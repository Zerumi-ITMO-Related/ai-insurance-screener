package com.honestdamage.screener.routing

import com.honestdamage.screener.config.AppConfig
import com.honestdamage.screener.model.ApiError
import com.honestdamage.screener.model.ErrorEnvelope
import com.honestdamage.screener.questionnaire.QuestionnaireService
import com.honestdamage.screener.screening.ApiException
import com.honestdamage.screener.screening.ScreeningService
import com.honestdamage.screener.screening.parseScreeningMultipart
import io.ktor.server.application.ApplicationCall
import io.ktor.server.response.respond
import io.ktor.server.routing.Route
import io.ktor.server.routing.get
import io.ktor.server.routing.post
import io.ktor.server.routing.route
import kotlinx.serialization.json.Json

fun Route.apiRoutes(
    config: AppConfig,
    json: Json,
    questionnaireService: QuestionnaireService,
    screeningService: ScreeningService,
) {
    route("/api") {
        get("/questionnaire") {
            call.respond(questionnaireService.getFlow())
        }

        post("/screenings/analyze") {
            val input = parseScreeningMultipart(call, config, json)
            call.respond(screeningService.analyze(input))
        }
    }
}

suspend fun ApplicationCall.respondError(exception: ApiException) {
    respond(
        exception.status,
        ErrorEnvelope(ApiError(code = exception.code, message = exception.message)),
    )
}
