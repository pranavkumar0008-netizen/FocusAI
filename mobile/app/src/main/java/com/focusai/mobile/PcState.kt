package com.focusai.mobile

import org.json.JSONException
import org.json.JSONObject

/** What a focus session is judged by. The PC's microphone does any listening. */
enum class Mode(val key: String, val label: String, val text: String) {
    APPS("apps", "Without voice", "Score from the apps in use"),
    BOTH("both", "With voice", "Score from apps and conversation"),
    VOICE("voice", "Voice only", "Score from conversation alone"),
    ;

    val listens get() = this != APPS
}

/** One plain answer to "am I on track?", with the same limits as the PC. */
enum class Verdict(val text: String) {
    GOOD("On track"), MIXED("Drifting"), BAD("Distracted"), NONE("No score yet");

    companion object {
        fun of(score: Int?) = when {
            score == null -> NONE
            score >= 70 -> GOOD
            score >= 40 -> MIXED
            else -> BAD
        }
    }
}

data class Tip(val action: String, val reason: String)

data class PcSession(val isBreak: Boolean, val mode: Mode, val totalSeconds: Long, val remainingMs: Long)

/** The PC's answer to a sync. */
data class PcState(
    val session: PcSession?,
    /** Empty when the PC has an earlier version that can't be told a mode. */
    val modes: List<Mode>,
    /** Today's focus score, from 0 to 100. */
    val score: Int?,
    val sessionScore: Int?,
    val microphone: Boolean,
    val focusSeconds: Int,
    val distractedSeconds: Int,
    val phoneInFocusSeconds: Int,
    val summary: String,
    val tips: List<Tip>,
)

private fun JSONObject.number(name: String): Int? = if (isNull(name)) null else getInt(name)

/** Leaves out anything an earlier version of the PC app doesn't send. */
@Throws(JSONException::class)
fun readState(json: JSONObject): PcState {
    val session = json.optJSONObject("session")?.let {
        val (started, ends) = it.getLong("started_at_ms") to it.getLong("ends_at_ms")
        PcSession(
            isBreak = it.getString("type") == "break",
            mode = Mode.entries.find { mode -> mode.key == it.optString("mode") } ?: Mode.APPS,
            totalSeconds = (ends - started) / 1000,
            remainingMs = it.optLong("remaining_ms", ends - System.currentTimeMillis()),
        )
    }
    val desktop = json.getJSONObject("desktop")
    val coach = json.optJSONObject("coach")
    val tips = coach?.optJSONArray("tips")
    val modes = json.optJSONArray("modes")?.strings().orEmpty()
    return PcState(
        session = session,
        modes = Mode.entries.filter { it.key in modes },
        score = desktop.number("score"),
        sessionScore = json.number("session_score"),
        microphone = json.optBoolean("microphone"),
        focusSeconds = desktop.getInt("focus_seconds"),
        distractedSeconds = desktop.getInt("distraction_seconds"),
        phoneInFocusSeconds = json.optJSONObject("phone")?.optJSONObject("during_focus")?.optInt("seconds") ?: 0,
        summary = coach?.optString("summary").orEmpty(),
        tips = List(tips?.length() ?: 0) { tips!!.getJSONObject(it) }
            .map { Tip(it.getString("action"), it.getString("reason")) },
    )
}

fun duration(seconds: Int): String {
    val minutes = seconds / 60
    return when {
        seconds < 60 -> "${seconds}s"
        minutes < 60 -> "${minutes}m"
        minutes % 60 == 0 -> "${minutes / 60}h"
        else -> "${minutes / 60}h ${minutes % 60}m"
    }
}
