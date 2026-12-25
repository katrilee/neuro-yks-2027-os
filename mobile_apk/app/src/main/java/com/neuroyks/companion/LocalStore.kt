package com.neuroyks.companion

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import android.os.Build
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.util.UUID

data class OutboxOp(
    val id: Long,
    val clientOpId: String,
    val path: String,
    val bodyJson: String,
    val createdAt: String,
    val attempts: Int,
    val lastError: String,
)

data class SyncSettings(
    val lanUrl: String,
    val remoteUrl: String,
    val token: String,
    val deviceId: String,
    val deviceName: String,
    val keepScreenOn: Boolean,
    val lastSyncAt: String,
    val lastEndpoint: String,
    val serverVersion: String,
)

class LocalStore(private val context: Context) :
    SQLiteOpenHelper(context, DB_NAME, null, DB_VERSION) {

    val mediaCacheDir: File by lazy {
        File(context.filesDir, "media_cache").apply { mkdirs() }
    }

    init {
        setWriteAheadLoggingEnabled(true)
    }

    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS kv_cache (
                k TEXT PRIMARY KEY,
                v TEXT NOT NULL,
                updated_at INTEGER NOT NULL
            )
            """.trimIndent()
        )
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS outbox_ops (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                client_op_id TEXT NOT NULL UNIQUE,
                path TEXT NOT NULL,
                body_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                last_error TEXT NOT NULL DEFAULT ''
            )
            """.trimIndent()
        )
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS settings (
                k TEXT PRIMARY KEY,
                v TEXT NOT NULL
            )
            """.trimIndent()
        )
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {
        // Non-destructive forward upgrades only
        onCreate(db)
    }

    fun seedIfNeeded() {
        val db = writableDatabase
        val hasState = getCache("state") != null
        val assets = context.assets

        if (!hasState) {
            val seedFiles = mapOf(
                "state" to "seed/state.json",
                "radar" to "seed/radar.json",
                "mastery" to "seed/mastery.json",
                "decks" to "seed/decks.json",
                "books_toc" to "seed/books_toc.json",
                "auto_status" to "seed/auto_status.json",
                "flow_active" to "seed/flow_active.json",
            )
            db.beginTransaction()
            try {
                for ((key, assetPath) in seedFiles) {
                    val raw = runCatching {
                        assets.open(assetPath).bufferedReader(Charsets.UTF_8).use { it.readText() }
                    }.getOrNull()
                    if (!raw.isNullOrBlank()) {
                        putCacheInternal(db, key, raw)
                    }
                }
                val deckFiles = runCatching { assets.list("seed/deck") ?: emptyArray() }.getOrDefault(emptyArray())
                for (fname in deckFiles) {
                    if (!fname.endsWith(".json")) continue
                    val did = fname.removeSuffix(".json")
                    val raw = runCatching {
                        assets.open("seed/deck/$fname").bufferedReader(Charsets.UTF_8).use { it.readText() }
                    }.getOrNull()
                    if (!raw.isNullOrBlank()) {
                        putCacheInternal(db, "deck:$did", raw)
                    }
                }
                db.setTransactionSuccessful()
            } finally {
                db.endTransaction()
            }
        }

        // Seed default PC LAN endpoint & pairing token on first install only (preserves user edits on upgrade)
        val defaultsRaw = runCatching {
            assets.open("seed/mobile_defaults.json").bufferedReader(Charsets.UTF_8).use { it.readText() }
        }.getOrNull()
        val defaults = defaultsRaw?.let { runCatching { JSONObject(it) }.getOrNull() }

        if (getSetting(KEY_DEVICE_ID).isBlank()) {
            setSetting(KEY_DEVICE_ID, "android_" + UUID.randomUUID().toString().take(8))
        }
        if (getSetting(KEY_DEVICE_NAME).isBlank()) {
            val model = "${Build.MANUFACTURER} ${Build.MODEL}".trim().ifBlank { "Android Telefon" }
            setSetting(KEY_DEVICE_NAME, model)
        }
        if (getSetting(KEY_LAN_URL).isBlank()) {
            val defLan = defaults?.optString("primary_lan_url", "").orEmpty()
            if (defLan.isNotBlank()) setSetting(KEY_LAN_URL, defLan)
        }
        if (getSetting(KEY_REMOTE_URL).isBlank()) {
            val defRemote = defaults?.optString("remote_url", "").orEmpty()
            if (defRemote.isNotBlank()) setSetting(KEY_REMOTE_URL, defRemote)
        }
        if (getSetting(KEY_TOKEN).isBlank()) {
            val defTok = defaults?.optString("token", "").orEmpty()
            if (defTok.isNotBlank()) setSetting(KEY_TOKEN, defTok)
        }
    }

    private fun putCacheInternal(db: SQLiteDatabase, key: String, value: String) {
        val cv = ContentValues().apply {
            put("k", key)
            put("v", value)
            put("updated_at", System.currentTimeMillis())
        }
        db.insertWithOnConflict("kv_cache", null, cv, SQLiteDatabase.CONFLICT_REPLACE)
    }

    fun getCache(key: String): String? {
        readableDatabase.rawQuery("SELECT v FROM kv_cache WHERE k = ? LIMIT 1", arrayOf(key)).use { c ->
            return if (c.moveToFirst()) c.getString(0) else null
        }
    }

    fun putCache(key: String, value: String) {
        putCacheInternal(writableDatabase, key, value)
    }

    fun applyBundle(bundle: JSONObject, overwriteState: Boolean) {
        val db = writableDatabase
        db.beginTransaction()
        try {
            if (overwriteState) {
                bundle.optJSONObject("state")?.let { putCacheInternal(db, "state", it.toString()) }
                bundle.optString("version", "").takeIf { it.isNotBlank() }?.let {
                    setSettingInternal(db, KEY_SERVER_VERSION, it)
                }
            }
            bundle.optJSONObject("radar")?.let { putCacheInternal(db, "radar", it.toString()) }
            bundle.optJSONObject("mastery")?.let { putCacheInternal(db, "mastery", it.toString()) }
            bundle.optJSONObject("decks")?.let { putCacheInternal(db, "decks", it.toString()) }
            bundle.optJSONObject("books_toc")?.let { putCacheInternal(db, "books_toc", it.toString()) }
            bundle.optJSONObject("auto_status")?.let { putCacheInternal(db, "auto_status", it.toString()) }
            bundle.optJSONObject("deck_details")?.let { details ->
                val keys = details.keys()
                while (keys.hasNext()) {
                    val did = keys.next()
                    details.optJSONObject(did)?.let { putCacheInternal(db, "deck:$did", it.toString()) }
                }
            }
            db.setTransactionSuccessful()
        } finally {
            db.endTransaction()
        }
    }

    fun enqueueOp(clientOpId: String, path: String, bodyJson: String, createdAt: String) {
        val cv = ContentValues().apply {
            put("client_op_id", clientOpId)
            put("path", path)
            put("body_json", bodyJson)
            put("created_at", createdAt)
            put("attempts", 0)
            put("last_error", "")
        }
        writableDatabase.insertWithOnConflict("outbox_ops", null, cv, SQLiteDatabase.CONFLICT_IGNORE)
    }

    fun getPendingOps(limit: Int = 100): List<OutboxOp> {
        val out = mutableListOf<OutboxOp>()
        readableDatabase.rawQuery(
            "SELECT id, client_op_id, path, body_json, created_at, attempts, last_error FROM outbox_ops ORDER BY id ASC LIMIT ?",
            arrayOf(limit.toString())
        ).use { c ->
            while (c.moveToNext()) {
                out.add(
                    OutboxOp(
                        id = c.getLong(0),
                        clientOpId = c.getString(1),
                        path = c.getString(2),
                        bodyJson = c.getString(3),
                        createdAt = c.getString(4),
                        attempts = c.getInt(5),
                        lastError = c.getString(6),
                    )
                )
            }
        }
        return out
    }

    fun getPendingOpsJson(limit: Int = 30): String {
        val arr = JSONArray()
        for (op in getPendingOps(limit)) {
            arr.put(
                JSONObject()
                    .put("clientOpId", op.clientOpId)
                    .put("path", op.path)
                    .put("bodyJson", op.bodyJson)
                    .put("createdAt", op.createdAt)
                    .put("attempts", op.attempts)
                    .put("lastError", op.lastError)
            )
        }
        return arr.toString()
    }

    fun getPendingCount(): Int {
        readableDatabase.rawQuery("SELECT COUNT(*) FROM outbox_ops", null).use { c ->
            return if (c.moveToFirst()) c.getInt(0) else 0
        }
    }

    fun removeConfirmedOps(opIds: Collection<String>) {
        if (opIds.isEmpty()) return
        val db = writableDatabase
        db.beginTransaction()
        try {
            for (id in opIds) {
                db.delete("outbox_ops", "client_op_id = ?", arrayOf(id))
            }
            db.setTransactionSuccessful()
        } finally {
            db.endTransaction()
        }
    }

    fun markOpFailure(clientOpId: String, error: String) {
        writableDatabase.execSQL(
            "UPDATE outbox_ops SET attempts = attempts + 1, last_error = ? WHERE client_op_id = ?",
            arrayOf(error.take(240), clientOpId)
        )
    }

    private fun setSettingInternal(db: SQLiteDatabase, key: String, value: String) {
        val cv = ContentValues().apply {
            put("k", key)
            put("v", value)
        }
        db.insertWithOnConflict("settings", null, cv, SQLiteDatabase.CONFLICT_REPLACE)
    }

    fun getSetting(key: String, default: String = ""): String {
        readableDatabase.rawQuery("SELECT v FROM settings WHERE k = ? LIMIT 1", arrayOf(key)).use { c ->
            return if (c.moveToFirst()) c.getString(0) else default
        }
    }

    fun setSetting(key: String, value: String) {
        setSettingInternal(writableDatabase, key, value)
    }

    fun getSettings(): SyncSettings {
        return SyncSettings(
            lanUrl = getSetting(KEY_LAN_URL).trim().trimEnd('/'),
            remoteUrl = getSetting(KEY_REMOTE_URL).trim().trimEnd('/'),
            token = getSetting(KEY_TOKEN).trim(),
            deviceId = getSetting(KEY_DEVICE_ID, "android"),
            deviceName = getSetting(KEY_DEVICE_NAME, "Android Telefon"),
            keepScreenOn = getSetting(KEY_KEEP_SCREEN_ON, "0") == "1",
            lastSyncAt = getSetting(KEY_LAST_SYNC_AT),
            lastEndpoint = getSetting(KEY_LAST_ENDPOINT),
            serverVersion = getSetting(KEY_SERVER_VERSION),
        )
    }

    fun saveConnectionSettings(lanUrl: String, remoteUrl: String, token: String) {
        setSetting(KEY_LAN_URL, lanUrl.trim().trimEnd('/'))
        setSetting(KEY_REMOTE_URL, remoteUrl.trim().trimEnd('/'))
        if (token.isNotBlank()) {
            setSetting(KEY_TOKEN, token.trim())
        }
    }

    fun getCachedMediaFile(bucket: String, fileName: String): File? {
        if (!isSafeSegment(bucket) || !isSafeSegment(fileName)) return null
        val f = File(File(mediaCacheDir, bucket), fileName)
        return if (f.isFile && f.length() > 0L) f else null
    }

    fun saveCachedMedia(bucket: String, fileName: String, bytes: ByteArray): File? {
        if (!isSafeSegment(bucket) || !isSafeSegment(fileName) || bytes.isEmpty()) return null
        val dir = File(mediaCacheDir, bucket).apply { mkdirs() }
        val tmp = File(dir, "$fileName.tmp")
        val target = File(dir, fileName)
        return runCatching {
            tmp.writeBytes(bytes)
            if (target.exists()) target.delete()
            if (!tmp.renameTo(target)) {
                tmp.copyTo(target, overwrite = true)
                tmp.delete()
            }
            target
        }.getOrNull()
    }

    fun isSafeSegment(seg: String): Boolean {
        return seg.isNotBlank() &&
            !seg.contains("..") &&
            !seg.contains('/') &&
            !seg.contains('\\') &&
            !seg.contains('\u0000')
    }

    companion object {
        private const val DB_NAME = "neuro_yks.db"
        private const val DB_VERSION = 1

        const val KEY_LAN_URL = "lan_url"
        const val KEY_REMOTE_URL = "remote_url"
        const val KEY_TOKEN = "auth_token"
        const val KEY_DEVICE_ID = "device_id"
        const val KEY_DEVICE_NAME = "device_name"
        const val KEY_KEEP_SCREEN_ON = "keep_screen_on"
        const val KEY_LAST_SYNC_AT = "last_sync_at"
        const val KEY_LAST_ENDPOINT = "last_endpoint"
        const val KEY_SERVER_VERSION = "server_version"
    }
}
