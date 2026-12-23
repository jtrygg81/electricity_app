package fi.spotforecast.app.ui.screens

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import fi.spotforecast.app.data.AppSettings
import fi.spotforecast.app.data.PriceKind
import fi.spotforecast.app.data.PricePoint
import fi.spotforecast.app.data.UiData
import fi.spotforecast.app.domain.ConsumerPrice
import fi.spotforecast.app.domain.HELSINKI
import fi.spotforecast.app.ui.Fmt
import fi.spotforecast.app.ui.components.PriceChart
import java.time.LocalDate

@Composable
fun ChartScreen(d: UiData, s: AppSettings) {
    var historyDays by remember(s.historyDays) { mutableIntStateOf(s.historyDays) }
    var selected by remember { mutableStateOf<PricePoint?>(null) }
    val from = LocalDate.now(HELSINKI).minusDays(historyDays.toLong()).atStartOfDay(HELSINKI).toInstant()
    val to = LocalDate.now(HELSINKI).plusDays(s.horizonDays.toLong() + 1).atStartOfDay(HELSINKI).toInstant()
    val pts = d.series.filter { it.start >= from && it.start < to }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
        Row(Modifier.padding(8.dp)) {
            listOf(0, 1, 2, 7).forEach { n ->
                FilterChip(selected = historyDays == n, onClick = { historyDays = n },
                    label = { Text(if (n == 0) "Tänään →" else "$n pv historiaa") }, modifier = Modifier.padding(end = 4.dp))
            }
        }
        Legend()
        if (pts.isEmpty()) Text("Ei näytettäviä hintoja.", Modifier.padding(12.dp))
        else PriceChart(pts, s.price, onSelect = { selected = it }, height = 360.dp, selected = selected)
        Text("Nipistä zoomataksesi, vedä siirtääksesi, napauta varttia nähdäksesi tiedot.",
            Modifier.padding(horizontal = 12.dp), style = MaterialTheme.typography.bodySmall)
        selected?.let { p ->
            SectionCard("Valittu vartti ${Fmt.dayTime(p.start)}–${Fmt.time(p.end)}") {
                KindBadge(p.kind == PriceKind.FORECAST)
                Text("Pörssihinta: ${Fmt.price(p.eurMwh, s.price)} ${ConsumerPrice.unit(s.price)}")
                if (p.kind == PriceKind.FORECAST) {
                    Text("Ennusteväli: ${Fmt.price(p.lo ?: p.eurMwh, s.price)} – ${Fmt.price(p.hi ?: p.eurMwh, s.price)}")
                    Text("Luottamus: ${Fmt.confidence(p.confidence)} · markkinatilanne: ${Fmt.regime(p.regime)} · ennustepäivä D+${p.leadDay ?: "?"} julkaistusta")
                }
                if (s.price.showConsumerEstimate) Text("Arvioitu kuluttajahinta: ${Fmt.num(ConsumerPrice.consumerEstimate(p.eurMwh, s.price))} c/kWh")
            }
        }
    }
}
