package com.honestdamage.screener

import com.honestdamage.screener.model.DamageStatus
import com.honestdamage.screener.model.DocumentKind
import com.honestdamage.screener.model.FindingSeverity
import com.honestdamage.screener.screening.AiAnalyzeResponseWire
import com.honestdamage.screener.screening.AiAnalysisResult
import com.honestdamage.screener.screening.AiBoxWire
import com.honestdamage.screener.screening.AiImageWire
import com.honestdamage.screener.screening.AiObservationWire
import com.honestdamage.screener.screening.AnalyzedPhoto
import com.honestdamage.screener.screening.CvAssessmentBuilder
import com.honestdamage.screener.screening.UploadedAttachment
import java.math.BigDecimal
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

/**
 * Билдер CV-оценки проверяется на синтетических ответах AI-сервиса: имена полей диктует
 * контракт `ai/service/app.py`, а здесь проверяются места, где молча появляется выдуманное
 * число или выдуманный термин — закрытый словарь видов повреждения (приложение 2 к п. 46),
 * доля маски повреждения на детали и отсутствие калибровки пиксель → м².
 */
class CvAssessmentBuilderTest {
    private fun observation(
        damageClass: String,
        partStatus: String = "assigned",
        part: String? = "front_bumper",
        containment: Double = 0.91,
        iou: Double = 0.042,
        unresolvedReason: String? = null,
        areaSqm: Double? = null,
        severity: Int? = null,
        severityConfidence: Double? = null,
        severityDefinition: String? = null,
        severityReason: String? = null,
    ): AiObservationWire = AiObservationWire(
        damageClass = damageClass,
        damageScore = 0.87,
        part = part,
        partScore = if (part != null) 0.74 else null,
        partStatus = partStatus,
        unresolvedReason = unresolvedReason,
        containment = containment,
        iou = iou,
        overlapPx = 4_700,
        areaFramePx = 5_200,
        areaSqm = areaSqm,
        frameRatio = 0.013,
        severity = severity,
        severityConfidence = severityConfidence,
        severityDefinition = severityDefinition,
        severityReason = severityReason,
        box = AiBoxWire(x = 120.0, y = 300.0, w = 210.0, h = 60.0),
    )

    private fun photo(
        name: String,
        observations: List<AiObservationWire>,
        status: String = "ok",
        findings: List<String> = emptyList(),
        blockers: List<String> = emptyList(),
    ): AnalyzedPhoto = AnalyzedPhoto(
        attachment = UploadedAttachment(
            name = name,
            kind = DocumentKind.DAMAGE_PHOTOS,
            contentType = "image/jpeg",
            bytes = ByteArray(64),
        ),
        response = AiAnalyzeResponseWire(
            status = status,
            image = AiImageWire(width = 1_200, height = 800, contentType = "image/jpeg", sha256 = "a".repeat(64)),
            observations = observations,
            findings = findings,
            calculatorBlockers = blockers,
            timingMs = 180.0,
            disclaimer = "Оценка ориентировочная.",
        ),
    )

    private fun build(
        vararg photos: AnalyzedPhoto,
        skippedFiles: List<UploadedAttachment> = emptyList(),
        documentKinds: List<DocumentKind> = emptyList(),
    ): AiAnalysisResult.Complete =
        CvAssessmentBuilder.build(photos.toList(), skippedFiles, documentKinds)

    private fun description(result: AiAnalysisResult.Complete, id: String): String? =
        result.findings.firstOrNull { it.id == id }?.description

    private fun evidence(result: AiAnalysisResult.Complete, index: Int): String =
        result.assessment.damageItems?.getOrNull(index)?.evidence?.joinToString("\n") ?: ""

    @Test
    fun `класс CarDD отдаёт термин словаря приложения 2, а не пересказ`() {
        val result = build(photo("front.jpg", listOf(observation("dent"))))

        val item = result.assessment.damageItems?.single()
        assertEquals("Вмятина", item?.damageType)
        assertEquals("передний бампер", item?.part)
        assertEquals(DamageStatus.CONFIRMED, item?.status)
        assertNull(description(result, "cv-term-ambiguous-1"))
        assertNull(description(result, "cv-part-unresolved-1"))
    }

