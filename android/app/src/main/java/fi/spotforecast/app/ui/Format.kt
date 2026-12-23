package fi.spotforecast.app.ui

import fi.spotforecast.app.domain.ConsumerPrice
import fi.spotforecast.app.domain.HELSINKI
import fi.spotforecast.app.domain.PriceSettings
import java.time.Instant
import java.time.format.DateTimeFormatter
import java.util.Locale

object Fmt {
    private val fi = Locale.forLanguageTag("fi-FI")
    private val time = DateTimeFormatter.ofPattern("HH:mm").withZone(HELSINKI)
    private val dayTime = DateTimeFormatter.ofPattern("EEE d.M. HH:mm", fi).withZone(HELSINKI)
    private val day = DateTimeFormatter.ofPattern("EEEE d.M.", fi).withZone(HELSINKI)
    fun time(t: Instant): String = time.format(t)
    fun dayTime(t: Instant): String = dayTime.format(t)
    fun day(t: Instant): String = day.format(t)
    fun price(eurMwh: Double, s: PriceSettings): String = String.format(fi, if (s.showCentsPerKwh) "%.2f" else "%.1f", ConsumerPrice.spot(eurMwh, s))
    fun num(v: Double, d: Int = 2): String = String.format(fi, "%.${d}f", v)
    fun ago(t: Instant?): String {
        if (t == null) return "ei koskaan"
        val m = (Instant.now().epochSecond - t.epochSecond) / 60
        return when { m < 1 -> "juuri nyt"; m < 60 -> "$m min sitten"; m < 1440 -> "${m / 60} h sitten"; else -> "${m / 1440} pv sitten" }
    }
    fun confidence(c: String?): String = when (c) { "high" -> "hyvä"; "medium" -> "kohtalainen"; "low" -> "heikko"; else -> "–" }
    fun regime(r: String?): String = when (r) { "elevated" -> "kohonnut epävarmuus"; "exceptional" -> "poikkeuksellinen markkinatilanne"; else -> "normaali" }
}
