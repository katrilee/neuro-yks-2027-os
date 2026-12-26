package com.neuroyks.companion

import android.webkit.JavascriptInterface
import org.json.JSONObject

class AndroidBridge(
    private val activity: MainActivity,
    private val store: LocalStore,
    private val syncManager: SyncManager,
    private val otaUpdater: OtaUpdater,
) {

    @JavascriptInterface
    fun getCache(key: String): String {
        return store.getCache(key).orEmpty()
    }

    @JavascriptInterface
    fun putCache(key: String, valueJson: String) {
        if (key.isNotBlank() && valueJson.isNotBlank()) {
            store.putCache(key, valueJson)
        }
    }

    @JavascriptInterface
    fun enqueueOp(clientOpId: String, path: String, bodyJson: String, createdAt: String) {
        if (clientOpId.isNotBlank() && path.isNotBlank()) {
            store.enqueueOp(clientOpId, path, bodyJson.ifBlank { "{}" }, createdAt)
            syncManager.enqueueOneShotWorker()
        }
    }

    @JavascriptInterface
    fun getPendingOps(): String {
        return store.getPendingOpsJson(30)
    }

    @JavascriptInterface
    fun getSyncStatus(): String {
        return syncManager.getStatusJson()
    }

    @JavascriptInterface
    fun requestSync(forceFullPull: Boolean) {
        syncManager.requestAsyncSync(forceFullPull)
    }

    @JavascriptInterface
    fun testConnection() {
        syncManager.testConnectionAsync()
    }

    @JavascriptInterface
    fun getSettings(): String {
        val cfg = store.getSettings()
        return JSONObject()
            .put("cloudUrl", cfg.cloudUrl)
            .put("cloudKey", cfg.cloudKey)
            .put("lanUrl", cfg.lanUrl)
            .put("remoteUrl", cfg.remoteUrl)
            .put("token", cfg.token)
            .put("deviceId", cfg.deviceId)
            .put("deviceName", cfg.deviceName)
            .put("keepScreenOn", cfg.keepScreenOn)
            .put("lastSyncAt", cfg.lastSyncAt)
            .put("lastEndpoint", cfg.lastEndpoint)
            .put("lastMode", cfg.lastMode)
            .toString()
    }

    @JavascriptInterface
    fun saveSettings(cloudUrl: String, cloudKey: String, lanUrl: String, remoteUrl: String, token: String) {
        store.saveConnectionSettings(cloudUrl, cloudKey, lanUrl, remoteUrl, token)
    }

    @JavascriptInterface
    fun setKeepScreenOn(enabled: Boolean) {
        store.setSetting(LocalStore.KEY_KEEP_SCREEN_ON, if (enabled) "1" else "0")
        activity.applyKeepScreenOn(enabled)
    }

    @JavascriptInterface
    fun setSystemBarTheme(theme: String) {
        activity.applySystemBarTheme(theme)
    }

    @JavascriptInterface
    fun openExternal(url: String) {
        activity.openExternalUrl(url)
    }

    @JavascriptInterface
    fun fetchDeckNow(deckId: String): String {
        return syncManager.fetchDeckBlocking(deckId).orEmpty()
    }

    @JavascriptInterface
    fun getAppInfo(): String {
        return JSONObject()
            .put("versionCode", BuildConfig.VERSION_CODE)
            .put("versionName", BuildConfig.VERSION_NAME)
            .put("releaseRepo", BuildConfig.GITHUB_RELEASE_REPO)
            .toString()
    }

    @JavascriptInterface
    fun checkForUpdate(manual: Boolean) {
        otaUpdater.checkAsync(manual)
    }

    @JavascriptInterface
    fun installLatestUpdate() {
        otaUpdater.downloadAndInstallAsync()
    }

    @JavascriptInterface
    fun getNativeTimerState(): String {
        return (activity.application as NeuroApp).timerStore.get().toJson().toString()
    }

    @JavascriptInterface
    fun updateTimer(
        running: Boolean,
        subject: String,
        topic: String,
        accSec: Long,
        startEpochMs: Long,
        pausedTotalSec: Long,
        jsAckedRev: Long,
    ) {
        if (running) {
            activity.ensureNotificationPermissionOnce()
        }
        val app = activity.application as NeuroApp
        val updated = app.timerStore.applyFromJs(
            running = running,
            subject = subject,
            topic = topic,
            accSec = accSec,
            startEpochMs = startEpochMs,
            pausedTotalSec = pausedTotalSec,
            jsAckedRev = jsAckedRev,
        )
        if (updated == null) {
            // JS was behind a shade Pause/Resume action — push authoritative native state back to JS!
            activity.pushNativeTimerToJs(app.timerStore.get().toJson().toString())
            return
        }
        FocusTimerService.syncFromStore(activity.applicationContext, updated.active)
    }
}
