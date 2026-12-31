package fi.spotforecast.app.data

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import java.time.Instant

/** Price unit everywhere inside the app: EUR/MWh, VAT 0 %, day-ahead spot FI. */
enum class PriceKind { ACTUAL, FORECAST }

data class PricePoint(
    val start: Instant,
    val end: Instant,
    val eurMwh: Double,
    val kind: PriceKind,
    val lo: Double? = null,       // prediction interval (forecasts only)
    val hi: Double? = null,
    val leadDay: Int? = null,
    val regime: String? = null,
    val confidence: String? = null,
)

// ---- forecast.json (schema_version 1) – produced by the Python engine ----------------------
@Serializable
data class ForecastDoc(
    @SerialName("schema_version") val schemaVersion: Int,
    @SerialName("model_version") val modelVersion: String,
    @SerialName("issued_at_utc") val issuedAtUtc: String,
    @SerialName("last_published_day") val lastPublishedDay: String,
    val model: String? = null,
    @SerialName("interval_level") val intervalLevel: Double = 0.9,
    val synthetic: Boolean = false,
    val reliability: String = "normal",
    @SerialName("reliability_notes") val reliabilityNotes: List<String> = emptyList(),
    val actuals: List<ActualDto> = emptyList(),
    val points: List<ForecastDto> = emptyList(),
    val explanations: List<ExplanationDto> = emptyList(),
    val validation: ValidationDto? = null,
    @SerialName("performance_recent") val performanceRecent: RecentPerfDto? = null,
    @SerialName("reliability_by_horizon") val reliabilityByHorizon: List<HorizonReliabilityDto> = emptyList(),
)

@Serializable
data class HorizonReliabilityDto(
    @SerialName("lead_day") val leadDay: Int,
    val coverage: Double? = null,
    @SerialName("full_days") val fullDays: Int = 0,
    val holiday: Boolean = false,
    val status: String,
)

@Serializable
data class ActualDto(val start: String, val end: String, val price: Double)

@Serializable
data class ForecastDto(
    val start: String, val end: String, val p50: Double, val lo: Double, val hi: Double,
    @SerialName("lead_day") val leadDay: Int, val regime: String = "normal", val confidence: String = "medium",
)

@Serializable
data class ExplanationDto(
    @SerialName("lead_day") val leadDay: Int, val date: String, val validated: Boolean = false,
    val factors: List<FactorDto> = emptyList(),
)

@Serializable
data class FactorDto(
    val key: String, @SerialName("label_fi") val labelFi: String,
    @SerialName("effect_eur_mwh") val effectEurMwh: Double, @SerialName("detail_fi") val detailFi: String = "",
)

@Serializable
data class ValidationDto(
    val performance: List<LeadPerfDto>? = null,
    @SerialName("interval_method") val intervalMethod: String? = null,
    @SerialName("final_model") val finalModel: String? = null,
    val synthetic: Boolean? = null,
    @SerialName("interval_calibration") val intervalCalibration: IntervalCalibrationDto? = null,
)

@Serializable
data class IntervalCalibrationDto(
    val level: Double,
    @SerialName("holdout_start") val holdoutStart: String,
    val holdout: List<CalibrationLeadDto> = emptyList(),
)

@Serializable
data class CalibrationLeadDto(
    @SerialName("lead_day") val leadDay: Int,
    val correction: Double,
    val n: Int,
    @SerialName("full_days") val fullDays: Int,
    @SerialName("start_date") val startDate: String? = null,
    @SerialName("end_date") val endDate: String? = null,
    val coverage: Double,
)

@Serializable
data class LeadPerfDto(
    @SerialName("lead_day") val leadDay: Int, val mae: Double, val rmse: Double, val bias: Double,
    val r2: Double? = null, val coverage: Double? = null, val n: Int = 0,
)

@Serializable
data class RecentPerfDto(
    val n: Int = 0,
    @SerialName("by_lead") val byLead: List<LeadPerfDto> = emptyList(),
    val history: List<HistoryDto> = emptyList(),
)

@Serializable
data class HistoryDto(
    val date: String, @SerialName("forecast_mean") val forecastMean: Double, @SerialName("actual_mean") val actualMean: Double,
)

/** Status of one data source after the latest refresh attempt. */
data class SourceStatus(val name: String, val ok: Boolean, val message: String = "", val at: Instant = Instant.now())