    @Test
    fun `разбитое стекло — «Разрушение», а не «Трещина»`() {
        val result = build(photo("glass.jpg", listOf(observation("glass shatter", part = "headlight"))))

        assertEquals("Разрушение", result.assessment.damageItems?.single()?.damageType)
        // Класс детали вне словаря carparts-seg остаётся как есть, а не «похожая» деталь.
        assertEquals("headlight", result.assessment.damageItems?.single()?.part)
    }

    @Test
    fun `lamp broken покрывает несколько терминов — термин не подставляется, есть finding`() {
        val result = build(photo("lamp.jpg", listOf(observation("lamp broken", part = "wheel"))))

        assertNull(result.assessment.damageItems?.single()?.damageType)
        val finding = result.findings.single { it.id == "cv-term-ambiguous-1" }
        assertEquals(FindingSeverity.MEDIUM, finding.severity)
        assertTrue(finding.description.contains("Отрыв") && finding.description.contains("Выпадение"),
            finding.description)
        assertTrue(finding.description.contains("эксперт"), finding.description)
    }

    @Test
    fun `сплюснутое колесо — внешний признак, термина методики нет`() {
        val result = build(photo("wheel.jpg", listOf(observation("tire flat", part = "wheel"))))

        assertNull(result.assessment.damageItems?.single()?.damageType)
        assertTrue(evidence(result, 0).contains("внешний признак"), evidence(result, 0))
        assertNull(result.positions.single().damageTerm)
    }

    @Test
    fun `привязка решается по доле маски — число видно в evidence, порог в finding`() {
        val result = build(
            photo(
                "bumper.jpg",
                listOf(
                    observation(
                        "scratch",
                        partStatus = "unresolved",
                        part = null,
                        containment = 0.42,
                        iou = 0.015,
                        unresolvedReason = "containment_below_threshold",
                    ),
                ),
            ),
        )

        // Неопределённая деталь не подставляется «первая подряд»: позиция остаётся null.
        assertNull(result.positions.single().part)
        assertEquals(DamageStatus.POSSIBLE, result.assessment.damageItems?.single()?.status)
        assertEquals("деталь не определена", result.assessment.damageItems?.single()?.part)
        assertTrue(evidence(result, 0).contains("0.420"), "доля маски должна быть видна в evidence")
        val finding = result.findings.single { it.id == "cv-part-unresolved-1" }
        assertTrue(finding.description.contains("порог 0,5"), finding.description)
    }

    @Test
    fun `причина «детектор деталей молчал» отличается от «пересечения нет»`() {
        val silent = build(
            photo(
                "silent.jpg",
                listOf(
                    observation("dent", partStatus = "unresolved", part = null, unresolvedReason = "no_part_detections"),
                ),
            ),
        )
        val outside = build(
            photo(
                "outside.jpg",
                listOf(
                    observation("dent", partStatus = "unresolved", part = null, unresolvedReason = "no_intersection"),
                ),
            ),
        )

        assertTrue(
            description(silent, "cv-part-unresolved-1")?.contains("не нашёл ни одной детали") == true,
            description(silent, "cv-part-unresolved-1") ?: "finding отсутствует",
        )
        assertTrue(
            description(outside, "cv-part-unresolved-1")?.contains("не пересеклась") == true,
            description(outside, "cv-part-unresolved-1") ?: "finding отсутствует",
        )
    }

    @Test
    fun `неизвестная причина привязки не подменяется — остаётся текстом сервиса`() {
        val result = build(
            photo(
                "odd.jpg",
                listOf(
                    observation("dent", partStatus = "unresolved", part = null, unresolvedReason = "gpu_timeout"),
                ),
            ),
        )

        assertTrue(description(result, "cv-part-unresolved-1")?.contains("gpu_timeout") == true)
    }

