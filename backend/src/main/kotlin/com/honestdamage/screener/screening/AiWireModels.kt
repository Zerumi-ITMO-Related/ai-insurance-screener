package com.honestdamage.screener.screening

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement

/**
 * DTO ответа AI-микросервиса (`POST /analyze`) — зеркало `ai/service/app.py`.
 *
 * Имена в JSON — snake_case, поэтому каждое поле несёт `SerialName`. Конфиг
 * декодера (`HttpAiAnalysisService.AI_JSON`) отдельно от конфига приложения:
 * здесь `ignoreUnknownKeys = true`, потому что AI-сервис — отдельный деплой, и
 * новое поле в его ответе не должно рвать backend; `explicitNulls = false` —
 * сервис отдаёт `null` только там, где он его действительно означает.
 */
@Serializable
data class AiImageWire(
    val width: Int,
    val height: Int,
    @SerialName("content_type") val contentType: String,
    val sha256: String,
)

@Serializable
data class AiBoxWire(
    val x: Double,
    val y: Double,
    val w: Double,
    val h: Double,
)

@Serializable
data class AiObservationWire(
    @SerialName("damage_class") val damageClass: String,
    @SerialName("damage_score") val damageScore: Double,
    val part: String? = null,
    @SerialName("part_score") val partScore: Double? = null,
    @SerialName("part_status") val partStatus: String,
    @SerialName("unresolved_reason") val unresolvedReason: String? = null,
    /** Доля маски повреждения, лежащая на детали — по ней связка выбирает деталь. */
    val containment: Double = 0.0,
    val iou: Double = 0.0,
    @SerialName("overlap_px") val overlapPx: Long = 0,
    @SerialName("area_frame_px") val areaFramePx: Long = 0,
    /** Всегда `null` у сервиса: калибровки пиксель → м² нет, площадь в м² выдумана. */
    @SerialName("area_sqm") val areaSqm: Double? = null,
    @SerialName("frame_ratio") val frameRatio: Double = 0.0,
    val box: AiBoxWire,
)

@Serializable
data class AiAnalyzeResponseWire(
    /** `ok` или `no_damage` — оба означают, что инференс выполнился. */
    val status: String,
    val image: AiImageWire,
    val observations: List<AiObservationWire> = emptyList(),
    /** Этап [8] не реализован: сервис отдаёт `null`. Держим как есть, а не интерпретируем. */
    val calculator: JsonElement? = null,
    @SerialName("calculator_blockers") val calculatorBlockers: List<String> = emptyList(),
    val findings: List<String> = emptyList(),
    @SerialName("timing_ms") val timingMs: Double = 0.0,
    val disclaimer: String = "",
)

/** Envelope ошибки FastAPI: `{"detail": {"code": …, "message": …}}`. */
@Serializable
data class AiErrorWire(val detail: AiErrorDetailWire? = null)

@Serializable
data class AiErrorDetailWire(val code: String, val message: String)
