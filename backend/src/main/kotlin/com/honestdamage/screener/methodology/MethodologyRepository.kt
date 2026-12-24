package com.honestdamage.screener.methodology

import java.math.BigDecimal
import java.time.LocalDate

/**
 * Статус человеческой сверки строки справочника. Строка со статусом, отличным от
 * [HUMAN_VERIFIED], в расчёте не участвует: позиция вместо числа отдаёт `null` с
 * явным finding (AGENTS.md, «Единая методика»).
 */
enum class VerificationStatus {
    HUMAN_VERIFIED,
    NEEDS_VERIFICATION,
    UNAVAILABLE,
    ;

    companion object {
        fun parse(raw: String): VerificationStatus = when (raw.trim().lowercase()) {
            "human_verified" -> HUMAN_VERIFIED
            "needs_verification" -> NEEDS_VERIFICATION
            "unavailable" -> UNAVAILABLE
            else -> UNAVAILABLE
        }
    }
}

/** Вид нормо-часов приложения 3: ремонт детали по площади или ремонт перекосов кузова. */
enum class NormHourKind {
    BODY_REPAIR,
    TWIST_REPAIR,
}

data class MethodologyEditionRow(
    val id: Int,
    val documentNumber: String,
    val editionLabel: String,
    val adoptedOn: LocalDate,
    val effectiveFrom: LocalDate,
    val effectiveTo: LocalDate?,
    val sourceRef: String,
)

/** Формула износа п. 4.1 с потолком стоимости детали. */
data class WearRuleRow(
    val ruleKey: String,
    val formulaText: String,
    val maxWearPercent: BigDecimal,
    val sourceRef: String,
)

/** Термин closed-словаря видов повреждений приложения 2. */
data class DamageTermRow(
    val ordinal: Int,
    val term: String,
    val characteristic: String,
    val sourceRef: String,
)

/** Категория сложности 1/2/3 приложения 3. */
data class ComplexityCategoryRow(
    val complexityCategory: Int,
    val definition: String,
    val sourceRef: String,
)

data class NormHourRow(
    val kind: NormHourKind,
    val ordinal: Int,
    /** Площадь повреждения в кв. м; `null` у строк перекосов — там размер не задан. */
    val areaSqm: BigDecimal?,
    val complexityCategory: Int,
    val normHours: BigDecimal,
    val sourceRef: String,
)

/** Пара ΔТ/ΔL приложения 4: `groupKey` — группа марок, `brandLabel` — её перечнь в источнике. */
data class WearCoefficientRow(
    val ordinal: Int,
    val vehicleCategory: String,
    val vehicleLabel: String,
    val groupKey: String,
    val brandLabel: String,
    val deltaT: BigDecimal,
    val deltaL: BigDecimal,
    val sourceRef: String,
)

/** Коэффициент срока эксплуатации Кс приложения 8 (п. 5.6, стоимость годных остатков). */
data class ServiceLifeCoefficientRow(
    val vehicleClass: String,
    val vehicleLabel: String,
    val yearsLabel: String,
    val serviceYearsFrom: Int,
    val serviceYearsTo: Int?,
    val coefficient: BigDecimal,
    val sourceRef: String,
)

/** Раздел методики, которого в справочнике нет: в отчёте он читается как «норматива нет». */
data class ReferenceGapRow(
    val sectionKey: String,
    val sectionLabel: String,
    val reason: String,
    val sourceRef: String,
    val status: String,
)

/** Результат поиска нормо-часов: найденная строка, либо отсутствие норматива. */
sealed interface NormHourLookup {
    data class Found(val row: NormHourRow, val roundedUpFromArea: BigDecimal?) : NormHourLookup

    /**
     * Строки нет. Причина важна для отчёта: для площади больше 0,30 кв. м нормо-часов
     * в методике нет вовсе (путь «замена»), а не «справочник не загружен».
     */
    data class Missing(val areaSqm: BigDecimal?, val reason: String) : NormHourLookup
}

/**
 * Снимок справочника одной редакции: только строки `human_verified`. Загружается один
 * раз на расчёт, чтобы калькулятор не ходил в базу за каждой позицией и не мог получить
 * разные нормо-часы для одной детали внутри одного отчёта.
 */
