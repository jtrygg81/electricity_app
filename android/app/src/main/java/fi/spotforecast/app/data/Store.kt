package fi.spotforecast.app.data

import android.content.Context
import androidx.datastore.preferences.core.booleanPreferencesKey
import androidx.datastore.preferences.core.doublePreferencesKey
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.intPreferencesKey
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.preferencesDataStore
import fi.spotforecast.app.BuildConfig
import fi.spotforecast.app.domain.PriceSettings
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.map
import java.io.File
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

val Context.dataStore by preferencesDataStore(name = "settings")

data class AppSettings(
    val forecastUrl: String = BuildConfig.DEFAULT_FORECAST_URL,
    val horizonDays: Int = 3,
    val historyDays: Int = 2,
    val autoUpdate: Boolean = true,
    val price: PriceSettings = PriceSettings(),
)

class SettingsRepo(private val ctx: Context) {
    private object K {
        val url = stringPreferencesKey("forecast_url"); val horizon = intPreferencesKey("horizon")
        val history = intPreferencesKey("history"); val auto = booleanPreferencesKey("auto")
        val cents = booleanPreferencesKey("cents"); val vat = booleanPreferencesKey("vat")
        val margin = doublePreferencesKey("margin"); val tax = doublePreferencesKey("tax")
        val transfer = doublePreferencesKey("transfer"); val consumer = booleanPreferencesKey("consumer")
    }

    val flow: Flow<AppSettings> = ctx.dataStore.data.map { p ->
        AppSettings(
            forecastUrl = p[K.url] ?: BuildConfig.DEFAULT_FORECAST_URL,
            horizonDays = p[K.horizon] ?: 3, historyDays = p[K.history] ?: 2, autoUpdate = p[K.auto] ?: true,
            price = PriceSettings(showCentsPerKwh = p[K.cents] ?: true, includeVat = p[K.vat] ?: true,
                marginCPerKwh = p[K.margin] ?: 0.0, electricityTaxCPerKwh = p[K.tax] ?: 2.325,
                transferCPerKwh = p[K.transfer] ?: 0.0, showConsumerEstimate = p[K.consumer] ?: false))
    }

    suspend fun update(s: AppSettings) {
        ctx.dataStore.edit { p ->
            p[K.url] = s.forecastUrl.trim(); p[K.horizon] = s.horizonDays.coerceIn(1, 3)
            p[K.history] = s.historyDays.coerceIn(0, 7); p[K.auto] = s.autoUpdate
            p[K.cents] = s.price.showCentsPerKwh; p[K.vat] = s.price.includeVat
            p[K.margin] = s.price.marginCPerKwh; p[K.tax] = s.price.electricityTaxCPerKwh
            p[K.transfer] = s.price.transferCPerKwh; p[K.consumer] = s.price.showConsumerEstimate
        }
    }
}

/** Plain-file cache: last good responses survive restarts and network outages. */
class FileCache(ctx: Context) {
    private val dir = File(ctx.filesDir, "cache").apply { mkdirs() }
    fun write(name: String, body: String) {
        val tmp = File(dir, "$name.tmp"); tmp.writeText(body); tmp.renameTo(File(dir, name))
    }
    fun read(name: String): String? = File(dir, name).takeIf { it.exists() }?.readText()
    fun modified(name: String): Instant? = File(dir, name).takeIf { it.exists() }?.let { Instant.ofEpochMilli(it.lastModified()) }
}

/** Small rotating diagnostic log (no personal data, no secrets). */
class DiagLog(ctx: Context) {
    private val f = File(ctx.filesDir, "diagnostics.log")
    private val fmt = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss").withZone(ZoneId.of("Europe/Helsinki"))
    @Synchronized fun log(msg: String) {
        if (f.exists() && f.length() > 64_000) f.writeText(f.readLines().takeLast(200).joinToString("\n") + "\n")
        f.appendText("${fmt.format(Instant.now())} $msg\n")
    }
    fun tail(n: Int = 60): List<String> = if (f.exists()) f.readLines().takeLast(n) else emptyList()
}
