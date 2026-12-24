package com.honestdamage.screener.screening

import com.honestdamage.screener.model.CaseDetails
import com.honestdamage.screener.model.DocumentKind
import com.honestdamage.screener.model.RulerCalibration
import com.honestdamage.screener.model.ScreeningReport
import com.honestdamage.screener.model.SurveyAnswer

/** Разобранный multipart-запрос: опрос, данные дела и вложения с байтами. */
data class ScreeningInput(
    val answers: List<SurveyAnswer>,
    val details: CaseDetails,
    val attachments: List<UploadedAttachment>,
)

/**
 * Вложение запроса: MIME берётся из части, а не из метаданных — CV-сервис принимает
 * файл по `content_type`, и расхождение здесь молча отдало бы PDF в image-пайплайн.
 */
data class UploadedAttachment(
    val name: String,
    val kind: DocumentKind,
    val contentType: String,
    val bytes: ByteArray,
    /** Отметка масштабной линейки на снимке (приложение 1 к п. 46); `null` — калибровки нет. */
    val ruler: RulerCalibration? = null,
) {
    override fun equals(other: Any?): Boolean {
        if (this === other) return true
        if (other !is UploadedAttachment) return false
        return name == other.name &&
            kind == other.kind &&
            contentType == other.contentType &&
            bytes.contentEquals(other.bytes) &&
            ruler == other.ruler
    }

    override fun hashCode(): Int =
        listOf(name, kind, contentType, ruler).hashCode() * 31 + bytes.contentHashCode()
}

/** Что сохраняется о кейсе: байты файлов в БД не лежат (см. AGENTS.md «Известные ограничения»). */
data class ScreeningCaseRecord(
    val report: ScreeningReport,
    val answers: List<SurveyAnswer>,
    val details: CaseDetails,
    val attachmentKinds: List<DocumentKind>,
)
