package com.honestdamage.screener.calculator

import com.honestdamage.screener.methodology.MethodologySnapshot
import com.honestdamage.screener.methodology.NormHourLookup
import com.honestdamage.screener.methodology.WearCoefficientRow
import java.math.BigDecimal
import java.math.RoundingMode
import java.time.LocalDate
import java.time.temporal.ChronoUnit

/** Позиция повреждения, которую калькулятор получает от CV-слоя. */
data class DamagePositionInput(
    /** Метка детали; `null` — связка damage × part не определила деталь. */
    val part: String?,
    /** Термин closed-словаря приложения 2; `null` — класса CV в словаре нет. */
    val damageTerm: String?,
    /** Категория сложности 1/2/3 от severity-классификатора; `null` — не измерена. */
    val complexityCategory: Int?,
    /** Площадь в кв. м после калибровки по масштабной линейке; `null` — не откалибрована. */
    val areaSqm: BigDecimal?,
    /** Класс датасета как есть — для аудита, не для вывода. */
    val damageClass: String?,
)

/** Данные ТС, влияющие на износ: категория, марка, срок эксплуатации, пробег. */
data class VehicleInput(
    /** Значение колонки `vehicle_category` справочника (`passenger`, `truck`, …). */
    val vehicleCategoryKey: String?,
    /** Марка из формы — свободный текст, нормализуется в группу приложения 4. */
    val brandLabel: String?,
    val accidentDate: LocalDate?,
    val vehicleYear: Int?,
    /** Пробег на дату ДТП в км; `null` — одометр не показан или не читается. */
    val mileageKm: Int?,
)

/** Итог по одной позиции: нормо-часы, путь «замена», или явный отказ считать. */
sealed interface PositionOutcome {
    data class Repair(
        val normHours: BigDecimal,
        val areaSqm: BigDecimal,
        /** Площадь, округлённая вверх до узла таблицы, если узел был между значениями. */
        val roundedUpFromArea: BigDecimal?,
        val sourceRef: String,
    ) : PositionOutcome

    /** Площадь больше предела приложения 3: ремонтных нормо-часов в методике нет. */
    data class Replacement(val reason: String) : PositionOutcome

    /** Позиция не посчитана: не хватает измерения, а не «среднего по классу». */
    data class NotCalculated(val reason: String) : PositionOutcome
}

data class CalculatedPosition(
    val part: String?,
    val damageTerm: String?,
    val damageClass: String?,
    val complexityCategory: Int?,
    val areaSqm: BigDecimal?,
    val outcome: PositionOutcome,
)

/** Износ Н_из по п. 4.1: число либо явный список причин, почему числа нет. */
data class WearOutcome(
    val percent: BigDecimal?,
    val reasons: List<String>,
    val sourceRefs: List<String>,
    /** Формула и потолок, как напечатаны в справочнике, для цитаты в отчёте. */
    val formulaText: String? = null,
)

/** Результат расчёта по одной редакции методики. */
data class CalculationResult(
    val editionLabel: String?,
    val positions: List<CalculatedPosition>,
    /** Сумма нормо-часов; `null`, если хоть одна позиция не посчитана. */
    val totalNormHours: BigDecimal?,
    val wear: WearOutcome,
    val notes: List<String>,
) {
    /**
     * Детали на замену по пути «замена» (площадь больше предела приложения 3).
     * `null` — расчёт не выполнялся; пустой список — расчёт выполнен и замен не
     * требуется. Одна деталь на нескольких снимках называется один раз.
     */
    fun replaceParts(): List<String>? =
        if (editionLabel == null) {
            null
        } else {
            positions.filter { it.outcome is PositionOutcome.Replacement }.mapNotNull { it.part }.distinct()
        }
}

/**
 * Детерминированный калькулятор нормо-часов и износа (этап [7]).
 *
 * Числа берутся только из справочника методики (`MethodologySnapshot`): одна и та же
 * позиция при двух запросах обязана получить один нормо-час. Калькулятор не выводет
 * рубли — справочника средней стоимости ЗЧ, материалов и нормо-часа (гл. 6, ведёт РСА)
 * в проекте нет, а выдуманная цена запрещена.
 */
class RepairCalculator {
    fun calculate(snapshot: MethodologySnapshot?, input: CalculationInput): CalculationResult {
        val positions = input.positions.map { calculatePosition(snapshot, it) }
        val uncalculated = positions.filter { it.outcome !is PositionOutcome.Repair }
        val totalNormHours = if (positions.isNotEmpty() && uncalculated.isEmpty()) {
            positions.fold(BigDecimal.ZERO) { acc, position ->
                acc + (position.outcome as PositionOutcome.Repair).normHours
            }
        } else {
            null
        }

        return CalculationResult(
            editionLabel = snapshot?.edition?.let { "${it.documentNumber} (${it.editionLabel})" },
            positions = positions,
            totalNormHours = totalNormHours?.setScale(2, RoundingMode.HALF_UP),
            wear = calculateWear(snapshot, input.vehicle),
            notes = buildNotes(snapshot, input, uncalculated),
        )
    }

