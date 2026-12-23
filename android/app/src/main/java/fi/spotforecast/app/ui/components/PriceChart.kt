package fi.spotforecast.app.ui.components

import android.graphics.Paint
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectTransformGestures
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableDoubleStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.nativeCanvas
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import fi.spotforecast.app.data.PriceKind
import fi.spotforecast.app.data.PricePoint
import fi.spotforecast.app.domain.ConsumerPrice
import fi.spotforecast.app.domain.PriceSettings
import fi.spotforecast.app.ui.Fmt
import fi.spotforecast.app.ui.theme.ActualColor
import fi.spotforecast.app.ui.theme.BandColor
import fi.spotforecast.app.ui.theme.ForecastColor
import java.time.Instant
import kotlin.math.max
import kotlin.math.min

/**
 * Step chart of 15-minute prices: published prices (blue, solid), forecasts (orange, dashed) with
 * the calibrated prediction interval (shaded).  Pinch to zoom, drag to pan, tap to select a period.
 */
@Composable
fun PriceChart(points: List<PricePoint>, settings: PriceSettings, onSelect: (PricePoint?) -> Unit,
               height: Dp = 280.dp, interactive: Boolean = true, selected: PricePoint? = null) {
    if (points.isEmpty()) return
    val tMin = points.first().start.epochSecond.toDouble()
    val tMax = points.last().end.epochSecond.toDouble()
    var x0 by remember(tMin, tMax) { mutableDoubleStateOf(tMin) }
    var x1 by remember(tMin, tMax) { mutableDoubleStateOf(tMax) }
    val textPaint = remember { Paint().apply { textSize = 28f; isAntiAlias = true; color = Color.Gray.toArgb() } }
    fun v(p: Double) = ConsumerPrice.spot(p, settings)

    var mod = Modifier.fillMaxWidth().height(height)
    if (interactive) {
        mod = mod.pointerInput(tMin, tMax) {
            detectTransformGestures { centroid, pan, zoom, _ ->
                val w = size.width.toDouble()
                val span = x1 - x0
                val cx = x0 + span * (centroid.x / w)
                val nSpan = (span / zoom).coerceIn(4 * 900.0, tMax - tMin)
                var n0 = cx - (cx - x0) * nSpan / span - pan.x / w * nSpan
                n0 = n0.coerceIn(tMin, tMax - nSpan)
                x0 = n0; x1 = n0 + nSpan
            }
        }.pointerInput(points) {
            detectTapGestures { off ->
                val t = x0 + (x1 - x0) * off.x / size.width
                onSelect(points.firstOrNull { it.start.epochSecond <= t && t < it.end.epochSecond })
            }
        }
    }
    Canvas(mod) {
        val left = 70f; val bottom = size.height - 40f; val top = 10f; val right = size.width - 10f
        val vis = points.filter { it.end.epochSecond > x0 && it.start.epochSecond < x1 }
        if (vis.isEmpty()) return@Canvas
        var yMin = vis.minOf { min(v(it.eurMwh), v(it.lo ?: it.eurMwh)) }
        var yMax = vis.maxOf { max(v(it.eurMwh), v(it.hi ?: it.eurMwh)) }
        if (yMax - yMin < 1e-6) { yMax += 1; yMin -= 1 }
        val pad = (yMax - yMin) * 0.08; yMin -= pad; yMax += pad
        fun X(t: Double) = (left + (t - x0) / (x1 - x0) * (right - left)).toFloat()
        fun Y(p: Double) = (bottom - (p - yMin) / (yMax - yMin) * (bottom - top)).toFloat()
        // grid + y labels
        for (i in 0..4) {
            val p = yMin + (yMax - yMin) * i / 4
            drawLine(Color.LightGray, Offset(left, Y(p)), Offset(right, Y(p)), 1f)
            drawContext.canvas.nativeCanvas.drawText(Fmt.num(p, 1), 4f, Y(p) + 10f, textPaint)
        }
        if (yMin < 0 && yMax > 0) drawLine(Color.DarkGray, Offset(left, Y(0.0)), Offset(right, Y(0.0)), 2f)
        // x labels (local time)
        val steps = 4
        for (i in 0..steps) {
            val t = x0 + (x1 - x0) * i / steps
            val label = if (x1 - x0 > 86400 * 1.5) Fmt.dayTime(Instant.ofEpochSecond(t.toLong())) else Fmt.time(Instant.ofEpochSecond(t.toLong()))
            drawContext.canvas.nativeCanvas.drawText(label, X(t) - 40f, size.height - 6f, textPaint)
        }
        // interval band
        val fc = vis.filter { it.kind == PriceKind.FORECAST && it.lo != null && it.hi != null }
        if (fc.isNotEmpty()) {
            val band = Path()
            fc.forEachIndexed { i, p ->
                val xs = X(p.start.epochSecond.toDouble()); val xe = X(p.end.epochSecond.toDouble())
                if (i == 0) band.moveTo(xs, Y(v(p.hi!!))) else band.lineTo(xs, Y(v(p.hi!!)))
                band.lineTo(xe, Y(v(p.hi)))
            }
            fc.asReversed().forEach { p ->
                band.lineTo(X(p.end.epochSecond.toDouble()), Y(v(p.lo!!)))
                band.lineTo(X(p.start.epochSecond.toDouble()), Y(v(p.lo)))
            }
            band.close()
            drawPath(band, BandColor)
        }
        // step lines
        fun stepPath(kind: PriceKind): Path {
            val path = Path(); var started = false; var lastEnd = -1L
            vis.filter { it.kind == kind }.forEach { p ->
                val xs = X(p.start.epochSecond.toDouble()); val y = Y(v(p.eurMwh))
                if (!started || p.start.epochSecond != lastEnd) path.moveTo(xs, y) else path.lineTo(xs, y)
                path.lineTo(X(p.end.epochSecond.toDouble()), y)
                started = true; lastEnd = p.end.epochSecond
            }
            return path
        }
        drawPath(stepPath(PriceKind.ACTUAL), ActualColor, style = Stroke(width = 4f))
        drawPath(stepPath(PriceKind.FORECAST), ForecastColor,
            style = Stroke(width = 4f, pathEffect = PathEffect.dashPathEffect(floatArrayOf(14f, 8f))))
        // now marker
        val now = Instant.now().epochSecond.toDouble()
        if (now in x0..x1) drawLine(Color.Red, Offset(X(now), top), Offset(X(now), bottom), 2f)
        selected?.let {
            val xs = X(it.start.epochSecond.toDouble()); val xe = X(it.end.epochSecond.toDouble())
            drawRect(Color(0x33000000), Offset(xs, top), androidx.compose.ui.geometry.Size(max(xe - xs, 3f), bottom - top))
        }
    }
}
