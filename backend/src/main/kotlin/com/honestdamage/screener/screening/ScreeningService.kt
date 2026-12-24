package com.honestdamage.screener.screening

import com.honestdamage.screener.model.CaseDetails
import com.honestdamage.screener.model.DocumentKind
import com.honestdamage.screener.model.FindingSeverity
import com.honestdamage.screener.model.MissingDocument
import com.honestdamage.screener.model.ScreeningFinding
import com.honestdamage.screener.model.ScreeningReport
import com.honestdamage.screener.model.ScreeningStatus
import com.honestdamage.screener.questionnaire.ValidatedAnswers
import java.time.Clock
import java.time.Instant

/** Байты загруженного файла вместе с метаданными для ответа CV-сервиса. */
data class UploadedAttachment(
    val id: String,
    val name: String,
    val kind: DocumentKind,
    val contentType: String,
    val bytes: ByteArray,
) {
    override fun equals(other: Any?): Boolean {
        if (this === other) return true
        if (other !is UploadedAttachment) return false
        return id == other.id &&
            name == other.name &&
            kind == other.kind &&
            contentType == other.contentType &&
            bytes.contentEquals(other.bytes)
    }

    override fun hashCode(): Int =
        listOf(id, name, kind, contentType).hashCode() * 31 + bytes.contentHashCode()
}

