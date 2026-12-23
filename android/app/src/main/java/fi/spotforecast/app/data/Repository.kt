package fi.spotforecast.app.data

import android.content.Context
import fi.spotforecast.app.domain.HELSINKI
import fi.spotforecast.app.domain.Merge
import fi.spotforecast.app.domain.PriceProvider
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.first
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.Serializable
import java.time.Duration
import java.time.Instant
import java.time.LocalDate

data class UiData(
    val series: List<PricePoint> = emptyList(),
    val forecast: ForecastDoc? = null,
    val lastActualUpdate: Instant? = null,
    val lastForecastUpdate: Instant? = null,
    val sources: List<SourceStatus> = emptyList(),
    val warnings: List<String> = emptyList(),
    val refreshing: Boolean = false,
)

@Serializable private data class CachedPoint(val s: Long, val e: Long, val p: Double)

class Repository private constructor(ctx: Context) : PriceProvider {
    private val api = Api()
    private val cache = FileCache(ctx)
    val settings = SettingsRepo(ctx)
    val diag = DiagLog(ctx)
    private val _state = MutableStateFlow(UiData())
    val state: StateFlow<UiData> = _state

    companion object {
        @Volatile private var inst: Repository? = null
        fun get(ctx: Context) = inst ?: synchronized(this) { inst ?: Repository(ctx.applicationContext).also { inst = it } }
        const val ACTUALS = "actuals.json"; const val FORECAST = "forecast.json"
        val STALE_FORECAST: Duration = Duration.ofHours(30)
    }

    override fun series(): List<PricePoint> = _state.value.series

    init { loadFromCache() }

    private fun loadFromCache() {
        val act = cache.read(ACTUALS)?.let { decodeActuals(it) } ?: emptyList()
        val fc = cache.read(FORECAST)?.let { runCatching { api.parseForecast(it) }.getOrNull() }
        publish(act, fc, cache.modified(ACTUALS), cache.modified(FORECAST), emptyList())
    }

    private fun decodeActuals(body: String): List<PricePoint> = runCatching {
        api.json.decodeFromString(ListSerializer(CachedPoint.serializer()), body)
            .map { PricePoint(Instant.ofEpochSecond(it.s), Instant.ofEpochSecond(it.e), it.p, PriceKind.ACTUAL) }
    }.getOrDefault(emptyList())

    private fun encodeActuals(p: List<PricePoint>) = api.json.encodeToString(ListSerializer(CachedPoint.serializer()),
        p.map { CachedPoint(it.start.epochSecond, it.end.epochSecond, it.eurMwh) })

    /** Fetch everything; on failure keep cached data and report the failing source. */
    suspend fun refresh(): Boolean {
        _state.value = _state.value.copy(refreshing = true)
        val s = settings.flow.first()
        val status = mutableListOf<SourceStatus>()
        val today = LocalDate.now(HELSINKI)
        val start = today.minusDays(maxOf(s.historyDays, 7).toLong()).atStartOfDay(HELSINKI).toInstant()
        val end = today.plusDays(2).atStartOfDay(HELSINKI).toInstant()
        var actuals: List<PricePoint>? = null
        try {
            actuals = api.eleringFi(start, end); status += SourceStatus("Elering (hinnat)", true)
        } catch (e: Exception) {
            status += SourceStatus("Elering (hinnat)", false, e.message ?: "virhe"); diag.log("elering: ${e.message}")
            try { actuals = api.porssisahkoLatest(); status += SourceStatus("porssisahko.net (varalähde)", true) }
            catch (e2: Exception) { status += SourceStatus("porssisahko.net (varalähde)", false, e2.message ?: "virhe"); diag.log("porssisahko: ${e2.message}") }
        }
        var actualTime = cache.modified(ACTUALS)
        val oldActuals = cache.read(ACTUALS)?.let { decodeActuals(it) } ?: emptyList()
        val mergedActuals = if (actuals != null) {
            val m = (oldActuals.filter { it.start >= start } + actuals).associateBy { it.start }.values.sortedBy { it.start }
            cache.write(ACTUALS, encodeActuals(m)); actualTime = Instant.now(); m
        } else oldActuals

        var fc: ForecastDoc? = cache.read(FORECAST)?.let { runCatching { api.parseForecast(it) }.getOrNull() }
        var fcTime = cache.modified(FORECAST)
        if (s.forecastUrl.isBlank()) {
            status += SourceStatus("Ennustesyöte", false, "Ennusteen osoitetta ei ole asetettu (Asetukset)")
        } else try {
            val (doc, body) = api.forecast(s.forecastUrl)
            require(doc.schemaVersion == 1) { "tuntematon ennusteformaatti ${doc.schemaVersion}" }
            fc = doc; cache.write(FORECAST, body); fcTime = Instant.now()
            status += SourceStatus("Ennustesyöte", true)
        } catch (e: Exception) {
            status += SourceStatus("Ennustesyöte", false, e.message ?: "virhe"); diag.log("forecast: ${e.message}")
        }
        publish(mergedActuals, fc, actualTime, fcTime, status)
        diag.log("refresh: actuals=${actuals != null} forecast=${status.lastOrNull()?.ok}")
        return actuals != null
    }

    private fun publish(actuals: List<PricePoint>, fc: ForecastDoc?, at: Instant?, ft: Instant?, status: List<SourceStatus>) {
        // Actuals carried inside forecast.json are used only if the direct fetch never succeeded.
        val fcActuals = fc?.actuals?.map { PricePoint(Instant.parse(it.start), Instant.parse(it.end), it.price, PriceKind.ACTUAL) } ?: emptyList()
        val allActuals = (fcActuals + actuals).associateBy { it.start }.values.toList()
        val fpts = fc?.points?.map {
            PricePoint(Instant.parse(it.start), Instant.parse(it.end), it.p50, PriceKind.FORECAST, it.lo, it.hi,
                it.leadDay, it.regime, it.confidence)
        } ?: emptyList()
        val warnings = mutableListOf<String>()
        if (fc != null) {
            val issued = Instant.parse(fc.issuedAtUtc)
            if (Duration.between(issued, Instant.now()) > STALE_FORECAST) warnings += "Ennuste on vanhentunut (annettu yli 30 h sitten) – luotettavuus heikentynyt."
            if (fc.reliability != "normal") warnings += "Ennusteen luotettavuus heikentynyt: osa lähtötiedoista puuttui."
            if (fc.synthetic) warnings += "TESTIDATA: ennustesyöte on synteettistä dataa, ei markkinahintoja."
        }
        _state.value = UiData(Merge.merge(allActuals, fpts), fc, at, ft, status, warnings, refreshing = false)
    }
}
