package fi.spotforecast.app.data

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.double
import kotlinx.serialization.json.long
import kotlinx.serialization.json.boolean
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.IOException
import java.time.Instant
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.util.concurrent.TimeUnit

/**
 * Keyless public endpoints only – no API keys are embedded in the app.
 *  - Elering dashboard API: FI day-ahead prices, EUR/MWh VAT 0, Unix-second timestamps (primary)
 *  - api.porssisahko.net v2: c/kWh incl. VAT valid on the delivery day (fallback, VAT removed)
 *  - forecast.json published by the user's own forecasting job (e.g. GitHub Pages)
 */
class Api(private val client: OkHttpClient = defaultClient()) {
    val json = Json { ignoreUnknownKeys = true; isLenient = true }

    companion object {
        fun defaultClient(): OkHttpClient = OkHttpClient.Builder()
            .connectTimeout(15, TimeUnit.SECONDS).readTimeout(30, TimeUnit.SECONDS)
            .retryOnConnectionFailure(true).build()
        private val ISO = DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ss.SSS'Z'").withZone(ZoneOffset.UTC)
    }

    /** GET with up to [retries] attempts and exponential back-off; https only. */
    suspend fun get(url: String, retries: Int = 3): String = withContext(Dispatchers.IO) {
        require(url.startsWith("https://")) { "Vain HTTPS-osoitteet sallitaan" }
        var last: Exception? = null
        repeat(retries) { attempt ->
            try {
                client.newCall(Request.Builder().url(url).header("User-Agent", "Porssisahkoennuste-Android/2.0").build())
                    .execute().use { r ->
                        if (r.isSuccessful) return@withContext r.body?.string() ?: throw IOException("tyhjä vastaus")
                        if (r.code in 400..499 && r.code != 429) throw IOException("HTTP ${r.code}")
                        last = IOException("HTTP ${r.code}")
                    }
            } catch (e: IOException) { last = e }
            delay(1000L shl attempt)
        }
        throw last ?: IOException("tuntematon virhe")
    }

    suspend fun eleringFi(start: Instant, end: Instant): List<PricePoint> {
        val url = "https://dashboard.elering.ee/api/nps/price?start=${ISO.format(start)}&end=${ISO.format(end.minusMillis(1))}"
        val root = json.parseToJsonElement(get(url)).jsonObject
        if (root["success"]?.jsonPrimitive?.boolean != true) throw IOException("Elering: success=false")
        val arr = root["data"]?.jsonObject?.get("fi")?.jsonArray ?: return emptyList()
        val pts = arr.map {
            val o = it.jsonObject
            Instant.ofEpochSecond(o["timestamp"]!!.jsonPrimitive.long) to o["price"]!!.jsonPrimitive.double
        }.sortedBy { it.first }
        return pts.mapIndexed { i, (t, p) ->
            // Resolution inferred from spacing (hourly before 1 Oct 2025, 15 min after)
            val next = pts.getOrNull(i + 1)?.first
            val step = if (next != null && next.epochSecond - t.epochSecond in setOf(900L, 3600L)) next.epochSecond - t.epochSecond
                       else if (i > 0) t.epochSecond - pts[i - 1].first.epochSecond else 900L
            PricePoint(t, t.plusSeconds(step), p, PriceKind.ACTUAL)
        }
    }

    suspend fun porssisahkoLatest(): List<PricePoint> {
        val root = json.parseToJsonElement(get("https://api.porssisahko.net/v2/latest-prices.json")).jsonObject
        return root["prices"]!!.jsonArray.map {
            val o = it.jsonObject
            val s = Instant.parse(o["startDate"]!!.jsonPrimitive.content)
            val incl = o["price"]!!.jsonPrimitive.double
            PricePoint(s, s.plusSeconds(900), removeVat(incl, s), PriceKind.ACTUAL)
        }.sortedBy { it.start }
    }

    suspend fun forecast(url: String): Pair<ForecastDoc, String> {
        val body = get(url)
        return json.decodeFromString(ForecastDoc.serializer(), body) to body
    }

    fun parseForecast(body: String): ForecastDoc = json.decodeFromString(ForecastDoc.serializer(), body)
}

/** c/kWh incl. VAT → EUR/MWh VAT 0 (VAT 25.5 % from 1.9.2024; 24 % before; 10 % 12/2022–4/2023). */
fun removeVat(cPerKwhIncl: Double, at: Instant): Double {
    val rate = when {
        at >= Instant.parse("2024-08-31T21:00:00Z") -> 0.255
        at >= Instant.parse("2023-04-30T21:00:00Z") -> 0.24
        at >= Instant.parse("2022-11-30T22:00:00Z") -> 0.10
        else -> 0.24
    }
    return if (cPerKwhIncl > 0) cPerKwhIncl / (1 + rate) * 10.0 else cPerKwhIncl * 10.0
}
