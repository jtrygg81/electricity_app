package fi.spotforecast.app.ui.theme

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color

/** Fixed semantic colours: published prices are always blue, forecasts always orange. */
val ActualColor = Color(0xFF1565C0)
val ForecastColor = Color(0xFFEF6C00)
val BandColor = Color(0x40EF6C00)
val CheapColor = Color(0xFF2E7D32)
val ExpensiveColor = Color(0xFFC62828)

@Composable
fun SpotTheme(content: @Composable () -> Unit) {
    val scheme = if (isSystemInDarkTheme()) darkColorScheme(primary = Color(0xFF90CAF9)) else lightColorScheme(primary = ActualColor)
    MaterialTheme(colorScheme = scheme, content = content)
}
