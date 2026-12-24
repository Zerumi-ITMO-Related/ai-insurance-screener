package com.honestdamage.screener

import com.honestdamage.screener.config.AppConfig
import com.honestdamage.screener.database.migrateDatabase
import com.honestdamage.screener.di.backendModule
import com.honestdamage.screener.routing.apiRoutes
import com.honestdamage.screener.routing.respondError
import com.honestdamage.screener.screening.ApiException
import com.honestdamage.screener.screening.AiAnalysisService
import com.honestdamage.screener.screening.ScreeningRepository
import com.honestdamage.screener.model.ApiError
import com.honestdamage.screener.model.ErrorEnvelope
import com.zaxxer.hikari.HikariDataSource
import io.ktor.http.HttpHeaders
import io.ktor.http.HttpMethod
import io.ktor.http.HttpStatusCode
import io.ktor.serialization.kotlinx.json.json
import io.ktor.server.application.Application
import io.ktor.server.application.ApplicationStopped
import io.ktor.server.application.install
import io.ktor.server.application.log
import io.ktor.server.engine.embeddedServer
import io.ktor.server.netty.Netty
import io.ktor.server.plugins.calllogging.CallLogging
import io.ktor.server.plugins.cors.routing.CORS
import io.ktor.server.plugins.statuspages.StatusPages
import io.ktor.server.plugins.statuspages.exception
import io.ktor.server.response.respond
import io.ktor.server.routing.get
import io.ktor.server.routing.routing
import kotlinx.serialization.SerializationException
import kotlinx.serialization.json.Json
import org.koin.ktor.plugin.Koin
import org.koin.ktor.ext.getKoin
import org.koin.logger.slf4jLogger
import java.io.IOException

fun main() {
    val config = AppConfig.fromEnvironment()
    embeddedServer(Netty, host = config.host, port = config.port) {
        module(config)
    }.start(wait = true)
}

fun Application.module(
    config: AppConfig = AppConfig.fromEnvironment(),
    repositoryOverride: ScreeningRepository? = null,
    aiAnalysisServiceOverride: AiAnalysisService? = null,
) {
    val json = Json {
        ignoreUnknownKeys = false
        explicitNulls = true
    }

    install(Koin) {
        slf4jLogger()
        modules(
            backendModule(
                config = config,
                json = json,
                repositoryOverride = repositoryOverride,
                aiAnalysisServiceOverride = aiAnalysisServiceOverride,
            ),
        )
    }
    if (repositoryOverride == null) {
        val dataSource = getKoin().get<HikariDataSource>()
        migrateDatabase(dataSource)
        this@module.monitor.subscribe(ApplicationStopped) {
            dataSource.close()
        }
    }

    install(CallLogging)
    install(io.ktor.server.plugins.contentnegotiation.ContentNegotiation) {
        json(json)
    }
    install(StatusPages) {
        exception<ApiException> { call, cause ->
            call.respondError(cause)
        }
        exception<SerializationException> { call, _ ->
            call.respond(
                HttpStatusCode.BadRequest,
                ErrorEnvelope(ApiError("invalid_json", "Request body contains invalid JSON.")),
            )
        }
        exception<IOException> { call, cause ->
            if (cause.message?.contains("Multipart content length exceeds limit") == true) {
                call.respond(
                    HttpStatusCode.PayloadTooLarge,
                    ErrorEnvelope(ApiError("payload_too_large", "A JSON field exceeds the 1 MiB limit.")),
                )
            } else {
                this@module.log.error("Request body could not be read", cause)
                call.respond(
                    HttpStatusCode.InternalServerError,
                    ErrorEnvelope(ApiError("internal_error", "The request body could not be read.")),
                )
            }
        }
        exception<Throwable> { call, cause ->
            this@module.log.error("Unhandled request error", cause)
            call.respond(
                HttpStatusCode.InternalServerError,
                ErrorEnvelope(ApiError("internal_error", "An unexpected server error occurred.")),
            )
        }
    }

    val koin = getKoin()
    routing {
        install(CORS) {
            config.corsAllowedHosts.forEach { host ->
                allowHost(host, schemes = listOf("http", "https"))
            }
            allowMethod(HttpMethod.Get)
            allowMethod(HttpMethod.Post)
            allowMethod(HttpMethod.Options)
            allowHeader(HttpHeaders.Accept)
            allowHeader(HttpHeaders.ContentType)
        }
        get("/health") {
            call.respond(mapOf("status" to "ok"))
        }
        apiRoutes(
            config = config,
            json = json,
            questionnaireService = koin.get(),
            screeningService = koin.get(),
        )
    }
}
