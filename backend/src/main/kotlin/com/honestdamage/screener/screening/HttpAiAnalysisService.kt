package com.honestdamage.screener.screening

import com.honestdamage.screener.model.DocumentKind
import com.honestdamage.screener.model.FindingSeverity
import com.honestdamage.screener.model.RulerCalibration
import com.honestdamage.screener.model.ScreeningFinding
import io.ktor.client.HttpClient
import io.ktor.client.engine.cio.CIO
import io.ktor.client.plugins.HttpTimeout
import io.ktor.client.request.forms.MultiPartFormDataContent
import io.ktor.client.request.post
import io.ktor.client.request.setBody
import io.ktor.client.statement.HttpResponse
import io.ktor.client.statement.bodyAsText
import io.ktor.http.Headers
import io.ktor.http.HttpHeaders
import io.ktor.http.content.PartData
import kotlinx.io.Buffer
import kotlinx.serialization.json.Json
import java.util.concurrent.TimeUnit

/**
 * CV-микросервис за HTTP: `POST /analyze` с одним снимком на вызов.
 *
 * Снимки перебираются последовательно — инференс на MacBook Air M1 идёт один процесс
 * за раз (AGENTS.md), параллельные вызовы дали бы только swap вместо ускорения.
 * Частичный результат лучше пустого: снимки, которые сервис не обработал, попадают в
 * отчёт finding'ом, а не молча теряются.
 */
class HttpAiAnalysisService(
    baseUrl: String,
    timeoutSeconds: Int,
    private val client: HttpClient = HttpClient(CIO) {
        install(HttpTimeout) {
            requestTimeoutMillis = TimeUnit.SECONDS.toMillis(timeoutSeconds.toLong())
            connectTimeoutMillis = TimeUnit.SECONDS.toMillis(10)
        }
    },
) : AiAnalysisService, AutoCloseable {
    private val endpoint = baseUrl.trim().trimEnd('/') + "/analyze"

    override suspend fun analyze(input: ScreeningInput): AiAnalysisResult {
        val photos = input.attachments.filter { it.isImage() }
        val skipped = input.attachments.filterNot { it.isImage() }
        if (photos.isEmpty()) {
            return AiAnalysisResult.Failed(
                "нет снимков для CV: ни одно вложение не имеет MIME типа image/*",
            )
        }

        val analyzed = mutableListOf<AnalyzedPhoto>()
        val failures = mutableListOf<Pair<String, String>>()
        for (photo in photos) {
            try {
                analyzed += AnalyzedPhoto(photo, analyzeOne(photo))
            } catch (error: AiCallException) {
                failures += photo.name to error.message.orEmpty()
            }
        }

        if (analyzed.isEmpty()) {
            return AiAnalysisResult.Failed(
                "CV-сервис не обработал ни одного снимка: " + failures.joinToString("; ") { (name, reason) -> "$name — $reason" },
            )
        }

        val complete = CvAssessmentBuilder.build(
            analyzed = analyzed,
            skippedFiles = skipped,
            documentKinds = input.attachments
                .filter { it.kind != DocumentKind.DAMAGE_PHOTOS }
                .map { it.kind }
                .distinct(),
        )
        if (failures.isEmpty()) return complete

        return complete.copy(
            findings = complete.findings + ScreeningFinding(
                id = "cv-partial",
                title = "Часть снимков не обработана",
                description = failures.joinToString("; ") { (name, reason) -> "$name — $reason" },
                severity = FindingSeverity.MEDIUM,
            ),
        )
    }

    private suspend fun analyzeOne(attachment: UploadedAttachment): AiAnalyzeResponseWire {
        val response: HttpResponse = try {
            client.post(endpoint) {
                setBody(multipartOf(attachment))
            }
        } catch (error: Exception) {
            throw AiCallException("запрос к $endpoint не выполнен: ${error.message ?: error::class.simpleName}")
        }

        val body = response.bodyAsText()
        if (response.status.value !in 200..299) {
            throw AiCallException("${response.status.value}: ${errorReasonOf(body)}")
        }

        return try {
            AI_JSON.decodeFromString(AiAnalyzeResponseWire.serializer(), body)
        } catch (error: Exception) {
            throw AiCallException("ответ сервиса не декодирован как AiAnalyzeResponseWire: ${error.message}")
        }
    }

    /**
     * `POST /analyze` принимает поле `file` (`UploadFile` в FastAPI) и необязательное
     * текстовое поле `ruler` (JSON калибровки по линейке), поэтому части собираются
     * вручную: DSL `formData` кладёт `Content-Disposition` без `filename`, и FastAPI
     * увидел бы обычное поле формы вместо загружаемого файла.
     *
     * Калибровка уходит только вместе с тем снимком, к которому она отмечена, — иначе
     * площадь одного кадра считалась бы по линейке другого.
     */
    private fun multipartOf(attachment: UploadedAttachment): MultiPartFormDataContent {
        val parts = mutableListOf<PartData>(
            PartData.BinaryItem(
                provider = { Buffer().apply { write(attachment.bytes) } },
                dispose = { },
                partHeaders = Headers.build {
                    append(
                        HttpHeaders.ContentDisposition,
                        "form-data; name=\"file\"; filename=\"${safeFileName(attachment.name)}\"",
                    )
                    append(HttpHeaders.ContentType, attachment.contentType)
                },
            ),
        )
        attachment.ruler?.let { ruler ->
            parts += PartData.FormItem(
                value = RULER_JSON.encodeToString(RulerCalibration.serializer(), ruler),
                dispose = { },
                partHeaders = Headers.build {
                    append(HttpHeaders.ContentDisposition, "form-data; name=\"ruler\"")
                },
            )
        }
        return MultiPartFormDataContent(parts)
    }

    /** Имя файла уходит в заголовок, поэтому кавычки и переводы строк из него вырезаются. */
    private fun safeFileName(name: String): String =
        name.replace(Regex("[\"\\r\\n]"), "_").ifBlank { "image" }

    /** Envelope FastAPI `{detail: {code, message}}`; у 422 `detail` — список, он берётся как текст. */
    private fun errorReasonOf(body: String): String {
        val decoded = runCatching { AI_JSON.decodeFromString(AiErrorWire.serializer(), body) }.getOrNull()
        val reason = decoded?.detail?.let { "${it.code}: ${it.message}" } ?: body
        return reason.replace('\n', ' ').take(300)
    }

    override fun close() = client.close()

    private class AiCallException(message: String) : Exception(message)
}

/** Ответы AI-сервиса декодируются своим конфигом — см. комментарий в `AiWireModels.kt`. */
private val AI_JSON = Json {
    ignoreUnknownKeys = true
    explicitNulls = false
}

/** Калибровка сериализуется в поле `ruler` числами — Python читает те же имена ключей. */
private val RULER_JSON = Json {
    explicitNulls = true
}

private fun UploadedAttachment.isImage(): Boolean = contentType.startsWith("image/")
