package com.honestdamage.screener.screening

import com.honestdamage.screener.config.AppConfig
import com.honestdamage.screener.model.AttachmentMetadata
import com.honestdamage.screener.model.CaseDetails
import com.honestdamage.screener.model.DocumentKind
import com.honestdamage.screener.model.SurveyAnswer
import io.ktor.http.ContentType
import io.ktor.http.HttpHeaders
import io.ktor.http.HttpStatusCode
import io.ktor.http.content.PartData
import io.ktor.server.application.ApplicationCall
import io.ktor.server.request.contentType
import io.ktor.server.request.receiveMultipart
import io.ktor.utils.io.readBuffer
import kotlinx.serialization.SerializationException
import kotlinx.serialization.json.Json

private const val MAX_JSON_FIELD_BYTES = 1024 * 1024
private const val MAX_ANSWERS = 100
private const val MAX_TEXT_LENGTH = 2_000
// Потолка в методике нет; 1 000 000 км отсекает явные опечатки ввода, не отклоняя
// реальные пробеги. Значение выше потолка → 400, а не «пренебрегаем».
private const val MAX_MILEAGE_KM = 1_000_000
// Калибровка по линейке: потолки отсекают опечатки ввода, а не реальные узловые снимки.
// 200 см длиннее любой линейки, которую кладут вплотную к детали (приложение 1 к п. 46),
// 20 000 px выше любого снимка с телефона.
private const val MIN_RULER_CM = 1.0
private const val MAX_RULER_CM = 200.0
private const val MAX_IMAGE_PX = 20_000
private val ALLOWED_MEDIA_TYPES = setOf(
    "application/pdf",
    "image/jpeg",
    "image/png",
    "image/webp",
)

