package fi.spotforecast.app.domain

import fi.spotforecast.app.data.Api
import fi.spotforecast.app.data.PriceKind
import fi.spotforecast.app.data.PricePoint
import fi.spotforecast.app.data.removeVat
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.Instant
import java.time.LocalDate

class DomainTest {
    private fun p(s: String, minutes: Long, v: Double, k: PriceKind, lo: Double? = null, hi: Double? = null) =
        Instant.parse(s).let { PricePoint(it, it.plusSeconds(minutes * 60), v, k, lo, hi) }

    @Test fun actualReplacesForecast() {
        val fc = listOf(p("2026-01-01T00:00:00Z", 15, 50.0, PriceKind.FORECAST, 40.0, 60.0),
                        p("2026-01-01T00:15:00Z", 15, 51.0, PriceKind.FORECAST, 41.0, 61.0))
        val act = listOf(p("2026-01-01T00:00:00Z", 15, 10.0, PriceKind.ACTUAL))
        val m = Merge.merge(act, fc)
        assertEquals(2, m.size)
        assertEquals(PriceKind.ACTUAL, m[0].kind); assertEquals(10.0, m[0].eurMwh, 1e-9); assertNull(m[0].hi)
        assertEquals(PriceKind.FORECAST, m[1].kind)
    }

    @Test fun hourlyExpandsToQuarters() {
        val m = Merge.merge(listOf(p("2025-09-01T00:00:00Z", 60, -3.0, PriceKind.ACTUAL)), emptyList())
        assertEquals(4, m.size); assertTrue(m.all { it.eurMwh == -3.0 })   // negative price preserved
    }

    @Test fun dstDays() {
        assertEquals(92, Periods.expectedQuarterHours(LocalDate.of(2026, 3, 29)))
        assertEquals(100, Periods.expectedQuarterHours(LocalDate.of(2026, 10, 25)))
        assertEquals(96, Periods.expectedQuarterHours(LocalDate.of(2026, 6, 1)))
    }

    @Test fun vatAndConsumer() {
        val s = PriceSettings(includeVat = true, marginCPerKwh = 0.5, electricityTaxCPerKwh = 2.325)
        assertEquals(12.55, ConsumerPrice.spot(100.0, s), 1e-9)
        assertEquals(-1.0, ConsumerPrice.spot(-10.0, s), 1e-9)          // no VAT on negative
        assertEquals(12.55 + (0.5 + 2.325) * 1.255, ConsumerPrice.consumerEstimate(100.0, s), 1e-9)
        assertEquals(100.0, removeVat(12.55, Instant.parse("2026-01-01T00:00:00Z")), 1e-9)
    }

    @Test fun cheapestWindowAvoidsGaps() {
        val base = Instant.parse("2026-01-01T00:00:00Z")
        val pts = (0 until 12).filter { it != 5 }.map {
            val s = base.plusSeconds(it * 900L); PricePoint(s, s.plusSeconds(900), if (it in 4..7) 1.0 else 50.0, PriceKind.ACTUAL)
        }
        val w = Periods.bestWindows(pts, base, 4, 1)
        assertEquals(1, w.size)
        assertTrue(w[0].mean > 1.0)   // the cheap block contains a gap → not chosen as a contiguous window
    }

    @Test fun chargingPlanner() {
        val base = Instant.parse("2026-01-01T00:00:00Z")
        val prices = listOf(50.0, 40.0, 10.0, 5.0, 60.0, 70.0, 3.0, 80.0)
        val pts = prices.mapIndexed { i, v -> val s = base.plusSeconds(i * 900L); PricePoint(s, s.plusSeconds(900), v, PriceKind.FORECAST, v - 5, v + 5) }
        val plan = GreedyChargingPlanner().plan(object : PriceProvider { override fun series() = pts },
            ChargingRequest(5.5, 11.0, base, base.plusSeconds(8 * 900L)))!!
        assertEquals(2, plan.periods.size)
        assertEquals((3.0 + 5.0) / 1000 * 2.75, plan.expectedCostEur, 1e-9)
    }

    @Test fun parsesForecastJson() {
        val body = """{"schema_version":1,"model_version":"spotforecast-2.0.0","issued_at_utc":"2026-12-16T13:30:00Z",
            "last_published_day":"2026-12-17","points":[{"start":"2026-12-17T22:00:00Z","end":"2026-12-17T22:15:00Z",
            "p50":40.0,"lo":20.0,"hi":70.0,"lead_day":1,"regime":"normal","confidence":"high","unknown":1}],"extra":{}}"""
        val doc = Api().parseForecast(body)
        assertEquals(1, doc.points.size); assertEquals("high", doc.points[0].confidence)
    }
}
