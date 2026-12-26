package com.neuroyks.companion

import android.app.Application
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.os.Build

class NeuroApp : Application() {

    lateinit var store: LocalStore
        private set

    lateinit var syncManager: SyncManager
        private set

    lateinit var timerStore: TimerStateStore
        private set

    override fun onCreate() {
        super.onCreate()
        createNotificationChannels()
        store = LocalStore(this)
        store.seedIfNeeded()
        timerStore = TimerStateStore(this)
        syncManager = SyncManager(this, store)
        syncManager.registerNetworkWatcher()
        syncManager.scheduleBackgroundWorkers()
    }

    private fun createNotificationChannels() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val nm = getSystemService(NotificationManager::class.java) ?: return

        // Retire old LOW-importance channel so upgraded devices immediately move timer to the top of the shade
        runCatching { nm.deleteNotificationChannel(LEGACY_CHANNEL_TIMER) }

        val timerChannel = NotificationChannel(
            CHANNEL_TIMER,
            getString(R.string.notif_timer_channel),
            NotificationManager.IMPORTANCE_DEFAULT
        ).apply {
            description = getString(R.string.notif_timer_channel_desc)
            setSound(null, null)
            enableVibration(false)
            enableLights(false)
            setShowBadge(false)
            lockscreenVisibility = Notification.VISIBILITY_PUBLIC
        }
        val syncChannel = NotificationChannel(
            CHANNEL_SYNC,
            getString(R.string.notif_sync_channel),
            NotificationManager.IMPORTANCE_MIN
        ).apply {
            description = getString(R.string.notif_sync_channel_desc)
            setShowBadge(false)
        }
        nm.createNotificationChannel(timerChannel)
        nm.createNotificationChannel(syncChannel)
    }

    companion object {
        private const val LEGACY_CHANNEL_TIMER = "neuro_focus_timer"
        const val CHANNEL_TIMER = "neuro_focus_timer_v2"
        const val CHANNEL_SYNC = "neuro_pc_sync"
    }
}
