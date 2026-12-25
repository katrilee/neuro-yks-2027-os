package com.neuroyks.companion

import android.webkit.JavascriptInterface
import org.json.JSONObject

class AndroidBridge(
    private val activity: MainActivity,
    private val store: LocalStore,
    private val syncManager: SyncManager,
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
            .put("lanUrl", cfg.lanUrl)
            .put("remoteUrl", cfg.remoteUrl)
            .put("token", cfg.token)
            .put("deviceId", cfg.deviceId)
            .put("deviceName", cfg.deviceName)
            .put("keepScreenOn", cfg.keepScreenOn)
            .put("lastSyncAt", cfg.lastSyncAt)
            .put("lastEndpoint", cfg.lastEndpoint)
            .toString()
    }

    @JavascriptInterface
    fun saveSettings(lanUrl: String, remoteUrl: String, token: String) {
        store.saveConnectionSettings(lanUrl, remoteUrl, token)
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
    fun updateTimer(
        running: Boolean,
        subject: String,
        topic: String,
        accSec: Long,
        startEpochMs: Long,
    ) {
        if (running) {
            activity.ensureNotificationPermissionOnce()
        }
        FocusTimerService.update(activity.applicationContext, running, subject, topic, accSec, startEpochMs)
    }
}
