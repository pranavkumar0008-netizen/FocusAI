package com.focusai.mobile

import com.focusai.mobile.UsageEvent.Kind.PAUSED
import com.focusai.mobile.UsageEvent.Kind.RESUMED
import com.focusai.mobile.UsageEvent.Kind.SCREEN_OFF
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class UsageAndPairingTest {
    private fun event(kind: UsageEvent.Kind, name: String, seconds: Long) =
        UsageEvent(kind, name, seconds * 1000)

    @Test
    fun appsAreSplitAndScreenOffEndsUse() {
        val sessions = buildSessions(
            listOf(
                event(RESUMED, "a", 10), event(PAUSED, "a", 40),
                event(RESUMED, "b", 41), event(SCREEN_OFF, "android", 101),
            ), 5_000_000,
        )
        assertEquals(listOf("a" to 30, "b" to 60), sessions.map { it.packageName to it.seconds })
        assertTrue(sessions.all { it.finished })
        assertEquals(5_000_000, nextCursor(sessions, 5_000_000))
    }

    @Test
    fun movingBetweenScreensOfOneAppIsOneSession() {
        val sessions = buildSessions(
            listOf(
                event(RESUMED, "a", 10), event(PAUSED, "a", 20),
                event(RESUMED, "a", 20), event(PAUSED, "a", 50),
            ), 60_000,
        )
        assertEquals(listOf(40), sessions.map { it.seconds })
    }

    @Test
    fun unfinishedUseIsReadAgainWithTheSameId() {
        val events = listOf(event(RESUMED, "a", 10))
        val first = buildSessions(events, 20_000)
        val second = buildSessions(events, 90_000)
        assertFalse(first.single().finished)
        assertEquals(10_000, nextCursor(first, 20_000))
        assertEquals(first.single().id, second.single().id)
        assertEquals(80, second.single().seconds)
    }

    @Test
    fun homeScreenIsIgnored() {
        val events = listOf(event(RESUMED, "home", 1), event(RESUMED, "a", 10), event(PAUSED, "a", 15))
        assertEquals(listOf("a"), buildSessions(events, 20_000, setOf("home")).map { it.packageName })
    }

    @Test
    fun onlyValidLocalPairingCodesAreAccepted() {
        fun code(host: String, version: Int = 1) =
            """{"v":$version,"name":"PC","hosts":["$host"],"port":5443,"cert":"${"ab".repeat(32)}","code":"x"}"""
        assertEquals("PC", parsePairingCode(code("192.168.1.5"))?.computerName)
        assertNull(parsePairingCode(code("8.8.8.8")))
        assertNull(parsePairingCode(code("192.168.1.5.evil.com")))
        assertNull(parsePairingCode(code("192.168.1.5", version = 2)))
        assertNull(parsePairingCode("https://example.com"))
    }
}