suspend fun parseScreeningMultipart(
    call: ApplicationCall,
    config: AppConfig,
    json: Json,
): ScreeningInput {
    if (!call.request.contentType().match(ContentType.MultiPart.FormData)) {
        throw ApiException(
            HttpStatusCode.UnsupportedMediaType,
            "multipart_required",
            "Expected multipart/form-data.",
        )
    }

    val declaredLength = call.request.headers[HttpHeaders.ContentLength]?.toLongOrNull()
    if (declaredLength != null && declaredLength > config.maxRequestBytes) {
        throw payloadTooLarge()
    }

    val fields = mutableMapOf<String, String>()
    val uploadedFiles = mutableListOf<ParsedFile>()
    var receivedBytes = 0L

    val multipart = call.receiveMultipart(formFieldLimit = MAX_JSON_FIELD_BYTES.toLong())
    while (true) {
        val part = multipart.readPart() ?: break
        try {
            val partName = part.name ?: throw invalidRequest("Multipart parts must have a field name.")
            when (part) {
                is PartData.FormItem -> {
                    if (partName !in setOf("answers", "details", "attachments")) {
                        throw invalidRequest("Unexpected multipart field '$partName'.")
                    }
                    if (fields.containsKey(partName)) {
                        throw invalidRequest("Multipart field '$partName' must appear only once.")
                    }
                    val fieldBytes = part.value.toByteArray(Charsets.UTF_8).size
                    if (fieldBytes > MAX_JSON_FIELD_BYTES) {
                        throw payloadTooLarge("A JSON field exceeds the 1 MiB limit.")
                    }
                    receivedBytes += fieldBytes
                    if (receivedBytes > config.maxRequestBytes) throw payloadTooLarge()
                    fields[partName] = part.value
                }

                is PartData.FileItem -> {
                    if (partName != "files") {
                        throw invalidRequest("Files must use the 'files' multipart field.")
                    }
                    if (uploadedFiles.size >= config.maxFiles) {
                        throw payloadTooLarge("At most ${config.maxFiles} files are allowed.")
                    }
                    val fileName = part.originalFileName?.takeIf(String::isNotBlank)
                        ?: throw invalidRequest("Every uploaded file must have a filename.")
                    if (fileName.length > 255) {
                        throw invalidRequest("Filenames must not exceed 255 characters.")
                    }
                    val mediaType = part.contentType?.toString()?.substringBefore(';')?.trim()?.lowercase()
                        ?.takeIf { it in ALLOWED_MEDIA_TYPES }
                    if (mediaType == null) {
                        throw ApiException(
                            HttpStatusCode.UnsupportedMediaType,
                            "unsupported_file_type",
                            "Only PDF, JPEG, PNG, and WebP files are supported.",
                        )
                    }
                    val content = part.provider().readBuffer(config.maxFileBytes + 1)
                    val size = content.size
                    val bytes = try {
                        if (size == 0L) throw invalidRequest("Empty files are not allowed.")
                        if (size > config.maxFileBytes) {
                            throw payloadTooLarge("Each file exceeds the configured per-file limit.")
                        }
                        ByteArray(size.toInt()).also { fileBytes ->
                            // readAtMostTo заполняет не более одного сегмента буфера: на файле
                            // в несколько сегментов один вызов отдаёт часть байт, и файл
                            // считался бы обрезанным. Дочитываем до конца, а не надеемся на один вызов.
                            var offset = 0
                            while (offset < fileBytes.size) {
                                val bytesRead = content.readAtMostTo(fileBytes, offset, fileBytes.size)
                                if (bytesRead <= 0) {
                                    throw IllegalStateException(
                                        "Could not read the complete uploaded file: expected $size bytes, read $offset.",
                                    )
                                }
                                offset += bytesRead
                            }
                        }
                    } finally {
                        content.close()
                    }
                    receivedBytes += size
                    if (receivedBytes > config.maxRequestBytes) throw payloadTooLarge()
                    uploadedFiles += ParsedFile(fileName, mediaType, bytes)
                }

                else -> throw invalidRequest("Unsupported multipart part.")
            }
        } finally {
            part.release()
        }
    }

    val answers = decodeField<List<SurveyAnswer>>(json, fields, "answers")
    val details = decodeField<CaseDetails>(json, fields, "details")
    val attachments = decodeField<List<AttachmentMetadata>>(json, fields, "attachments")

    if (answers.size > MAX_ANSWERS) {
        throw invalidRequest("At most $MAX_ANSWERS questionnaire answers are allowed.")
    }
    answers.forEach { answer ->
        if (answer.questionId.isBlank() || answer.value.isBlank()) {
            throw invalidRequest("Question IDs and answer values must not be blank.")
        }
        if (listOf(answer.questionId, answer.questionTitle, answer.value, answer.label)
                .any { it.length > MAX_TEXT_LENGTH }
        ) {
            throw invalidRequest("Questionnaire answer text is too long.")
        }
    }
    if (uploadedFiles.size != attachments.size) {
        throw invalidRequest("The number of uploaded files must match the attachments metadata.")
    }
    if (uploadedFiles.map { it.name } != attachments.map { it.name }) {
        throw invalidRequest("Uploaded file order and attachments metadata do not match.")
    }
    if (attachments.any { it.name.isBlank() || it.name.length > 255 }) {
        throw invalidRequest("Attachment names must contain 1 to 255 characters.")
    }
    validateRulers(attachments)
    validateDetails(details)

    return ScreeningInput(
        answers = answers,
        details = details,
        attachments = uploadedFiles.zip(attachments) { file, metadata ->
            UploadedAttachment(
                name = metadata.name,
                kind = metadata.kind,
                contentType = file.contentType,
                bytes = file.bytes,
                ruler = metadata.ruler,
            )
        },
    )
}

private data class ParsedFile(
    val name: String,
    val contentType: String,
    val bytes: ByteArray,
)

private inline fun <reified T> decodeField(
    json: Json,
    fields: Map<String, String>,
    name: String,
): T {
    val value = fields[name] ?: throw invalidRequest("Required multipart field '$name' is missing.")
    return try {
        json.decodeFromString<T>(value)
    } catch (exception: SerializationException) {
        throw invalidRequest("Multipart field '$name' contains invalid JSON or does not match the API schema.")
    }
}

