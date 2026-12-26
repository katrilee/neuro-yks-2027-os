package com.neuroyks.companion

import android.app.Notification
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.drawable.Icon
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.SystemClock
import android.view.View
import android.widget.RemoteViews

/**
 * Always-on-top live study chronometer notification service for phone & tablet.
 * - Silent IMPORTANCE_DEFAULT channel + CATEGORY_STOPWATCH + sortKey("0000") + ongoing = always pinned at top.
 * - Works with screen locked or app minimized/swiped away.
 * - Direct in-shade Pause / Resume (no app switch!) + Bitir (opens app directly onto Finish/Boss Hit panel).
 * - Uses authoritative TimerStateStore so elapsed time stays exact to the second across background pauses.
 */
class FocusTimerService : Service() {

    private val refreshHandler = Handler(Looper.getMainLooper())
    private val refreshTick = object : Runnable {
        override fun run() {
            val snap = (application as NeuroApp).timerStore.get()
            if (!snap.active) {
                stopForeground(STOP_FOREGROUND_REMOVE)
                stopSelf()
                return
            }
            if (snap.running) {
                postForeground(snap)
                refreshHandler.postDelayed(this, PROGRESS_REFRESH_MS)
            }
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val app = application as NeuroApp
        val action = intent?.action ?: ACTION_REFRESH

        when (action) {
            ACTION_STOP -> {
                refreshHandler.removeCallbacks(refreshTick)
                stopForeground(STOP_FOREGROUND_REMOVE)
                stopSelf()
                return START_NOT_STICKY
            }

            ACTION_TOGGLE_PAUSE -> {
                val snap = app.timerStore.togglePauseFromNotification()
                if (!snap.active) {
                    refreshHandler.removeCallbacks(refreshTick)
                    stopForeground(STOP_FOREGROUND_REMOVE)
                    stopSelf()
                    return START_NOT_STICKY
                }
                postForeground(snap)
                scheduleRefreshIfRunning(snap)
                notifyActivityTimerChanged(snap)
                return START_STICKY
            }

            ACTION_PAUSE_FOR_FINISH -> {
                val snap = app.timerStore.pauseForFinishFromNotification()
                if (snap.active) {
                    postForeground(snap)
                    refreshHandler.removeCallbacks(refreshTick)
                }
                notifyActivityTimerChanged(snap)
                return START_STICKY
            }

            else -> {
                val snap = app.timerStore.get()
                if (!snap.active) {
                    refreshHandler.removeCallbacks(refreshTick)
                    stopForeground(STOP_FOREGROUND_REMOVE)
                    stopSelf()
                    return START_NOT_STICKY
                }
                postForeground(snap)
                scheduleRefreshIfRunning(snap)
                return START_STICKY
            }
        }
    }

    override fun onDestroy() {
        refreshHandler.removeCallbacks(refreshTick)
        super.onDestroy()
    }

    private fun scheduleRefreshIfRunning(snap: NativeTimerSnapshot) {
        refreshHandler.removeCallbacks(refreshTick)
        if (snap.running) {
            refreshHandler.postDelayed(refreshTick, PROGRESS_REFRESH_MS)
        }
    }

    private fun notifyActivityTimerChanged(snap: NativeTimerSnapshot) {
        val b = Intent(BROADCAST_TIMER_CHANGED).apply {
            setPackage(packageName)
            putExtra(EXTRA_STATE_JSON, snap.toJson().toString())
        }
        sendBroadcast(b)
    }

    private fun postForeground(snap: NativeTimerSnapshot) {
        val notif = buildNotification(snap)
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
            stopSelf()
        }
    }

