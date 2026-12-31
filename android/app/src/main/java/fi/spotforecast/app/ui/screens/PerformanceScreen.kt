package fi.spotforecast.app.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import fi.spotforecast.app.data.LeadPerfDto
import fi.spotforecast.app.data.UiData
import fi.spotforecast.app.ui.Fmt

@Composable
fun PerformanceScreen(d: UiData) {
    val fc = d.forecast
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
        if (fc == null) { WarningCard("Ennustetta ei ole ladattu."); return@Column }
        SectionCard("Malli") {
            Text("Versio: ${fc.modelVersion}")
            Text("Menetelmä: ${fc.validation?.finalModel ?: fc.model ?: "–"}, ennustevälit: ${fc.validation?.intervalMethod ?: "–"}")
            Text("Ennuste annettu: ${Fmt.dayTime(java.time.Instant.parse(fc.issuedAtUtc))}")
            Text("Lähdedatan tila: ${if (fc.reliability == "normal") "normaali" else "heikentynyt"}")
            fc.reliabilityByHorizon.forEach {
                val coverage = it.coverage?.let { value -> ", kattavuus ${Fmt.num(value * 100, 0)} %" } ?: ""
                Text("D+${it.leadDay} ennusteen luotettavuus: ${it.status}$coverage (täysiä päiviä ${it.fullDays})")
            }
            if (fc.validation?.synthetic == true) Text("HUOM: validointitulokset on laskettu synteettisellä testidatalla, " +
                "eivät kuvaa todellista tarkkuutta.", color = MaterialTheme.colorScheme.error)
        }
        SectionCard("Viimeaikainen toteutunut tarkkuus") {
            val r = fc.performanceRecent
            if (r == null || r.byLead.isEmpty()) Text("Arkistoituja ennusteita ei vielä ole riittävästi vertailuun.")
            else PerfTable(r.byLead)
        }
        SectionCard("Historiallinen validointi (walk-forward)") {
            val p = fc.validation?.performance
            if (p.isNullOrEmpty()) Text("Validointituloksia ei ole saatavilla.") else PerfTable(p)
            fc.validation?.intervalCalibration?.let { calibration ->
                Text("Kalibroidun ennustevälin testijakso (tavoite ${Fmt.num(calibration.level * 100, 0)} %, alkaen ${calibration.holdoutStart}):")
                calibration.holdout.forEach {
                    val dates = if (it.startDate != null && it.endDate != null)
                        " (${it.startDate}–${it.endDate})" else ""
                    Text("D+${it.leadDay}: testijakson kattavuus ${Fmt.num(it.coverage * 100, 0)} %$dates, korjaus ${Fmt.num(it.correction / 10)} c/kWh (n=${it.n}, päiviä ${it.fullDays})")
                }
            }
        }
        SectionCard("Ennuste vs. toteutunut (päivän keskihinta, c/kWh ALV 0)") {
            val h = fc.performanceRecent?.history.orEmpty()
            if (h.isEmpty()) Text("Ei vielä vertailuhistoriaa.")
            h.takeLast(30).forEach {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                    Text(it.date); Text("ennuste ${Fmt.num(it.forecastMean / 10)}"); Text("toteutunut ${Fmt.num(it.actualMean / 10)}")
                }
            }
        }
    }
}

@Composable
private fun PerfTable(rows: List<LeadPerfDto>) {
    Text("c/kWh, ALV 0 %. MAE = keskim. absoluuttinen virhe, RMSE = neliöllinen keskivirhe, harha = ennuste − toteutunut.",
        style = MaterialTheme.typography.bodySmall)
    rows.forEach {
        Text("D+${it.leadDay}: MAE ${Fmt.num(it.mae / 10)}, RMSE ${Fmt.num(it.rmse / 10)}, harha ${Fmt.num(it.bias / 10)}" +
            (it.coverage?.let { c -> ", välin kattavuus ${Fmt.num(c * 100, 0)} %" } ?: "") + " (n=${it.n})")
    }
}
