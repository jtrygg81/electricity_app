package fi.spotforecast.app.domain

import fi.spotforecast.app.data.PriceKind
import fi.spotforecast.app.data.PricePoint
import java.time.Duration
import java.time.Instant

object Merge {
    private val Q = Duration.ofMinutes(15)

    /** Expands hourly (or coarser) actual points to 15-minute points (step function). */
    fun toQuarterHours(points: List<PricePoint>): List<PricePoint> = points.flatMap { p ->
        val len = Duration.between(p.start, p.end)
        if (len <= Q) listOf(p) else {
            val n = (len.toMinutes() / 15).toInt()
            (0 until n).map { i ->
                val s = p.start.plus(Q.multipliedBy(i.toLong()))
                p.copy(start = s, end = s.plus(Q))
            }
        }
    }

    /**
     * Published prices always win: a forecast is shown only for periods without a published price.
     * Duplicates are resolved by keeping the LAST occurrence (most recent publication).
     * Gaps are left as gaps – no value is invented.
     */
    fun merge(actuals: List<PricePoint>, forecasts: List<PricePoint>): List<PricePoint> {
        val byStart = LinkedHashMap<Instant, PricePoint>()
        toQuarterHours(forecasts).forEach { byStart[it.start] = it.copy(kind = PriceKind.FORECAST) }
        toQuarterHours(actuals).forEach { byStart[it.start] = it.copy(kind = PriceKind.ACTUAL, lo = null, hi = null) }
        return byStart.values.sortedBy { it.start }
    }

    fun current(points: List<PricePoint>, now: Instant): PricePoint? =
        points.firstOrNull { !now.isBefore(it.start) && now.isBefore(it.end) }
}
