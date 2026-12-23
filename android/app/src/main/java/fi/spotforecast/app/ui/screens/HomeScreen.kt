package fi.spotforecast.app.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import fi.spotforecast.app.data.AppSettings
import fi.spotforecast.app.data.PriceKind
import fi.spotforecast.app.data.UiData
import fi.spotforecast.app.domain.ConsumerPrice
import fi.spotforecast.app.domain.HELSINKI
import fi.spotforecast.app.domain.Merge
import fi.spotforecast.app.domain.Periods
import fi.spotforecast.app.domain.Window
import fi.spotforecast.app.domain.PriceSettings
import fi.spotforecast.app.ui.Fmt
import fi.spotforecast.app.ui.components.PriceChart
import fi.spotforecast.app.ui.theme.CheapColor
import fi.spotforecast.app.ui.theme.ExpensiveColor
import java.time.Instant
import java.time.LocalDate

@Composable
fun HomeScreen(d: UiData, s: AppSettings, onRefresh: () -> Unit) {
    val now = Instant.now()
    val ps = s.price
    val unit = ConsumerPrice.unit(ps)
    val horizonEnd = LocalDate.now(HELSINKI).plusDays(s.horizonDays.toLong() + 1).atStartOfDay(HELSINKI).toInstant()
    val upcoming = d.series.filter { it.end > now && it.start < horizonEnd }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
        d.warnings.forEach { WarningCard(it) }
        d.sources.filter { !it.ok }.forEach { WarningCard("${it.name}: ${it.message}") }

        SectionCard("Hinta nyt") {
            val cur = Merge.current(d.series, now)
            if (cur == null) Text("Nykyistä hintaa ei ole saatavilla.")
            else {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(Fmt.price(cur.eurMwh, ps), fontSize = 40.sp, fontWeight = FontWeight.Bold)
                    Column { Text(unit); KindBadge(cur.kind == PriceKind.FORECAST) }
                }
                Text("Vartti ${Fmt.time(cur.start)}–${Fmt.time(cur.end)} · pörssihinta", style = MaterialTheme.typography.bodySmall)
                if (ps.showConsumerEstimate) Text("Arvioitu kuluttajahinta (pörssi + marginaali + sähkövero" +
                    (if (ps.transferCPerKwh > 0) " + siirto" else "") + "): ${Fmt.num(ConsumerPrice.consumerEstimate(cur.eurMwh, ps))} c/kWh",
                    style = MaterialTheme.typography.bodySmall)
            }
        }

        SectionCard("Tulevat hinnat") {
            Legend()
            PriceChart(upcoming, ps, onSelect = {}, height = 220.dp, interactive = false)
            val published = upcoming.filter { it.kind == PriceKind.ACTUAL }
            val fc = upcoming.filter { it.kind == PriceKind.FORECAST }
            Text(if (published.isEmpty()) "Ei julkaistuja tulevia hintoja."
                 else "Julkaistut hinnat: ${published.size} varttia, ${Fmt.dayTime(published.last().end)} asti.",
                style = MaterialTheme.typography.bodySmall)
            if (fc.isNotEmpty()) Text("Ennuste: ${Fmt.dayTime(fc.first().start)} – ${Fmt.dayTime(fc.last().end)}, " +
                "${((d.forecast?.intervalLevel ?: 0.9) * 100).toInt()} % ennusteväli.", style = MaterialTheme.typography.bodySmall)
        }

        SectionCard("Päivien keskihinnat") {
            val today = LocalDate.now(HELSINKI)
            Periods.dailyAverages(d.series.filter { it.start.atZone(HELSINKI).toLocalDate() >= today && it.start < horizonEnd })
                .forEach { a ->
                    Row(Modifier.fillMaxWidth().padding(vertical = 2.dp), horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically) {
                        Text(Fmt.day(a.date.atStartOfDay(HELSINKI).toInstant()))
                        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                            Text("${Fmt.price(a.mean, ps)} ${if (ps.showCentsPerKwh) "c/kWh" else "€/MWh"}" + if (!a.complete) " (osittainen)" else "")
                            KindBadge(a.shareForecast > 0.5)
                        }
                    }
                }
        }

        val cheap = Periods.bestWindows(upcoming, now, 4, 3, cheapest = true)
        val exp = Periods.bestWindows(upcoming, now, 4, 3, cheapest = false)
        SectionCard("Halvimmat tunnin jaksot") { WindowList(cheap, ps, true) }
        SectionCard("Kalleimmat tunnin jaksot") { WindowList(exp, ps, false) }

        SectionCard("Ennusteen epävarmuus") {
            val fcs = upcoming.filter { it.kind == PriceKind.FORECAST }
            if (fcs.isEmpty()) Text("Ei ennustejaksoja – kaikki näytettävät hinnat ovat julkaistuja.")
            else fcs.groupBy { it.leadDay }.toSortedMap(compareBy<Int?> { it ?: 0 }).forEach { (lead, g) ->
                val w = g.map { (it.hi ?: it.eurMwh) - (it.lo ?: it.eurMwh) }.average()
                val conf = g.groupingBy { it.confidence }.eachCount().maxByOrNull { it.value }?.key
                val reg = g.map { it.regime }.let { r -> if ("exceptional" in r) "exceptional" else if ("elevated" in r) "elevated" else "normal" }
                Text("${Fmt.day(g.first().start)}: luottamus ${Fmt.confidence(conf)}, keskim. välin leveys " +
                    "${Fmt.num(if (ps.showCentsPerKwh) w / 10 else w, 1)} ${if (ps.showCentsPerKwh) "c/kWh" else "€/MWh"} (ALV 0), tilanne: ${Fmt.regime(reg)}")
            }
        }

        SectionCard("Tiedot päivitetty") {
            Text("Hinnat: ${Fmt.ago(d.lastActualUpdate)}")
            Text("Ennuste: ${Fmt.ago(d.lastForecastUpdate)}" + (d.forecast?.let { " (annettu ${Fmt.dayTime(Instant.parse(it.issuedAtUtc))})" } ?: ""))
            OutlinedButton(onClick = onRefresh, enabled = !d.refreshing) { Text(if (d.refreshing) "Päivitetään…" else "Päivitä nyt") }
        }
    }
}

@Composable
private fun WindowList(ws: List<Window>, ps: PriceSettings, cheap: Boolean) {
    if (ws.isEmpty()) { Text("Ei riittävästi tietoa."); return }
    ws.forEach { w ->
        Row(Modifier.fillMaxWidth().padding(vertical = 2.dp), horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically) {
            Text("${Fmt.dayTime(w.start)}–${Fmt.time(w.end)}")
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(Fmt.price(w.mean, ps), color = if (cheap) CheapColor else ExpensiveColor, fontWeight = FontWeight.Bold)
                KindBadge(w.anyForecast)
            }
        }
    }
}