class ScreeningService(
    private val repository: ScreeningRepository,
    private val aiAnalysisService: AiAnalysisService,
    private val caseNumberGenerator: CaseNumberGenerator,
    private val clock: Clock = Clock.systemUTC(),
) {
    /**
     * Сценарий целиком на backend: CV-сервис вызывается здесь, отчёт собирается из
     * наблюдений и вводных данных, затем сохраняется одним JSON.
     *
     * Порядок фиксированный: `analyze()` → CV-наблюдения → `CvAssessmentBuilder` → `save()`.
     * Продуктовая дисциплина: ни одного выдуманного числа. Пока справочника средней
     * стоимости ЗЧ, материалов и нормо-часа (гл. 6, ведёт РСА) в базе нет, суммы в отчёте
     * `null`, а причина — явный finding.
     */
    suspend fun analyze(
        answers: ValidatedAnswers,
        details: CaseDetails,
        attachments: List<ScreeningAttachment>,
        files: List<UploadedAttachment>,
    ): ScreeningReport {
        val ai = analyzePhotos(files)
        val outcome = CvAssessmentBuilder.build(ai.responses, ai.rejections)

        val paidAmount = details.paidAmount?.toRubles()
        val repairEstimate = details.repairEstimate?.toRubles()
        val franchise = details.franchise?.toRubles()
        val rawDifference = if (paidAmount != null && repairEstimate != null) {
            repairEstimate - paidAmount
        } else {
            null
        }

        val findings = buildFindings(answers, details, attachments, outcome)
        val status = decideStatus(rawDifference, findings, files.isNotEmpty())

        val report = ScreeningReport(
            caseNumber = caseNumberGenerator.next(),
            createdAt = Instant.now(clock),
            status = status,
            insuranceType = details.insuranceType,
            routeLabel = answers.routeLabel,
            paidAmount = paidAmount,
            repairEstimate = repairEstimate,
            franchise = franchise,
            rawDifference = rawDifference,
            vehicleLabel = vehicleLabel(details),
            findings = findings,
            missingDocuments = missingDocuments(attachments),
            explanation = explanation(status),
            aiAssessment = outcome.assessment,
        )

        repository.save(report, answers.answers, details, attachments)
        return report
    }

    private suspend fun analyzePhotos(files: List<UploadedAttachment>): AiBatchResult {
        if (files.isEmpty()) return AiBatchResult(emptyList(), emptyList())

        val responses = mutableListOf<AiAnalysisResponse>()
        val rejections = mutableListOf<UploadedAttachment>()

        // Кадров много, GPU один: кадры обрабатываются последовательно, а не пулом.
        files.forEach { file ->
            when (val result = aiAnalysisService.analyze(file)) {
                is AiAnalysisResult.Success -> responses += result.response
                is AiAnalysisResult.Unavailable -> rejections += file
            }
        }

        return AiBatchResult(responses, rejections)
    }

    private fun buildFindings(
        answers: ValidatedAnswers,
        details: CaseDetails,
        attachments: List<ScreeningAttachment>,
        outcome: CvOutcome,
    ): MutableList<ScreeningFinding> {
        val findings = mutableListOf<ScreeningFinding>()

        if (answers.answers.isEmpty()) {
            findings += ScreeningFinding(
                code = "no-answers",
                severity = FindingSeverity.ERROR,
                message = "Не получено ни одного ответа опроса — сверка не может быть выполнена.",
            )
        }

        if (details.paidAmount.isNullOrBlank() || details.repairEstimate.isNullOrBlank()) {
            findings += ScreeningFinding(
                code = "missing-amount",
                severity = FindingSeverity.WARNING,
                message = "Указана только одна сумма: арифметическое сравнение выплаты и стоимости ремонта недоступно.",
            )
        }

        REQUIRED_DOCUMENTS
            .filter { required -> attachments.none { it.kind == required } }
            .forEach { missing ->
                findings += ScreeningFinding(
                    code = "missing-document",
                    severity = FindingSeverity.WARNING,
                    message = "Не загружен документ «${missing.label}»: состав работ и основания расчёта не подтверждены.",
                )
            }

        details.damages.forEach { damage ->
            findings += ScreeningFinding(
                code = "declared-damage",
                severity = FindingSeverity.INFO,
                message = "Заявлено повреждение: $damage. Требуется подтверждение по фотографиям и акту осмотра.",
            )
        }

        findings += outcome.findings
        return findings
    }

    private fun decideStatus(
        rawDifference: Long?,
        findings: List<ScreeningFinding>,
        hasPhotos: Boolean,
    ): ScreeningStatus = when {
        // Приложения 1 требует не менее 2 снимков на зону повреждений: без кадров сверка
        // не начинается, и отчёт обязан быть `insufficient`, а не «расчёта нет».
        !hasPhotos -> ScreeningStatus.INSUFFICIENT
        // MVP никогда не принимает решение о выплате: всегда human-in-the-loop.
        findings.isNotEmpty() -> ScreeningStatus.MANUAL_REVIEW
        rawDifference != null -> ScreeningStatus.COMPLETE
        else -> ScreeningStatus.INSUFFICIENT
    }

    private fun missingDocuments(attachments: List<ScreeningAttachment>): List<MissingDocument> {
        val uploaded = attachments.map { it.kind }.toSet()
        return REQUIRED_DOCUMENTS
            .filterNot { it in uploaded }
            .map { document ->
                MissingDocument(
                    kind = document,
                    reason = "документ «${document.label}» не загружен",
                )
            }
    }

    private fun vehicleLabel(details: CaseDetails): String {
        val vehicle = listOf(details.vehicleMake, details.vehicleModel).filter { it.isNotBlank() }.joinToString(" ")
        return listOf(vehicle, details.vehicleYear).filter { it.isNotBlank() }.joinToString(" ").ifBlank { "Автомобиль без данных" }
    }

    private fun explanation(status: ScreeningStatus): String = when (status) {
        ScreeningStatus.COMPLETE -> "Суммы выплаты и стоимости ремонта сравнены; расчёт из справочника методики добавляется, когда цены доступны."
        ScreeningStatus.MANUAL_REVIEW -> "Сверка собрана, но вывод требует проверки: расчёт по единой методике (Положение ЦБ РФ № 755-П) и состав работ обязан подтвердить эксперт."
        ScreeningStatus.INSUFFICIENT -> "Данных дела недостаточно для сверки: не хватает фотографий повреждений либо сумм."
    }

    private fun String.toRubles(): Long? = trim().replace(" ", "").replace("\u00A0", "").toLongOrNull()

    companion object {
        private val REQUIRED_DOCUMENTS = listOf(
            DocumentKind.INSURANCE_CALCULATION,
            DocumentKind.INSPECTION_ACT,
        )
    }
}

/** Результат вызова CV-сервиса по всем кадрам запроса. */
data class AiBatchResult(
    val responses: List<AiAnalysisResponse>,
    val rejections: List<UploadedAttachment>,
    val notes: List<String>,
)
