package com.neuroyks.companion

import android.content.Context
import org.json.JSONObject

data class NativeTimerSnapshot(
    val active: Boolean,
    val running: Boolean,
    val subject: String,
    val topic: String,
    val accSec: Long,
    val startEpochMs: Long,
    val pausedAtMs: Long,
    val pausedTotalSec: Long,
    val nativeRev: Long,
) {
    /** Exact live elapsed seconds as of nowMs. */
    fun liveElapsedSec(nowMs: Long = System.currentTimeMillis()): Long {
        if (!active) return 0L
        return if (running && startEpochMs > 0L) {
            ((nowMs - startEpochMs) / 1000L).coerceAtLeast(accSec).coerceAtLeast(0L)
        } else {
            accSec.coerceAtLeast(0L)
        }
    }

    fun toJson(): JSONObject = JSONObject()
        .put("active", active)
        .put("running", running)
        .put("subject", subject)
        .put("topic", topic)
        .put("accSec", liveElapsedSec())
        .put("startEpochMs", startEpochMs)
        .put("pausedAtMs", pausedAtMs)
        .put("pausedTotalSec", pausedTotalSec)
        .put("nativeRev", nativeRev)
}

/**
 * Authoritative native SharedPreferences timer state so notification shade controls
 * (Duraklat / Devam Et / Bitir) stay 100% accurate even when WebView is paused or killed.
 */
class TimerStateStore(context: Context) {
    private val prefs = context.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)
    private val lock = Any()

    fun get(): NativeTimerSnapshot = synchronized(lock) { readUnlocked() }

    private fun readUnlocked(): NativeTimerSnapshot = NativeTimerSnapshot(
        active = prefs.getBoolean(K_ACTIVE, false),
        running = prefs.getBoolean(K_RUNNING, false),
        subject = prefs.getString(K_SUBJECT, "YKS").orEmpty().ifBlank { "YKS" },
        topic = prefs.getString(K_TOPIC, "Odak Oturumu").orEmpty().ifBlank { "Odak Oturumu" },
        accSec = prefs.getLong(K_ACC_SEC, 0L),
        startEpochMs = prefs.getLong(K_START_EPOCH, 0L),
        pausedAtMs = prefs.getLong(K_PAUSED_AT, 0L),
        pausedTotalSec = prefs.getLong(K_PAUSED_TOTAL, 0L),
        nativeRev = prefs.getLong(K_NATIVE_REV, 0L),
    )

    private fun writeUnlocked(s: NativeTimerSnapshot) {
        prefs.edit()
            .putBoolean(K_ACTIVE, s.active)
            .putBoolean(K_RUNNING, s.running)
            .putString(K_SUBJECT, s.subject)
            .putString(K_TOPIC, s.topic)
            .putLong(K_ACC_SEC, s.accSec.coerceAtLeast(0L))
            .putLong(K_START_EPOCH, s.startEpochMs.coerceAtLeast(0L))
            .putLong(K_PAUSED_AT, s.pausedAtMs.coerceAtLeast(0L))
            .putLong(K_PAUSED_TOTAL, s.pausedTotalSec.coerceAtLeast(0L))
            .putLong(K_NATIVE_REV, s.nativeRev)
            .apply()
    }

    /**
     * Applies JS update ONLY if JS has seen the latest native revision (prevents stale
     * background intervals from undoing a Pause/Resume tapped in the notification shade).
     */
    fun applyFromJs(
        running: Boolean,
        subject: String,
        topic: String,
        accSec: Long,
        startEpochMs: Long,
        pausedTotalSec: Long,
        jsAckedRev: Long,
    ): NativeTimerSnapshot? = synchronized(lock) {
        val cur = readUnlocked()
        if (jsAckedRev >= 0L && jsAckedRev < cur.nativeRev) {
            return null // JS is stale; caller should reconcile JS from native first!
        }
        val active = running || accSec > 0L
        val next = if (!active) {
            NativeTimerSnapshot(false, false, "YKS", "Odak Oturumu", 0L, 0L, 0L, 0L, cur.nativeRev)
        } else {
            val now = System.currentTimeMillis()
            val cleanStart = if (running) {
                if (startEpochMs > 0L) startEpochMs else now - accSec.coerceAtLeast(0L) * 1000L
            } else 0L
            NativeTimerSnapshot(
                active = true,
                running = running,
                subject = subject.ifBlank { "YKS" },
                topic = topic.ifBlank { "Odak Oturumu" },
                accSec = accSec.coerceAtLeast(0L),
                startEpochMs = cleanStart,
                pausedAtMs = if (running) 0L else if (cur.pausedAtMs > 0L && !cur.running) cur.pausedAtMs else now,
                pausedTotalSec = pausedTotalSec.coerceAtLeast(0L),
                nativeRev = cur.nativeRev,
            )
        }
        writeUnlocked(next)
        return next
    }

    fun togglePauseFromNotification(): NativeTimerSnapshot = synchronized(lock) {
        val cur = readUnlocked()
        if (!cur.active) return cur
        val now = System.currentTimeMillis()
        val next = if (cur.running) {
            val frozen = cur.liveElapsedSec(now)
            cur.copy(
                running = false,
                accSec = frozen,
                startEpochMs = 0L,
                pausedAtMs = now,
                nativeRev = cur.nativeRev + 1L,
            )
        } else {
            val extraPause = if (cur.pausedAtMs > 0L) ((now - cur.pausedAtMs) / 1000L).coerceAtLeast(0L) else 0L
            cur.copy(
                running = true,
                startEpochMs = now - cur.accSec.coerceAtLeast(0L) * 1000L,
                pausedAtMs = 0L,
                pausedTotalSec = cur.pausedTotalSec + extraPause,
                nativeRev = cur.nativeRev + 1L,
            )
        }
        writeUnlocked(next)
        return next
    }

    fun pauseForFinishFromNotification(): NativeTimerSnapshot = synchronized(lock) {
        val cur = readUnlocked()
        if (!cur.active) return cur
        if (!cur.running) return cur
        val now = System.currentTimeMillis()
        val frozen = cur.liveElapsedSec(now)
        val next = cur.copy(
            running = false,
            accSec = frozen,
            startEpochMs = 0L,
            pausedAtMs = now,
            nativeRev = cur.nativeRev + 1L,
        )
        writeUnlocked(next)
        return next
    }

    fun clear(): NativeTimerSnapshot = synchronized(lock) {
        val cur = readUnlocked()
        val next = NativeTimerSnapshot(false, false, "YKS", "Odak Oturumu", 0L, 0L, 0L, 0L, cur.nativeRev + 1L)
        writeUnlocked(next)
        return next
    }

    companion object {
        private const val PREFS_NAME = "neuro_timer_state"
        private const val K_ACTIVE = "active"
        private const val K_RUNNING = "running"
        private const val K_SUBJECT = "subject"
        private const val K_TOPIC = "topic"
        private const val K_ACC_SEC = "acc_sec"
        private const val K_START_EPOCH = "start_epoch_ms"
        private const val K_PAUSED_AT = "paused_at_ms"
        private const val K_PAUSED_TOTAL = "paused_total_sec"
        private const val K_NATIVE_REV = "native_rev"
    }
}
