package fi.spotforecast.app.ui.screens

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Slider
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import fi.spotforecast.app.data.AppSettings
import fi.spotforecast.app.data.UiData

@Composable
fun SettingsScreen(current: AppSettings, d: UiData, diagnostics: () -> List<String>, onSave: (AppSettings) -> Unit) {
    var s by remember(current) { mutableStateOf(current) }
    var margin by remember(current) { mutableStateOf(current.price.marginCPerKwh.toString()) }
    var tax by remember(current) { mutableStateOf(current.price.electricityTaxCPerKwh.toString()) }
    var transfer by remember(current) { mutableStateOf(current.price.transferCPerKwh.toString()) }
    var showDiag by remember { mutableStateOf(false) }
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(12.dp)) {
        OutlinedTextField(s.forecastUrl, { s = s.copy(forecastUrl = it) }, Modifier.fillMaxWidth(),
            label = { Text("Ennustesyötteen osoite (https://…/forecast.json)") }, singleLine = true)
        Text("Ennusteen pituus: ${s.horizonDays} pv")
        Slider(s.horizonDays.toFloat(), { s = s.copy(horizonDays = it.toInt()) }, valueRange = 1f..3f, steps = 1)
        Text("Historiaa kaaviossa: ${s.historyDays} pv")
        Slider(s.historyDays.toFloat(), { s = s.copy(historyDays = it.toInt()) }, valueRange = 0f..7f, steps = 6)
        Toggle("Automaattinen päivitys (kerran tunnissa)", s.autoUpdate) { s = s.copy(autoUpdate = it) }
        Toggle("Näytä c/kWh (pois: €/MWh)", s.price.showCentsPerKwh) { s = s.copy(price = s.price.copy(showCentsPerKwh = it)) }
        Toggle("Sisällytä ALV 25,5 %", s.price.includeVat) { s = s.copy(price = s.price.copy(includeVat = it)) }
        Toggle("Näytä arvioitu kuluttajahinta erikseen", s.price.showConsumerEstimate) { s = s.copy(price = s.price.copy(showConsumerEstimate = it)) }
        Text("Kuluttajahinta-arvion osat (c/kWh, ALV 0). Pörssihinta näytetään aina erikseen.", style = MaterialTheme.typography.bodySmall)
        Num("Myyjän marginaali", margin) { margin = it }
        Num("Sähkövero (veroluokka I, sis. huoltovarmuusmaksu)", tax) { tax = it }
        Num("Siirron energiamaksu (valinnainen)", transfer) { transfer = it }
        Button(onClick = {
            onSave(s.copy(price = s.price.copy(
                marginCPerKwh = margin.replace(',', '.').toDoubleOrNull() ?: 0.0,
                electricityTaxCPerKwh = tax.replace(',', '.').toDoubleOrNull() ?: 2.325,
                transferCPerKwh = transfer.replace(',', '.').toDoubleOrNull() ?: 0.0)))
        }, Modifier.padding(vertical = 8.dp)) { Text("Tallenna") }

        Text("Tietolähteet", style = MaterialTheme.typography.titleMedium)
        d.sources.forEach { Text("${if (it.ok) "✓" else "✗"} ${it.name}${if (it.message.isNotBlank()) ": ${it.message}" else ""}") }
        Text("Lähteet: Elering (Nord Pool / SDAC day-ahead -hinnat), porssisahko.net, oma ennustesyöte. " +
            "Ennustemallin lähtötiedot: Fingrid avoin data (CC BY 4.0), Open-Meteo (CC BY 4.0), ENTSO-E, NVE.",
            style = MaterialTheme.typography.bodySmall)
        Button(onClick = { showDiag = !showDiag }) { Text(if (showDiag) "Piilota diagnostiikka" else "Näytä diagnostiikkaloki") }
        if (showDiag) diagnostics().forEach { Text(it, style = MaterialTheme.typography.bodySmall) }
    }
}

@Composable
private fun Toggle(label: String, value: Boolean, onChange: (Boolean) -> Unit) {
    Row(Modifier.fillMaxWidth().padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(label, Modifier.weight(1f)); Switch(value, onChange)
    }
}

@Composable
private fun Num(label: String, value: String, onChange: (String) -> Unit) {
    OutlinedTextField(value, onChange, Modifier.fillMaxWidth(), label = { Text(label) }, singleLine = true,
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal))
}
