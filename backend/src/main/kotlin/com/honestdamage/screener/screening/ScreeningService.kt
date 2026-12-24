package com.honestdamage.screener.screening

import com.honestdamage.screener.model.FindingSeverity
import com.honestdamage.screener.model.InsuranceType
import com.honestdamage.screener.model.ScreeningFinding
import com.honestdamage.screener.model.ScreeningReport
import com.honestdamage.screener.model.ScreeningStatus
import java.time.Clock
import java.time.Instant

/**
 * Сборка отчёта: `ScreeningReport` из вводных данных и результата AI-анализа.
 *
 * Граница ответственности (AGENTS.md «AI-конвейер»): CV отдаёт наблюдения, а статус,
 * суммы и сравнение — здесь. Сравнение — это арифметика над двумя числами, которые
 * ввёл пользователь (`repairEstimate − paidAmount`), а не вывод методики: недоплата
 * как заключение считается калькулятором (этап [8]), которого ещё нет, поэтому отчёт
 * называет разницу «разницей», а не «недоплатой».
 */
class ScreeningService(
    private val repository: ScreeningRepository,
    private val aiAnalysisService: AiAnalysisService,
    private val caseNumberGenerator: CaseNumberGenerator,
    private val clock: Clock = Clock.systemUTC(),
) {
    suspend fun analyze(input: ScreeningInput): ScreeningReport {
        val now = Instant.now(clock)
        val caseNumber = caseNumberGenerator.next()

        val report = when (val result = aiAnalysisService.analyze(input)) {
            is AiAnalysisResult.Complete -> completeReport(caseNumber, now, input, result)
            AiAnalysisResult.Unavailable ->
                placeholderReport(caseNumber, now, input, "AI-анализ не подключён")
            is AiAnalysisResult.Failed ->
                placeholderReport(caseNumber, now, input, result.reason)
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

    /**
     * AI отработал: в отчёте есть оценка (`aiAssessment`) и её пробелы, но нет рублей —
     * нормо-часы и износ считает калькулятор по `methodology_*`, а деньги требует
     * справочник средней стоимости ЗЧ и нормо-часа (гл. 6, ведёт РСА), которого в
     * репозитории нет.
     */
    private fun completeReport(
        caseNumber: String,
        createdAt: Instant,
        input: ScreeningInput,
        result: AiAnalysisResult.Complete,
    ): ScreeningReport {
        val paidAmount = parseAmount(input.details.paidAmount)
        val repairEstimate = parseAmount(input.details.repairEstimate)
        val rawDifference = if (paidAmount != null && repairEstimate != null) {
            repairEstimate - paidAmount
        } else {
            null
        }

        return ScreeningReport(
            caseNumber = caseNumber,
            createdAt = createdAt.toString(),
            status = when {
                rawDifference == null -> ScreeningStatus.INSUFFICIENT
                rawDifference <= 0.0 -> ScreeningStatus.NO_DIFFERENCE
                else -> ScreeningStatus.REVIEW
            },
            routeLabel = routeLabelOf(input),
            paidAmount = paidAmount,
            repairEstimate = repairEstimate,
            rawDifference = rawDifference,
            findings = result.findings,
            // Список обязательных документов по ОСАГО и КАСКО в репозитории не зафиксирован
            // (требования приложения 1 касаются снимков, а не документов), поэтому список
            // недостающего остаётся пустым: называть документ отсутствующим можно только
            // по зафиксированному требованию.
            missingDocuments = emptyList(),
            vehicleLabel = vehicleLabel(input.details),
            insuranceType = input.details.insuranceType,
            franchise = parseAmount(input.details.franchise),
            demoMode = false,
            explanation = "Оценка собрана CV-моделями по снимкам (этапы [0..3]); расчёт по единой " +
                "методике (этап [8]) не подключён, поэтому стоимости в рублях в отчёте нет. " +
                "Разница — арифметика двух сумм, введённых пользователем, а не заключение о недоплате. " +
                "Оценка ориентировочная и требует сверки экспертом.",
            aiAssessment = result.assessment,
        )
    }

    /**
     * AI не отработал: отчёт честно говорит, что ничего не распознавалось. Суммы
     * пользователя сохраняются как введённые, `rawDifference` остаётся `null` — без
     * распознавания сравнивать нечего, а `aiAssessment` тут не появляется вовсе.
     */
    private fun placeholderReport(
        caseNumber: String,
        createdAt: Instant,
        input: ScreeningInput,
        reason: String,
    ): ScreeningReport =
        ScreeningReport(
            caseNumber = caseNumber,
            createdAt = createdAt.toString(),
            status = ScreeningStatus.INSUFFICIENT,
            routeLabel = routeLabelOf(input),
            paidAmount = parseAmount(input.details.paidAmount),
            repairEstimate = parseAmount(input.details.repairEstimate),
            rawDifference = null,
            findings = listOf(
                ScreeningFinding(
                    id = "analysis-unavailable",
                    title = "AI-анализ не выполнен",
                    description = "Ответы и данные дела сохранены. Документы и фотографии не " +
                        "распознавались; оценка, сравнение сумм и рекомендации не сформированы. " +
                        "Причина: $reason",
                    severity = FindingSeverity.INFO,
                ),
            ),
            missingDocuments = emptyList(),
            vehicleLabel = vehicleLabel(input.details),
            insuranceType = input.details.insuranceType,
            franchise = parseAmount(input.details.franchise),
            demoMode = false,
            explanation = "AI-анализ не выполнен ($reason). Этот placeholder не является оценкой " +
                "страховой выплаты и не анализирует содержимое файлов.",
        )

    /**
     * Маршрут в отчёте — метка полиса и последний ответ опроса. В графе нет id узлов для
     * «маршрута» (`SurveyAnswer` несёт только `questionId`), поэтому здесь метка ответа,
     * а не восстановленный путь по графу.
     */
    private fun routeLabelOf(input: ScreeningInput): String {
        val insurance = when (input.details.insuranceType) {
            InsuranceType.OSAGO -> "ОСАГО"
            InsuranceType.CASCO -> "КАСКО"
        }
        val lastAnswer = input.answers.lastOrNull()?.label?.takeIf { it.isNotBlank() }
        return if (lastAnswer == null) insurance else "$insurance · $lastAnswer"
    }
}
