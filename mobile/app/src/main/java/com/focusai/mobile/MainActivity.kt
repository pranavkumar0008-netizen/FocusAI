package com.focusai.mobile

import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.os.SystemClock
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.background
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import com.google.mlkit.vision.barcode.common.Barcode
import com.google.mlkit.vision.codescanner.GmsBarcodeScannerOptions
import com.google.mlkit.vision.codescanner.GmsBarcodeScanning
import java.io.IOException
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONException
import org.json.JSONObject

private val Sun = Color(0xFFFFC24A)
private val Ink = Color(0xFF1B1C33)
private val Light = lightColorScheme(
    primary = Color(0xFF29357C), onPrimary = Color.White,
    secondaryContainer = Color(0xFFFFE3AE), onSecondaryContainer = Ink,
    background = Color(0xFFEEF1F8), onBackground = Color(0xFF171C36),
    surface = Color.White, onSurface = Color(0xFF171C36),
    surfaceVariant = Color(0xFFE6EAF4), onSurfaceVariant = Color(0xFF565E7D),
    error = Color(0xFFAD2C50),
)
private val Dark = darkColorScheme(
    primary = Sun, onPrimary = Ink,
    secondaryContainer = Color(0xFF4A3D24), onSecondaryContainer = Color(0xFFFFE3AE),
    background = Color(0xFF0B1024), onBackground = Color(0xFFEDF0FB),
    surface = Color(0xFF141A33), onSurface = Color(0xFFEDF0FB),
    surfaceVariant = Color(0xFF1E2643), onSurfaceVariant = Color(0xFFA3ACC9),
    error = Color(0xFFFF8FA9),
)

/** The same landscape as the desktop app: sky from top to horizon, then three hills. */
private data class Scene(val sky: List<Color>, val hills: List<Color>)

private fun sceneFor(hour: Int) = when (hour) {
    in 5..7 -> Scene(
        listOf(Color(0xFF252A5E), Color(0xFF6A4A86), Color(0xFFE08A78)),
        listOf(Color(0xFF63406F), Color(0xFF432F5F), Color(0xFF271F45)),
    )
    in 8..16 -> Scene(
        listOf(Color(0xFF12497F), Color(0xFF276FA6), Color(0xFF8CC3D3)),
        listOf(Color(0xFF347A86), Color(0xFF205C6C), Color(0xFF123F51)),
    )
    in 17..19 -> Scene(
        listOf(Color(0xFF1B2052), Color(0xFF74396D), Color(0xFFE27955)),
        listOf(Color(0xFF6A3560), Color(0xFF452650), Color(0xFF261A3C)),
    )
    else -> Scene(
        listOf(Color(0xFF070B1F), Color(0xFF141D4B), Color(0xFF33407C)),
        listOf(Color(0xFF1C2658), Color(0xFF121A42), Color(0xFF0A1030)),
    )
}

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            MaterialTheme(colorScheme = if (isSystemInDarkTheme()) Dark else Light) {
                Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
                    FocusScreen()
                }
            }
        }
    }
}

private data class AppTime(val label: String, val seconds: Int)

/** The PC's clock may differ, so the countdown runs on this phone's own timer. */
private data class RunningSession(val isBreak: Boolean, val totalSeconds: Long, val endsAtElapsed: Long)

private fun readSession(state: JSONObject): RunningSession? {
    val session = state.optJSONObject("session") ?: return null
    val started = session.getLong("started_at_ms")
    val ends = session.getLong("ends_at_ms")
    val left = session.optLong("remaining_ms", ends - System.currentTimeMillis())
    return RunningSession(
        session.getString("type") == "break", (ends - started) / 1000,
        SystemClock.elapsedRealtime() + left,
    )
}

private fun duration(seconds: Int): String {
    val minutes = seconds / 60
    return when {
        seconds < 60 -> "${seconds}s"
        minutes < 60 -> "${minutes}m"
        else -> "${minutes / 60}h ${minutes % 60}m"
    }
}

