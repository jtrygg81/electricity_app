package fi.spotforecast.app.domain

/**
 * Converts the wholesale spot price (EUR/MWh, VAT 0) into display values.
 * The spot price itself is never mixed with taxes or margins: [consumerEstimate] is a separate,
 * clearly labelled estimate of the energy-related per-kWh cost.
 */
data class PriceSettings(
    val showCentsPerKwh: Boolean = true,
    val includeVat: Boolean = true,
    val vatRate: Double = 0.255,
    val marginCPerKwh: Double = 0.0,          // retailer margin, VAT 0
    val electricityTaxCPerKwh: Double = 2.325, // tax class I incl. security-of-supply fee, VAT 0 (2026)
    val transferCPerKwh: Double = 0.0,         // network energy fee, VAT 0 (optional)
    val showConsumerEstimate: Boolean = false,
)

object ConsumerPrice {
    /** Spot price in the selected unit.  VAT is applied to positive prices only (common retail practice). */
    fun spot(eurMwh: Double, s: PriceSettings): Double {
        val withVat = if (s.includeVat && eurMwh > 0) eurMwh * (1 + s.vatRate) else eurMwh
        return if (s.showCentsPerKwh) withVat / 10.0 else withVat
    }

    /** Estimated consumer energy cost c/kWh = spot + margin + electricity tax + transfer (+ VAT). */
    fun consumerEstimate(eurMwh: Double, s: PriceSettings): Double {
        val spotC = eurMwh / 10.0
        val vatMul = if (s.includeVat) 1 + s.vatRate else 1.0
        val spotPart = if (spotC > 0) spotC * vatMul else spotC
        return spotPart + (s.marginCPerKwh + s.electricityTaxCPerKwh + s.transferCPerKwh) * vatMul
    }

    fun unit(s: PriceSettings): String = (if (s.showCentsPerKwh) "c/kWh" else "€/MWh") + (if (s.includeVat) " (sis. ALV)" else " (ALV 0 %)")
}
