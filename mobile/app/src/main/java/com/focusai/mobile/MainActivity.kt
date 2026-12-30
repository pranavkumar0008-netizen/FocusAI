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
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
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
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONException
import org.json.JSONObject
import java.io.IOException
import java.time.LocalDate
import java.time.ZoneId

private val Light = lightColorScheme(
    primary = Color(0xFF2B7A5C), onPrimary = Color.White,
    secondaryContainer = Color(0xFFD9E9E1), onSecondaryContainer = Color(0xFF1F2723),
    background = Color(0xFFF5F6F3), onBackground = Color(0xFF1F2723),
    surface = Color.White, onSurface = Color(0xFF1F2723),
    surfaceVariant = Color(0xFFEEF0EC), onSurfaceVariant = Color(0xFF5C6761),
    error = Color(0xFFA83B32),
)
private val Dark = darkColorScheme(
    primary = Color(0xFF6CC7A3), onPrimary = Color(0xFF10201A),
    secondaryContainer = Color(0xFF2B4239), onSecondaryContainer = Color(0xFFE6EBE8),
    background = Color(0xFF131716), onBackground = Color(0xFFE6EBE8),
    surface = Color(0xFF1B201E), onSurface = Color(0xFFE6EBE8),
    surfaceVariant = Color(0xFF252B28), onSurfaceVariant = Color(0xFF9BA7A1),
    error = Color(0xFFEE8F86),
)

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
            Section("Focus session") {
                val active = running
                if (active != null) {
                    Countdown(active)
                    OutlinedButton(
                        onClick = { session("/sync/session/end") }, enabled = !busy,
                        modifier = Modifier.align(Alignment.CenterHorizontally),
                    ) { Text(if (active.isBreak) "End break" else "End session") }
                } else {
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        listOf(25, 45, 60).forEach {
                            FilterChip(selected = minutes == it, onClick = { minutes = it }, label = { Text("$it min") })
                        }
                    }
                    Button(
                        onClick = { session("/sync/session/start", JSONObject().put("duration_minutes", minutes)) },
                        enabled = !busy && state != null,
                    ) { Text("Start on phone and PC") }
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
        Modifier.fillMaxWidth(), shape = RoundedCornerShape(16.dp),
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
    Box(Modifier.fillMaxWidth(), contentAlignment = Alignment.Center) {
        CircularProgressIndicator(
            progress = { left.toFloat() / session.totalSeconds.coerceAtLeast(1) },
            modifier = Modifier.size(190.dp), strokeWidth = 8.dp, strokeCap = StrokeCap.Round,
            trackColor = MaterialTheme.colorScheme.surfaceVariant,
        )
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            Text("%02d:%02d".format(left / 60, left % 60), style = MaterialTheme.typography.displaySmall, fontWeight = FontWeight.SemiBold)
            Text(if (session.isBreak) "Break" else "Focusing", color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}
