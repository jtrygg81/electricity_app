package fi.spotforecast.app.domain

import fi.spotforecast.app.data.PriceKind
import fi.spotforecast.app.data.PricePoint
import java.time.Instant
import kotlin.math.ceil

/**
 * Reusable interface for a future EV-charging (or any shiftable load) module.  Not wired to any
 * vehicle or charger in version 1; the home screen uses it only for the "halvimmat jaksot" list.
 */
interface PriceProvider {
    /** Merged series: published prices where available, otherwise forecasts with intervals. */
    fun series(): List<PricePoint>
}

data class ChargingRequest(val energyKwh: Double, val powerKw: Double, val earliest: Instant, val deadline: Instant,
                           val riskAversion: Double = 0.0, val contiguous: Boolean = false)

data class ChargingPlan(val periods: List<PricePoint>, val expectedCostEur: Double, val costLoEur: Double,
                        val costHiEur: Double, val sharePublished: Double)

interface ChargingPlanner { fun plan(provider: PriceProvider, req: ChargingRequest): ChargingPlan? }

/** Minimises expected spot cost (+ riskAversion × interval upper excess).  Spot energy only, VAT 0. */
class GreedyChargingPlanner : ChargingPlanner {
    override fun plan(provider: PriceProvider, req: ChargingRequest): ChargingPlan? {
        val kwhPerQ = req.powerKw * 0.25
        val need = ceil(req.energyKwh / kwhPerQ).toInt()
        val cand = provider.series().filter { !it.start.isBefore(req.earliest) && it.start.isBefore(req.deadline) }
        if (cand.size < need || need <= 0) return null
        fun score(p: PricePoint) = p.eurMwh + req.riskAversion * ((p.hi ?: p.eurMwh) - p.eurMwh)
        val chosen = if (req.contiguous) {
            (0..cand.size - need).minByOrNull { i -> cand.subList(i, i + need).sumOf { score(it) } }!!
                .let { cand.subList(it, it + need) }
        } else cand.sortedBy { score(it) }.take(need).sortedBy { it.start }
        val kwh = DoubleArray(need) { kwhPerQ }.also { it[need - 1] = req.energyKwh - kwhPerQ * (need - 1) }
        fun cost(sel: (PricePoint) -> Double) = chosen.indices.sumOf { sel(chosen[it]) / 1000.0 * kwh[it] }
        return ChargingPlan(chosen, cost { it.eurMwh }, cost { it.lo ?: it.eurMwh }, cost { it.hi ?: it.eurMwh },
            chosen.count { it.kind == PriceKind.ACTUAL }.toDouble() / need)
    }
}
