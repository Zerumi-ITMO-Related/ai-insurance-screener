package com.honestdamage.screener.screening

import com.honestdamage.screener.model.AIAssessment
import com.honestdamage.screener.model.ScreeningFinding

/**
 * Связь backend'а с AI-микросервисом (`ai/service/app.py`).
 *
 * Граница ответственности зафиксирована в AGENTS.md: CV-сервис отдаёт **наблюдения**
 * (тип повреждения, деталь, связка по IoU, площадь в пикселях) и явные blockers,
 * но не деньги. Эта сумма — этап [8], детерминированный калькулятор по справочнику
 * `methodology_*`, — в репозитории ещё не реализована, поэтому ни один путь здесь
 * не выдавает стоимость ремонта: нераспознанное отдаёт `null` с finding.
 */
interface AiAnalysisService {
    suspend fun analyze(input: ScreeningInput): AiAnalysisResult
}

sealed interface AiAnalysisResult {
    /**
     * CV-сервис отработал хотя бы на одном снимке. Отчёт собирает `ScreeningService`:
     * суммы и статус дела — его ответственность, здесь только оценка и её пробелы.
     */
    data class Complete(
        val assessment: AIAssessment,
        val findings: List<ScreeningFinding>,
    ) : AiAnalysisResult

    /** AI-микросервис не подключён (`AI_SERVICE_URL` не задан): отчёт остаётся placeholder'ом. */
    object Unavailable : AiAnalysisResult

    /**
     * AI-микросервис подключён, но ответа нет или он отклонён. Причина обязательна:
     * отчёт обязан сказать, что именно не сработало, а не молча вернуть placeholder.
     */
    data class Failed(val reason: String) : AiAnalysisResult
}
