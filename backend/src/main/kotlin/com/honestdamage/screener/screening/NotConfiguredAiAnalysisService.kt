package com.honestdamage.screener.screening

/**
 * AI-сервис не настроен (`AI_SERVICE_URL` не задан).
 *
 * Этот сервис намеренно ничего не читает из вложений и не возвращает ни одной позиции:
 * `Unavailable` заставляет `ScreeningService` собрать placeholder-отчёт с явным текстом
 * «AI-анализ не подключён». Правил методики он тоже не применяет — иначе в отчёте
 * появились бы числа, которых никто не считал (AGENTS.md «никогда не выдаёт выдуманное число»).
 */
class NotConfiguredAiAnalysisService : AiAnalysisService {
    override suspend fun analyze(input: ScreeningInput): AiAnalysisResult = AiAnalysisResult.Unavailable
}