    @Test
    fun `ни площади в м², ни нормо-часов, ни рублей билдер не выдаёт`() {
        val result = build(photo("front.jpg", listOf(observation("dent"))))

        assertNull(result.positions.single().areaSqm)
        assertNull(result.assessment.repairCostEstimate)
        assertNull(result.assessment.wearPercent)
        assertNull(result.assessment.partsToReplace)
        assertNull(result.assessment.damageItems?.single()?.complexityCategory)
        assertEquals("damage-seg + parts-seg (ONNX, этапы [0..3])", result.assessment.model)
        assertTrue(
            evidence(result, 0).contains("калибровки пиксель → м²"),
            "площадь в м² обязана быть названа не измеренной",
        )
    }

    @Test
    fun `площадь в м² проходит в позицию без двоичного хвоста`() {
        val result = build(photo("ruler.jpg", listOf(observation("dent", areaSqm = 0.30))))

        val area = result.positions.single().areaSqm
        // Порог пути «замена» читается сравнением, а не масштабом: 0,3 должен быть ровно 0,30.
        assertTrue(area != null && area.compareTo(BigDecimal("0.30")) == 0, area?.toPlainString() ?: "площадь null")
        // BigDecimal(Double) дал бы 0.2999999999999999888… и сдвинул границу 0,30 на «ремонт».
        assertTrue(BigDecimal(0.30).compareTo(BigDecimal("0.30")) < 0)
    }

    @Test
    fun `категория сложности проходит в пункт отчёта и в позицию калькулятора`() {
        val result = build(
            photo(
                "bumper.jpg",
                listOf(
                    observation(
                        "dent",
                        severity = 2,
                        severityConfidence = 0.81,
                        severityDefinition = "сложные деформации с образованием складок",
                    ),
                ),
            ),
        )

        assertEquals("2", result.assessment.damageItems?.single()?.complexityCategory)
        assertEquals(2, result.positions.single().complexityCategory)
        val line = evidence(result, 0)
        assertTrue(line.contains("категория сложности: 2"), line)
        assertTrue(line.contains("0.810"), "уверенность обязана быть видна: $line")
        assertTrue(line.contains("складок"), "формулировка справочника обязана быть видна: $line")
        // Этап [4] заявляется в метке модели только когда severity действительно отдала число.
        assertEquals("damage-seg + parts-seg + severity (ONNX, этапы [0..4])", result.assessment.model)
        assertNull(description(result, "cv-severity-missing-1"))
    }

    @Test
    fun `без категории сложности позиция не считается и причина названа текстом сервиса`() {
        val result = build(
            photo(
                "tiny.jpg",
                listOf(observation("dent", severityReason = "кроп 12×10 px меньше 24 px")),
            ),
        )

        assertNull(result.assessment.damageItems?.single()?.complexityCategory)
        assertNull(result.positions.single().complexityCategory)
        val finding = result.findings.single { it.id == "cv-severity-missing-1" }
        assertEquals(FindingSeverity.MEDIUM, finding.severity)
        assertTrue(finding.description.contains("кроп 12×10 px меньше 24 px"), finding.description)
        assertTrue(finding.description.contains("не считается"), finding.description)
        assertTrue(
            evidence(result, 0).contains("категория сложности не определена"),
            evidence(result, 0),
        )
        assertEquals("damage-seg + parts-seg (ONNX, этапы [0..3])", result.assessment.model)
    }

    @Test
    fun `три позиции с одной причиной — один finding, а не три одинаковых`() {
        val result = build(
            photo(
                "front.jpg",
                listOf(
                    observation("dent", severityReason = "severity-модели нет"),
                    observation("scratch", severityReason = "severity-модели нет"),
                ),
            ),
            photo("hood.jpg", listOf(observation("crack", part = "hood", severityReason = "severity-модели нет"))),
        )

        val findings = result.findings.filter { it.id.startsWith("cv-severity-missing") }
        assertEquals(1, findings.size, "группировка обязана идти по причине: ${findings.map { it.id }}")
        assertTrue(findings.single().description.contains("Вмятина"), findings.single().description)
        assertTrue(findings.single().description.contains("Риска"), findings.single().description)
        assertTrue(findings.single().description.contains("Трещина"), findings.single().description)
        assertTrue(findings.single().description.contains("hood.jpg"), findings.single().description)
    }

