package com.neuroyks.companion

import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedInputStream
import java.net.HttpURLConnection
import java.net.URL

data class HttpResult(
    val ok: Boolean,
    val code: Int,
    val body: String,
    val error: String = "",
)

data class EndpointProbe(
    val baseUrl: String,
    val ok: Boolean,
    val authOk: Boolean,
    val version: String,
    val message: String,
)

class SyncClient {

    fun orderedEndpoints(cfg: SyncSettings): List<Pair<String, Int>> {
        val list = mutableListOf<Pair<String, Int>>()
        val lan = cfg.lanUrl.trim().trimEnd('/')
        val remote = cfg.remoteUrl.trim().trimEnd('/')
        if (lan.startsWith("http://") || lan.startsWith("https://")) {
            list.add(lan to 2200)
        }
        if ((remote.startsWith("http://") || remote.startsWith("https://")) && remote != lan) {
            list.add(remote to 4500)
        }
        return list
    }

    fun probeFirstReachable(cfg: SyncSettings): EndpointProbe {
        val endpoints = orderedEndpoints(cfg)
        if (endpoints.isEmpty()) {
            return EndpointProbe("", ok = false, authOk = false, version = "", message = "PC adresi tanımlı değil.")
        }
        var lastError = "PC sunucusuna ulaşılamadı."
        for ((url, timeoutMs) in endpoints) {
            val res = httpGet("$url/api/sync/ping", cfg.token, timeoutMs, 3500)
            if (res.ok) {
                val obj = runCatching { JSONObject(res.body) }.getOrNull()
                if (obj != null && obj.optString("app") == "neuro-yks-27") {
                    val authOk = obj.optBoolean("auth_ok", false)
                    val ver = obj.optString("version", "")
                    if (!authOk) {
                        return EndpointProbe(
                            baseUrl = url,
                            ok = true,
                            authOk = false,
                            version = ver,
                            message = "PC bulundu ($url) ama eşleştirme anahtarı (token) geçersiz."
                        )
                    }
                    return EndpointProbe(
                        baseUrl = url,
                        ok = true,
                        authOk = true,
                        version = ver,
                        message = "PC bağlantısı hazır ($url)."
                    )
                }
            } else if (res.error.isNotBlank()) {
                lastError = "$url · ${res.error}"
            }
        }
        return EndpointProbe("", ok = false, authOk = false, version = "", message = lastError)
    }

    fun pushOps(
        baseUrl: String,
        token: String,
        deviceId: String,
        deviceName: String,
        ops: List<OutboxOp>,
        includeBundle: Boolean = true,
    ): HttpResult {
        val arr = JSONArray()
        for (op in ops) {
            val bodyObj = runCatching { JSONObject(op.bodyJson) }.getOrElse { JSONObject() }
            arr.put(
                JSONObject()
                    .put("client_op_id", op.clientOpId)
                    .put("path", op.path)
                    .put("body", bodyObj)
                    .put("created_at", op.createdAt)
            )
        }
        val payload = JSONObject()
            .put("device_id", deviceId)
            .put("device_name", deviceName)
            .put("include_bundle", includeBundle)
            .put("ops", arr)
            .toString()
        return httpPost("$baseUrl/api/sync/push", token, payload, 4000, 15000)
    }

    fun pullBundle(baseUrl: String, token: String, includeDecks: Boolean): HttpResult {
        val flag = if (includeDecks) "1" else "0"
        return httpGet("$baseUrl/api/sync/pull?include_decks=$flag", token, 4000, 20000)
    }

    fun fetchDeck(baseUrl: String, token: String, deckId: String): HttpResult {
        return httpGet("$baseUrl/api/sync/deck/$deckId", token, 3500, 10000)
    }

    fun downloadMedia(baseUrl: String, token: String, bucket: String, fileName: String): ByteArray? {
        val urlStr = "$baseUrl/$bucket/$fileName"
        var conn: HttpURLConnection? = null
        return try {
            conn = (URL(urlStr).openConnection() as HttpURLConnection).apply {
                requestMethod = "GET"
                connectTimeout = 2500
                readTimeout = 12000
                useCaches = false
                if (token.isNotBlank()) setRequestProperty("X-Neuro-Token", token)
            }
            if (conn.responseCode in 200..299) {
                BufferedInputStream(conn.inputStream).use { it.readBytes() }
            } else {
                null
            }
        } catch (_: Exception) {
            null
        } finally {
            conn?.disconnect()
        }
    }

    private fun httpGet(urlStr: String, token: String, connectMs: Int, readMs: Int): HttpResult {
        var conn: HttpURLConnection? = null
        return try {
            conn = (URL(urlStr).openConnection() as HttpURLConnection).apply {
                requestMethod = "GET"
                connectTimeout = connectMs
                readTimeout = readMs
                useCaches = false
                setRequestProperty("Accept", "application/json")
                if (token.isNotBlank()) setRequestProperty("X-Neuro-Token", token)
            }
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val body = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }.orEmpty()
            HttpResult(ok = code in 200..299, code = code, body = body, error = if (code in 200..299) "" else "HTTP $code")
        } catch (exc: Exception) {
            HttpResult(ok = false, code = 0, body = "", error = exc.message ?: "Bağlantı hatası")
        } finally {
            conn?.disconnect()
        }
    }

    private fun httpPost(urlStr: String, token: String, jsonBody: String, connectMs: Int, readMs: Int): HttpResult {
        var conn: HttpURLConnection? = null
        return try {
            val bytes = jsonBody.toByteArray(Charsets.UTF_8)
            conn = (URL(urlStr).openConnection() as HttpURLConnection).apply {
                requestMethod = "POST"
                connectTimeout = connectMs
                readTimeout = readMs
                doOutput = true
                useCaches = false
                setRequestProperty("Content-Type", "application/json; charset=utf-8")
                setRequestProperty("Accept", "application/json")
                setFixedLengthStreamingMode(bytes.size)
                if (token.isNotBlank()) setRequestProperty("X-Neuro-Token", token)
            }
            conn.outputStream.use { it.write(bytes) }
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val body = stream?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }.orEmpty()
            HttpResult(ok = code in 200..299, code = code, body = body, error = if (code in 200..299) "" else "HTTP $code")
        } catch (exc: Exception) {
            HttpResult(ok = false, code = 0, body = "", error = exc.message ?: "Bağlantı hatası")
        } finally {
            conn?.disconnect()
        }
    }
}
