package com.focusai.mobile

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PcStateTest {
    @Test
    fun theWholeReplyIsRead() {
        val state = readState(JSONObject(REPLY))
        assertEquals(PcSession(false, Mode.BOTH, 1500, 600_000), state.session)
        assertEquals(listOf(Mode.APPS, Mode.BOTH, Mode.VOICE), state.modes)
        assertEquals(listOf(59, 82), listOf(state.score, state.sessionScore))
        assertEquals("Close YouTube while you work, and keep it for your breaks.", state.tips.first().action)
    }

    @Test
    fun anEarlierPcVersionIsUnderstood() {
        val state = readState(JSONObject(EARLIER))
        assertNull(state.score)
        assertNull(state.session)
        assertTrue(state.modes.isEmpty() && state.tips.isEmpty() && state.summary.isEmpty())
        assertEquals(1200, state.focusSeconds)
    }

    @Test
    fun aScoreGivesOnePlainVerdict() {
        assertEquals(
            listOf(Verdict.GOOD, Verdict.GOOD, Verdict.MIXED, Verdict.MIXED, Verdict.BAD, Verdict.BAD, Verdict.NONE),
            listOf(100, 70, 69, 40, 39, 0, null).map(Verdict::of),
        )
    }

    companion object {
        const val REPLY = """{
            "session": {"id": 3, "type": "focus", "mode": "both", "remaining_ms": 600000,
                "started_at_ms": 1000000, "ends_at_ms": 2500000},
            "modes": ["apps", "both", "voice"], "session_score": 82, "microphone": true,
            "coach": {"summary": "You are drifting today, with a focus score of 59, down from 81 yesterday. 2h 10m went to focus and 1h 25m was lost to distractions, mostly YouTube.",
                "tips": [
                    {"action": "Close YouTube while you work, and keep it for your breaks.", "reason": "YouTube took 44m today, more than any other distraction on screen."},
                    {"action": "Put your phone in a drawer before you start a focus session.", "reason": "Distracting phone apps took 10m of your focus sessions today."}]},
            "desktop": {"score": 59, "focus_seconds": 7800, "distraction_seconds": 5100},
            "phone": {"total_seconds": 2640, "distracted_seconds": 1500, "during_focus": {"sessions": 2, "opens": 3, "seconds": 600}}
        }"""
        const val EARLIER = """{"session": null, "focus_duration_options": [25, 45, 60],
            "desktop": {"focus_seconds": 1200, "distraction_seconds": 60},
            "phone": {"total_seconds": 0, "distracted_seconds": 0, "during_focus": {"sessions": 0, "opens": 0, "seconds": 0}}}"""
    }
}
