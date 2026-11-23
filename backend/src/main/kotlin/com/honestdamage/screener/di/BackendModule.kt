package com.honestdamage.screener.di

import com.honestdamage.screener.config.AppConfig
import com.honestdamage.screener.database.PostgresScreeningRepository
import com.honestdamage.screener.database.createDataSource
import com.honestdamage.screener.questionnaire.QuestionnaireService
import com.honestdamage.screener.screening.AiAnalysisService
import com.honestdamage.screener.screening.ScreeningRepository
import com.honestdamage.screener.screening.ScreeningService
import com.honestdamage.screener.screening.UnavailableAiAnalysisService
import kotlinx.serialization.json.Json
import org.koin.core.module.Module
import org.koin.dsl.module

fun backendModule(
    config: AppConfig,
    json: Json,
    repositoryOverride: ScreeningRepository?,
    aiAnalysisServiceOverride: AiAnalysisService?,
): Module =
    module {
        single { config }
        single { json }
        single { QuestionnaireService.load(get()) }
        single { QuestionnaireService(get()) }

        single { createDataSource(get()) }
        single<ScreeningRepository> {
            repositoryOverride ?: PostgresScreeningRepository(get(), get())
        }
        single<AiAnalysisService> {
            aiAnalysisServiceOverride ?: UnavailableAiAnalysisService()
        }
        single { ScreeningService(get(), get()) }
    }
