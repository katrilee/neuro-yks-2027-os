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
    val mode: String,
    val message: String,
)

class SyncManager(
    private val context: Context,
    val store: LocalStore,
    val client: SyncClient = SyncClient(),
) {
    private val executor = Executors.newSingleThreadExecutor()
    private val isSyncing = AtomicBoolean(false)

    @Volatile var lastState: String = "offline"
    @Volatile var lastError: String = ""
    @Volatile var activeEndpoint: String = ""
    @Volatile var activeMode: String = ""
    @Volatile var lastKnownOnline: Boolean = false

    interface Listener {
        fun onSyncStatusChanged(statusJson: String)
        fun onSyncCompleted(infoJson: String)
        fun onTestResult(resultJson: String)
    }

    @Volatile var listener: Listener? = null

    fun registerNetworkWatcher() {
        runCatching {
            val cm = context.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
            val req = NetworkRequest.Builder().addCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET).build()
            cm.registerNetworkCallback(req, object : ConnectivityManager.NetworkCallback() {
                override fun onAvailable(network: Network) = requestAsyncSync(false)
            })
            val wifiReq = NetworkRequest.Builder().addTransportType(NetworkCapabilities.TRANSPORT_WIFI).build()
            cm.registerNetworkCallback(wifiReq, object : ConnectivityManager.NetworkCallback() {
                override fun onAvailable(network: Network) = requestAsyncSync(false)
            })
        }
    }

    fun scheduleBackgroundWorkers() {
        runCatching {
            val constraints = Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()
            val periodic = PeriodicWorkRequestBuilder<SyncWorker>(15, TimeUnit.MINUTES)
                .setConstraints(constraints)
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 30, TimeUnit.SECONDS)
                .build()
            WorkManager.getInstance(context).enqueueUniquePeriodicWork("neuro_periodic_sync", ExistingPeriodicWorkPolicy.KEEP, periodic)
        }
    }

    fun enqueueOneShotWorker() {
        runCatching {
            val constraints = Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()
            val req = OneTimeWorkRequestBuilder<SyncWorker>()
                .setConstraints(constraints)
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 15, TimeUnit.SECONDS)
                .build()
            WorkManager.getInstance(context).enqueueUniqueWork("neuro_outbox_sync", ExistingWorkPolicy.REPLACE, req)
        }
    }

    fun getStatusJson(): String {
        val pending = store.getPendingCount()
        val cfg = store.getSettings()
        val effState = when {
            lastState == "syncing" -> "syncing"
            pending > 0 && lastState != "error" -> "pending"
            else -> lastState
        }
        return JSONObject()
            .put("state", effState)
            .put("pendingCount", pending)
            .put("lastSyncAt", cfg.lastSyncAt.ifBlank { JSONObject.NULL })
            .put("activeEndpoint", activeEndpoint.ifBlank { cfg.lastEndpoint })
            .put("syncMode", activeMode.ifBlank { cfg.lastMode })
            .put("lastError", lastError)
            .toString()
    }

    private fun emitStatus() { listener?.onSyncStatusChanged(getStatusJson()) }

    fun requestAsyncSync(forceFullPull: Boolean = false) {
        if (store.getPendingCount() > 0) enqueueOneShotWorker()
        executor.execute { syncBlocking(forceFullPull) }
    }

    fun testConnectionAsync() {
        executor.execute {
            val probe = client.probeFirstReachable(store.getSettings())
            lastKnownOnline = probe.ok && probe.authOk
            if (probe.ok && probe.authOk) {
                activeEndpoint = probe.baseUrl
                activeMode = probe.mode
                store.setSetting(LocalStore.KEY_LAST_ENDPOINT, probe.baseUrl)
                store.setSetting(LocalStore.KEY_LAST_MODE, probe.mode)
                lastState = if (store.getPendingCount() > 0) "pending" else "online"
                lastError = ""
            } else {
                lastError = probe.message
                lastState = if (probe.ok && !probe.authOk) "error" else "offline"
            }
            emitStatus()
            listener?.onTestResult(JSONObject().put("ok", probe.ok && probe.authOk).put("message", probe.message).toString())
        }
    }

    fun syncBlocking(forceFullPull: Boolean = false): SyncOutcome {
        if (!isSyncing.compareAndSet(false, true)) {
            return SyncOutcome(true, 0, 0, store.getPendingCount(), activeEndpoint, activeMode, "Eşitleme devam ediyor.")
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
                return SyncOutcome(false, 0, 0, store.getPendingCount(), "", "", probe.message)
            }

            lastKnownOnline = true
            val baseUrl = probe.baseUrl
            val mode = probe.mode
            activeEndpoint = baseUrl
            activeMode = mode
            store.setSetting(LocalStore.KEY_LAST_ENDPOINT, baseUrl)
            store.setSetting(LocalStore.KEY_LAST_MODE, mode)

            var appliedTotal = 0
            var skippedTotal = 0
            var dataChanged = false
            val ops = store.getPendingOps(100)

            if (mode == "cloud") {
                val confirmed = mutableListOf<String>()
                for (op in ops) {
                    val res = client.pushCloudEvent(baseUrl, cfg.cloudKey, op)
                    if (res.ok) {
                        confirmed.add(op.clientOpId)
                        appliedTotal++
                    } else if (res.code == 400) {
                        confirmed.add(op.clientOpId)
                        store.markOpFailure(op.clientOpId, "HTTP 400")
                    } else {
                        store.markOpFailure(op.clientOpId, res.error.ifBlank { "HTTP ${res.code}" })
                    }
                }
                store.removeConfirmedOps(confirmed)

                val versionChanged = probe.version.isNotBlank() && probe.version != cfg.serverVersion
                val needPull = forceFullPull || versionChanged || store.getCache("state").isNullOrBlank()
                if (store.getPendingCount() == 0 && needPull) {
                    val stateRes = client.pullCloudState(baseUrl, cfg.cloudKey)
                    if (stateRes.ok) {
                        val obj = runCatching { JSONObject(stateRes.body) }.getOrNull()
                        val st = obj?.optJSONObject("state")
                        if (st != null && obj.optInt("pending_events", 0) == 0) {
                            store.putCache("state", st.toString())
                            obj.optString("cloud_version", "").takeIf { it.isNotBlank() }?.let { store.setSetting(LocalStore.KEY_SERVER_VERSION, it) }
                            dataChanged = true
                        }
                    }
                    var remoteDeckHashes: JSONObject? = null
                    val exRes = client.pullCloudExtras(baseUrl, cfg.cloudKey)
                    if (exRes.ok) {
                        val ex = runCatching { JSONObject(exRes.body) }.getOrNull()?.optJSONObject("extras")
                        if (ex != null) {
                            listOf("radar", "mastery", "books_toc", "auto_status").forEach { k ->
                                ex.optJSONObject(k)?.let { store.putCache(k, it.toString()); dataChanged = true }
                            }
                            remoteDeckHashes = ex.optJSONObject("deck_hashes")
                        }
                    }
                    val dkRes = client.pullCloudDecks(baseUrl, cfg.cloudKey)
                    if (dkRes.ok) {
                        val dObj = runCatching { JSONObject(dkRes.body) }.getOrNull()
                        if (dObj != null && dObj.optBoolean("ok", false)) {
                            store.putCache("decks", dObj.toString())
                            dataChanged = true
                            val prevHashes = runCatching { JSONObject(store.getSetting("cached_deck_hashes", "{}")) }.getOrElse { JSONObject() }
                            val arr = dObj.optJSONArray("decks")
                            if (arr != null) {
                                for (i in 0 until arr.length()) {
                                    val did = arr.optJSONObject(i)?.optString("id", "").orEmpty()
                                    if (!store.isSafeSegment(did)) continue
                                    val newH = remoteDeckHashes?.optString(did, "").orEmpty()
                                    val oldH = prevHashes.optString(did, "")
                                    val missing = store.getCache("deck:$did").isNullOrBlank()
                                    if (missing || (newH.isNotBlank() && newH != oldH)) {
                                        val fetched = client.fetchCloudDeck(baseUrl, cfg.cloudKey, did)
                                        if (fetched.ok && fetched.body.isNotBlank()) {
                                            store.putCache("deck:$did", fetched.body)
                                            if (newH.isNotBlank()) prevHashes.put(did, newH)
                                        }
                                    }
                                }
                                store.setSetting("cached_deck_hashes", prevHashes.toString())
                            }
                        }
                    }
                }
            } else {
                var pushedBundle: JSONObject? = null
                if (ops.isNotEmpty()) {
                    val pushRes = client.pushOps(baseUrl, cfg.token, cfg.deviceId, cfg.deviceName, ops, includeBundle = true)
                    if (!pushRes.ok) {
                        lastError = pushRes.error.ifBlank { "Gönderim hatası" }
                        lastState = "error"
                        enqueueOneShotWorker()
                        emitStatus()
                        return SyncOutcome(false, 0, 0, store.getPendingCount(), baseUrl, mode, lastError)
                    }
                    val obj = runCatching { JSONObject(pushRes.body) }.getOrNull()
                    if (obj != null && obj.optBoolean("ok", false)) {
                        appliedTotal = obj.optInt("applied", 0)
                        skippedTotal = obj.optInt("skipped_duplicates", 0)
                        val confirmed = mutableListOf<String>()
                        val arr = obj.optJSONArray("results")
                        if (arr != null) {
                            for (i in 0 until arr.length()) {
                                val r = arr.optJSONObject(i) ?: continue
                                val cid = r.optString("client_op_id", "")
                                if (cid.isNotBlank() && r.optBoolean("confirmed", false)) confirmed.add(cid)
                                else if (cid.isNotBlank()) store.markOpFailure(cid, r.optString("error", "Sunucu hatası"))
                            }
                        }
                        store.removeConfirmedOps(confirmed)
                        pushedBundle = obj.optJSONObject("bundle")
                    }
                }
                val needFullDecks = forceFullPull || store.getCache("decks").isNullOrBlank()
                val versionChanged = probe.version.isNotBlank() && probe.version != cfg.serverVersion
                val bundle = if (pushedBundle != null && !needFullDecks) pushedBundle
                else if (forceFullPull || versionChanged || pushedBundle == null) {
                    val pullRes = client.pullBundle(baseUrl, cfg.token, includeDecks = needFullDecks)
                    if (pullRes.ok) runCatching { JSONObject(pullRes.body) }.getOrNull() else null
                } else null
                if (bundle != null && bundle.optBoolean("ok", true)) {
                    store.applyBundle(bundle, overwriteState = store.getPendingCount() == 0)
                    dataChanged = true
                }
            }

            val stamp = SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss", Locale.US).format(Date())
            store.setSetting(LocalStore.KEY_LAST_SYNC_AT, stamp)

            val pendingFinal = store.getPendingCount()
            lastState = if (pendingFinal > 0) "pending" else "online"
            lastError = ""
            emitStatus()

            listener?.onSyncCompleted(
                JSONObject().put("ok", true).put("applied", appliedTotal).put("skipped", skippedTotal)
                    .put("dataChanged", dataChanged || appliedTotal > 0)
                    .put("pendingAfter", pendingFinal).put("endpoint", baseUrl).put("mode", mode).put("lastSyncAt", stamp).toString()
            )
            return SyncOutcome(true, appliedTotal, skippedTotal, pendingFinal, baseUrl, mode, "Eşitlendi.")
        } catch (exc: Exception) {
            lastKnownOnline = false
            lastError = exc.message ?: "Beklenmeyen senkron hatası"
            lastState = if (store.getPendingCount() > 0) "pending" else "offline"
            if (store.getPendingCount() > 0) enqueueOneShotWorker()
            emitStatus()
            return SyncOutcome(false, 0, 0, store.getPendingCount(), activeEndpoint, activeMode, lastError)
        } finally {
            isSyncing.set(false)
        }
    }

    fun fetchDeckBlocking(deckId: String): String? {
        if (!store.isSafeSegment(deckId)) return null
        val cfg = store.getSettings()
        val mode = activeMode.ifBlank { cfg.lastMode }
        val url = activeEndpoint.ifBlank { cfg.lastEndpoint }
        val res = if (mode == "cloud" || cfg.cloudUrl.isNotBlank()) {
            client.fetchCloudDeck(cfg.cloudUrl, cfg.cloudKey, deckId)
        } else if (url.isNotBlank()) {
            client.fetchDeck(url, cfg.token, deckId)
        } else return null
        if (res.ok && res.body.isNotBlank()) {
            store.putCache("deck:$deckId", res.body)
            return res.body
        }
        return null
    }

    fun downloadAndCacheMedia(bucket: String, fileName: String): ByteArray? {
        if (!lastKnownOnline || activeMode != "lan") return null
        if (!store.isSafeSegment(bucket) || !store.isSafeSegment(fileName)) return null
        val cfg = store.getSettings()
        val url = activeEndpoint.ifBlank { cfg.lastEndpoint }
        if (url.isBlank()) return null
        val bytes = client.downloadMedia(url, cfg.token, bucket, fileName) ?: return null
        store.saveCachedMedia(bucket, fileName, bytes)
        return bytes
    }
}
