package com.neuroyks.companion

import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

data class SyncOutcome(
    val ok: Boolean,
    val applied: Int,
    val skipped: Int,
    val pendingAfter: Int,
    val endpoint: String,
    val message: String,
)

class SyncManager(
    private val context: Context,
    val store: LocalStore,
    val client: SyncClient = SyncClient(),
) {
    private val executor = Executors.newSingleThreadExecutor()
    private val isSyncing = AtomicBoolean(false)

    @Volatile
    var lastState: String = "offline" // online | syncing | pending | offline | error

    @Volatile
    var lastError: String = ""

    @Volatile
    var activeEndpoint: String = ""

    @Volatile
    var lastKnownOnline: Boolean = false

    interface Listener {
        fun onSyncStatusChanged(statusJson: String)
        fun onSyncCompleted(infoJson: String)
        fun onTestResult(resultJson: String)
    }

    @Volatile
    var listener: Listener? = null

    fun registerNetworkWatcher() {
        runCatching {
            val cm = context.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
            val req = NetworkRequest.Builder()
                .addCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
                .build()
            cm.registerNetworkCallback(req, object : ConnectivityManager.NetworkCallback() {
                override fun onAvailable(network: Network) {
                    requestAsyncSync(forceFullPull = false)
                }
            })
            // Also watch Wi-Fi LAN networks even without internet (home offline router -> PC sync!)
            val wifiReq = NetworkRequest.Builder()
                .addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
                .build()
            cm.registerNetworkCallback(wifiReq, object : ConnectivityManager.NetworkCallback() {
                override fun onAvailable(network: Network) {
                    requestAsyncSync(forceFullPull = false)
                }
            })
        }
    }

    fun scheduleBackgroundWorkers() {
        runCatching {
            val constraints = Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .build()
            val periodic = PeriodicWorkRequestBuilder<SyncWorker>(15, TimeUnit.MINUTES)
                .setConstraints(constraints)
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 30, TimeUnit.SECONDS)
                .build()
            WorkManager.getInstance(context).enqueueUniquePeriodicWork(
                "neuro_periodic_sync",
                ExistingPeriodicWorkPolicy.KEEP,
                periodic
            )
        }
    }

    fun enqueueOneShotWorker() {
        runCatching {
            val constraints = Constraints.Builder()
                .setRequiredNetworkType(NetworkType.CONNECTED)
                .build()
            val req = OneTimeWorkRequestBuilder<SyncWorker>()
                .setConstraints(constraints)
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 15, TimeUnit.SECONDS)
                .build()
            WorkManager.getInstance(context).enqueueUniqueWork(
                "neuro_outbox_sync",
                ExistingWorkPolicy.REPLACE,
                req
            )
        }
    }

    fun getStatusJson(): String {
        val pending = store.getPendingCount()
        val cfg = store.getSettings()
        val effectiveState = when {
            lastState == "syncing" -> "syncing"
            pending > 0 && lastState != "error" -> "pending"
            else -> lastState
        }
        return JSONObject()
            .put("state", effectiveState)
            .put("pendingCount", pending)
            .put("lastSyncAt", cfg.lastSyncAt.ifBlank { JSONObject.NULL })
            .put("activeEndpoint", activeEndpoint.ifBlank { cfg.lastEndpoint })
            .put("lastError", lastError)
            .toString()
    }

    private fun emitStatus() {
        listener?.onSyncStatusChanged(getStatusJson())
    }

    fun requestAsyncSync(forceFullPull: Boolean = false) {
        if (store.getPendingCount() > 0) {
            enqueueOneShotWorker()
        }
        executor.execute {
            syncBlocking(forceFullPull)
        }
    }

    fun testConnectionAsync() {
        executor.execute {
            val probe = client.probeFirstReachable(store.getSettings())
            lastKnownOnline = probe.ok && probe.authOk
            if (probe.ok && probe.authOk) {
                activeEndpoint = probe.baseUrl
                store.setSetting(LocalStore.KEY_LAST_ENDPOINT, probe.baseUrl)
                lastState = if (store.getPendingCount() > 0) "pending" else "online"
                lastError = ""
            } else {
                lastError = probe.message
                lastState = if (probe.ok && !probe.authOk) "error" else "offline"
            }
            emitStatus()
            listener?.onTestResult(
                JSONObject()
                    .put("ok", probe.ok && probe.authOk)
                    .put("message", probe.message)
                    .toString()
            )
        }
    }

    fun syncBlocking(forceFullPull: Boolean = false): SyncOutcome {
        if (!isSyncing.compareAndSet(false, true)) {
            return SyncOutcome(
                ok = true,
                applied = 0,
                skipped = 0,
                pendingAfter = store.getPendingCount(),
                endpoint = activeEndpoint,
                message = "Eşitleme zaten devam ediyor."
            )
        }
        try {
            val cfg = store.getSettings()
            val pendingBefore = store.getPendingCount()
            lastState = "syncing"
            lastError = ""
            emitStatus()

            val probe = client.probeFirstReachable(cfg)
            if (!probe.ok || !probe.authOk) {
                lastKnownOnline = false
                lastError = if (probe.ok && !probe.authOk) probe.message else ""
                lastState = if (probe.ok && !probe.authOk) "error" else if (pendingBefore > 0) "pending" else "offline"
                if (pendingBefore > 0) enqueueOneShotWorker()
                emitStatus()
                return SyncOutcome(
                    ok = false,
                    applied = 0,
                    skipped = 0,
                    pendingAfter = store.getPendingCount(),
                    endpoint = "",
                    message = probe.message
                )
            }

            lastKnownOnline = true
            val baseUrl = probe.baseUrl
            activeEndpoint = baseUrl
            store.setSetting(LocalStore.KEY_LAST_ENDPOINT, baseUrl)

            var appliedTotal = 0
            var skippedTotal = 0
            var pushedBundle: JSONObject? = null

            // 1. Push pending outbox ops FIRST (idempotent batch replay)
            val ops = store.getPendingOps(100)
            if (ops.isNotEmpty()) {
                val pushRes = client.pushOps(
                    baseUrl = baseUrl,
                    token = cfg.token,
                    deviceId = cfg.deviceId,
                    deviceName = cfg.deviceName,
                    ops = ops,
                    includeBundle = true
                )
                if (pushRes.ok) {
                    val obj = runCatching { JSONObject(pushRes.body) }.getOrNull()
                    if (obj != null && obj.optBoolean("ok", false)) {
                        appliedTotal = obj.optInt("applied", 0)
                        skippedTotal = obj.optInt("skipped_duplicates", 0)
                        val resultsArr = obj.optJSONArray("results")
                        val confirmed = mutableListOf<String>()
                        if (resultsArr != null) {
                            for (i in 0 until resultsArr.length()) {
                                val r = resultsArr.optJSONObject(i) ?: continue
                                val cid = r.optString("client_op_id", "")
                                if (cid.isNotBlank() && r.optBoolean("confirmed", false)) {
                                    confirmed.add(cid)
                                } else if (cid.isNotBlank()) {
                                    store.markOpFailure(cid, r.optString("error", "Sunucu hatası"))
                                }
                            }
                        }
                        store.removeConfirmedOps(confirmed)
                        pushedBundle = obj.optJSONObject("bundle")
                    }
                } else {
                    lastError = pushRes.error.ifBlank { "Gönderim hatası" }
                    lastState = "error"
                    enqueueOneShotWorker()
                    emitStatus()
                    return SyncOutcome(
                        ok = false,
                        applied = 0,
                        skipped = 0,
                        pendingAfter = store.getPendingCount(),
                        endpoint = baseUrl,
                        message = lastError
                    )
                }
            }

            // 2. Pull fresh snapshot (skip full deck dump unless manual/version changed/missing decks)
            val pendingAfterPush = store.getPendingCount()
            val needFullDecks = forceFullPull || store.getCache("decks").isNullOrBlank()
            val serverVerChanged = probe.version.isNotBlank() && probe.version != cfg.serverVersion
            val bundleToApply = if (pushedBundle != null && !needFullDecks) {
                pushedBundle
            } else if (forceFullPull || serverVerChanged || pushedBundle == null) {
                val pullRes = client.pullBundle(baseUrl, cfg.token, includeDecks = needFullDecks)
                if (pullRes.ok) {
                    runCatching { JSONObject(pullRes.body) }.getOrNull()
                } else {
                    null
                }
            } else {
                pushedBundle
            }

            // CRITICAL INVARIANT: Only overwrite local state when outbox is completely empty,
            // so ops queued concurrently during the network roundtrip are NEVER overwritten!
            val safeToOverwriteState = pendingAfterPush == 0 && store.getPendingCount() == 0
            if (bundleToApply != null && bundleToApply.optBoolean("ok", true)) {
                store.applyBundle(bundleToApply, overwriteState = safeToOverwriteState)
            }

            val stamp = SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss", Locale.US).format(Date())
            store.setSetting(LocalStore.KEY_LAST_SYNC_AT, stamp)

            val pendingFinal = store.getPendingCount()
            lastState = if (pendingFinal > 0) "pending" else "online"
            lastError = ""
            emitStatus()

            val info = JSONObject()
                .put("ok", true)
                .put("applied", appliedTotal)
                .put("skipped", skippedTotal)
                .put("pendingAfter", pendingFinal)
                .put("endpoint", baseUrl)
                .put("lastSyncAt", stamp)
                .toString()
            listener?.onSyncCompleted(info)

            return SyncOutcome(
                ok = true,
                applied = appliedTotal,
                skipped = skippedTotal,
                pendingAfter = pendingFinal,
                endpoint = baseUrl,
                message = "PC ile eşitlendi."
            )
        } catch (exc: Exception) {
            lastKnownOnline = false
            lastError = exc.message ?: "Beklenmeyen senkron hatası"
            lastState = if (store.getPendingCount() > 0) "pending" else "offline"
            if (store.getPendingCount() > 0) enqueueOneShotWorker()
            emitStatus()
            return SyncOutcome(
                ok = false,
                applied = 0,
                skipped = 0,
                pendingAfter = store.getPendingCount(),
                endpoint = activeEndpoint,
                message = lastError
            )
        } finally {
            isSyncing.set(false)
        }
    }

    fun fetchDeckBlocking(deckId: String): String? {
        if (!store.isSafeSegment(deckId)) return null
        val cfg = store.getSettings()
        val url = activeEndpoint.ifBlank { cfg.lastEndpoint }.ifBlank {
            val probe = client.probeFirstReachable(cfg)
            if (probe.ok && probe.authOk) probe.baseUrl else ""
        }
        if (url.isBlank()) return null
        val res = client.fetchDeck(url, cfg.token, deckId)
        if (res.ok && res.body.isNotBlank()) {
            store.putCache("deck:$deckId", res.body)
            return res.body
        }
        return null
    }

    fun downloadAndCacheMedia(bucket: String, fileName: String): ByteArray? {
        if (!lastKnownOnline) return null
        if (!store.isSafeSegment(bucket) || !store.isSafeSegment(fileName)) return null
        val cfg = store.getSettings()
        val url = activeEndpoint.ifBlank { cfg.lastEndpoint }
        if (url.isBlank()) return null
        val bytes = client.downloadMedia(url, cfg.token, bucket, fileName) ?: return null
        store.saveCachedMedia(bucket, fileName, bytes)
        return bytes
    }
}
