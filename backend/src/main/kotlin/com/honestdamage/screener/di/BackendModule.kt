package com.honestdamage.screener.di

import com.honestdamage.screener.config.AppConfig
import com.honestdamage.screener.database.PostgresScreeningRepository
import com.honestdamage.screener.database.createDataSource
import com.honestdamage.screener.questionnaire.QuestionnaireService
import com.honestdamage.screener.screening.AiAnalysisService
import com.honestdamage.screener.screening.CaseNumberGenerator
import com.honestdamage.screener.screening.HttpAiAnalysisService
import com.honestdamage.screener.screening.NotConfiguredAiAnalysisService
import com.honestdamage.screener.screening.ScreeningRepository
import com.honestdamage.screener.screening.ScreeningService
import com.honestdamage.screener.screening.UUIDCaseNumberGenerator
import com.zaxxer.hikari.HikariDataSource
import kotlinx.serialization.json.Json
import org.koin.core.module.Module
import org.koin.dsl.module

/** Причина, с которой отчёт остаётся честным, когда AI-сервис не настроен. */
const val AI_NOT_CONFIGURED_REASON = "AI-анализ не подключён"

/**
 * Один экран — один модуль Koin (`CONTRIBUTING.md`), без `startKoin` внутри модуля.
 *
 * AI подключается только когда задан `AI_SERVICE_URL`: без него сервис отдаёт
 * `Unavailable`, и отчёт говорит «AI-анализ не подключён» вместо выдуманных чисел.
 * Порядок вызова фиксирован: `HttpAiAnalysisService.analyze()` → CV-наблюдения →
 * `CvAssessmentBuilder` (обязан отдать `null` вместо суммы) → `PostgresScreeningRepository.save()`.
 *
 * Переопределения — для тестов: in-memory репозиторий и stub AI-сервиса подставляют
 * тем же методом, без отдельного wiring-графа.
 */
fun backendModule(
    config: AppConfig,
    json: Json,
    repositoryOverride: ScreeningRepository? = null,
    aiAnalysisServiceOverride: AiAnalysisService? = null,
): Module = module {
    single { config }
    single { json }
    single<HikariDataSource> { createDataSource(config) }
    single { QuestionnaireService(QuestionnaireService.load(json)) }
    single<ScreeningRepository> {
        repositoryOverride ?: PostgresScreeningRepository(get(), get())
    }
    single<AiAnalysisService> {
        aiAnalysisServiceOverride ?: if (config.aiServiceUrl.isBlank()) {
            NotConfiguredAiAnalysisService(AI_NOT_CONFIGURED_REASON)
        } else {
            HttpAiAnalysisService(config.aiServiceUrl, config.aiTimeoutMs)
        }
    }
    single<CaseNumberGenerator> { UUIDCaseNumberGenerator() }
    single { ScreeningService(get(), get(), get(), get()) }
}
