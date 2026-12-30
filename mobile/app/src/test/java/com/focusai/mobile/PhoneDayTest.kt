package com.focusai.mobile

import android.content.pm.ApplicationInfo.CATEGORY_GAME
import android.content.pm.ApplicationInfo.CATEGORY_PRODUCTIVITY
import android.content.pm.ApplicationInfo.CATEGORY_SOCIAL
import android.content.pm.ApplicationInfo.CATEGORY_UNDEFINED
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class PhoneDayTest {
    @Test
    fun mailIsWorkAndSocialMediaIsNot() {
        listOf(
            Triple("com.google.android.gm", "Gmail", CATEGORY_SOCIAL) to State.FOCUSED,
            Triple("com.Slack", "Slack", CATEGORY_UNDEFINED) to State.FOCUSED,
            Triple("com.zoho.mail", "Zoho Mail", CATEGORY_UNDEFINED) to State.FOCUSED,
            Triple("com.some.notes", "Notes", CATEGORY_PRODUCTIVITY) to State.FOCUSED,
            Triple("com.instagram.android", "Instagram", CATEGORY_SOCIAL) to State.DISTRACTED,
            Triple("com.some.game", "Mailman Run", CATEGORY_GAME) to State.DISTRACTED,
            Triple("com.whatsapp", "WhatsApp", CATEGORY_SOCIAL) to State.NEUTRAL,
            Triple("com.android.chrome", "Chrome", CATEGORY_UNDEFINED) to State.NEUTRAL,
        ).forEach { (app, expected) ->
            assertEquals(app.second, expected, builtInState(app.first, app.second, app.third))
        }
    }

    @Test
    fun aDayIsScoredLikeThePc() {
        val states = mapOf("mail" to State.FOCUSED, "game" to State.DISTRACTED, "web" to State.NEUTRAL)
        val sessions = listOf(
            UsageSession("mail", 0, 200_000, true), UsageSession("web", 200_000, 300_000, true),
            UsageSession("mail", 400_000, 550_000, true), UsageSession("game", 43_200_000, 43_400_000, false),
        )
        val day = phoneDay(sessions, 0) { AppInfo(it, states.getValue(it)) }
        assertEquals(listOf(350, 100, 200), State.entries.map(day::seconds))
        assertEquals(62, day.score)
        assertEquals("mail", day.apps.first().label)
        assertEquals(0.5f, day.stretches.last().start, 0.001f)
        assertEquals("5m of work. 3m went to distractions, mostly game.", day.reason)
        assertNull(phoneDay(listOf(UsageSession("mail", 0, 59_000, true)), 0) { AppInfo(it, State.FOCUSED) }.score)
    }

    @Test
    fun unknownCategoriesAreIgnored() {
        val read = readCategories(JSONObject("""{"com.slack": "neutral", "com.other": "sideways"}"""))
        assertEquals(mapOf("com.slack" to State.NEUTRAL), read)
    }
}
