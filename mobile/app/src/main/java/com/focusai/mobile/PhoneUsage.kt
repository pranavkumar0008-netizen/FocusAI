package com.focusai.mobile

import android.app.AppOpsManager
import android.app.usage.UsageEvents
import android.app.usage.UsageStatsManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Process

/** Reads which apps were in front. It never sees what happens inside them. */
class PhoneUsage(private val context: Context) {
    private val packages: PackageManager = context.packageManager

    fun hasPermission(): Boolean {
        val operations = context.getSystemService(AppOpsManager::class.java)
        return operations.unsafeCheckOpNoThrow(
            AppOpsManager.OPSTR_GET_USAGE_STATS, Process.myUid(), context.packageName,
        ) == AppOpsManager.MODE_ALLOWED
    }

    fun sessions(fromMs: Long, toMs: Long): List<UsageSession> {
        val raw = context.getSystemService(UsageStatsManager::class.java).queryEvents(fromMs, toMs)
            ?: return emptyList()
        val events = mutableListOf<UsageEvent>()
        val event = UsageEvents.Event()
        while (raw.getNextEvent(event)) {
            val kind = when (event.eventType) {
                UsageEvents.Event.ACTIVITY_RESUMED -> UsageEvent.Kind.RESUMED
                UsageEvents.Event.ACTIVITY_PAUSED -> UsageEvent.Kind.PAUSED
                UsageEvents.Event.SCREEN_NON_INTERACTIVE,
                UsageEvents.Event.DEVICE_SHUTDOWN -> UsageEvent.Kind.SCREEN_OFF
                else -> null
            }
            if (kind != null) {
                events += UsageEvent(kind, event.packageName.orEmpty(), event.timeStamp)
            }
        }
        return buildSessions(events, toMs, homeScreens() + context.packageName + "com.android.systemui")
    }

    fun label(packageName: String): String = try {
        packages.getApplicationLabel(packages.getApplicationInfo(packageName, 0)).toString()
    } catch (_: PackageManager.NameNotFoundException) {
        packageName
    }

    private fun homeScreens(): Set<String> = packages.queryIntentActivities(
        Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_HOME), 0,
    ).map { it.activityInfo.packageName }.filter { it != "com.android.settings" }.toSet()
}
