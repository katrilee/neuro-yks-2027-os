package com.neuroyks.companion

import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedInputStream
import java.net.HttpURLConnection
import java.net.URL

data class HttpResult(val ok: Boolean, val code: Int, val body: String, val error: String = "")

data class EndpointProbe(
    val mode: String, // "cloud" | "lan" | ""
    val baseUrl: String,
    val ok: Boolean,
    val authOk: Boolean,
    val version: String,
    val message: String,
)

class SyncClient {

    /**
     * CLOUD-FIRST (Zero-IP, works 24/7 even when PC is completely turned OFF!):
     * 1) Always tries permanent Cloudflare Pages + D1 URL first.
     * 2) Falls back to optional LAN / remote PC URL if cloud is unreachable.
     */
    fun probeFirstReachable(cfg: SyncSettings): EndpointProbe {
        var lastError = "Bulut veya PC sunucusuna ulaşılamadı."

        val cloud = cfg.cloudUrl.trim().trimEnd('/')
        if ((cloud.startsWith("https://") || cloud.startsWith("http://")) && cfg.cloudKey.isNotBlank()) {
            val verRes = httpGet("$cloud/api/sync/version", mapOf("Authorization" to "Bearer ${cfg.cloudKey}"), 4000, 6000)
            if (verRes.ok) {
                val vo = runCatching { JSONObject(verRes.body) }.getOrNull()
                if (vo != null && vo.optBoolean("ok", false)) {
                    return EndpointProbe("cloud", cloud, true, true, vo.optString("version", ""), "7/24 Bulut bağlantısı hazır ($cloud).")
                }
            } else if (verRes.code == 401) {
                return EndpointProbe("cloud", cloud, true, false, "", "Bulut erişim anahtarı geçersiz.")
            } else if (verRes.error.isNotBlank()) {
                lastError = "Bulut: ${verRes.error}"
            }
        }

        val candidates = listOf(cfg.lanUrl to 1800, cfg.remoteUrl to 3500)
        for ((rawUrl, timeoutMs) in candidates) {
            val url = rawUrl.trim().trimEnd('/')
            if (!url.startsWith("http://") && !url.startsWith("https://")) continue
            val res = httpGet("$url/api/sync/ping", mapOf("X-Neuro-Token" to cfg.token), timeoutMs, 3500)
            if (res.ok) {
                val obj = runCatching { JSONObject(res.body) }.getOrNull()
                if (obj != null && obj.optString("app") == "neuro-yks-27") {
                    val authOk = obj.optBoolean("auth_ok", false)
                    val ver = obj.optString("version", "")
                    return if (authOk) EndpointProbe("lan", url, true, true, ver, "PC bağlantısı hazır ($url).")
                    else EndpointProbe("lan", url, true, false, ver, "PC bulundu ama LAN anahtarı geçersiz.")
                }
            } else if (res.error.isNotBlank()) {
                lastError = "$url · ${res.error}"
            }
        }
        return EndpointProbe("", "", false, false, "", lastError)
    }

    // ---- Cloudflare D1 Cloud Sync (PC-independent 24/7) ----
    fun pushCloudEvent(baseUrl: String, ardaKey: String, op: OutboxOp): HttpResult {
        val bodyObj = runCatching { JSONObject(op.bodyJson) }.getOrElse { JSONObject() }
        val payload = JSONObject()
            .put("id", op.clientOpId)
            .put("path", op.path)
            .put("body", bodyObj)
            .put("created_at", op.createdAt)
            .toString()
        return httpPost("$baseUrl/api/sync/event", mapOf("Authorization" to "Bearer $ardaKey"), payload, 4500, 15000)
    }

    fun pullCloudState(baseUrl: String, ardaKey: String): HttpResult =
        httpGet("$baseUrl/api/sync/state", mapOf("Authorization" to "Bearer $ardaKey"), 4500, 18000)

    fun pullCloudExtras(baseUrl: String, ardaKey: String): HttpResult =
        httpGet("$baseUrl/api/sync/extras", mapOf("Authorization" to "Bearer $ardaKey"), 4500, 15000)

    fun pullCloudDecks(baseUrl: String, ardaKey: String): HttpResult =
        httpGet("$baseUrl/api/sync/decks", mapOf("Authorization" to "Bearer $ardaKey"), 4500, 12000)