data class MethodologySnapshot(
    val edition: MethodologyEditionRow,
    val wearRule: WearRuleRow?,
    val damageTerms: List<DamageTermRow>,
    val complexityCategories: List<ComplexityCategoryRow>,
    val normHours: List<NormHourRow>,
    val wearCoefficients: List<WearCoefficientRow>,
    val serviceLifeCoefficients: List<ServiceLifeCoefficientRow>,
    /** Строк `needs_verification` / `unavailable` в этой редакции по имени таблицы. */
    val unverifiedRows: Map<String, Int>,
) {
    /** Потолок износа из п. 4.1; `null`, если правило не верифицировано человеком. */
    val maxWearPercent: BigDecimal?
        get() = wearRule?.maxWearPercent

    fun damageTerm(term: String): DamageTermRow? {
        val wanted = normalizeTerm(term)
        return damageTerms.firstOrNull { normalizeTerm(it.term) == wanted }
    }

    /** Нормо-часы ремонта детали по площади и категории сложности. */
    fun bodyRepairNormHour(areaSqm: BigDecimal?, complexityCategory: Int): NormHourLookup {
        if (areaSqm == null) {
            return NormHourLookup.Missing(null, "площадь повреждения не измерена")
        }
        val exact = normHours.firstOrNull {
            it.kind == NormHourKind.BODY_REPAIR &&
                it.complexityCategory == complexityCategory &&
                it.areaSqm != null &&
                it.areaSqm.compareTo(areaSqm) == 0
        }
        if (exact != null) {
            return NormHourLookup.Found(exact, roundedUpFromArea = null)
        }
        // Таблица приложения 3 дискретна (шаг 0,01), интерполяции в методике нет.
        // Округляем вверх до ближайшего узла — часы не занижаются, и округление
        // видно в аудите позиции через roundedUpFromArea.
        val ceiling = normHours
            .filter {
                it.kind == NormHourKind.BODY_REPAIR &&
                    it.complexityCategory == complexityCategory &&
                    it.areaSqm != null &&
                    it.areaSqm.compareTo(areaSqm) > 0
            }
            .minByOrNull { it.areaSqm!! }
        if (ceiling != null) {
            return NormHourLookup.Found(ceiling, roundedUpFromArea = areaSqm)
        }
        return NormHourLookup.Missing(
            areaSqm,
            "приложение 3 заканчивается на площади $MAX_BODY_REPAIR_AREA кв. м: " +
                "нормо-часов ремонта для большей площади в методике нет",
        )
    }

    /** Строки перекосов кузова: площадь в источнике не задана, выбор по категории. */
    fun twistRepairNormHour(complexityCategory: Int): NormHourRow? =
        normHours.firstOrNull {
            it.kind == NormHourKind.TWIST_REPAIR && it.complexityCategory == complexityCategory
        }

    /** Пары ΔТ/ΔL для категории ТС: выбор группы марок — задача нормализатора, не здесь. */
    fun wearCoefficients(vehicleCategory: String): List<WearCoefficientRow> =
        wearCoefficients.filter { it.vehicleCategory == vehicleCategory }

    fun serviceLifeCoefficient(vehicleClass: String, serviceYears: Int): ServiceLifeCoefficientRow? =
        serviceLifeCoefficients.firstOrNull {
            it.vehicleClass == vehicleClass &&
                it.serviceYearsFrom <= serviceYears &&
                (it.serviceYearsTo == null || serviceYears <= it.serviceYearsTo)
        }

    companion object {
        /** Предел таблицы нормо-часов приложения 3: больше — только путь «замена». */
        val MAX_BODY_REPAIR_AREA: BigDecimal = BigDecimal("0.30")

        private fun normalizeTerm(term: String): String =
            term.trim().lowercase().replace('\u00A0', ' ').replace(Regex("\\s+"), " ")
    }
}

/**
 * Чтение справочника методики (миграции `V2…V14`). Калькулятор обязан брать значения
 * только отсюда: текст Положения не подаётся ни OCR, ни LLM, а заметки в `docs/`
 * источником чисел не являются.
 */
interface MethodologyRepository {
    /**
     * Редакция, действовавшая на дату ДТП. При `damageDate == null` возвращает
     * единственную доступную редакцию, если она одна, иначе `null`: угадать редакцию
     * по «средней» дате нельзя.
     */
    suspend fun snapshotFor(damageDate: LocalDate?): MethodologySnapshot?

    suspend fun referenceGaps(): List<ReferenceGapRow>
}
