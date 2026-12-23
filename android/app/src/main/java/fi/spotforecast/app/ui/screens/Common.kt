package fi.spotforecast.app.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import fi.spotforecast.app.ui.theme.ActualColor
import fi.spotforecast.app.ui.theme.ForecastColor

@Composable
fun SectionCard(title: String, content: @Composable () -> Unit) {
    Card(Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 6.dp)) {
        Column(Modifier.padding(12.dp)) {
            Text(title, style = MaterialTheme.typography.titleMedium)
            Spacer(Modifier.padding(2.dp))
            content()
        }
    }
}

@Composable
fun WarningCard(text: String) {
    Card(Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 4.dp),
        colors = CardDefaults.cardColors(containerColor = Color(0xFFFFF3E0))) {
        Text("⚠ $text", Modifier.padding(10.dp), color = Color(0xFF6D4C41))
    }
}

@Composable
fun Legend() {
    Row(Modifier.padding(horizontal = 12.dp), verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        Box(Modifier.size(10.dp).background(ActualColor, CircleShape)); Text("Julkaistu hinta", style = MaterialTheme.typography.bodySmall)
        Spacer(Modifier.width(8.dp))
        Box(Modifier.size(10.dp).background(ForecastColor, CircleShape)); Text("Ennuste (+ ennusteväli)", style = MaterialTheme.typography.bodySmall)
    }
}

@Composable
fun KindBadge(isForecast: Boolean) {
    Text(if (isForecast) "ENNUSTE" else "JULKAISTU", color = Color.White,
        modifier = Modifier.background(if (isForecast) ForecastColor else ActualColor, MaterialTheme.shapes.small)
            .padding(horizontal = 6.dp, vertical = 2.dp), style = MaterialTheme.typography.labelSmall)
}
