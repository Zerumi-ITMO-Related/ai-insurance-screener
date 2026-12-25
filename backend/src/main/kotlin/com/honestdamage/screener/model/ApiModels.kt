package com.honestdamage.screener.model

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

@Serializable
enum class InsuranceType {
    OSAGO,
    CASCO,
}

@Serializable
enum class DocumentKind {
    @SerialName("insurance_calculation")
    INSURANCE_CALCULATION,

    @SerialName("inspection_act")
    INSPECTION_ACT,

    @SerialName("policy")
    POLICY,

    @SerialName("payment_confirmation")
    PAYMENT_CONFIRMATION,

    @SerialName("repair_estimate")
    REPAIR_ESTIMATE,

    @SerialName("repair_order")
    REPAIR_ORDER,

    @SerialName("damage_photos")
    DAMAGE_PHOTOS,

    @SerialName("other")
    OTHER,
}

@Serializable
data class QuestionOption(
    val value: String,
    val label: String,
    val description: String? = null,
)

@Serializable
data class QuestionNode(
    val id: String,
    val type: QuestionType,
    val title: String,
    val description: String? = null,
    val placeholder: String? = null,
    val required: Boolean = false,
    val options: List<QuestionOption>? = null,
    val transitions: Map<String, String>? = null,
    val next: String? = null,
    val actionLabel: String? = null,
)

@Serializable
enum class QuestionType {
    @SerialName("text")
    TEXT,

    @SerialName("date")
    DATE,

    @SerialName("single_select")
    SINGLE_SELECT,

    @SerialName("info")
    INFO,
}

@Serializable
data class QuestionnaireFlow(
    val schemaVersion: String,
    val startNodeId: String,
    val nodes: Map<String, QuestionNode>,
)

@Serializable
data class SurveyAnswer(
    val questionId: String,
    val questionTitle: String,
    val value: String,
    val label: String,
)

/**
 * Категория (вид) транспортного средства — closed-словарь приложения 4 к п. 46
 * Положения ЦБ РФ № 755-П. Значения `SerialName` совпадают с колонкой
 * `vehicle_category` таблицы `methodology_wear_coefficient`: калькулятор берёт
 * оттуда ΔТ и ΔL для формулы износа п. 4.1, а по приложению 8 та же категория
 * выбирает Кс для стоимости годных остатков (п. 5.6). Без категории износ
 * считается как `null` с finding, а не «на глаз».
 *
 * `wireName` — то же значение, что `SerialName`, для запросов к справочнику:
 * совпадение проверяется тестом, потому что расхождение здесь молча подставило бы
 * не ту группу ΔТ/ΔL.
 */
@Serializable
enum class VehicleCategory(val wireName: String) {
    @SerialName("passenger")
    PASSENGER("passenger"),

    @SerialName("truck")
    TRUCK("truck"),

    @SerialName("bus")
    BUS("bus"),

    @SerialName("trolleybus_tram")
    TROLLEYBUS_TRAM("trolleybus_tram"),

    @SerialName("trailer_truck")
    TRAILER_TRUCK("trailer_truck"),

    @SerialName("trailer_passenger")
    TRAILER_PASSENGER("trailer_passenger"),

    @SerialName("motorcycle")
    MOTORCYCLE("motorcycle"),

    @SerialName("moped")
    MOPED("moped"),

    @SerialName("special")
    SPECIAL("special"),

    @SerialName("bicycle")
    BICYCLE("bicycle"),
}

@Serializable
data class CaseDetails(
    val insuranceType: InsuranceType,
    val insurer: String,
    val paidAmount: String,
    val repairEstimate: String,
    val vehicleMake: String,
    val vehicleModel: String,
    val vehicleYear: String,
    val franchise: String,
    val damages: List<String>,
    // Категории (вид) ТС по приложению 4 к п. 46: без неё ΔТ и ΔL не выбираются.
    val vehicleCategory: VehicleCategory? = null,
    // Пробег ТС на дату ДТП в километрах (п. 26): `mileageKm` — значение из
    // документа пользователя. В формуле п. 4.1 `Пр` в тысячах километров, поэтому
    // километры делятся на 1000. При null калькулятор обязан взять расчётный пробег
    // из приложения 7 (seed `V12`, строки `needs_verification` — в расчёт не берутся)
    // либо отдать null с finding: выбор столбца таблицы требует режима использования ТС.
    val mileageKm: Int? = null,
)

@Serializable
data class AttachmentMetadata(
    val name: String,
    val kind: DocumentKind,
    // Калибровка пиксель → м² по масштабной линейке (приложение 1 к п. 46: узловые снимки
    // с вертикальной линейкой вплотную к детали). Без неё маска остаётся пикселями, а
    // нормо-час приложения 3 требует площадь в кв. м, поэтому позиция не считается.
    val ruler: RulerCalibration? = null,
)

/**
 * Отметка концов масштабной линейки на снимке. Координаты — в пикселях **исходного**
 * снимка (frontend пересчитывает их из экранного масштаба через `naturalWidth`), а не
 * в уменьшенном кадре модели: CV-сервис возвращает размеры своего кадра, и бэкенд
 * пересчитывает калибровку в него по отношению ширины.
 */
