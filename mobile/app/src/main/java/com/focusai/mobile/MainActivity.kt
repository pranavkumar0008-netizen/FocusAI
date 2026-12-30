package com.focusai.mobile

import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import com.google.mlkit.vision.barcode.common.Barcode
import com.google.mlkit.vision.codescanner.GmsBarcodeScannerOptions
import com.google.mlkit.vision.codescanner.GmsBarcodeScanning
import java.io.IOException
import java.time.LocalDate
import java.time.ZoneId
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONException
import org.json.JSONObject

private const val UNEXPECTED = "Your PC sent an unexpected reply. Update FocusAI on both devices."

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            Theme {
                Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) { FocusScreen() }
            }
        }
    }
}

private fun LocalDate.midnight() = atStartOfDay(ZoneId.systemDefault()).toInstant().toEpochMilli()

@Composable
private fun FocusScreen() {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val store = remember { PcStore(context) }
    val usage = remember { PhoneUsage(context) }
    val categories = remember { CategoryStore(context) }
    var sessions by remember { mutableStateOf<List<UsageSession>>(emptyList()) }
    var earlier by remember { mutableStateOf<Pair<LocalDate, List<UsageSession>>?>(null) }
    var paired by remember { mutableStateOf(store.load()) }
    var shown by remember { mutableStateOf(Shown(allowed = usage.hasPermission(), pcName = paired?.name)) }

    /** Work the days out again, for new usage or changed categories. */
    fun judge() {
        val chosen = categories.chosen()
        val info = { name: String ->
            usage.about(name).let { it.copy(state = chosen[name.lowercase()] ?: it.state) }
        }
        val (today, before) = earlier ?: return
        val week = (6L downTo 1L).map { today.minusDays(it) }.map { date ->
            val (from, to) = date.midnight() to date.plusDays(1).midnight()
            WeekDay(date, phoneDay(before.filter { it.startMs in from until to }, from, info))
        }
        val day = phoneDay(sessions, today.midnight(), info)
        shown = shown.copy(phone = day, week = week + WeekDay(today, day))
    }

    fun forget(message: String?) {
        store.clear()
        SyncWorker.cancel(context)
        paired = null
        shown = shown.copy(message = message, pcName = null, pc = null, running = null)
    }

    suspend fun refresh() {
        val allowed = usage.hasPermission()
        if (allowed) {
            withContext(Dispatchers.IO) {
                val today = LocalDate.now()
                sessions = usage.sessions(today.midnight(), System.currentTimeMillis())
                // Earlier days don't change, so read them once.
                if (earlier?.first != today) {
                    earlier = today to usage.sessions(today.minusDays(6).midnight(), today.midnight())
                }
            }
        }
        shown = shown.copy(allowed = allowed)
        judge()
        if (paired == null) return
        try {
            val latest = readState(syncWithPc(context))
            judge()
            shown = shown.copy(message = null, pc = latest, running = latest.session?.let { RunningSession(it) })
        } catch (error: PcException) {
            if (error.status == 401) {
                forget("Your PC disconnected this phone. Scan a new code to connect again.")
            } else {
                shown = shown.copy(message = error.message)
            }
        } catch (error: IOException) {
            shown = shown.copy(message = error.message)
        }
    }

    fun run(action: suspend () -> Unit) {
        if (shown.busy) return
        shown = shown.copy(busy = true)
        scope.launch {
            try {
                action()
            } catch (error: IOException) {
                shown = shown.copy(message = error.message)
            } catch (_: JSONException) {
                shown = shown.copy(message = UNEXPECTED)
            } finally {
                shown = shown.copy(busy = false)
            }
        }
    }

    val actions = remember {
        object : Actions {
            override fun allowUsage() = context.startActivity(Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS))

            override fun appInfo() = context.startActivity(
                Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", context.packageName, null)),
            )

            override fun choose(packageName: String, state: State) {
                categories.choose(packageName, state)
                judge()
                if (paired != null) run { refresh() }
            }

            override fun connect() {
                val options = GmsBarcodeScannerOptions.Builder().setBarcodeFormats(Barcode.FORMAT_QR_CODE).build()
                GmsBarcodeScanning.getClient(context, options).startScan()
                    .addOnSuccessListener { barcode ->
                        val code = parsePairingCode(barcode.rawValue.orEmpty())
                        if (code == null) {
                            shown = shown.copy(message = "That isn't a FocusAI code. Open Phone in FocusAI on your PC.")
                            return@addOnSuccessListener
                        }
                        run {
                            val reply = withContext(Dispatchers.IO) {
                                PcClient(code.hosts, code.port, code.certificateSha256).post(
                                    "/sync/pair", JSONObject().put("code", code.code).put("name", Build.MODEL),
                                )
                            }
                            val pc = PairedPc(
                                code.computerName, code.hosts, code.port, code.certificateSha256,
                                reply.getString("token"),
                            )
                            store.save(pc)
                            categories.sendAll()
                            paired = pc
                            shown = shown.copy(pcName = pc.name)
                            SyncWorker.schedule(context)
                            refresh()
                        }
                    }
                    .addOnFailureListener {
                        shown = shown.copy(message = "The scanner could not open. Check Google Play services and try again.")
                    }
            }

            override fun start(minutes: Int, mode: Mode) =
                send("/sync/session/start", JSONObject().put("duration_minutes", minutes).put("mode", mode.key))

            override fun end() = send("/sync/session/end")

            private fun send(path: String, body: JSONObject = JSONObject()) = run {
                val pc = paired ?: return@run
                withContext(Dispatchers.IO) { PcClient(pc).post(path, body) }
                refresh()
            }

            override fun disconnect() = run {
                val pc = paired ?: return@run
                val removed = withContext(Dispatchers.IO) {
                    try {
                        PcClient(pc).post("/sync/unpair")
                        true
                    } catch (_: IOException) {
                        false
                    }
                }
                forget(if (removed) null else "Disconnected here, but the PC couldn't be reached. Remove this phone in FocusAI on your PC too.")
            }
        }
    }

    val owner = LocalLifecycleOwner.current
    LaunchedEffect(owner, paired?.token) {
        owner.lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED) {
            while (true) {
                try {
                    refresh()
                } catch (_: JSONException) {
                    shown = shown.copy(message = UNEXPECTED)
                }
                delay(10_000)
            }
        }
    }
    Home(shown, actions)
}
