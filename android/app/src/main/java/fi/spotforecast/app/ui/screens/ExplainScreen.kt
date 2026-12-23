package fi.spotforecast.app.ui.screens

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import fi.spotforecast.app.data.AppSettings
import fi.spotforecast.app.data.UiData
import fi.spotforecast.app.ui.Fmt
import fi.spotforecast.app.ui.theme.CheapColor
import fi.spotforecast.app.ui.theme.ExpensiveColor

@Composable
fun ExplainScreen(d: UiData, s: AppSettings) {
    val fc = d.forecast
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState())) {
        Text("Selitykset näyttävät, kuinka paljon mallin ennuste muuttuu, kun kyseinen tekijä korvataan " +
            "tavanomaisella arvollaan. Vain historiallisessa validoinnissa ennustetarkkuutta merkitsevästi " +
            "parantaneet tekijät näytetään. Kyse on mallin herkkyydestä, ei todistetusta syy-yhteydestä.",
            Modifier.padding(12.dp), style = MaterialTheme.typography.bodySmall)
        if (fc == null) { Text("Ennustetta ei ole ladattu.", Modifier.padding(12.dp)); return@Column }
        fc.explanations.forEach { e ->
            SectionCard("Ennuste ${e.date} (D+${e.leadDay} viimeisimmästä julkaistusta päivästä)") {
                if (!e.validated || e.factors.isEmpty()) Text("Validoituja selityksiä ei ole saatavilla tälle ennusteelle.")
                e.factors.forEach { f ->
                    val c = f.effectEurMwh / 10.0
                    Text("${f.labelFi}: ${if (c >= 0) "+" else ""}${Fmt.num(c)} c/kWh (ALV 0)",
                        color = if (c >= 0) ExpensiveColor else CheapColor)
                    if (f.detailFi.isNotBlank()) Text(f.detailFi, style = MaterialTheme.typography.bodySmall)
                }
            }
        }
        if (fc.reliabilityNotes.isNotEmpty()) SectionCard("Puuttuvat tai heikentyneet lähtötiedot") {
            fc.reliabilityNotes.forEach { Text("• $it", style = MaterialTheme.typography.bodySmall) }
        }
    }
}
