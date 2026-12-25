package com.neuroyks.companion

import android.app.Application
import android.app.NotificationChannel
import android.app.NotificationManager
import android.os.Build

class NeuroApp : Application() {

    lateinit var store: LocalStore
        private set

    lateinit var syncManager: SyncManager
        private set

    override fun onCreate() {
        super.onCreate()
        createNotificationChannels()
        store = LocalStore(this)
        store.seedIfNeeded()
        syncManager = SyncManager(this, store)
        syncManager.registerNetworkWatcher()
        syncManager.scheduleBackgroundWorkers()
    }

    private fun createNotificationChannels() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return
        val nm = getSystemService(NotificationManager::class.java) ?: return

        val timerChannel = NotificationChannel(
            CHANNEL_TIMER,
            getString(R.string.notif_timer_channel),
            NotificationManager.IMPORTANCE_LOW
        ).apply {
            description = getString(R.string.notif_timer_channel_desc)
            setShowBadge(false)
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
        const val CHANNEL_TIMER = "neuro_focus_timer"
        const val CHANNEL_SYNC = "neuro_pc_sync"
    }
}
