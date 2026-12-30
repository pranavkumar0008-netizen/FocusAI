package com.focusai.mobile

import android.content.Context
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.NetworkType
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.IOException
import java.util.concurrent.TimeUnit

private const val UPLOAD_SIZE = 400
private val syncLock = Mutex()

/**
 * Upload usage since the last successful sync, then return the PC's state.
 * Android itself keeps recent usage, so time away from the PC is caught up later.
 */
suspend fun syncWithPc(context: Context): JSONObject = withContext(Dispatchers.IO) {
    syncLock.withLock {
        val store = PcStore(context)
        val pc = store.load() ?: throw IOException("Connect to your PC first.")
        val client = PcClient(pc)
        val usage = PhoneUsage(context)
        if (usage.hasPermission()) {
            val now = System.currentTimeMillis()
            val sessions = usage.sessions(store.cursor, now)
            sessions.chunked(UPLOAD_SIZE).forEach { part ->
                val records = JSONArray()
                part.forEach {
                    records.put(
                        JSONObject()
                            .put("id", it.id)
                            .put("package", it.packageName)
                            .put("label", usage.label(it.packageName))
                            .put("started_at_ms", it.startMs)
                            .put("duration_seconds", it.seconds),
                    )
                }
                client.post("/sync/usage", JSONObject().put("records", records))
            }
            // Move forward only after every upload was accepted.
            store.cursor = nextCursor(sessions, now)
        }
        client.get("/sync/state").also { store.lastSync = System.currentTimeMillis() }
    }
}

class SyncWorker(context: Context, parameters: WorkerParameters) : CoroutineWorker(context, parameters) {
    override suspend fun doWork(): Result = try {
        syncWithPc(applicationContext)
        Result.success()
    } catch (error: PcException) {
        if (error.status == 401) {
            // The PC removed this phone, so stop sharing with it.
            PcStore(applicationContext).clear()
            cancel(applicationContext)
        }
        Result.failure()
    } catch (_: IOException) {
        // The PC is off or out of range; the next scheduled run catches up.
        Result.success()
    }

    companion object {
        private const val NAME = "sync-with-pc"

        fun schedule(context: Context) {
            val request = PeriodicWorkRequestBuilder<SyncWorker>(15, TimeUnit.MINUTES)
                .setConstraints(Constraints(requiredNetworkType = NetworkType.UNMETERED))
                .build()
            WorkManager.getInstance(context)
                .enqueueUniquePeriodicWork(NAME, ExistingPeriodicWorkPolicy.KEEP, request)
        }

        fun cancel(context: Context) {
            WorkManager.getInstance(context).cancelUniqueWork(NAME)
        }
    }
}
