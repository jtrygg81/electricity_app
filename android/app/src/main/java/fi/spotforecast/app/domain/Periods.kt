package fi.spotforecast.app.domain

import fi.spotforecast.app.data.PriceKind
import fi.spotforecast.app.data.PricePoint
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId

val HELSINKI: ZoneId = ZoneId.of("Europe/Helsinki")

data class DailyAverage(val date: LocalDate, val mean: Double, val nPeriods: Int, val shareForecast: Double, val complete: Boolean)
data class Window(val start: Instant, val end: Instant, val mean: Double, val anyForecast: Boolean, val meanHi: Double?)

object Periods {
    /** Daily averages by Helsinki calendar day (23/24/25-hour days handled by counting periods). */
    fun dailyAverages(points: List<PricePoint>): List<DailyAverage> =
        points.groupBy { it.start.atZone(HELSINKI).toLocalDate() }.map { (d, ps) ->
            val expected = expectedQuarterHours(d)
            DailyAverage(d, ps.map { it.eurMwh }.average(), ps.size,
                ps.count { it.kind == PriceKind.FORECAST }.toDouble() / ps.size, ps.size >= expected)
        }.sortedBy { it.date }

    fun expectedQuarterHours(d: LocalDate): Int {
        val s = d.atStartOfDay(HELSINKI).toInstant()
        val e = d.plusDays(1).atStartOfDay(HELSINKI).toInstant()
        return ((e.epochSecond - s.epochSecond) / 900).toInt()
    }

    /** Cheapest (or most expensive) contiguous windows of [quarters] periods after [from], non-overlapping. */
    fun bestWindows(points: List<PricePoint>, from: Instant, quarters: Int, count: Int, cheapest: Boolean = true): List<Window> {
        val ps = points.filter { !it.end.isBefore(from) && it.start >= from.minusSeconds(899) }.sortedBy { it.start }
        if (ps.size < quarters) return emptyList()
        val cands = (0..ps.size - quarters).mapNotNull { i ->
            val w = ps.subList(i, i + quarters)
            // require contiguity (no gaps)
            val contiguous = w.zipWithNext().all { (a, b) -> a.end == b.start }
            if (!contiguous) null else Window(w.first().start, w.last().end, w.map { it.eurMwh }.average(),
                w.any { it.kind == PriceKind.FORECAST }, if (w.any { it.hi != null }) w.map { it.hi ?: it.eurMwh }.average() else null)
        }
        val sorted = if (cheapest) cands.sortedBy { it.mean } else cands.sortedByDescending { it.mean }
        val chosen = mutableListOf<Window>()
        for (c in sorted) {
            if (chosen.none { it.start < c.end && c.start < it.end }) chosen += c
            if (chosen.size == count) break
        }
        return chosen.sortedBy { it.start }
    }
}
