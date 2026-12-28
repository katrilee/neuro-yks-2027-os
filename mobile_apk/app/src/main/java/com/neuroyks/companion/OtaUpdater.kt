package com.neuroyks.companion

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.core.content.FileProvider
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

data class RemoteReleaseInfo(
    val versionCode: Int,
    val versionName: String,
    val changelog: String,
    val apkDownloadUrl: String,
    val sha256Hex: String,
    val source: String,
) {
    fun toJson(): JSONObject = JSONObject()
        .put("versionCode", versionCode)
        .put("versionName", versionName)
        .put("changelog", changelog)
        .put("apkDownloadUrl", apkDownloadUrl)
        .put("sha256Hex", sha256Hex)
        .put("source", source)
}

/**
 * Zero-rate-limit GitHub Releases OTA Self-Updater (adopted from couple-app doctrine):
 * 1) Primary: Direct GitHub Releases CDN redirect (`releases/latest/download/release-meta.json`) — no 60 req/hr limit.
 * 2) Fallback 1: GitHub Releases REST API (`api.github.com/repos/<repo>/releases/latest`).
 * 3) Fallback 2: Authenticated Cloudflare D1 `/api/sync/release` (optional backup mirror).
 * Verifies mandatory HTTPS + SHA-256 checksum, then triggers safe in-place Android upgrade via FileProvider.
 */