    private fun calculatePosition(
        snapshot: MethodologySnapshot?,
        position: DamagePositionInput,
    ): CalculatedPosition {
        val base = CalculatedPosition(
            part = position.part,
            damageTerm = position.damageTerm,
            damageClass = position.damageClass,
            complexityCategory = position.complexityCategory,
            areaSqm = position.areaSqm,
            outcome = PositionOutcome.NotCalculated("справочник методики недоступен"),
        )
        if (snapshot == null) return base

        if (position.part == null) {
            return base.copy(
                outcome = PositionOutcome.NotCalculated(
                    "деталь не определена: связка damage × part не дала привязки, нормо-час по позиции не выбирается",
                ),
            )
        }
        if (position.damageTerm == null) {
            return base.copy(
                outcome = PositionOutcome.NotCalculated(
                    "вид повреждения вне closed-словаря приложения 2 (класс CV: ${position.damageClass}), " +
                        "термин не подбирается",
                ),
            )
        }
        if (snapshot.damageTerm(position.damageTerm) == null) {
            return base.copy(
                outcome = PositionOutcome.NotCalculated(
                    "термина «${position.damageTerm}» в словаре справочника нет — позиция не посчитана",
                ),
            )
        }
        if (position.complexityCategory == null) {
            return base.copy(
                outcome = PositionOutcome.NotCalculated(
                    "категория сложности не измерена: severity-классификатор не подключён, " +
                        "а нормо-час приложения 3 выбирается по площади и категории",
                ),
            )
        }
        val lookup = snapshot.bodyRepairNormHour(position.areaSqm, position.complexityCategory)
        return when (lookup) {
            is NormHourLookup.Found -> base.copy(
                outcome = PositionOutcome.Repair(
                    normHours = lookup.row.normHours,
                    areaSqm = lookup.row.areaSqm ?: position.areaSqm!!,
                    roundedUpFromArea = lookup.roundedUpFromArea,
                    sourceRef = lookup.row.sourceRef,
                ),
            )

            is NormHourLookup.Missing -> base.copy(
                // Порог не объявляет замену автоматически: решение за экспертом, а
                // затраты на замену требуют цены ЗЧ, которой в проекте нет.
                outcome = PositionOutcome.Replacement(lookup.reason),
            )
        }
    }

    private fun calculateWear(snapshot: MethodologySnapshot?, vehicle: VehicleInput): WearOutcome {
        if (snapshot == null) {
            return WearOutcome(null, listOf("справочник методики недоступен: редакция не найдена"), emptyList())
        }
        val rule = snapshot.wearRule
            ?: return WearOutcome(
                null,
                listOf("правило износа п. 4.1 не верифицировано человеком — расчёт не выполняется"),
                emptyList(),
            )

        val reasons = mutableListOf<String>()
        val coefficients = wearCoefficients(snapshot, vehicle, reasons)
        val serviceYears = serviceYears(vehicle, reasons)
        val mileage = mileageKm(vehicle, snapshot, reasons)

        if (coefficients == null || serviceYears == null || mileage == null) {
            return WearOutcome(null, reasons, listOf(rule.sourceRef), rule.formulaText)
        }

        // Единица `Пр` в п. 4.1 — тысяч километров (стр. 11 PDF: «пробег… (тысяч
        // километров)»), а одометр и форма дают километры. Без пересчёта ΔL·Пр
        // насыщает экспоненту на любых реальных пробегах, и износ молча упирается
        // в потолок 50% вместо числа формулы.
        val mileageThousandKm = mileage.toDouble() / 1000.0
        val exponent = coefficients.deltaT.toDouble() * serviceYears +
            coefficients.deltaL.toDouble() * mileageThousandKm
        val ceiling = rule.maxWearPercent.setScale(2, RoundingMode.HALF_UP)
        val computed = BigDecimal.valueOf(100.0 * (1.0 - Math.exp(-exponent))).setScale(2, RoundingMode.HALF_UP)
        // Потолок п. 4.1: износ не может превышать 50% стоимости детали.
        val percent = computed.min(ceiling)
        if (percent < computed) {
            reasons += "износ ограничен потолком п. 4.1 — ${ceiling.stripTrailingZeros().toPlainString()}% стоимости детали"
        }
        return WearOutcome(
            percent = percent,
            reasons = reasons,
            sourceRefs = listOf(
                rule.sourceRef,
                "${coefficients.sourceRef} (ΔТ=${coefficients.deltaT}, ΔL=${coefficients.deltaL})",
            ),
            formulaText = rule.formulaText,
        )
    }