@Composable
private fun FocusScreen() {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val store = remember { PcStore(context) }
    val usage = remember { PhoneUsage(context) }
    var pc by remember { mutableStateOf(store.load()) }
    var allowed by remember { mutableStateOf(usage.hasPermission()) }
    var apps by remember { mutableStateOf<List<AppTime>>(emptyList()) }
    var state by remember { mutableStateOf<JSONObject?>(null) }
    var running by remember { mutableStateOf<RunningSession?>(null) }
    var message by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    var minutes by rememberSaveable { mutableIntStateOf(25) }
    var confirmDisconnect by remember { mutableStateOf(false) }

    suspend fun refresh() {
        allowed = usage.hasPermission()
        if (allowed) {
            apps = withContext(Dispatchers.IO) {
                val midnight = LocalDate.now().atStartOfDay(ZoneId.systemDefault()).toInstant().toEpochMilli()
                usage.sessions(midnight, System.currentTimeMillis())
                    .groupBy { it.packageName }
                    .map { (name, sessions) -> AppTime(usage.label(name), sessions.sumOf { it.seconds }) }
                    .sortedByDescending { it.seconds }
            }
        }
        if (pc == null) return
        try {
            val latest = syncWithPc(context)
            state = latest
            running = readSession(latest)
            message = null
        } catch (error: PcException) {
            if (error.status == 401) {
                store.clear()
                SyncWorker.cancel(context)
                pc = null
                state = null
                running = null
                message = "Your PC disconnected this phone. Scan a new code to connect again."
            } else {
                message = error.message
            }
        } catch (error: IOException) {
            message = error.message
        }
    }

    fun run(action: suspend () -> Unit) {
        if (busy) return
        busy = true
        scope.launch {
            try {
                action()
            } catch (error: IOException) {
                message = error.message
            } catch (_: JSONException) {
                message = "Your PC sent an unexpected reply. Update FocusAI on both devices."
            } finally {
                busy = false
            }
        }
    }

    fun connect() {
        val options = GmsBarcodeScannerOptions.Builder().setBarcodeFormats(Barcode.FORMAT_QR_CODE).build()
        GmsBarcodeScanning.getClient(context, options).startScan()
            .addOnSuccessListener { barcode ->
                val code = parsePairingCode(barcode.rawValue.orEmpty())
                if (code == null) {
                    message = "That isn't a FocusAI code. Open Phone in FocusAI on your PC."
                    return@addOnSuccessListener
                }
                run {
                    val reply = withContext(Dispatchers.IO) {
                        PcClient(code.hosts, code.port, code.certificateSha256).post(
                            "/sync/pair", JSONObject().put("code", code.code).put("name", Build.MODEL),
                        )
                    }
                    val paired = PairedPc(
                        code.computerName, code.hosts, code.port, code.certificateSha256,
                        reply.getString("token"),
                    )
                    store.save(paired)
                    pc = paired
                    SyncWorker.schedule(context)
                    refresh()
                }
            }
            .addOnFailureListener { message = "The scanner could not open. Check Google Play services and try again." }
    }

    fun session(path: String, body: JSONObject = JSONObject()) = run {
        val current = pc ?: return@run
        withContext(Dispatchers.IO) { PcClient(current).post(path, body) }
        refresh()
    }

    val owner = LocalLifecycleOwner.current
    LaunchedEffect(owner, pc?.token) {
        owner.lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) {
            while (true) {
                try {
                    refresh()
                } catch (_: JSONException) {
                    message = "Your PC sent an unexpected reply. Update FocusAI on both devices."
                }
                delay(10_000)
            }
        }
    }

    Column(
        Modifier.fillMaxSize().verticalScroll(rememberScrollState()).safeDrawingPadding().padding(20.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        Text("FocusAI", style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.SemiBold)
        message?.let {
            Text(
                it, color = MaterialTheme.colorScheme.error,
                modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite },
            )
        }

        if (!allowed) {
            Section("Allow usage access") {
                Text("FocusAI needs this to see which apps are open and for how long. It can't see messages, photos or anything inside an app.")
                Text("Find FocusAI in the list, then turn on access.", color = MaterialTheme.colorScheme.onSurfaceVariant)
                Button(onClick = { context.startActivity(Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS)) }) {
                    Text("Open settings")
                }
            }
        }

        if (pc == null) {
            Section("Connect to PC") {
                Text("On your PC, open FocusAI, choose Phone, and select Connect a phone. Then scan the code.")
                Text(
                    "App names and times go only to your PC, encrypted, over your Wi-Fi.",
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                Button(onClick = ::connect, enabled = !busy) { Text("Connect to PC") }
            }
        } else {
            Landscape {
                val active = running
                if (active != null) {
                    Countdown(active)
                    Button(
                        onClick = { session("/sync/session/end") }, enabled = !busy, colors = glassButton(),
                    ) { Text(if (active.isBreak) "End break" else "End session") }
                } else {
                    Text("Make some time", style = MaterialTheme.typography.displaySmall, fontWeight = FontWeight.Bold)
                    Text("The same timer runs on your PC.")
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
                    Button(
                        onClick = { session("/sync/session/start", JSONObject().put("duration_minutes", minutes)) },
                        enabled = !busy && state != null,
                        colors = ButtonDefaults.buttonColors(
                            containerColor = Sun, contentColor = Ink,
                            disabledContainerColor = Glass, disabledContentColor = Color.White,
                        ),
                    ) { Text(if (state == null) "Waiting for your PC" else "Start focus") }
                }
            }
        }

        if (allowed) {
            Section("Phone today") {
                Text(duration(apps.sumOf { it.seconds }), style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.SemiBold)
                state?.optJSONObject("phone")?.optJSONObject("during_focus")?.let {
                    if (it.optInt("opens") > 0) {
                        Text("${duration(it.optInt("seconds"))} of this was during focus sessions.")
                    }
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
        }

        pc?.let { current ->
            state?.optJSONObject("desktop")?.let {
                Section("PC today") {
                    Row(horizontalArrangement = Arrangement.spacedBy(40.dp)) {
                        Figure("Focus", duration(it.optInt("focus_seconds")))
                        Figure("Distracting", duration(it.optInt("distraction_seconds")))
                    }
                }
            }
            TextButton(onClick = { confirmDisconnect = true }, enabled = !busy) { Text("Disconnect from ${current.name}") }
            if (confirmDisconnect) {
                AlertDialog(
                    onDismissRequest = { confirmDisconnect = false },
                    title = { Text("Disconnect from ${current.name}?") },
                    text = { Text("Your phone activity will also be deleted from the PC if it can be reached.") },
                    confirmButton = {
                        TextButton(onClick = {
                            confirmDisconnect = false
                            run {
                                val removed = withContext(Dispatchers.IO) {
                                    try {
                                        PcClient(current).post("/sync/unpair")
                                        true
                                    } catch (_: IOException) {
                                        false
                                    }
                                }
                                store.clear()
                                SyncWorker.cancel(context)
                                pc = null
                                state = null
                                running = null
                                message = if (removed) null else
                                    "Disconnected here, but the PC couldn't be reached. Remove this phone in FocusAI on your PC too."
                            }
                        }) { Text("Disconnect") }
                    },
                    dismissButton = { TextButton(onClick = { confirmDisconnect = false }) { Text("Cancel") } },
                )
            }
        }
    }
}

@Composable
private fun Section(title: String, content: @Composable androidx.compose.foundation.layout.ColumnScope.() -> Unit) {
    Card(
        Modifier.fillMaxWidth(), shape = RoundedCornerShape(24.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
    ) {
        Column(Modifier.padding(20.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Text(title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
            content()
        }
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
private fun Countdown(session: RunningSession) {
    var now by remember { mutableLongStateOf(SystemClock.elapsedRealtime()) }
    LaunchedEffect(session) {
        while (true) {
            now = SystemClock.elapsedRealtime()
            delay(500)
        }
    }
    val left = ((session.endsAtElapsed - now) / 1000).coerceIn(0, session.totalSeconds)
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

private val Glass = Color(0x99080C20)

@Composable
private fun glassButton() = ButtonDefaults.buttonColors(
    containerColor = Glass, contentColor = Color.White,
    disabledContainerColor = Glass, disabledContentColor = Color.White,
)

@Composable
private fun Landscape(content: @Composable androidx.compose.foundation.layout.ColumnScope.() -> Unit) {
    val scene = sceneFor(LocalTime.now().hour)
    CompositionLocalProvider(LocalContentColor provides Color.White) {
        Column(
            Modifier.fillMaxWidth().clip(RoundedCornerShape(28.dp)).drawBehind {
                drawRect(Brush.verticalGradient(scene.sky))
                // Each hill: where its edge starts, dips and ends, as a share of the height.
                val edges = listOf(listOf(0.72f, 0.56f, 0.70f), listOf(0.80f, 0.88f, 0.76f), listOf(0.92f, 0.84f, 0.90f))
                edges.forEachIndexed { index, (start, bend, end) ->
                    drawPath(
                        Path().apply {
                            moveTo(0f, size.height * start)
                            quadraticTo(size.width * 0.5f, size.height * bend, size.width, size.height * end)
                            lineTo(size.width, size.height)
                            lineTo(0f, size.height)
                            close()
                        },
                        scene.hills[index],
                    )
                }
            }.heightIn(min = 300.dp).padding(24.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp), content = content,
        )
    }
}
