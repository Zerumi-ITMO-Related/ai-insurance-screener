package com.honestdamage.screener.screening

import com.honestdamage.screener.database.ScreeningRecord
import com.honestdamage.screener.database.ScreeningRepository
import com.honestdamage.screener.model.AIAssessment
import com.honestdamage.screener.model.AIDamageFinding
import com.honestdamage.screener.model.CaseDetails
import com.honestdamage.screener.model.DocumentKind
import com.honestdamage.screener.model.FindingSeverity
import com.honestdamage.screener.model.InsuranceType
import com.honestdamage.screener.model.RepairCostEstimate
import com.honestdamage.screener.model.ScreeningFinding
import com.honestdamage.screener.model.ScreeningReport
import com.honestdamage.screener.model.ScreeningStatus
import com.honestdamage.screener.model.SurveyAnswer
import com.honestdamage.screener.questionnaire.QuestionnaireService
import java.time.Clock
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import java.util.Locale

data class ScreeningInput(
    val answers: List<SurveyAnswer>,
    val details: CaseDetails,
    val attachments: List<UploadedAttachment>,
)

/**
 * Сборка отчёта: сверка ввода с требованиями приложения 1, вызов AI и сохранение кейса.
 *
 * Чисел, которых сервис не знает, в отчёте не появляется: сумма ремонта и износ — это
 * этап [8] (калькулятор по справочнику методики), а справочника средней стоимости ЗЧ и
 * нормо-часа (гл. 6, ведёт РСА) в репозитории нет, поэтому `repairCostEstimate` и
 * `wearPercent` остаются `null`. Разница `rawDifference` — арифметика двух сумм, введённых
 * пользователем, и она не называется недоплатой.
 */
