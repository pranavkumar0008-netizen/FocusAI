package com.focusai.mobile

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import java.time.LocalTime

val Sun = Color(0xFFFFC24A)
val Ink = Color(0xFF1B1C33)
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

@Composable
fun Theme(content: @Composable () -> Unit) =
    MaterialTheme(colorScheme = if (isSystemInDarkTheme()) Dark else Light, content = content)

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

val Glass = Color(0x99080C20)

@Composable
fun glassButton() = ButtonDefaults.buttonColors(
    containerColor = Glass, contentColor = Color.White,
    disabledContainerColor = Glass, disabledContentColor = Color.White,
)

@Composable
fun Section(title: String, content: @Composable ColumnScope.() -> Unit) {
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
fun Landscape(content: @Composable ColumnScope.() -> Unit) {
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

private fun colorOf(verdict: Verdict) = when (verdict) {
    Verdict.GOOD -> Color(0xFF58D6A6)
    Verdict.MIXED -> Sun
    Verdict.BAD -> Color(0xFFFF7D9D)
    Verdict.NONE -> Color.White
}

/** The score as a number and as a ring, on a dark face so it reads over any sky. */
@Composable
fun ScoreRing(score: Int?, label: String) {
    val verdict = Verdict.of(score)
    val color = colorOf(verdict)
    Box(
        Modifier.size(200.dp).background(Color(0xF20B1024), CircleShape).clearAndSetSemantics {
            contentDescription = if (score == null) "$label: ${verdict.text}" else "$label: $score out of 100, ${verdict.text}"
        },
        contentAlignment = Alignment.Center,
    ) {
        Canvas(Modifier.fillMaxSize().padding(14.dp)) {
            val stroke = Stroke(14.dp.toPx(), cap = StrokeCap.Round)
            val edge = stroke.width / 2
            val area = Size(size.width - stroke.width, size.height - stroke.width)
            drawArc(Color(0x33FFFFFF), 0f, 360f, false, Offset(edge, edge), area, style = stroke)
            if (score != null && score > 0) {
                drawArc(color, -90f, 3.6f * score, false, Offset(edge, edge), area, style = stroke)
            }
        }
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            Text(label, style = MaterialTheme.typography.labelLarge, color = Color.White)
            if (score == null) {
                Text("No score yet", color = Color.White, fontWeight = FontWeight.SemiBold)
            } else {
                Text("$score", color = color, fontSize = 60.sp, lineHeight = 64.sp, fontWeight = FontWeight.Bold)
                Text("out of 100", style = MaterialTheme.typography.labelMedium, color = Color(0xCCFFFFFF))
            }
        }
    }
}

@Composable
fun colorOf(state: State) = when (state) {
    State.FOCUSED -> if (isSystemInDarkTheme()) Sun else Color(0xFFDB9200)
    State.NEUTRAL -> Color(0xFF8F9AC4)
    State.DISTRACTED -> if (isSystemInDarkTheme()) Color(0xFFFF6D90) else Color(0xFFD93F6B)
}

/** When the phone was used, from midnight to midnight. */
@Composable
fun DayStrip(stretches: List<Stretch>) {
    val colors = State.entries.associateWith { colorOf(it) }
    val track = MaterialTheme.colorScheme.surfaceVariant
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Canvas(
            Modifier.fillMaxWidth().height(32.dp).clip(RoundedCornerShape(8.dp)).semantics {
                contentDescription = "Used ${stretches.size} times today"
            },
        ) {
            drawRect(track)
            stretches.forEach {
                val width = ((it.end - it.start) * size.width).coerceAtLeast(2.dp.toPx())
                drawRect(colors.getValue(it.state), Offset(it.start * size.width, 0f), Size(width, size.height))
            }
        }
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            listOf("12 am", "6 am", "12 pm", "6 pm", "12 am").forEach {
                Text(it, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
    }
}