    /** Пара ΔТ/ΔL: категория ТС и группа марок приложения 4. */
    private fun wearCoefficients(
        snapshot: MethodologySnapshot,
        vehicle: VehicleInput,
        reasons: MutableList<String>,
    ): WearCoefficientRow? {
        val category = vehicle.vehicleCategoryKey
        if (category.isNullOrBlank()) {
            reasons += "категория ТС не указана: приложение 4 выбирает ΔТ/ΔL по категории, а не по умолчанию"
            return null
        }
        val rows = snapshot.wearCoefficients(category)
        if (rows.isEmpty()) {
            reasons += "категории «$category» в перечне приложения 4 нет"
            return null
        }
        if (rows.size == 1) return rows.single()

        val brand = vehicle.brandLabel?.trim()?.takeIf { it.isNotEmpty() }
        if (brand == null) {
            reasons += "марка не указана, а для категории «$category» приложение 4 даёт несколько групп"
            return null
        }
        val matched = rows.filter { group -> matchesBrand(group.brandLabel, brand) }
        if (matched.size == 1) return matched.single()
        if (matched.size > 1) {
            reasons += "марка «$brand» попала в несколько групп приложения 4 (${matched.map { it.groupKey }}) — " +
                "перечни источника пересекаются, выбор не определён"
            return null
        }
        // «Прочие легковые автомобили» — значение самой методики, а не догадка:
        // марка не найдена ни в одном перечне, и источник относит её именно сюда.
        val fallback = rows.firstOrNull { it.groupKey == OTHER_GROUP_KEY }
        if (fallback != null) return fallback
        reasons += "марка «$brand» не найдена в перечнях приложения 4, а группы «независимо от марки» " +
            "и «иностранных изготовителей» различаются по стране изготовителя — это решение эксперта"
        return null
    }

    /** Срок эксплуатации в полных годах на дату ДТП. */
    private fun serviceYears(vehicle: VehicleInput, reasons: MutableList<String>): Int? {
        val year = vehicle.vehicleYear
        if (year == null) {
            reasons += "год выпуска ТС не указан: срок эксплуатации для п. 4.1 неоткуда взять"
            return null
        }
        val date = vehicle.accidentDate
        if (date == null) {
            reasons += "дата ДТП не указана: срок эксплуатации считаем на дату ДТП, а не «на сегодня»"
            return null
        }
        if (year > date.year) {
            reasons += "год выпуска $year позже даты ДТП $date"
            return null
        }
        val fullYears = ChronoUnit.YEARS.between(LocalDate.of(year, 1, 1), date)
        return fullYears.toInt().takeIf { it >= 0 }
    }

    /**
     * Пробег на дату ДТП в км. Расчётный пробег по приложению 7 не применяется:
     * строки справочника ждут человеческой сверки, а выбор столбца для грузовых и
     * легковых юрлиц требует режима использования, которого в опросе нет.
     */
    private fun mileageKm(vehicle: VehicleInput, snapshot: MethodologySnapshot, reasons: MutableList<String>): Int? {
        val mileage = vehicle.mileageKm
        if (mileage != null) return mileage
        val unverified = snapshot.unverifiedRows[AVERAGE_MILEAGE_TABLE] ?: 0
        reasons += if (unverified > 0) {
            "пробег не указан, а расчётный пробег по приложению 7 требует сверки человеком " +
                "($unverified строк со статусом needs_verification)"
        } else {
            "пробег не указан: одометр или расчётный пробег приложения 7 — единственные источники п. 4.3"
        }
        return null
    }

    private fun buildNotes(
        snapshot: MethodologySnapshot?,
        input: CalculationInput,
        uncalculated: List<CalculatedPosition>,
    ): List<String> = buildList {
        if (snapshot == null) {
            add("Справочник методики не прочитан: редакция не найдена, расчёт не выполнялся.")
            return@buildList
        }
        snapshot.unverifiedRows.forEach { (table, count) ->
            add("В расчёт не взяты $count строк таблицы `$table` — они ждут человеческой сверки.")
        }
        if (uncalculated.isNotEmpty()) {
            add("${uncalculated.size} позиции не посчитаны: у них нет измерения, а не «среднего по классу».")
        }
        add("Рублей в расчёте нет: нормо-часы — не деньги, а справочника средней стоимости ЗЧ, " +
            "материалов и нормо-часа (гл. 6, ведёт РСА) в проекте нет.")
        if (input.positions.isEmpty()) {
            add("Позиций повреждения нет: CV не дал наблюдений, расчёт по методике нечего вести.")
        }
    }

    companion object {
        private const val OTHER_GROUP_KEY = "other_passenger"
        private const val AVERAGE_MILEAGE_TABLE = "methodology_average_mileage"

        /**
         * Марка ищется по перечню `brand_label` группы: перечни источника набраны
         * через запятую, сравнение по слову без учёта регистра. Подстрока не используется —
         * «Niva» не должна попадать в группу «Chevrolet Niva» по случайному пересечению.
         */
        fun matchesBrand(brandLabel: String, brand: String): Boolean {
            val wanted = normalize(brand)
            return brandLabel.split(',').any { normalize(it) == wanted }
        }

        private fun normalize(value: String): String =
            value.trim().lowercase().replace('\u00A0', ' ').replace(Regex("\\s+"), " ")
    }
}

/** Что калькулятор получает от одного кейса: позиции и данные ТС. */
data class CalculationInput(
    val positions: List<DamagePositionInput>,
    val vehicle: VehicleInput,
)
