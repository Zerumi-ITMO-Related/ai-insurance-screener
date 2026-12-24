package com.honestdamage.screener

import com.honestdamage.screener.config.AppConfig
import com.honestdamage.screener.model.AttachmentMetadata
import com.honestdamage.screener.model.CaseDetails
import com.honestdamage.screener.model.DocumentKind
import com.honestdamage.screener.model.InsuranceType
import com.honestdamage.screener.model.QuestionnaireFlow
import com.honestdamage.screener.model.RulerCalibration
import com.honestdamage.screener.model.ScreeningReport
import com.honestdamage.screener.model.ScreeningStatus
import com.honestdamage.screener.model.SurveyAnswer
import com.honestdamage.screener.model.VehicleCategory
import com.honestdamage.screener.screening.ScreeningCaseRecord
import com.honestdamage.screener.screening.ScreeningRepository
import com.honestdamage.screener.screening.ScreeningInput
import com.honestdamage.screener.screening.AiAnalysisService
import com.honestdamage.screener.screening.AiAnalysisResult
import io.ktor.client.request.get
import io.ktor.client.request.post
import io.ktor.client.request.setBody
import io.ktor.client.statement.bodyAsText
import io.ktor.http.ContentDisposition
import io.ktor.http.ContentType
import io.ktor.http.Headers
import io.ktor.http.HttpHeaders
import io.ktor.http.HttpStatusCode
import io.ktor.client.request.forms.MultiPartFormDataContent
import io.ktor.client.request.forms.formData
import io.ktor.server.testing.testApplication
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

class ApiRoutesTest {
    @Test
    fun `questionnaire endpoint serves the backend graph`() = testApplication {
        val repository = RecordingRepository()
        application {
            module(
                config = testConfig(),
                repositoryOverride = repository,
            )
        }

        val response = client.get("/api/questionnaire")
        val flow = Json.decodeFromString<QuestionnaireFlow>(response.bodyAsText())

        assertEquals(HttpStatusCode.OK, response.status)
        assertEquals("1.0", flow.schemaVersion)
        assertEquals("where", flow.startNodeId)
        assertTrue(flow.nodes.containsKey("complete"))
        flow.nodes.values.forEach { node ->
            node.next?.let { next ->
                assertNotNull(flow.nodes[next], "Unknown next node '$next' from '${node.id}'.")
            }
            node.transitions?.values?.forEach { next ->
                assertNotNull(flow.nodes[next], "Unknown transition target '$next' from '${node.id}'.")
            }
        }
    }

    @Test
    fun `analyze returns an explicit placeholder and persists only file metadata`() = testApplication {
        val repository = RecordingRepository()
        val analysisService = RecordingAnalysisService()
        application {
            module(
                config = testConfig(),
                repositoryOverride = repository,
                aiAnalysisServiceOverride = analysisService,
            )
        }

        val response = client.post("/api/screenings/analyze") {
            setBody(multipartBody(fileBytes = byteArrayOf(1, 2, 3)))
        }
        val report = Json.decodeFromString<ScreeningReport>(response.bodyAsText())
        val saved = assertNotNull(repository.saved)

        assertEquals(HttpStatusCode.OK, response.status)
        assertEquals(ScreeningStatus.INSUFFICIENT, report.status)
        assertNull(report.rawDifference)
        assertNull(report.aiAssessment)
        assertEquals(125_000.0, report.paidAmount)
        assertTrue("CASE-[A-F0-9]{8}".toRegex().matches(report.caseNumber))
        assertEquals(listOf(DocumentKind.DAMAGE_PHOTOS), saved.attachmentKinds)
        assertEquals(report.caseNumber, saved.report.caseNumber)
        assertEquals("Toyota Corolla", report.vehicleLabel)
        assertEquals(
            listOf(1.toByte(), 2.toByte(), 3.toByte()),
            assertNotNull(analysisService.input).attachments.single().bytes.toList(),
        )
    }

    @Test
    fun `analyze rejects a file above the configured limit`() = testApplication {
        val repository = RecordingRepository()
        application {
            module(
                config = testConfig().copy(maxFileBytes = 2),
                repositoryOverride = repository,
            )
        }

        val response = client.post("/api/screenings/analyze") {
            setBody(multipartBody(fileBytes = byteArrayOf(1, 2, 3)))
        }

        assertEquals(HttpStatusCode.PayloadTooLarge, response.status)
        assertTrue(response.bodyAsText().contains("payload_too_large"))
        assertNull(repository.saved)
    }

    @Test
    fun `analyze rejects malformed amounts`() = testApplication {
        val repository = RecordingRepository()
        application {
            module(
                config = testConfig(),
                repositoryOverride = repository,
            )
        }

        val response = client.post("/api/screenings/analyze") {
            setBody(multipartBody(paidAmount = "not-a-number"))
        }

        assertEquals(HttpStatusCode.BadRequest, response.status)
        assertTrue(response.bodyAsText().contains("invalid_request"))
        assertNull(repository.saved)
    }

