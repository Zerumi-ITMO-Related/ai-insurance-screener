package com.honestdamage.screener.screening

import com.honestdamage.screener.model.FindingSeverity
import com.honestdamage.screener.model.ScreeningFinding
import com.honestdamage.screener.model.ScreeningReport
import com.honestdamage.screener.model.ScreeningStatus
import java.time.Clock
import java.time.Instant
import java.util.UUID

class ScreeningService(
    private val repository: ScreeningRepository,
    private val aiAnalysisService: AiAnalysisService,
    private val clock: Clock = Clock.systemUTC(),
) {
    suspend fun analyze(input: ScreeningInput): ScreeningReport {
        val now = Instant.now(clock)
        val caseNumber = "CASE-${UUID.randomUUID().toString().take(8).uppercase()}"
        val report = when (val result = aiAnalysisService.analyze(input)) {
            is AiAnalysisResult.Complete -> result.report
            AiAnalysisResult.Unavailable -> unavailableReport(caseNumber, now, input)
        }

        repository.save(
            ScreeningCaseRecord(
                report = report,
                answers = input.answers,
                details = input.details,
                attachmentKinds = input.attachments.map { it.kind },
            ),
        )
        return report
    }

    private fun unavailableReport(
        caseNumber: String,
        createdAt: Instant,
        input: ScreeningInput,
    ): ScreeningReport =
        ScreeningReport(
            caseNumber = caseNumber,
            createdAt = createdAt.toString(),
            status = ScreeningStatus.INSUFFICIENT,
            routeLabel = "AI-анализ пока недоступен",
            paidAmount = parseAmount(input.details.paidAmount),
            repairEstimate = parseAmount(input.details.repairEstimate),
            rawDifference = null,
            findings = listOf(
                ScreeningFinding(
                    id = "analysis-unavailable",
                    title = "AI-анализ пока не подключён",
                    description = "Ответы и данные дела сохранены. Документы и фотографии не распознавались; оценка, сравнение сумм и рекомендации не сформированы.",
                    severity = FindingSeverity.INFO,
                ),
            ),
            missingDocuments = emptyList(),
            vehicleLabel = listOf(input.details.vehicleMake, input.details.vehicleModel)
                .filter(String::isNotBlank)
                .joinToString(" ")
                .ifBlank { "Автомобиль не указан" },
            insuranceType = input.details.insuranceType,
            franchise = parseAmount(input.details.franchise),
            demoMode = false,
            explanation = "AI-микросервис пока не подключён. Этот placeholder не является оценкой страховой выплаты и не анализирует содержимое файлов.",
        )

    private fun parseAmount(value: String): Double? {
        if (value.isBlank()) return null
        val normalized = value.replace(Regex("\\s"), "").replace(',', '.')
        return normalized.toDoubleOrNull()?.takeIf { it.isFinite() && it >= 0 }
    }
}