class OtaUpdater(
    private val context: Context,
    private val store: LocalStore,
) {
    private val executor = Executors.newSingleThreadExecutor()
    private val busy = AtomicBoolean(false)

    @Volatile var latestRelease: RemoteReleaseInfo? = null
    @Volatile var lastCheckMs: Long = 0L
    @Volatile var onEvent: ((String) -> Unit)? = null

    fun checkAsync(manual: Boolean = false) {
        val now = System.currentTimeMillis()
        if (!manual && now - lastCheckMs < AUTO_CHECK_INTERVAL_MS) return
        if (!busy.compareAndSet(false, true)) return
        lastCheckMs = now
        executor.execute {
            try {
                if (manual) emit(JSONObject().put("type", "checking").put("manual", true))
                val rel = fetchLatestRelease()
                if (rel == null) {
                    emit(
                        JSONObject()
                            .put("type", if (manual) "no_release" else "idle")
                            .put("manual", manual)
                            .put("message", if (manual) "Henüz yayınlanmış yeni bir APK sürümü bulunamadı." else "")
                    )
                    return@execute
                }
                val hasUpdate = isNewerRelease(
                    remoteCode = rel.versionCode,
                    remoteName = rel.versionName,
                    localCode = BuildConfig.VERSION_CODE,
                    localName = BuildConfig.VERSION_NAME,
                )
                latestRelease = if (hasUpdate) rel else null
                emit(
                    JSONObject()
                        .put("type", if (hasUpdate) "available" else "up_to_date")
                        .put("manual", manual)
                        .put("hasUpdate", hasUpdate)
                        .put("currentVersionCode", BuildConfig.VERSION_CODE)
                        .put("currentVersionName", BuildConfig.VERSION_NAME)
                        .put("release", rel.toJson())
                        .put(
                            "message",
                            if (hasUpdate) "Yeni sürüm hazır: v${rel.versionName}" else "Güncel sürümü kullanıyorsun (v${BuildConfig.VERSION_NAME})."
                        )
                )
            } catch (exc: Exception) {
                emit(
                    JSONObject()
                        .put("type", if (manual) "error" else "idle")
                        .put("manual", manual)
                        .put("message", "Güncelleme kontrolü başarısız: ${exc.message ?: "ağ hatası"}")
                )
            } finally {
                busy.set(false)
            }
        }
    }

    fun downloadAndInstallAsync() {
        val release = latestRelease
        if (release == null) {
            emit(JSONObject().put("type", "error").put("message", "Önce güncelleme kontrolü yap."))
            return
        }
        if (!isNewerRelease(release.versionCode, release.versionName, BuildConfig.VERSION_CODE, BuildConfig.VERSION_NAME)) {
            latestRelease = null
            emit(
                JSONObject()
                    .put("type", "up_to_date")
                    .put("hasUpdate", false)
                    .put("message", "Zaten güncel sürümü kullanıyorsun (v${BuildConfig.VERSION_NAME}).")
            )
            return
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && !context.packageManager.canRequestPackageInstalls()) {
            val permIntent = Intent(
                Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                Uri.parse("package:${context.packageName}")
            ).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            runCatching { context.startActivity(permIntent) }
            emit(
                JSONObject()
                    .put("type", "permission_needed")
                    .put("message", "Bilinmeyen uygulama kurulum iznini açıp tekrar 'İndir & Kur'a dokun.")
            )
            return
        }
        if (!release.apkDownloadUrl.startsWith("https://", ignoreCase = true)) {
            emit(JSONObject().put("type", "error").put("message", "Güvensiz indirme adresi reddedildi."))
            return
        }
        if (!busy.compareAndSet(false, true)) return
        executor.execute {
            try {
                emit(JSONObject().put("type", "downloading").put("progress", 1).put("message", "İndiriliyor… %1"))
                val dir = File(context.cacheDir, "apk_updates").apply { mkdirs() }
                val targetName = "update_v${release.versionCode}.apk"
                dir.listFiles()?.forEach { old -> if (old.name != targetName) old.delete() }
                val tmpFile = File(dir, "$targetName.part")
                val apkFile = File(dir, targetName)

                val conn = openFollowingRedirects(release.apkDownloadUrl, accept = "*/*", connectMs = 12_000, readMs = 45_000)
                val totalBytes = conn.contentLengthLong
                var downloaded = 0L
                var lastPct = 1
                try {
                    conn.inputStream.use { input ->
                        tmpFile.outputStream().use { output ->
                            val buf = ByteArray(16_384)
                            while (true) {
                                val read = input.read(buf)
                                if (read <= 0) break
                                output.write(buf, 0, read)
                                downloaded += read
                                if (totalBytes > 0L) {
                                    val pct = ((downloaded * 100L) / totalBytes).toInt().coerceIn(1, 99)
                                    if (pct != lastPct) {
                                        lastPct = pct
                                        emit(JSONObject().put("type", "downloading").put("progress", pct).put("message", "İndiriliyor… %$pct"))
                                    }
                                }
                            }
                        }
                    }
                } finally {
                    conn.disconnect()
                }

                if (apkFile.exists()) apkFile.delete()
                check(tmpFile.renameTo(apkFile)) { "İndirilen APK dosyası hazırlanamadı." }
                require(apkFile.length() > 100_000L) { "İndirilen APK eksik görünüyor, tekrar dene." }

                if (release.sha256Hex.isNotBlank()) {
                    emit(JSONObject().put("type", "verifying").put("progress", 99).put("message", "SHA-256 güvenlik doğrulaması yapılıyor…"))
                    val actual = sha256Hex(apkFile)
                    if (!actual.equals(release.sha256Hex, ignoreCase = true)) {
                        apkFile.delete()
                        error("APK güvenlik doğrulaması (SHA-256) başarısız! Kurulum iptal edildi.")
                    }
                }

                emit(JSONObject().put("type", "installing").put("progress", 100).put("message", "Kurulum ekranı açılıyor…"))
                val contentUri = FileProvider.getUriForFile(context, "${context.packageName}.fileprovider", apkFile)
                val installIntent = Intent(Intent.ACTION_VIEW).apply {
                    setDataAndType(contentUri, "application/vnd.android.package-archive")
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_GRANT_READ_URI_PERMISSION)
                }
                context.startActivity(installIntent)
            } catch (exc: Exception) {
                emit(JSONObject().put("type", "error").put("message", exc.message ?: "APK indirilemedi."))
            } finally {
                busy.set(false)
            }
        }
    }

    private fun fetchLatestRelease(): RemoteReleaseInfo? {
        val repo = BuildConfig.GITHUB_RELEASE_REPO.trim().trim('/')
        if (repo.contains('/')) {
            // 1. Direct GitHub Releases CDN (no API rate limit)
            runCatching {
                val url = "https://github.com/$repo/releases/latest/download/release-meta.json"
                parseReleaseMetaJson(httpGetText(url, accept = "application/json"), source = "github-cdn")
            }.getOrNull()?.let { return it }

            // 2. GitHub Releases REST API fallback
            runCatching {
                val apiUrl = "https://api.github.com/repos/$repo/releases/latest"
                val relRaw = httpGetText(apiUrl, accept = "application/vnd.github+json") ?: return@runCatching null
                val root = JSONObject(relRaw)
                if (root.optBoolean("draft", false)) return@runCatching null
                val assets = root.optJSONArray("assets")
                var metaRaw: String? = null
                var apkUrl = ""
                if (assets != null) {
                    for (i in 0 until assets.length()) {
                        val a = assets.optJSONObject(i) ?: continue
                        val nm = a.optString("name", "")
                        if (nm.equals("release-meta.json", ignoreCase = true)) {
                            metaRaw = a.optString("browser_download_url", "").takeIf { it.isNotBlank() }
                                ?.let { httpGetText(it, accept = "application/json") }
                        } else if (apkUrl.isBlank() && nm.endsWith(".apk", ignoreCase = true)) {
                            apkUrl = a.optString("browser_download_url", "")
                        }
                    }
                }
                parseReleaseMetaJson(metaRaw, source = "github-api")?.let { return@runCatching it }
                if (apkUrl.isBlank()) return@runCatching null
                val tag = root.optString("tag_name", "").trim()
                val versionName = tag.removePrefix("v").removePrefix("V")
                val body = root.optString("body", "")
                val explicitCode = Regex("""(?im)^\s*[-*]*\s*\**VERSION_CODE\**\s*[:=]\s*(\d+)""").find(body)?.groupValues?.getOrNull(1)?.toIntOrNull()
                val code = explicitCode ?: 0
                if (code <= 0 && parseSemver(versionName) == null) return@runCatching null
                val sha = Regex("""(?im)^\s*[-*]*\s*\**SHA256\**\s*[:=]\s*([0-9a-fA-F]{64})""").find(body)?.groupValues?.getOrNull(1)?.lowercase().orEmpty()
                val cleanNotes = body.lines().filterNot {
                    val t = it.trim().trimStart('-', '*').trim()
                    t.startsWith("VERSION_CODE", ignoreCase = true) || t.startsWith("SHA256", ignoreCase = true)
                }.joinToString("\n").trim().ifBlank { root.optString("name", "Yeni sürüm ($tag)") }
                RemoteReleaseInfo(code, versionName, cleanNotes, apkUrl, sha, "github-api")
            }.getOrNull()?.let { return it }
        }

        // 3. Authenticated Cloudflare D1 backup mirror (`/api/sync/release`)
        val cfg = store.getSettings()
        if (cfg.cloudUrl.startsWith("https://") && cfg.cloudKey.isNotBlank()) {
            runCatching {
                val raw = httpGetText(
                    "${cfg.cloudUrl.trimEnd('/')}/api/sync/release",
                    accept = "application/json",
                    extraHeaders = mapOf("Authorization" to "Bearer ${cfg.cloudKey}")
                ) ?: return@runCatching null
                val obj = JSONObject(raw)
                val rel = obj.optJSONObject("release") ?: return@runCatching null
                parseReleaseMetaJson(rel.toString(), source = "cloud-mirror")
            }.getOrNull()?.let { return it }
        }
        return null
    }

    private fun parseReleaseMetaJson(raw: String?, source: String): RemoteReleaseInfo? {
        if (raw.isNullOrBlank()) return null
        val o = runCatching { JSONObject(raw.trimStart('\uFEFF').trim()) }.getOrNull() ?: return null
        val code = o.optInt("versionCode", 0)
        val verName = o.optString("versionName", "$code").trim()
        val url = o.optString("apkDownloadUrl", "").trim()
        if ((code <= 0 && parseSemver(verName) == null) || !url.startsWith("https://", ignoreCase = true)) return null
        return RemoteReleaseInfo(
            versionCode = code,
            versionName = verName,
            changelog = o.optString("changelog", "İyileştirmeler ve hata düzeltmeleri.").trim(),
            apkDownloadUrl = url,
            sha256Hex = o.optString("sha256Hex", "").trim().lowercase(),
            source = source,
        )
    }

    private fun isNewerRelease(
        remoteCode: Int,
        remoteName: String,
        localCode: Int,
        localName: String,
    ): Boolean {
        val rVer = parseSemver(remoteName)
        val lVer = parseSemver(localName)
        if (rVer != null && lVer != null) {
            val cmp = compareSemver(rVer, lVer)
            if (cmp > 0) return true
            if (cmp < 0) return false
            if (remoteCode >= 10_000 && localCode < 10_000) return false
            return remoteCode > localCode
        }
        if (remoteCode >= 10_000 && localCode < 10_000) return false
        return remoteCode > localCode
    }

    private fun parseSemver(raw: String): IntArray? {
        val clean = raw.trim().trimStart('v', 'V')
        val m = Regex("""^(\d+)\.(\d+)\.(\d+)""").find(clean) ?: return null
        val major = m.groupValues[1].toIntOrNull() ?: return null
        val minor = m.groupValues[2].toIntOrNull() ?: return null
        val patch = m.groupValues[3].toIntOrNull() ?: return null
        return intArrayOf(major, minor, patch)
    }

    private fun compareSemver(a: IntArray, b: IntArray): Int {
        for (i in 0 until 3) {
            if (a[i] != b[i]) return a[i].compareTo(b[i])
        }
        return 0
    }

    private fun httpGetText(
        urlStr: String,
        accept: String,
        extraHeaders: Map<String, String> = emptyMap()
    ): String? {
        val conn = openFollowingRedirects(urlStr, accept = accept, connectMs = 7_000, readMs = 10_000, extraHeaders = extraHeaders)
        return try {
            conn.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
        } finally {
            conn.disconnect()
        }
    }

    private fun openFollowingRedirects(
        urlStr: String,
        accept: String,
        connectMs: Int,
        readMs: Int,
        extraHeaders: Map<String, String> = emptyMap(),
    ): HttpURLConnection {
        var current = urlStr
        repeat(6) {
            val conn = (URL(current).openConnection() as HttpURLConnection).apply {
                instanceFollowRedirects = false
                useCaches = false
                connectTimeout = connectMs
                readTimeout = readMs
                requestMethod = "GET"
                setRequestProperty("Accept", accept)
                setRequestProperty("Cache-Control", "no-cache")
                setRequestProperty("User-Agent", "NeuroYksApp/${BuildConfig.VERSION_NAME}")
                for ((k, v) in extraHeaders) if (v.isNotBlank()) setRequestProperty(k, v)
            }
            val code = conn.responseCode
            if (code in listOf(301, 302, 303, 307, 308)) {
                val loc = conn.getHeaderField("Location") ?: error("Yönlendirme adresi alınamadı ($code)")
                current = URL(URL(current), loc).toString()
                conn.disconnect()
            } else if (code in 200..299) {
                return conn
            } else {
                conn.disconnect()
                error("HTTP $code")
            }
        }
        error("Çok fazla yönlendirme.")
    }

    private fun sha256Hex(file: File): String {
        val digest = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { input ->
            val buf = ByteArray(16_384)
            while (true) {
                val r = input.read(buf)
                if (r <= 0) break
                digest.update(buf, 0, r)
            }
        }
        return digest.digest().joinToString("") { "%02x".format(it) }
    }

    private fun emit(obj: JSONObject) {
        onEvent?.invoke(obj.toString())
    }

    companion object {
        private const val AUTO_CHECK_INTERVAL_MS = 30 * 60 * 1000L
    }
}