    @Test
    fun `категория вне словаря 1, 2, 3 не используется и названа отдельно`() {
        val result = build(
            photo(
                "odd.jpg",
                listOf(observation("dent", severity = 4, severityConfidence = 0.99, severityReason = null)),
            ),
        )

        assertNull(result.assessment.damageItems?.single()?.complexityCategory)
        assertNull(result.positions.single().complexityCategory)
        val finding = result.findings.single { it.id == "cv-severity-out-of-range-1" }
        assertTrue(finding.description.contains("категорию 4"), finding.description)
        assertTrue(finding.description.contains("не использовано"), finding.description)
        assertTrue(evidence(result, 0).contains("вне словаря 1/2/3"), evidence(result, 0))
    }

    @Test
    fun `замечания сервиса и блокировки уходят в findings, а не в числа отчёта`() {
        val result = build(
            photo(
                "front.jpg",
                listOf(observation("dent")),
                findings = listOf("кадр не удовлетворяет требованиям приложения 1"),
                blockers = listOf("нет справочника РСА"),
            ),
        )

        val service = result.findings.single { it.id == "cv-service-1" }
        assertEquals(FindingSeverity.INFO, service.severity)
        assertEquals("кадр не удовлетворяет требованиям приложения 1", service.description)
        assertTrue(description(result, "calculator-no-prices")?.contains("нет справочника РСА") == true)
    }

    @Test
    fun `документы без OCR и файлы, не переданные в CV, названы отдельно`() {
        val pdf = UploadedAttachment("act.pdf", DocumentKind.INSPECTION_ACT, "application/pdf", ByteArray(32))
        val result = build(
            photo("front.jpg", listOf(observation("dent"))),
            skippedFiles = listOf(pdf),
            documentKinds = listOf(DocumentKind.INSPECTION_ACT, DocumentKind.POLICY),
        )

        assertTrue(description(result, "ocr-not-connected")?.contains("inspection_act") == true)
        assertTrue(description(result, "cv-skipped-files")?.contains("act.pdf (application/pdf)") == true)
    }

    @Test
    fun `несколько кадров не перезаписывают друг друга`() {
        val result = build(
            photo("left.jpg", listOf(observation("dent"), observation("scratch"))),
            photo("right.jpg", listOf(observation("crack", part = "hood"))),
        )

        assertEquals(3, result.assessment.damageItems?.size)
        assertEquals(listOf("dent", "scratch", "crack"), result.assessment.damageItems?.map { it.damageClass })
        assertEquals(listOf("передний бампер", "передний бампер", "капот"), result.assessment.damageItems?.map { it.part })
        assertTrue(
            evidence(result, 0).contains("left.jpg") &&
                evidence(result, 1).contains("left.jpg") &&
                evidence(result, 2).contains("right.jpg"),
            "каждое наблюдение обязано ссылаться на свой снимок",
        )
        assertEquals("CV нашёл 3 повреждений на 2 снимках из 2", result.assessment.damageVerdict)
    }

    @Test
    fun `кадр без повреждений назван счётчиком наблюдений, а не агрегатом уверенности`() {
        val result = build(photo("clean.jpg", emptyList(), status = "no_damage"))

        assertEquals("CV не нашёл повреждений на снимках (1)", result.assessment.damageVerdict)
        assertNull(result.assessment.damageConfidence)
        assertTrue(result.assessment.damageItems?.isEmpty() == true)
        assertTrue(
            result.assessment.notes?.any { it.contains("не означает их отсутствия") } == true,
            "отсутствие наблюдений обязано быть объяснено",
        )
    }
}
