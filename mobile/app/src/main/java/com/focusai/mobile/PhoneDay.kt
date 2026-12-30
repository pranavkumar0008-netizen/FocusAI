package com.focusai.mobile

import kotlin.math.roundToInt

data class AppUse(val packageName: String, val label: String, val state: State, val seconds: Int)

/** One stretch of phone use, as a share of the day from 0 to 1. */
data class Stretch(val start: Float, val end: Float, val state: State)

/** One day on this phone, judged the same way as a day on the PC. */
data class PhoneDay(val apps: List<AppUse> = emptyList(), val stretches: List<Stretch> = emptyList()) {
    fun seconds(state: State) = apps.filter { it.state == state }.sumOf { it.seconds }

    val total get() = apps.sumOf { it.seconds }

    /** The share of time spent on focus, with neutral time counting half. */
    val score: Int?
        get() = if (total < 60) null else
            ((seconds(State.FOCUSED) + seconds(State.NEUTRAL) / 2.0) * 100 / total).roundToInt()

    /** Why the score is what it is, in a sentence or two. */
    val reason: String
        get() {
            val (work, lost) = seconds(State.FOCUSED) to seconds(State.DISTRACTED)
            val worst = apps.filter { it.state == State.DISTRACTED }.maxByOrNull { it.seconds }
            return when {
                total < 60 -> "The score appears after a minute of phone use."
                lost < 60 && work < 60 -> "Mostly neutral apps so far. Sort them below for a fairer score."
                lost < 60 -> "${duration(work)} of work, and almost no distractions."
                work < 60 -> "${duration(lost)} went to distractions, mostly ${worst?.label}."
                else -> "${duration(work)} of work. ${duration(lost)} went to distractions, mostly ${worst?.label}."
            }
        }
}

data class AppInfo(val label: String, val state: State)

private const val DAY_MS = 24 * 60 * 60 * 1000f

fun phoneDay(sessions: List<UsageSession>, midnightMs: Long, info: (String) -> AppInfo): PhoneDay {
    val known = sessions.map { it.packageName }.distinct().associateWith(info)
    val apps = sessions.groupBy { it.packageName }
        .map { (name, used) -> AppUse(name, known.getValue(name).label, known.getValue(name).state, used.sumOf { it.seconds }) }
        .sortedByDescending { it.seconds }
    val stretches = sessions.map {
        val at = { time: Long -> ((time - midnightMs) / DAY_MS).coerceIn(0f, 1f) }
        Stretch(at(it.startMs), at(it.endMs), known.getValue(it.packageName).state)
    }
    return PhoneDay(apps, stretches)
}
