package com.honestdamage.screener.questionnaire

import com.honestdamage.screener.model.QuestionnaireFlow
import kotlinx.serialization.json.Json

class QuestionnaireService(
    private val flow: QuestionnaireFlow,
) {
    fun getFlow(): QuestionnaireFlow = flow

    companion object {
        fun load(json: Json): QuestionnaireFlow {
            val resource = QuestionnaireService::class.java.getResourceAsStream("/questionnaire.json")
                ?: error("questionnaire.json resource is missing")
            return resource.bufferedReader().use { reader ->
                json.decodeFromString<QuestionnaireFlow>(reader.readText())
            }
        }
    }
}
