package com.neuroyks.companion

import android.app.Notification
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder

class FocusTimerService : Service() {

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val action = intent?.action ?: ACTION_STOP
        if (action == ACTION_STOP) {
            stopForeground(STOP_FOREGROUND_REMOVE)
            stopSelf()
            return START_NOT_STICKY
        }

        val running = intent?.getBooleanExtra(EXTRA_RUNNING, false) ?: false
        val subject = intent?.getStringExtra(EXTRA_SUBJECT).orEmpty().ifBlank { "YKS" }
        val topic = intent?.getStringExtra(EXTRA_TOPIC).orEmpty().ifBlank { "Odak Oturumu" }
        val accSec = intent?.getLongExtra(EXTRA_ACC_SEC, 0L) ?: 0L
        val startEpochMs = intent?.getLongExtra(EXTRA_START_EPOCH, 0L) ?: 0L

        val notif = buildNotification(running, subject, topic, accSec, startEpochMs)
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
                startForeground(
                    NOTIF_ID,
                    notif,
                    ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE
                )
            } else {
                startForeground(NOTIF_ID, notif)
            }
        } catch (_: Exception) {
            // Gracefully ignore if OS denies foreground service start in background
            stopSelf()
        }
        return START_NOT_STICKY
    }

    private fun buildNotification(
        running: Boolean,
        subject: String,
        topic: String,
        accSec: Long,
        startEpochMs: Long,
    ): Notification {
        val openIntent = Intent(this, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val contentPi = PendingIntent.getActivity(
            this,
            0,
            openIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Notification.Builder(this, NeuroApp.CHANNEL_TIMER)
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(this)
        }

        val mins = accSec / 60
        val secs = accSec % 60
        val formatted = String.format("%02d:%02d", mins, secs)

        builder
            .setSmallIcon(R.drawable.ic_stat_focus)
            .setColor(0xFFD2B27C.toInt())
            .setContentTitle(if (running) "Odak: $subject" else "Duraklatıldı: $subject ($formatted)")
            .setContentText(topic)
            .setContentIntent(contentPi)
            .setOngoing(running)
            .setOnlyAlertOnce(true)

        if (running && startEpochMs > 0L) {
            builder.setShowWhen(true)
            builder.setWhen(startEpochMs)
            builder.setUsesChronometer(true)
        } else {
            builder.setShowWhen(false)
            builder.setUsesChronometer(false)
        }

        return builder.build()
    }

    companion object {
        const val NOTIF_ID = 2701
        const val ACTION_UPDATE = "com.neuroyks.companion.TIMER_UPDATE"
        const val ACTION_STOP = "com.neuroyks.companion.TIMER_STOP"
        const val EXTRA_RUNNING = "running"
        const val EXTRA_SUBJECT = "subject"
        const val EXTRA_TOPIC = "topic"
        const val EXTRA_ACC_SEC = "acc_sec"
        const val EXTRA_START_EPOCH = "start_epoch"

        fun update(
            context: Context,
            running: Boolean,
            subject: String,
            topic: String,
            accSec: Long,
            startEpochMs: Long,
        ) {
            val intent = Intent(context, FocusTimerService::class.java).apply {
                if (!running && accSec <= 0L) {
                    action = ACTION_STOP
                } else {
                    action = ACTION_UPDATE
                    putExtra(EXTRA_RUNNING, running)
                    putExtra(EXTRA_SUBJECT, subject)
                    putExtra(EXTRA_TOPIC, topic)
                    putExtra(EXTRA_ACC_SEC, accSec)
                    putExtra(EXTRA_START_EPOCH, startEpochMs)
                }
            }
            try {
                if (intent.action == ACTION_STOP) {
                    context.stopService(Intent(context, FocusTimerService::class.java))
                } else if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                    context.startForegroundService(intent)
                } else {
                    context.startService(intent)
                }
            } catch (_: Exception) {
                // Safe no-op if notifications/FGS are restricted
            }
        }
    }
}