    private fun buildNotification(snap: NativeTimerSnapshot): Notification {
        val nowMs = System.currentTimeMillis()
        val liveSec = snap.liveElapsedSec(nowMs)
        val formatted = formatDuration(liveSec)
        val chronoBase = SystemClock.elapsedRealtime() - liveSec * 1000L

        // Body tap opens fullscreen Studying State
        val openIntent = Intent(this, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_NEW_TASK
            putExtra(EXTRA_NOTIF_ACTION, "open")
        }
        val contentPi = PendingIntent.getActivity(
            this,
            REQ_OPEN,
            openIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        // Action 1: Duraklat / Devam Et (stays right in the notification shade — zero app bounce!)
        val toggleIntent = Intent(this, FocusTimerService::class.java).apply {
            action = ACTION_TOGGLE_PAUSE
        }
        val togglePi = PendingIntent.getService(
            this,
            REQ_TOGGLE,
            toggleIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        // Action 2: Bitir (freezes elapsed seconds + opens app directly onto Finish & Boss Hit panel!)
        val finishIntent = Intent(this, MainActivity::class.java).apply {
            flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_NEW_TASK
            putExtra(EXTRA_NOTIF_ACTION, "finish")
        }
        val finishPi = PendingIntent.getActivity(
            this,
            REQ_FINISH,
            finishIntent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        // Compute focus milestone progress bar
        val (progressPct, milestoneText) = computeMilestone(liveSec, snap.running)

        // Custom Collapsed RemoteViews (sleek single row with live right-aligned chronometer)
        val collapsed = RemoteViews(packageName, R.layout.notif_timer_collapsed).apply {
            setTextViewText(R.id.notif_col_title, if (snap.running) snap.subject else "Duraklatıldı · ${snap.subject}")
            setTextViewText(R.id.notif_col_sub, snap.topic)
            if (snap.running) {
                setViewVisibility(R.id.notif_col_chrono, View.VISIBLE)
                setViewVisibility(R.id.notif_col_paused, View.GONE)
                setChronometer(R.id.notif_col_chrono, chronoBase, null, true)
            } else {
                setViewVisibility(R.id.notif_col_chrono, View.GONE)
                setViewVisibility(R.id.notif_col_paused, View.VISIBLE)
                setTextViewText(R.id.notif_col_paused, formatted)
            }
        }

        // Custom Expanded RemoteViews (big Gold chronometer + status pill + progress bar + milestone)
        val expanded = RemoteViews(packageName, R.layout.notif_timer_expanded).apply {
            setTextViewText(R.id.notif_exp_badge, if (snap.running) "● ODAKTA" else "❚❚ DURAKLATILDI")
            setInt(
                R.id.notif_exp_badge,
                "setBackgroundResource",
                if (snap.running) R.drawable.notif_pill_running else R.drawable.notif_pill_paused
            )
            val badgeColor = getColor(if (snap.running) R.color.notif_sage else R.color.notif_gold)
            setTextColor(R.id.notif_exp_badge, badgeColor)
            setTextViewText(R.id.notif_exp_subject, snap.subject)
            setTextViewText(R.id.notif_exp_topic, snap.topic)
            setProgressBar(R.id.notif_exp_progress, 100, progressPct, false)
            setTextViewText(R.id.notif_exp_milestone, milestoneText)
            if (snap.running) {
                setViewVisibility(R.id.notif_exp_chrono, View.VISIBLE)
                setViewVisibility(R.id.notif_exp_paused, View.GONE)
                setChronometer(R.id.notif_exp_chrono, chronoBase, null, true)
            } else {
                setViewVisibility(R.id.notif_exp_chrono, View.GONE)
                setViewVisibility(R.id.notif_exp_paused, View.VISIBLE)
                setTextViewText(R.id.notif_exp_paused, formatted)
            }
        }

        val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            Notification.Builder(this, NeuroApp.CHANNEL_TIMER)
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(this).setPriority(Notification.PRIORITY_HIGH)
        }

        val toggleIcon = Icon.createWithResource(
            this,
            if (snap.running) R.drawable.ic_notif_pause else R.drawable.ic_notif_play
        )
        val finishIcon = Icon.createWithResource(this, R.drawable.ic_notif_finish)

        val toggleAction = Notification.Action.Builder(
            toggleIcon,
            if (snap.running) "Duraklat" else "Devam Et",
            togglePi
        ).build()

        val finishAction = Notification.Action.Builder(
            finishIcon,
            "Bitir",
            finishPi
        ).build()

        builder
            .setSmallIcon(R.drawable.ic_stat_focus)
            .setColor(0xFFD4A64A.toInt())
            .setContentTitle(if (snap.running) "Odak: ${snap.subject}" else "Duraklatıldı: ${snap.subject} ($formatted)")
            .setContentText(snap.topic)
            .setSubText(if (snap.running) "Çalışıyor" else "Beklemede")
            .setContentIntent(contentPi)
            .setOngoing(true)
            .setAutoCancel(false)
            .setOnlyAlertOnce(true)
            .setVisibility(Notification.VISIBILITY_PUBLIC)
            .setCategory(Notification.CATEGORY_STOPWATCH)
            .setSortKey("0000")
            .setCustomContentView(collapsed)
            .setCustomBigContentView(expanded)
            .setStyle(Notification.DecoratedCustomViewStyle())
            .addAction(toggleAction)
            .addAction(finishAction)

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
            builder.setForegroundServiceBehavior(Notification.FOREGROUND_SERVICE_IMMEDIATE)
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            // Silent updates even on DEFAULT importance channel
            builder.setAllowSystemGeneratedContextualActions(false)
        }
        if (snap.running && liveSec >= 0L) {
            builder.setShowWhen(true)
            builder.setWhen(nowMs - liveSec * 1000L)
            builder.setUsesChronometer(true)
        } else {
            builder.setShowWhen(false)
            builder.setUsesChronometer(false)
        }

        // Android 16+ Live Update promotion (best-effort reflection so all SDKs compile cleanly)
        runCatching {
            val m = builder.javaClass.getMethod("setRequestPromotedOngoing", Boolean::class.javaPrimitiveType)
            m.invoke(builder, true)
        }

        return builder.build()
    }

    private fun computeMilestone(sec: Long, running: Boolean): Pair<Int, String> {
        val stateSuffix = if (running) "" else " · Duraklatıldı"
        return when {
            sec < 180L -> {
                val left = 180L - sec
                val pct = ((sec * 100L) / 180L).toInt().coerceIn(2, 100)
                pct to "3 dk Kıvılcım için ${left} sn$stateSuffix"
            }
            sec < 2700L -> {
                val pct = (((sec - 180L) * 100L) / (2700L - 180L)).toInt().coerceIn(4, 100)
                pct to "3 dk Kıvılcım ✓ · Akıştasın (${sec / 60} / 45 dk)$stateSuffix"
            }
            sec < 3900L -> {
                val pct = (((sec - 2700L) * 100L) / (3900L - 2700L)).toInt().coerceIn(5, 100)
                pct to "Derin odak ✓ · (${sec / 60} / 65 dk)$stateSuffix"
            }
            else -> 100 to "Uzun odak (${sec / 60} dk) — kısa mola önerilir$stateSuffix"
        }
    }

    private fun formatDuration(totalSec: Long): String {
        val s = totalSec.coerceAtLeast(0L)
        val h = s / 3600L
        val m = (s % 3600L) / 60L
        val sec = s % 60L
        return if (h > 0L) String.format("%d:%02d:%02d", h, m, sec)
        else String.format("%02d:%02d", m, sec)
    }

    companion object {
        const val NOTIF_ID = 2701
        const val ACTION_REFRESH = "com.neuroyks.companion.TIMER_REFRESH"
        const val ACTION_TOGGLE_PAUSE = "com.neuroyks.companion.TIMER_TOGGLE_PAUSE"
        const val ACTION_PAUSE_FOR_FINISH = "com.neuroyks.companion.TIMER_PAUSE_FOR_FINISH"
        const val ACTION_STOP = "com.neuroyks.companion.TIMER_STOP"
        const val BROADCAST_TIMER_CHANGED = "com.neuroyks.companion.TIMER_CHANGED"
        const val EXTRA_NOTIF_ACTION = "notif_action"
        const val EXTRA_STATE_JSON = "state_json"

        private const val REQ_OPEN = 1001
        private const val REQ_TOGGLE = 1002
        private const val REQ_FINISH = 1003
        private const val PROGRESS_REFRESH_MS = 10_000L

        fun syncFromStore(context: Context, active: Boolean) {
            val intent = Intent(context, FocusTimerService::class.java).apply {
                action = if (active) ACTION_REFRESH else ACTION_STOP
            }
            try {
                if (!active) {
                    context.stopService(Intent(context, FocusTimerService::class.java))
                } else if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                    context.startForegroundService(intent)
                } else {
                    context.startService(intent)
                }
            } catch (_: Exception) {
                // Safe no-op if OS blocks FGS start
            }
        }
    }
}