private fun validateDetails(details: CaseDetails) {
    if (details.vehicleMake.isBlank() || details.vehicleModel.isBlank()) {
        throw invalidRequest("Vehicle make and model are required.")
    }
    if (listOf(
            details.insurer,
            details.paidAmount,
            details.repairEstimate,
            details.vehicleMake,
            details.vehicleModel,
            details.vehicleYear,
            details.franchise,
        ).any { it.length > MAX_TEXT_LENGTH }
    ) {
        throw invalidRequest("Case details contain a field that is too long.")
    }
    if (details.damages.size > 50 || details.damages.any { it.length > 255 }) {
        throw invalidRequest("The damages list is invalid.")
    }
    listOf(details.paidAmount, details.repairEstimate, details.franchise).forEach { amount ->
        if (amount.isNotBlank()) {
            val normalized = amount.replace(Regex("\\s"), "").replace(',', '.')
            val parsed = normalized.toDoubleOrNull()
            if (parsed == null || !parsed.isFinite() || parsed < 0) {
                throw invalidRequest("Amounts must be non-negative numbers.")
            }
        }
    }
    details.mileageKm?.let { mileage ->
        if (mileage < 0 || mileage > MAX_MILEAGE_KM) {
            throw invalidRequest("Mileage must be a whole number of kilometres within 0..$MAX_MILEAGE_KM.")
        }
    }
}

/**
 * Калибровка по масштабной линейке (приложение 1 к п. 46). Проверяется только ввод:
 * применимость к кадру CV проверяет `RulerArea` там, где известны размеры кадра.
 * Отклонение — 400, а не «молча игнорируем линейку»: отмеченная линейка, которую
 * сервис не применил, читатель принимает за измерение.
 */
private fun validateRulers(attachments: List<AttachmentMetadata>) {
    attachments.forEach { metadata ->
        val ruler = metadata.ruler ?: return@forEach
        if (metadata.kind != DocumentKind.DAMAGE_PHOTOS) {
            throw invalidRequest("Ruler calibration is only accepted on damage photos.")
        }
        if (!ruler.lengthCm.isFinite() || ruler.lengthCm < MIN_RULER_CM || ruler.lengthCm > MAX_RULER_CM) {
            throw invalidRequest("Ruler length must be a number of centimeters within $MIN_RULER_CM..$MAX_RULER_CM.")
        }
        if (ruler.imageWidthPx <= 0 || ruler.imageHeightPx <= 0 ||
            ruler.imageWidthPx > MAX_IMAGE_PX || ruler.imageHeightPx > MAX_IMAGE_PX
        ) {
            throw invalidRequest("Ruler image dimensions must be whole pixels within 1..$MAX_IMAGE_PX.")
        }
        if (listOf(ruler.fromX, ruler.fromY, ruler.toX, ruler.toY).any { !it.isFinite() }) {
            throw invalidRequest("Ruler endpoints must be finite numbers.")
        }
        if (ruler.fromX < 0 || ruler.fromX > ruler.imageWidthPx ||
            ruler.fromY < 0 || ruler.fromY > ruler.imageHeightPx ||
            ruler.toX < 0 || ruler.toX > ruler.imageWidthPx ||
            ruler.toY < 0 || ruler.toY > ruler.imageHeightPx
        ) {
            throw invalidRequest("Ruler endpoints must lie inside the image.")
        }
        if (RulerArea.spanPx(ruler) < RulerArea.MIN_RULER_PX) {
            throw invalidRequest(
                "Ruler endpoints are too close: mark at least ${RulerArea.MIN_RULER_PX.toInt()} px of the ruler.",
            )
        }
    }
}

private fun invalidRequest(message: String): ApiException =
    ApiException(HttpStatusCode.BadRequest, "invalid_request", message)

private fun payloadTooLarge(message: String = "Request exceeds the configured upload limits."): ApiException =
    ApiException(HttpStatusCode.PayloadTooLarge, "payload_too_large", message)
