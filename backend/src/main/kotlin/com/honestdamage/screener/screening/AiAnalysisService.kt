package com.honestdamage.screener.screening

import com.honestdamage.screener.model.ScreeningReport

sealed interface AiAnalysisResult {
    data class Complete(val report: ScreeningReport) : AiAnalysisResult

    data object Unavailable : AiAnalysisResult
}

interface AiAnalysisService {
    suspend fun analyze(input: ScreeningInput): AiAnalysisResult
}

class UnavailableAiAnalysisService : AiAnalysisService {
    override suspend fun analyze(input: ScreeningInput): AiAnalysisResult =
        AiAnalysisResult.Unavailable
}
