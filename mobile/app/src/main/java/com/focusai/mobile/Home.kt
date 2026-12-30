package com.focusai.mobile

import android.os.SystemClock
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay

data class AppTime(val label: String, val seconds: Int)

/** The PC's clock may differ, so the countdown runs on this phone's own timer. */
data class RunningSession(val session: PcSession, val endsAtElapsed: Long) {
    constructor(session: PcSession) : this(session, SystemClock.elapsedRealtime() + session.remainingMs)
}

/** Everything the screen shows. */
data class Shown(
    val message: String? = null,
    /** Whether Android lets FocusAI see app usage. */
    val allowed: Boolean = true,
    val pcName: String? = null,
    /** The PC's last answer, or nothing before the first one. */
    val pc: PcState? = null,
    val running: RunningSession? = null,
    val apps: List<AppTime> = emptyList(),
    val busy: Boolean = false,
)

/** Everything the screen can ask for. */
interface Actions {
    fun allowUsage()
    fun connect()
    fun start(minutes: Int, mode: Mode)
    fun end()
    fun disconnect()
}

@Composable
fun Home(shown: Shown, actions: Actions) {
    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState()).safeDrawingPadding().padding(20.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        Text("FocusAI", style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.SemiBold)
        shown.message?.let {
            Text(
                it, color = MaterialTheme.colorScheme.error,
                modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite },
            )
        }
        if (!shown.allowed) {
            Section("Allow usage access") {
                Text("FocusAI needs this to see which apps are open and for how long. It can't see messages, photos or anything inside an app.")
                Text("Find FocusAI in the list, then turn on access.", color = MaterialTheme.colorScheme.onSurfaceVariant)
                Button(onClick = actions::allowUsage) { Text("Open settings") }
            }
        }
        if (shown.pcName == null) {
            Section("Connect to PC") {
                Text("On your PC, open FocusAI, choose Phone, and select Connect a phone. Then scan the code.")
                Text(
                    "App names and times go only to your PC, encrypted, over your Wi-Fi.",
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                Button(onClick = actions::connect, enabled = !shown.busy) { Text("Connect to PC") }
            }
        } else {
            Landscape {
                val running = shown.running
                if (running != null) Running(running, shown.pc, shown.busy, actions) else Ready(shown.pc, shown.busy, actions)
            }
        }
        shown.pc?.let { pc ->
            Coach(pc)
            Section("PC today") {
                Row(horizontalArrangement = Arrangement.spacedBy(40.dp)) {
                    Figure("Focus", duration(pc.focusSeconds))
                    Figure("Distracting", duration(pc.distractedSeconds))
                }
            }
        }
        if (shown.allowed) PhoneToday(shown.apps, shown.pc)
        shown.pcName?.let { Disconnect(it, shown.busy, actions) }
    }
}

@Composable
private fun Running(running: RunningSession, pc: PcState?, busy: Boolean, actions: Actions) {
    val session = running.session
    if (!session.isBreak) {
        Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) {
            ScoreRing(pc?.sessionScore, "This session")
        }
        pc?.sessionScore?.let { Headline(Verdict.of(it).text) }
    }
    Countdown(running)
    if (session.mode.listens && !session.isBreak) {
        Text(if (pc?.microphone == true) "Your PC's microphone is on. No words are saved." else "Your PC's microphone is not available.")
    }
    Button(onClick = actions::end, enabled = !busy, colors = glassButton()) {
        Text(if (session.isBreak) "End break" else "End session")
    }
}

@Composable
private fun Ready(pc: PcState?, busy: Boolean, actions: Actions) {
    var minutes by rememberSaveable { mutableIntStateOf(25) }
    var chosen by rememberSaveable { mutableStateOf(Mode.APPS) }
    // The PC may have lost its voice models since this was chosen.
    val mode = if (pc != null && chosen in pc.modes) chosen else Mode.APPS
    if (pc != null) {
        Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) {
            ScoreRing(pc.score, "Today's focus")
        }
    }
    Headline(if (pc?.score == null) "Make some time" else Verdict.of(pc.score).text)
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        listOf(25, 45, 60).forEach {
            FilterChip(
                selected = minutes == it, onClick = { minutes = it }, label = { Text("$it min") },
                colors = FilterChipDefaults.filterChipColors(
                    containerColor = Glass, labelColor = Color.White,
                    selectedContainerColor = Color.White, selectedLabelColor = Ink,
                ),
                border = null,
            )
        }
    }
    if (pc != null && pc.modes.size > 1) {
        Column(Modifier.selectableGroup(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            pc.modes.forEach { option ->
                val shape = RoundedCornerShape(16.dp)
                Column(
                    Modifier.fillMaxWidth().clip(shape).background(Glass)
                        .border(2.dp, if (option == mode) Sun else Color.Transparent, shape)
                        .selectable(option == mode, role = Role.RadioButton) { chosen = option }
                        .padding(horizontal = 16.dp, vertical = 10.dp),
                ) {
                    Text(option.label, fontWeight = FontWeight.SemiBold)
                    Text(option.text, style = MaterialTheme.typography.bodySmall)
                }
            }
        }
    }
    if (mode.listens) {
        Text("Your PC's microphone will listen to everyone near it until the session ends. Tell them first. No words are saved.")
    }
    Button(
        onClick = { actions.start(minutes, mode) }, enabled = !busy && pc != null,
        colors = ButtonDefaults.buttonColors(
            containerColor = Sun, contentColor = Ink,
            disabledContainerColor = Glass, disabledContentColor = Color.White,
        ),
    ) { Text(if (pc == null) "Waiting for your PC" else "Start focus") }
}