@Serializable
data class RulerCalibration(
    /** Длина линейки в сантиметрах, как она напечатана на ней или указана экспертом. */
    val lengthCm: Double,
    val fromX: Double,
    val fromY: Double,
    val toX: Double,
    val toY: Double,
    val imageWidthPx: Int,
    val imageHeightPx: Int,
)

@Serializable
data class ScreeningFinding(
    val id: String,
    val title: String,
    val description: String,
    val severity: FindingSeverity,
    val source: String? = null,
)

@Serializable
enum class FindingSeverity {
    @SerialName("high")
    HIGH,

    @SerialName("medium")
    MEDIUM,

    @SerialName("info")
    INFO,
}

@Serializable
enum class ScreeningStatus {
    @SerialName("review")
    REVIEW,

    @SerialName("insufficient")
    INSUFFICIENT,

    @SerialName("no_difference")
    NO_DIFFERENCE,
}

@Serializable
data class AIDamageFinding(
    val part: String,
    val status: DamageStatus,
    val confidence: Double? = null,
    // Вид повреждения — термин closed-словаря приложения 2, а не класс датасета
    // (AGENTS.md). null, когда класса CV в словаре нет: подставлять похожий термин
    // нельзя, позиция остаётся с нераспознанным видом.
    val damageType: String? = null,
    // Категория сложности этого повреждения: число 1/2/3, присвоенное severity-
    // классификатором (этап [4]) по приложению 3. null, когда категории нет — тогда
    // нормо-час не выбирается. Диапазон, напечатанный в приложении 2 для термина
    // («1–2» для вмятины), остаётся в справочнике методики.
    val complexityCategory: String? = null,
    // Класс CV как есть (CarDD) — для аудита маппинга, не для вывода эксперту.
    val damageClass: String? = null,
    val evidence: List<String>? = null,
)

@Serializable
enum class DamageStatus {
    @SerialName("confirmed")
    CONFIRMED,

    @SerialName("possible")
    POSSIBLE,

    @SerialName("not_detected")
    NOT_DETECTED,
}

@Serializable
data class AIAssessment(
    val damageVerdict: String? = null,
    val damageConfidence: Double? = null,
    val damageItems: List<AIDamageFinding>? = null,
    val repairCostEstimate: RepairCostEstimate? = null,
    // Износ Н_из по формуле п. 4.1, проценты. Пока калькулятор не читает
    // `methodology_*`, остаётся null — число «из примера» тут запрещено.
    val wearPercent: Double? = null,
    // Позиции, для которых ремонт по таблице нормо-часов не применим (площадь
    // > 0,30 кв. м): замена, решение за экспертом. null — расчёт не выполнялся.
    val partsToReplace: List<String>? = null,
    // Позиции расчёта по детали с нормо-часами и цитатой строки справочника: без них
    // число нормо-часа до читателя доходит, а строка приложения 3, из которой оно взято,
    // — нет. null — расчёт не выполнялся; пустой список — расчёт выполнен и позиций нет.
    val positions: List<AssessmentPosition>? = null,
    // Дисклеймеры и пробелы, которые сервис вернул вместе с оценкой.
    val notes: List<String>? = null,
    val model: String? = null,
)

/**
 * Одна позиция расчёта (этап [7]) в отчёте: измерение, исход и ссылка на строку
 * справочника. Числа отдаёт калькулятор, LLM тут не участвует; отсутствие числа —
 * `null` с явной причиной, а не среднее по классу.
 */
@Serializable
data class AssessmentPosition(
    /** Метка детали; null — связка damage × part деталь не определила. */
    val part: String?,
    /** Термин closed-словаря приложения 2; null — класса CV в словаре нет. */
    val damageTerm: String?,
    /** Класс CV-модели как есть — для аудита, не для вывода. */
    val damageClass: String?,
    /** Категория сложности 1/2/3 от severity-классификатора; null — не измерена. */
    val complexityCategory: Int?,
    /** Площадь в кв. м после калибровки по масштабной линейке; null — не откалибрована. */
    val areaSqm: Double?,
    /** Исход позиции: `repair` | `replacement` | `not_calculated`. */
    val outcome: String,
    /** Нормо-часы только у пути «ремонт»; у остальных исходов null. */
    val normHours: Double? = null,
    /** Узел таблицы, до которого площадь округлена вверх; null — узел совпал со значением. */
    val roundedUpFromArea: Double? = null,
    /** Цитата строки справочника (приложение 3) для нормо-часа; null — числа нет. */
    val sourceRef: String? = null,
    /** Причина отказа считать или текст пути «замена» — дословно из калькулятора. */
    val reason: String? = null,
)

@Serializable
data class RepairCostEstimate(
    val min: Double,
    val max: Double,
)

@Serializable
data class ScreeningReport(
    val caseNumber: String,
    val createdAt: String,
    val status: ScreeningStatus,
    val routeLabel: String,
    val paidAmount: Double?,
    val repairEstimate: Double?,
    val rawDifference: Double?,
    val findings: List<ScreeningFinding>,
    val missingDocuments: List<DocumentKind>,
    val vehicleLabel: String,
    val insuranceType: InsuranceType,
    val franchise: Double?,
    val demoMode: Boolean,
    val explanation: String,
    val aiAssessment: AIAssessment? = null,
)

@Serializable
data class ApiError(
    val code: String,
    val message: String,
)

@Serializable
data class ErrorEnvelope(
    val error: ApiError,
)