class ScreeningService(
    private val repository: ScreeningRepository,
    private val questionnaireService: QuestionnaireService,
    private val aiAnalysisService: AiAnalysisService,
    private val caseNumberGenerator: CaseNumberGenerator,
    private val clock: Clock = Clock.systemUTC(),
) {
    suspend fun analyze(input: ScreeningInput): ScreeningReport {
        val validation = questionnaireService.validate(input.answers)

        val aiResult = aiAnalysisService.analyze(
            photos = input.attachments.filter { it.contentType.startsWith("image/") },
            skippedFiles = input.attachments.filterNot { it.contentType.startsWith("image/") },
            documentKinds = input.attachments.map { it.kind }.distinct(),
            details = input.details,
        )

        val findings = buildList {
            validation.findings.forEach { add(it.toScreeningFinding()) }
            aiResult.findings.forEach { add(it) }
        }
        val missingDocuments = missingDocumentKinds(input)

        val paidAmount = input.details.paidAmount.toAmount()
        val repairEstimate = input.details.repairEstimate.toAmount()
        val rawDifference = if (paidAmount != null && repairEstimate != null) {
            repairEstimate - paidAmount
        } else {
            null
        }

        val aiAssessment = when (aiResult) {
            is AiAnalysisResult.Complete -> aiResult.assessment
            // AI не настроен или не ответил: отчёт остаётся свёркой ввода, а не выводом
            // модели; статус обязан сказать об этом явно (см. decideStatus).
            is AiAnalysisResult.Unavailable -> null
        }

        val status = decideStatus(
            aiAvailable = aiAssessment != null,
            blockingFindings = findings.filter { it.severity == FindingSeverity.HIGH },
            rawDifference = rawDifference,
        )

        val report = ScreeningReport(
            caseNumber = caseNumberGenerator.newCaseNumber(),
            createdAt = DateTimeFormatter.ISO_INSTANT.now(clock),
            status = status,
            routeLabel = routeLabel(input),
            paidAmount = paidAmount,
            repairEstimate = repairEstimate,
            rawDifference = rawDifference,
            findings = findings,
            missingDocuments = missingDocuments,
            vehicleLabel = vehicleLabel(input.details),
            insuranceType = input.details.insuranceType,
            franchise = input.details.franchise.toAmount(),
            demoMode = false,
            explanation = explanation(status, aiAssessment, rawDifference),
            aiAssessment = aiAssessment,
        )

        repository.save(
            ScreeningRecord(
                caseNumber = report.caseNumber,
                createdAt = report.createdAt,
                answers = input.answers,
                caseDetails = input.details,
                attachmentKinds = input.attachments.map { it.kind },
                report = report,
            ),
        )

        return report
    }

    /**
     * Статус решает не модель: свёрка ввода и наличие результата AI.
     *
     * `INSUFFICIENT` — данных не хватает (снимков нет, требуемого документа нет, сумма не
     * введена, AI не ответил). `REVIEW` — свёрка собрана и требует взгляда эксперта.
     * `NO_DIFFERENCE` — введённые суммы равны; это равенство двух чисел пользователя, а не
     * вывод о корректности выплаты.
     */
    private fun decideStatus(
        aiAvailable: Boolean,
        blockingFindings: List<ScreeningFinding>,
        rawDifference: Double?,
    ): ScreeningStatus {
        if (!aiAvailable || blockingFindings.isNotEmpty() || rawDifference == null) {
            return ScreeningStatus.INSUFFICIENT
        }
        return if (rawDifference == 0.0) ScreeningStatus.NO_DIFFERENCE else ScreeningStatus.REVIEW
    }

    private fun missingDocumentKinds(input: ScreeningInput): List<DocumentKind> {
        val kinds = input.attachments.map { it.kind }.toSet()
        val required = when (input.details.insuranceType) {
            InsuranceType.OSAGO -> setOf(DocumentKind.ACCIDENT_REPORT, DocumentKind.ASSESSMENT)
            InsuranceType.KASKO -> setOf(DocumentKind.ASSESSMENT, DocumentKind.INVOICE)
        }
        return required.filterNot { it in kinds }.ifEmpty {
            // Требования приложения 1 по КАСКО не закрыты ни одним известным документом:
            // список обязательных документов для КАСКО в репозитории не зафиксирован.
            emptyList()
        }
    }

    private fun routeLabel(input: ScreeningInput): String {
        val route = input.answers.lastOrNull()?.routeId
        return if (input.details.insuranceType == InsuranceType.OSAGO) {
            "ОСАГО${route?.let { ", маршрут: $it" } ?: ""}"
        } else {
            "КАСКО${route?.let { ", маршрут: $it" } ?: ""}"
        }
    }

    private fun vehicleLabel(details: CaseDetails): String =
        listOf(details.vehicleMake, details.vehicleModel, details.vehicleYear)
            .filter { it.isNotBlank() }
            .joinToString(" ")

    private fun explanation(
        status: ScreeningStatus,
        aiAssessment: AIAssessment?,
        rawDifference: Double?,
    ): String = when (status) {
        ScreeningStatus.INSUFFICIENT ->
            "Сверки сумм нет: данных или результата AI не хватает. Нераспознанная деталь или " +
                "отсутствующий справочник дают null с явным finding, а не выдуманное число."
        ScreeningStatus.NO_DIFFERENCE ->
            "Введённая выплата равна введённой оценке ремонта. Это равенство двух чисел " +
                "пользователя, а не вывод о корректности выплаты страховой."
        ScreeningStatus.REVIEW ->
            "Оценка ориентировочная и требует проверки экспертом: расчёт по единой методике " +
                "(этап [8]) подключается отдельно, рубли без справочника средней стоимости " +
                "(гл. 6, ведёт РСА) не выводятся." +
            aiAssessment?.let { assessment ->
                val items = assessment.damageItems.orEmpty()
                val unresolved = items.count { it.status == AIDamageFindingStatus.unresolved }
                if (rawDifference != null) " Разница введённых сумм: ${formatAmount(rawDifference)} руб." else ""
            }.orEmpty()
    }

    private fun formatAmount(value: Double): String =
        String.format(Locale.ROOT, "%.2f", value)

    private fun String.toAmount(): Double? {
        val normalized = trim().replace(Regex("\\s"), "").replace(',', '.')
        val parsed = normalized.toDoubleOrNull() ?: return null
        return if (parsed.isFinite() && parsed >= 0) parsed else null
    }

    private fun ValidationFinding.toScreeningFinding(): ScreeningFinding = ScreeningFinding(
        id = id,
        title = title,
        description = description,
        severity = FindingSeverity.HIGH,
    )
}