@Composable
private fun Headline(text: String) =
    Text(text, style = MaterialTheme.typography.displaySmall, fontWeight = FontWeight.Bold)

@Composable
private fun Coach(pc: PcState) {
    if (pc.summary.isEmpty()) return
    Section("Coach") {
        Text(pc.summary)
        pc.tips.forEachIndexed { index, tip ->
            Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Box(
                    Modifier.size(28.dp).background(MaterialTheme.colorScheme.surfaceVariant, CircleShape),
                    contentAlignment = Alignment.Center,
                ) { Text("${index + 1}", fontWeight = FontWeight.SemiBold, style = MaterialTheme.typography.bodyMedium) }
                Column(Modifier.weight(1f)) {
                    Text(tip.action, fontWeight = FontWeight.SemiBold)
                    Text(tip.reason, color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodyMedium)
                }
            }
        }
    }
}

@Composable
private fun PhoneToday(apps: List<AppTime>, pc: PcState?) = Section("Phone today") {
    Text(duration(apps.sumOf { it.seconds }), style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.SemiBold)
    if (pc != null && pc.phoneInFocusSeconds > 0) {
        Text("${duration(pc.phoneInFocusSeconds)} of this was during focus sessions. Distracting apps lower the score then.")
    }
    val longest = apps.firstOrNull()?.seconds ?: 0
    apps.take(6).forEach { app ->
        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                Text(app.label, Modifier.weight(1f))
                Text(duration(app.seconds), color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Box(
                Modifier.fillMaxWidth(app.seconds.toFloat() / longest.coerceAtLeast(1)).height(6.dp)
                    .background(MaterialTheme.colorScheme.primary, RoundedCornerShape(3.dp)),
            )
        }
    }
    if (apps.isEmpty()) Text("Nothing used yet today.", color = MaterialTheme.colorScheme.onSurfaceVariant)
}

@Composable
private fun Disconnect(pcName: String, busy: Boolean, actions: Actions) {
    var asking by remember { mutableStateOf(false) }
    TextButton(onClick = { asking = true }, enabled = !busy) { Text("Disconnect from $pcName") }
    if (asking) {
        AlertDialog(
            onDismissRequest = { asking = false },
            title = { Text("Disconnect from $pcName?") },
            text = { Text("Your phone activity will also be deleted from the PC if it can be reached.") },
            confirmButton = {
                TextButton(onClick = {
                    asking = false
                    actions.disconnect()
                }) { Text("Disconnect") }
            },
            dismissButton = { TextButton(onClick = { asking = false }) { Text("Cancel") } },
        )
    }
}

@Composable
private fun Figure(label: String, value: String) {
    Column {
        Text(label, color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodyMedium)
        Text(value, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold)
    }
}

@Composable
private fun Countdown(running: RunningSession) {
    val session = running.session
    var now by remember { mutableLongStateOf(SystemClock.elapsedRealtime()) }
    LaunchedEffect(running) {
        while (true) {
            now = SystemClock.elapsedRealtime()
            delay(500)
        }
    }
    val left = ((running.endsAtElapsed - now) / 1000).coerceIn(0, session.totalSeconds)
    Text(if (session.isBreak) "Rest your eyes." else "One thing at a time.")
    Text(
        "%02d:%02d".format(left / 60, left % 60),
        style = MaterialTheme.typography.displayLarge, fontWeight = FontWeight.Bold,
    )
    LinearProgressIndicator(
        progress = { 1f - left.toFloat() / session.totalSeconds.coerceAtLeast(1) },
        modifier = Modifier.fillMaxWidth().height(8.dp), color = Sun, trackColor = Glass, strokeCap = StrokeCap.Round,
    )
}
