package com.neuroyks.companion

import android.content.Context
import androidx.work.Worker
import androidx.work.WorkerParameters

class SyncWorker(
    appContext: Context,
    workerParams: WorkerParameters,
) : Worker(appContext, workerParams) {

    override fun doWork(): Result {
        val app = applicationContext as NeuroApp
        val outcome = app.syncManager.syncBlocking(forceFullPull = false)
        return if (outcome.ok || outcome.pendingAfter == 0) {
            Result.success()
        } else {
            Result.retry()
        }
    }
}
