package com.focusai.mobile

import android.graphics.Bitmap
import android.graphics.Canvas
import androidx.activity.ComponentActivity
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.assertIsSelected
import androidx.compose.ui.test.hasClickAction
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.hasTextExactly
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.io.File
import java.time.LocalDate

/** Draws the real screen on this computer. Set FOCUSAI_SHOTS to a folder to keep pictures. */
@RunWith(RobolectricTestRunner::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [35], qualifiers = "w400dp-h1900dp-xhdpi")
class HomeTest {
    @get:Rule
    val screen = createAndroidComposeRule<ComponentActivity>()
    private val asked = mutableListOf<String>()

    private fun show(shown: Shown, pc: Boolean = true) {
        screen.setContent { Page(shown) }
        if (pc) screen.onNodeWithText("My PC").performClick()
    }

    @Composable
    private fun Page(shown: Shown) =
        Theme {
            Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
                Home(shown, object : Actions {
                    override fun allowUsage() { asked += "allow" }
                    override fun appInfo() { asked += "info" }
                    override fun choose(packageName: String, state: State) { asked += "$packageName ${state.key}" }
                    override fun connect() { asked += "connect" }
                    override fun start(minutes: Int, mode: Mode) { asked += "start $minutes ${mode.key}" }
                    override fun end() { asked += "end" }
                    override fun disconnect() { asked += "disconnect" }
                })
            }
        }

    private fun picture(name: String) {
        val folder = System.getenv("FOCUSAI_SHOTS") ?: return
        val picture = screen.runOnIdle {
            val view = screen.activity.window.decorView
            Bitmap.createBitmap(view.width, view.height, Bitmap.Config.ARGB_8888).also { view.draw(Canvas(it)) }
        }
        File(folder, "$name.png").outputStream().use { picture.compress(Bitmap.CompressFormat.PNG, 100, it) }
    }

    private fun stretch(start: Double, end: Double, state: State) = Stretch((start / 24).toFloat(), (end / 24).toFloat(), state)
    private val phone = PhoneDay(
        listOf(
            AppUse("com.google.android.gm", "Gmail", State.FOCUSED, 2700),
            AppUse("com.instagram.android", "Instagram", State.DISTRACTED, 1500),
            AppUse("com.android.chrome", "Chrome", State.NEUTRAL, 900),
        ),
        listOf(
            stretch(8.5, 9.0, State.FOCUSED), stretch(11.2, 11.4, State.DISTRACTED),
            stretch(13.0, 13.25, State.NEUTRAL), stretch(16.0, 16.25, State.FOCUSED), stretch(17.5, 17.7, State.DISTRACTED),
        ),
    )
    private val week = (6L downTo 0L).map {
        val day = if (it == 6L) PhoneDay() else phone.copy(apps = phone.apps.map { app -> if (app.state == State.DISTRACTED) app.copy(seconds = 600 * it.toInt() + 60) else app })
        WeekDay(LocalDate.of(2026, 12, 30).minusDays(it), if (it == 0L) phone else day)
    }
    private val ready = readState(JSONObject(PcStateTest.REPLY).put("session", JSONObject.NULL))

    @Test
    fun aVoiceSessionStartsAfterAWarning() {
        show(Shown(pcName = "OFFICE-PC", pc = ready))
        screen.onNodeWithContentDescription("PC today: 59 out of 100, Drifting").assertExists()
        screen.onNodeWithText("Without voice").assertIsSelected()
        picture("ready")
        screen.onNodeWithText("Voice only").performScrollTo().performClick()
        screen.onNodeWithText("Tell them first", substring = true).assertExists()
        screen.onNodeWithText("45 min").performScrollTo().performClick()
        picture("voice")
        screen.onNodeWithText("Start focus").performScrollTo().performClick()
        assertEquals(listOf("start 45 voice"), asked)
    }

    @Test
    fun aRunningSessionShowsItsOwnScore() {
        val state = readState(JSONObject(PcStateTest.REPLY))
        show(Shown(pcName = "OFFICE-PC", pc = state, running = RunningSession(state.session!!)))
        screen.onNodeWithContentDescription("This session: 82 out of 100, On track").assertExists()
        screen.onNodeWithText("microphone is on", substring = true).assertExists()
        picture("running")
        screen.onNodeWithText("End session").performScrollTo().performClick()
        assertEquals(listOf("end"), asked)
    }

    @Test
    @Config(qualifiers = "+night")
    fun theCoachExplainsWhatToChange() {
        show(Shown(pcName = "OFFICE-PC", pc = ready))
        screen.onNodeWithText("Close YouTube", substring = true).assertExists()
        picture("dark")
    }

    @Test
    fun anEarlierPcVersionStillWorks() {
        val earlier = readState(JSONObject(PcStateTest.EARLIER))
        show(Shown(pcName = "OFFICE-PC", pc = earlier))
        screen.onNodeWithText("Voice only").assertDoesNotExist()
        screen.onNodeWithText("Coach").assertDoesNotExist()
        screen.onNodeWithText("Start focus").assertIsEnabled().performClick()
        assertEquals(listOf("start 25 apps"), asked)
    }

    @Test
    fun thePhoneHasItsOwnScoreWithoutAPc() {
        show(Shown(phone = phone, week = week), pc = false)
        screen.onNodeWithContentDescription("Phone today: 62 out of 100, Drifting").assertExists()
        screen.onNodeWithText("45m of work. 25m went to distractions, mostly Instagram.").assertExists()
        picture("phone")
        screen.onNodeWithText("Chrome").performScrollTo().performClick()
        screen.onNode(hasTextExactly("Focus") and hasClickAction()).performScrollTo().performClick()
        assertEquals(listOf("com.android.chrome focused"), asked)
        picture("choose")
    }

    @Test
    @Config(qualifiers = "+night")
    fun thePhoneTabWorksInTheDark() {
        show(Shown(phone = phone, week = week), pc = false)
        picture("phone-dark")
    }

    @Test
    fun aNewPhoneIsToldHowToAllowUsage() {
        show(Shown(allowed = false), pc = false)
        picture("new")
        screen.onNodeWithText("Open settings").performClick()
        screen.onNodeWithText("App info").performClick()
        screen.onNodeWithText("My PC").performClick()
        screen.onNode(hasText("Connect to PC") and hasClickAction()).performClick()
        assertEquals(listOf("allow", "info", "connect"), asked)
    }

    @Test
    fun nothingCanStartBeforeThePcAnswers() {
        show(Shown(pcName = "OFFICE-PC", message = "Your PC can't be reached."))
        screen.onNodeWithText("Waiting for your PC").assertIsNotEnabled()
    }
}
