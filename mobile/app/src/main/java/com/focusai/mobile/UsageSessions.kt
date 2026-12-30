package com.focusai.mobile

/** One uninterrupted stretch with an app in front. */
data class UsageSession(
    val packageName: String,
    val startMs: Long,
    val endMs: Long,
    val finished: Boolean,
) {
    val seconds: Int get() = ((endMs - startMs) / 1000).toInt()

    /** Stable, so re-sending a session updates it on the PC instead of duplicating it. */
    val id: String get() = "$packageName@$startMs".takeLast(100)
}

data class UsageEvent(val kind: Kind, val packageName: String, val timeMs: Long) {
    enum class Kind { RESUMED, PAUSED, SCREEN_OFF }
}

/** Turn Android's raw foreground events into sessions. */
fun buildSessions(events: List<UsageEvent>, nowMs: Long, ignored: Set<String> = emptySet()): List<UsageSession> {
    val sessions = mutableListOf<UsageSession>()
    var current: String? = null
    var startedAt = 0L

    fun close(at: Long, finished: Boolean) {
        val name = current ?: return
        if (name !in ignored && at - startedAt >= 1000) {
            sessions += UsageSession(name, startedAt, at, finished)
        }
        current = null
    }

    events.forEachIndexed { index, event ->
        when (event.kind) {
            UsageEvent.Kind.RESUMED -> if (event.packageName != current) {
                close(event.timeMs, true)
                current = event.packageName
                startedAt = event.timeMs
            }
            // Moving between two screens of one app pauses and resumes at once.
            UsageEvent.Kind.PAUSED -> if (event.packageName == current) {
                val next = events.getOrNull(index + 1)
                val resumesNow = next != null && next.kind == UsageEvent.Kind.RESUMED &&
                    next.packageName == current && next.timeMs - event.timeMs <= 1000
                if (!resumesNow) close(event.timeMs, true)
            }
            UsageEvent.Kind.SCREEN_OFF -> close(event.timeMs, true)
        }
    }
    close(nowMs, false)
    return sessions
}

/** Where the next sync should start: before anything still in progress. */
fun nextCursor(sessions: List<UsageSession>, readUntilMs: Long): Long =
    sessions.firstOrNull { !it.finished }?.startMs ?: readUntilMs
