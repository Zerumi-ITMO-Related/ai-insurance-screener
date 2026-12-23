package com.honestdamage.screener.screening

import com.honestdamage.screener.model.CaseDetails

/** Суммы приходят из формы строками («125 000,50»): пустое или неразборное — null, а не 0. */
internal fun parseAmount(value: String): Double? =
    value
        .trim()
        .replace("\\s".toRegex(), "")
        .replace(",", ".")
        .toDoubleOrNull()

internal fun vehicleLabel(details: CaseDetails): String {
    val parts = listOfNotNull(
        details.vehicleMake.takeIf { it.isNotBlank() },
        details.vehicleModel.takeIf { it.isNotBlank() },
        details.vehicleYear.takeIf { it.isNotBlank() },
    )
    return parts.joinToString(" ").ifBlank { "Автомобиль не указан" }
}