    @Test
    fun `analyze reads a file spanning several buffer segments completely`() = testApplication {
        val repository = RecordingRepository()
        val analysisService = RecordingAnalysisService()
        application {
            module(
                config = testConfig(),
                repositoryOverride = repository,
                aiAnalysisServiceOverride = analysisService,
            )
        }

        // 300 000 байт заведомо больше сегмента буфера (8 192 байт): «прочитан один
        // сегмент» здесь отличается от «прочитан файл», и обрезанный файл дал бы
        // молча недочитанные байты в AI-запрос.
        val fileBytes = ByteArray(300_000) { (it % 251).toByte() }
        val response = client.post("/api/screenings/analyze") {
            setBody(multipartBody(fileBytes = fileBytes))
        }

        assertEquals(HttpStatusCode.OK, response.status)
        val uploaded = assertNotNull(analysisService.input).attachments.single()
        assertEquals(fileBytes.size.toLong(), uploaded.bytes.size.toLong())
        assertContentEquals(fileBytes.toList(), uploaded.bytes.toList())
    }

    @Test
    fun `analyze rejects oversized JSON fields`() = testApplication {
        val repository = RecordingRepository()
        application {
            module(
                config = testConfig(),
                repositoryOverride = repository,
            )
        }

        val response = client.post("/api/screenings/analyze") {
            setBody(multipartBody(answersOverride = "x".repeat(1024 * 1024 + 1)))
        }

        assertEquals(HttpStatusCode.PayloadTooLarge, response.status)
        assertNull(repository.saved)
    }

    @Test
    fun `analyze accepts vehicle category and mileage`() = testApplication {
        val repository = RecordingRepository()
        val analysisService = RecordingAnalysisService()
        application {
            module(
                config = testConfig(),
                repositoryOverride = repository,
                aiAnalysisServiceOverride = analysisService,
            )
        }

        val response = client.post("/api/screenings/analyze") {
            setBody(multipartBody(vehicleCategory = VehicleCategory.PASSENGER, mileageKm = 87_000))
        }

        assertEquals(HttpStatusCode.OK, response.status)
        val details = assertNotNull(repository.saved).details
        assertEquals(VehicleCategory.PASSENGER, details.vehicleCategory)
        assertEquals(87_000, details.mileageKm)
        assertEquals(VehicleCategory.PASSENGER, assertNotNull(analysisService.input).details.vehicleCategory)
    }

    @Test
    fun `analyze keeps vehicle category and mileage optional as null`() = testApplication {
        val repository = RecordingRepository()
        application {
            module(
                config = testConfig(),
                repositoryOverride = repository,
            )
        }

        // Серверный Json держит explicitNulls = true, поэтому frontend отдаёт
        // ключи с null явно — они должны читаться как null, а не падать.
        val response = client.post("/api/screenings/analyze") {
            setBody(
                multipartBody(
                    detailsOverride = """
                        {
                          "insuranceType": "OSAGO",
                          "insurer": "Страховая",
                          "paidAmount": "125 000",
                          "repairEstimate": "150 000",
                          "vehicleMake": "Toyota",
                          "vehicleModel": "Corolla",
                          "vehicleYear": "2020",
                          "franchise": "",
                          "damages": ["Бампер"],
                          "vehicleCategory": null,
                          "mileageKm": null
                        }
                    """.trimIndent(),
                ),
            )
        }

        assertEquals(HttpStatusCode.OK, response.status)
        val details = assertNotNull(repository.saved).details
        assertNull(details.vehicleCategory)
        assertNull(details.mileageKm)
    }

    @Test
    fun `analyze passes the ruler calibration of a photo to the AI service`() = testApplication {
        val analysisService = RecordingAnalysisService()
        application {
            module(
                config = testConfig(),
                aiAnalysisServiceOverride = analysisService,
            )
        }

        // Калибровка живёт на вложении, а не в `details`: отметка относится к конкретному
        // снимку, и калькулятор обязан получать её вместе с этим снимком.
        val response = client.post("/api/screenings/analyze") {
            setBody(
                multipartBody(
                    fileBytes = byteArrayOf(1, 2, 3),
                    attachmentsOverride = """
                        [
                          {
                            "name": "damage.jpg",
                            "kind": "damage_photos",
                            "ruler": {
                              "lengthCm": 30,
                              "fromX": 120,
                              "fromY": 200,
                              "toX": 128,
                              "toY": 1040,
                              "imageWidthPx": 1600,
                              "imageHeightPx": 1200
                            }
                          }
                        ]
                    """.trimIndent(),
                ),
            )
        }

        assertEquals(HttpStatusCode.OK, response.status, response.bodyAsText())
        val uploaded = assertNotNull(analysisService.input).attachments.single()
        assertEquals(RulerCalibration(30.0, 120.0, 200.0, 128.0, 1040.0, 1600, 1200), uploaded.ruler)
    }