    fun fetchCloudDeck(baseUrl: String, ardaKey: String, deckId: String): HttpResult =
        httpGet("$baseUrl/api/sync/deck/$deckId", mapOf("Authorization" to "Bearer $ardaKey"), 4500, 12000)

    // ---- Optional Direct LAN PC Sync ----
    fun pushOps(baseUrl: String, token: String, deviceId: String, deviceName: String, ops: List<OutboxOp>, includeBundle: Boolean = true): HttpResult {
        val arr = JSONArray()
        for (op in ops) {
            val bodyObj = runCatching { JSONObject(op.bodyJson) }.getOrElse { JSONObject() }
            arr.put(JSONObject().put("client_op_id", op.clientOpId).put("path", op.path).put("body", bodyObj).put("created_at", op.createdAt))
        }
        val payload = JSONObject()
            .put("device_id", deviceId)
            .put("device_name", deviceName)
            .put("include_bundle", includeBundle)
            .put("ops", arr)
            .toString()
        return httpPost("$baseUrl/api/sync/push", mapOf("X-Neuro-Token" to token), payload, 4000, 15000)
    }

    fun pullBundle(baseUrl: String, token: String, includeDecks: Boolean): HttpResult =
        httpGet("$baseUrl/api/sync/pull?include_decks=${if (includeDecks) "1" else "0"}", mapOf("X-Neuro-Token" to token), 4000, 20000)

    fun fetchDeck(baseUrl: String, token: String, deckId: String): HttpResult =
        httpGet("$baseUrl/api/sync/deck/$deckId", mapOf("X-Neuro-Token" to token), 3500, 10000)

    fun downloadMedia(baseUrl: String, token: String, bucket: String, fileName: String): ByteArray? {
        var conn: HttpURLConnection? = null
        return try {
            conn = (URL("$baseUrl/$bucket/$fileName").openConnection() as HttpURLConnection).apply {
                requestMethod = "GET"; connectTimeout = 2500; readTimeout = 12000; useCaches = false
                if (token.isNotBlank()) setRequestProperty("X-Neuro-Token", token)
            }
            if (conn.responseCode in 200..299) BufferedInputStream(conn.inputStream).use { it.readBytes() } else null
        } catch (_: Exception) { null } finally { conn?.disconnect() }
    }

    private fun httpGet(urlStr: String, headers: Map<String, String>, connectMs: Int, readMs: Int): HttpResult {
        var conn: HttpURLConnection? = null
        return try {
            conn = (URL(urlStr).openConnection() as HttpURLConnection).apply {
                requestMethod = "GET"; connectTimeout = connectMs; readTimeout = readMs; useCaches = false
                setRequestProperty("Accept", "application/json")
                for ((k, v) in headers) if (v.isNotBlank()) setRequestProperty(k, v)
            }
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val body = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }.orEmpty()
            HttpResult(code in 200..299, code, body, if (code in 200..299) "" else "HTTP $code")
        } catch (exc: Exception) {
            HttpResult(false, 0, "", exc.message ?: "Bağlantı hatası")
        } finally { conn?.disconnect() }
    }

    private fun httpPost(urlStr: String, headers: Map<String, String>, jsonBody: String, connectMs: Int, readMs: Int): HttpResult {
        var conn: HttpURLConnection? = null
        return try {
            val bytes = jsonBody.toByteArray(Charsets.UTF_8)
            conn = (URL(urlStr).openConnection() as HttpURLConnection).apply {
                requestMethod = "POST"; connectTimeout = connectMs; readTimeout = readMs
                doOutput = true; useCaches = false
                setRequestProperty("Content-Type", "application/json; charset=utf-8")
                setRequestProperty("Accept", "application/json")
                setFixedLengthStreamingMode(bytes.size)
                for ((k, v) in headers) if (v.isNotBlank()) setRequestProperty(k, v)
            }
            conn.outputStream.use { it.write(bytes) }
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val body = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }.orEmpty()
            HttpResult(code in 200..299, code, body, if (code in 200..299) "" else "HTTP $code")
        } catch (exc: Exception) {
            HttpResult(false, 0, "", exc.message ?: "Bağlantı hatası")
        } finally { conn?.disconnect() }
    }
}
