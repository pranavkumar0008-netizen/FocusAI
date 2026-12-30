package com.focusai.mobile

import android.os.SystemClock
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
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
import androidx.compose.material3.OutlinedButton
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
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import java.time.LocalDate
import java.time.format.TextStyle
import java.util.Locale
import kotlinx.coroutines.delay

/** One of the last seven days on this phone. */
data class WeekDay(val date: LocalDate, val day: PhoneDay)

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
    val phone: PhoneDay = PhoneDay(),
    val week: List<WeekDay> = emptyList(),
    val busy: Boolean = false,
)

/** Everything the screen can ask for. */
interface Actions {
    fun allowUsage()
    fun appInfo()
    fun choose(packageName: String, state: State)
    fun connect()
    fun start(minutes: Int, mode: Mode)
    fun end()
    fun disconnect()
}

@Composable
fun Home(shown: Shown, actions: Actions) {
    var onPc by rememberSaveable { mutableStateOf(false) }
    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState()).safeDrawingPadding().padding(20.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        Text("FocusAI", style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.SemiBold)
        Row(
            Modifier.fillMaxWidth().clip(CircleShape).background(MaterialTheme.colorScheme.surfaceVariant).padding(4.dp).selectableGroup(),
        ) {
            listOf("This phone" to false, "My PC" to true).forEach { (label, pc) ->
                val picked = pc == onPc
                Box(
                    Modifier.weight(1f).clip(CircleShape)
                        .background(if (picked) MaterialTheme.colorScheme.primary else Color.Transparent)
                        .selectable(picked, role = Role.Tab) { onPc = pc }.padding(vertical = 12.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    Text(
                        label, fontWeight = FontWeight.SemiBold,
                        color = if (picked) MaterialTheme.colorScheme.onPrimary else MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }
        }
        shown.message?.let {
            Text(
                it, color = MaterialTheme.colorScheme.error,
                modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite },
            )
        }
        if (onPc) OnPc(shown, actions) else OnPhone(shown, actions)
    }
}

@Composable
private fun OnPhone(shown: Shown, actions: Actions) {
    if (!shown.allowed) {
        Section("Turn on usage access") {
            Text("FocusAI can't record anything until you allow this. It sees which apps are open and for how long, never messages, photos or anything inside an app.")
            Text("Tap Open settings, find FocusAI in the list and turn on the switch.")
            Button(onClick = actions::allowUsage) { Text("Open settings") }
            Text("Is the switch grey?", fontWeight = FontWeight.SemiBold)
            Text("Newer versions of Android lock it for apps installed from a file. Open App info, tap the three dots at the top, choose Allow restricted settings, then try the switch again.")
            OutlinedButton(onClick = actions::appInfo) { Text("App info") }
        }
        return
    }
    val day = shown.phone
    Landscape {
        Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) {
            ScoreRing(day.score, "Phone today")
        }
        Headline(if (day.score == null) "Nothing much yet" else Verdict.of(day.score).text)
        Text(day.reason)
    }
    if (day.total > 0) {
        Section("Today's phone time") {
            Text(duration(day.total), style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.SemiBold)
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                State.entries.forEach { Figure(it.label, duration(day.seconds(it)), it) }
            }
            DayStrip(day.stretches)
        }
        Section("Apps") {
            Text("Tap an app to change what it counts as.", color = MaterialTheme.colorScheme.onSurfaceVariant)
            Apps(day.apps, actions)
        }
    }
    if (shown.week.any { it.day.score != null }) Section("Last 7 days") { Week(shown.week) }
}

@Composable
private fun Apps(apps: List<AppUse>, actions: Actions) {
    var open by rememberSaveable { mutableStateOf<String?>(null) }
    var all by rememberSaveable { mutableStateOf(false) }
    val longest = apps.first().seconds.coerceAtLeast(1)
    (if (all) apps else apps.take(8)).forEach { app ->
        val opened = open == app.packageName
        Column(
            Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp))
                .clickable(onClickLabel = "Change category") { open = if (opened) null else app.packageName }.padding(vertical = 6.dp),
            verticalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(app.label, fontWeight = FontWeight.SemiBold)
                    Text(app.state.label, color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall)
                }
                Text(duration(app.seconds))
            }
            Box(
                Modifier.fillMaxWidth(app.seconds.toFloat() / longest).height(6.dp)
                    .background(colorOf(app.state), RoundedCornerShape(3.dp)),
            )
            if (opened) {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    State.entries.forEach {
                        FilterChip(selected = app.state == it, onClick = { actions.choose(app.packageName, it) }, label = { Text(it.label) })
                    }
                }
            }
        }
    }
    if (apps.size > 8) TextButton(onClick = { all = !all }) { Text(if (all) "Show fewer" else "Show all ${apps.size} apps") }
}

@Composable
private fun Week(week: List<WeekDay>) {
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        week.forEachIndexed { index, (date, day) ->
            val name = if (index == week.lastIndex) "Today" else date.dayOfWeek.getDisplayName(TextStyle.SHORT, Locale.getDefault())
            Column(
                Modifier.weight(1f).clearAndSetSemantics {
                    contentDescription = "$name: ${day.score?.let { "score $it" } ?: "no score"}, ${duration(day.total)}"
                },
                horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                Text("${day.score ?: "–"}", fontWeight = FontWeight.SemiBold)
                Box(Modifier.fillMaxWidth(0.6f).height(90.dp), contentAlignment = Alignment.BottomCenter) {
                    Box(
                        Modifier.fillMaxWidth().fillMaxHeight((day.score ?: 0).coerceAtLeast(2) / 100f)
                            .background(MaterialTheme.colorScheme.primary, RoundedCornerShape(topStart = 6.dp, topEnd = 6.dp)),
                    )
                }
                Text(name, style = MaterialTheme.typography.labelSmall, maxLines = 1, softWrap = false)
            }
        }
    }
    Text("Focus score for each day. Android keeps only the last few days, so earlier ones can be empty.", color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall)
}

@Composable
private fun OnPc(shown: Shown, actions: Actions) {
    if (shown.pcName == null) {
        Section("Connect to PC") {
            Text("See this phone's day on your PC, next to what you did there, and start focus sessions from here.")
            Text("On your PC, open FocusAI, choose Phone, and select Connect a phone. Then scan the code.")
            Text(
                "App names and times go only to your PC, encrypted, over your Wi-Fi.",
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            Button(onClick = actions::connect, enabled = !shown.busy) { Text("Connect to PC") }
        }
        return
    }
    Landscape {
        val running = shown.running
        if (running != null) Running(running, shown.pc, shown.busy, actions) else Ready(shown.pc, shown.busy, actions)
    }
    shown.pc?.let { pc ->
        Coach(pc)
        Section("PC today") {
            Row(horizontalArrangement = Arrangement.spacedBy(40.dp)) {
                Figure("Focus", duration(pc.focusSeconds))
                Figure("Distracting", duration(pc.distractedSeconds))
            }
            if (pc.phoneInFocusSeconds > 0) {
                Text("You used this phone for ${duration(pc.phoneInFocusSeconds)} during focus sessions. Work apps raise the PC's score then, and distracting ones lower it.")
            }
        }
    }
    Disconnect(shown.pcName, shown.busy, actions)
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
            ScoreRing(pc.score, "PC today")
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
private fun Figure(label: String, value: String, state: State? = null) {
    Column {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            state?.let { Box(Modifier.size(10.dp).background(colorOf(it), CircleShape)) }
            Text(label, color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodyMedium)
        }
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