    @Test
    fun `analyze rejects a ruler marked on a file that is not a photo`() = testApplication {
        val repository = RecordingRepository()
        application {
            module(
                config = testConfig(),
                repositoryOverride = repository,
            )
        }

        val response = client.post("/api/screenings/analyze") {
            setBody(
                multipartBody(
                    fileBytes = byteArrayOf(1, 2, 3),
                    fileContentType = ContentType.Application.Pdf.toString(),
                    attachmentsOverride = """
                        [
                          {
                            "name": "act.pdf",
                            "kind": "inspection_act",
                            "ruler": {
                              "lengthCm": 30,
                              "fromX": 1,
                              "fromY": 1,
                              "toX": 100,
                              "toY": 1,
                              "imageWidthPx": 1000,
                              "imageHeightPx": 1000
                            }
                          }
                        ]
                    """.trimIndent(),
                ),
            )
        }

        assertEquals(HttpStatusCode.BadRequest, response.status)
        assertTrue(response.bodyAsText().contains("invalid_request"))
        assertNull(repository.saved)
    }

    @Test
    fun `analyze rejects mileage outside the allowed range`() = testApplication {
        val repository = RecordingRepository()
        application {
            module(
                config = testConfig(),
                repositoryOverride = repository,
            )
        }

        val negative = client.post("/api/screenings/analyze") {
            setBody(multipartBody(mileageKm = -1))
        }
        val tooLarge = client.post("/api/screenings/analyze") {
            setBody(multipartBody(mileageKm = 1_000_001))
        }

        assertEquals(HttpStatusCode.BadRequest, negative.status)
        assertTrue(negative.bodyAsText().contains("invalid_request"))
        assertEquals(HttpStatusCode.BadRequest, tooLarge.status)
        assertTrue(tooLarge.bodyAsText().contains("invalid_request"))
        assertNull(repository.saved)
    }
}

private class RecordingRepository : ScreeningRepository {
    var saved: ScreeningCaseRecord? = null

    override suspend fun save(record: ScreeningCaseRecord) {
        saved = record
    }
}

private class RecordingAnalysisService : AiAnalysisService {
    var input: ScreeningInput? = null

    override suspend fun analyze(input: ScreeningInput): AiAnalysisResult {
        this.input = input
        return AiAnalysisResult.Unavailable
    }
}

private fun testConfig() = AppConfig(corsAllowedHosts = listOf("localhost:5173"))

private fun multipartBody(
    paidAmount: String = "125 000",
    fileBytes: ByteArray? = null,
    fileContentType: String = ContentType.Image.JPEG.toString(),
    answersOverride: String? = null,
    detailsOverride: String? = null,
    attachmentsOverride: String? = null,
    vehicleCategory: VehicleCategory? = null,
    mileageKm: Int? = null,
): MultiPartFormDataContent {
    val json = Json { explicitNulls = false }
    val answers = listOf(
        SurveyAnswer(
            questionId = "policy-type",
            questionTitle = "По какому полису?",
            value = "osago",
            label = "ОСАГО",
        ),
    )
    val details = CaseDetails(
        insuranceType = InsuranceType.OSAGO,
        insurer = "Страховая",
        paidAmount = paidAmount,
        repairEstimate = "150 000",
        vehicleMake = "Toyota",
        vehicleModel = "Corolla",
        vehicleYear = "2020",
        franchise = "",
        damages = listOf("Бампер"),
        vehicleCategory = vehicleCategory,
        mileageKm = mileageKm,
    )
    val attachments = attachmentsOverride ?: json.encodeToString(
        if (fileBytes == null) {
            emptyList()
        } else {
            listOf(AttachmentMetadata(name = "damage.jpg", kind = DocumentKind.DAMAGE_PHOTOS))
        },
    )

    return MultiPartFormDataContent(
        formData {
            append("answers", answersOverride ?: json.encodeToString(answers))
            append("details", detailsOverride ?: json.encodeToString(details))
            append("attachments", attachments)
            if (fileBytes != null) {
                append(
                    "files",
                    fileBytes,
                    Headers.build {
                        append(HttpHeaders.ContentType, fileContentType)
                        append(
                            HttpHeaders.ContentDisposition,
                            ContentDisposition.File.withParameter(
                                ContentDisposition.Parameters.FileName,
                                "damage.jpg",
                            ).toString(),
                        )
                    },
                )
            }
        },
    )
}
