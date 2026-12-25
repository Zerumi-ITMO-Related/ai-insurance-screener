package com.honestdamage.screener

import com.honestdamage.screener.calculator.DamagePositionInput
import com.honestdamage.screener.methodology.ComplexityCategoryRow
import com.honestdamage.screener.methodology.DamageTermRow
import com.honestdamage.screener.methodology.MethodologyEditionRow
import com.honestdamage.screener.methodology.MethodologyRepository
import com.honestdamage.screener.methodology.MethodologySnapshot
import com.honestdamage.screener.methodology.NormHourKind
import com.honestdamage.screener.methodology.NormHourRow
import com.honestdamage.screener.methodology.ReferenceGapRow
import com.honestdamage.screener.methodology.WearCoefficientRow
import com.honestdamage.screener.methodology.WearRuleRow
import com.honestdamage.screener.model.AIAssessment
import com.honestdamage.screener.model.AIDamageFinding
import com.honestdamage.screener.model.CaseDetails
import com.honestdamage.screener.model.DamageStatus
import com.honestdamage.screener.model.DocumentKind
import com.honestdamage.screener.model.FindingSeverity
import com.honestdamage.screener.model.InsuranceType
import com.honestdamage.screener.model.ScreeningFinding
import com.honestdamage.screener.model.ScreeningReport
import com.honestdamage.screener.model.ScreeningStatus
import com.honestdamage.screener.model.SurveyAnswer
import com.honestdamage.screener.model.VehicleCategory
import com.honestdamage.screener.screening.AiAnalysisResult
import com.honestdamage.screener.screening.AiAnalysisService
import com.honestdamage.screener.screening.CaseNumberGenerator
import com.honestdamage.screener.screening.ScreeningCaseRecord
import com.honestdamage.screener.screening.ScreeningInput
import com.honestdamage.screener.screening.ScreeningRepository
import com.honestdamage.screener.screening.ScreeningService
import com.honestdamage.screener.screening.UploadedAttachment
import java.math.BigDecimal
import java.time.Clock
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneOffset
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlinx.coroutines.runBlocking

/**
 * Отчёт собирается здесь, а не в калькуляторе и не в билдере CV: проверяется то, что
 * читатель видит в `ScreeningReport` — что расчёт дошёл до отчёта, что рублей в нём нет,
 * что одна причина не описывается дважды и что отказ справочника не выглядит как
 * «данных нет».
 */
class ScreeningServiceTest {
    private class RecordingRepository : ScreeningRepository {
        val saved = mutableListOf<ScreeningCaseRecord>()

        override suspend fun save(record: ScreeningCaseRecord) {
            saved += record
        }
    }

    private class FixedAi(private val result: AiAnalysisResult) : AiAnalysisService {
        override suspend fun analyze(input: ScreeningInput): AiAnalysisResult = result
    }

    private class FixedGenerator(private val value: String) : CaseNumberGenerator {
        override fun next(): String = value
    }

    private class FakeMethodology(
        private val snapshot: MethodologySnapshot?,
        private val gaps: List<ReferenceGapRow> = emptyList(),
        private val failure: String? = null,
    ) : MethodologyRepository {
        override suspend fun snapshotFor(damageDate: LocalDate?): MethodologySnapshot? {
            failure?.let { throw IllegalStateException(it) }
            return snapshot
        }

        override suspend fun referenceGaps(): List<ReferenceGapRow> = gaps
    }

    private fun snapshot(
        unverifiedRows: Map<String, Int> = emptyMap(),
    ): MethodologySnapshot = MethodologySnapshot(
        edition = MethodologyEditionRow(
            id = 1,
            documentNumber = "755-П",
            editionLabel = "редакция с изменениями на 14 мая 2026 года",
            adoptedOn = LocalDate.of(2021, 3, 4),
            effectiveFrom = LocalDate.of(2026, 5, 14),
            effectiveTo = null,
            sourceRef = "Положение Банка России от 04.03.2021 № 755-П",
        ),
        wearRule = WearRuleRow(
            ruleKey = "wear_formula",
            formulaText = "Н_из = 100 × (1 − e^(−(ΔТ·Т + ΔL·Пр)))",
            maxWearPercent = BigDecimal("50.00"),
            sourceRef = "п. 4.1",
        ),
        damageTerms = listOf(
            DamageTermRow(1, "Вмятина", "категории 1–2", "приложение 2"),
            DamageTermRow(2, "Риска", "категория 1", "приложение 2"),
        ),
        complexityCategories = listOf(
            ComplexityCategoryRow(1, "повреждения без нарушения геометрии", "приложение 3"),
            ComplexityCategoryRow(2, "повреждения с деформацией", "приложение 3"),
            ComplexityCategoryRow(3, "разрушение детали", "приложение 3"),
        ),
        normHours = listOf(
            NormHourRow(NormHourKind.BODY_REPAIR, 5, BigDecimal("0.05"), 1, BigDecimal("2.40"), "приложение 3, строка 5"),
        ),
        wearCoefficients = listOf(
            WearCoefficientRow(
                ordinal = 1,
                vehicleCategory = "passenger",
                vehicleLabel = "легковые",
                groupKey = "japan",
                brandLabel = "Daihatsu, Datsun, Honda, Isuzu, Mazda, Mitsubishi, Nissan, Subaru, Suzuki, Toyota",
                deltaT = BigDecimal("0.045"),
                deltaL = BigDecimal("0.0015"),
                sourceRef = "приложение 4",
            ),
        ),
        serviceLifeCoefficients = emptyList(),
        unverifiedRows = unverifiedRows,
    )

    private fun details(
        paidAmount: String = "120000",
        repairEstimate: String = "180000",
        mileageKm: Int? = 78_000,
    ): CaseDetails = CaseDetails(
        insuranceType = InsuranceType.OSAGO,
        insurer = "Проверка",
        paidAmount = paidAmount,
        repairEstimate = repairEstimate,
        vehicleMake = "Toyota",
        vehicleModel = "Corolla",
        vehicleYear = "2019",
        franchise = "0",
        damages = listOf("вмятина заднего крыла"),
        vehicleCategory = VehicleCategory.PASSENGER,
        mileageKm = mileageKm,
    )

    private fun input(
        details: CaseDetails = details(),
        accidentDate: String = "2026-11-15",
    ): ScreeningInput = ScreeningInput(
        answers = listOf(
            SurveyAnswer("when", "Дата ДТП", accidentDate, "15.11.2026"),
        ),
        details = details,
        attachments = listOf(
            UploadedAttachment("frame-1.jpg", DocumentKind.DAMAGE_PHOTOS, "image/jpeg", ByteArray(1)),
        ),
    )

    private fun assessment(
        notes: List<String>? = listOf("Оценка ориентировочная и требует проверки экспертом."),
    ): AIAssessment = AIAssessment(
        damageVerdict = "Повреждения кузовных панелей",
        damageConfidence = 0.81,
        damageItems = listOf(
            AIDamageFinding(
                part = "заднее крыло",
                status = DamageStatus.CONFIRMED,
                confidence = 0.81,
                damageType = "Вмятина",
                complexityCategory = "категории 1–2",
                damageClass = "dent",
            ),
        ),
        notes = notes,
        model = "damage-seg-onnx",
    )

    private fun position(
        part: String? = "заднее крыло",
        damageTerm: String? = "Вмятина",
        complexityCategory: Int? = 1,
        areaSqm: BigDecimal? = BigDecimal("0.05"),
        damageClass: String? = "dent",
    ): DamagePositionInput = DamagePositionInput(
        part = part,
        damageTerm = damageTerm,
        complexityCategory = complexityCategory,
        areaSqm = areaSqm,
        damageClass = damageClass,
    )

    private fun service(
        ai: AiAnalysisService,
        methodology: MethodologyRepository,
        repository: RecordingRepository = RecordingRepository(),
    ): Pair<ScreeningService, RecordingRepository> =
        Pair(
            ScreeningService(
                repository = repository,
                aiAnalysisService = ai,
                caseNumberGenerator = FixedGenerator("CASE-TEST0001"),
                methodologyRepository = methodology,
                clock = Clock.fixed(Instant.parse("2026-12-24T10:00:00Z"), ZoneOffset.UTC),
            ),
            repository,
        )

    private fun ids(report: ScreeningReport): List<String> = report.findings.map { it.id }

    @Test
    fun aiНедоступенОтчётPlaceholderБезОценки(): Unit = runBlocking {
        val (service, repository) = service(FixedAi(AiAnalysisResult.Unavailable), FakeMethodology(snapshot()))

        val report = service.analyze(input())

        assertEquals(ScreeningStatus.INSUFFICIENT, report.status)
        assertEquals("CASE-TEST0001", report.caseNumber)
        // Без распознавания сравнивать нечего: `rawDifference` остаётся null, хотя обе
        // суммы введены, и недоплата не вычисляется.
        assertNull(report.rawDifference)
        assertNull(report.aiAssessment)
        assertTrue(ids(report).contains("analysis-unavailable"))
        // Суммы пользователя сохраняются как введённые.
        assertEquals(120000.0, report.paidAmount)
        assertEquals(180000.0, report.repairEstimate)
        assertEquals(1, repository.saved.size)
        assertEquals(listOf(DocumentKind.DAMAGE_PHOTOS), repository.saved.single().attachmentKinds)
    }

    @Test
    fun расчётДостигаетОтчётаИРублейВНет(): Unit = runBlocking {
        val result = AiAnalysisResult.Complete(
            assessment = assessment(),
            findings = listOf(
                ScreeningFinding("cv-service-1", "Замечание CV-сервиса", "площадь в м² не откалибрована", FindingSeverity.INFO),
            ),
            positions = listOf(position()),
        )
        val (service, _) = service(FixedAi(result), FakeMethodology(snapshot()))

        val report = service.analyze(input())

        assertEquals(ScreeningStatus.REVIEW, report.status)
        assertEquals(60000.0, report.rawDifference)
        val ai = assertNotNull(report.aiAssessment)
        // Износ п. 4.1 доходит до читателя — единственное число методики в отчёте.
        assertNotNull(ai.wearPercent)
        assertTrue((ai.wearPercent ?: 0.0) > 0.0 && (ai.wearPercent ?: 0.0) <= 50.0)
        assertNull(ai.repairCostEstimate)
        // Позиция посчитана: находки «позиция не посчитана» для неё быть не должно.
        assertTrue(ids(report).none { it.startsWith("calc-position-") })
        assertTrue(report.explanation.contains("Расчёт по единой методике (этап [8]) выполнен"))
        // Дисклеймер AI-сервиса не теряется при сборке отчёта.
        assertTrue((ai.notes ?: emptyList()).any { it.contains("требует проверки экспертом") })
    }

    @Test
    fun позицииРасчётаОтдаютНормочасИСтрокуСправочника(): Unit = runBlocking {
        val result = AiAnalysisResult.Complete(assessment = assessment(), findings = emptyList(), positions = listOf(position()))
        val (service, _) = service(FixedAi(result), FakeMethodology(snapshot()))

        val report = service.analyze(input())

        val positions = assertNotNull(assertNotNull(report.aiAssessment).positions)
        // Одна позиция — одна запись: нормо-час без строки таблицы читатель не сверит,
        // поэтому `source_ref` обязана дойти до отчёта вместе с числом.
        val recorded = positions.single()
        assertEquals("заднее крыло", recorded.part)
        assertEquals("Вмятина", recorded.damageTerm)
        assertEquals("dent", recorded.damageClass)
        assertEquals(1, recorded.complexityCategory)
        assertEquals(0.05, recorded.areaSqm)
        assertEquals("repair", recorded.outcome)
        assertEquals(2.40, recorded.normHours)
        assertEquals("приложение 3, строка 5", recorded.sourceRef)
        assertNull(recorded.roundedUpFromArea)
        assertNull(recorded.reason)
    }

    @Test
    fun путьЗаменаВПозицииБезНормочаса(): Unit = runBlocking {
        val result = AiAnalysisResult.Complete(
            assessment = assessment(),
            findings = emptyList(),
            positions = listOf(position(areaSqm = BigDecimal("0.40"))),
        )
        val (service, _) = service(FixedAi(result), FakeMethodology(snapshot()))

        val report = service.analyze(input())

        val recorded = assertNotNull(assertNotNull(report.aiAssessment).positions).single()
        assertEquals("replacement", recorded.outcome)
        // Нормо-часов для площади больше предела в методике нет: ни числа, ни ссылки на строку.
        assertNull(recorded.normHours)
        assertNull(recorded.sourceRef)
        assertTrue((recorded.reason ?: "").isNotBlank())
        assertEquals(0.40, recorded.areaSqm)
    }

    @Test
    fun расчётНеВыполненПозицийВОтчётеНет(): Unit = runBlocking {
        val result = AiAnalysisResult.Complete(assessment = assessment(), findings = emptyList(), positions = listOf(position()))
        val (service, _) = service(FixedAi(result), FakeMethodology(snapshot = null))

        val report = service.analyze(input())

        // `null` — «расчёт не выполнялся», пустой список — «расчёт выполнен и позиций нет».
        assertNull(assertNotNull(report.aiAssessment).positions)
    }

    @Test
    fun площадьИзмеренаПричинаНазываетSeverityАНеПлощадь(): Unit = runBlocking {
        // Калибровка пиксель → м² получена, категории сложности нет. Отчёт не вправе
        // утверждать, что площадь не измерена: ложная блокировка отправляет читателя
        // искать дефект снимков вместо severity-классификатора.
        val result = AiAnalysisResult.Complete(
            assessment = assessment(),
            findings = emptyList(),
            positions = listOf(position(complexityCategory = null, areaSqm = BigDecimal("0.0205"))),
        )
        val (service, _) = service(FixedAi(result), FakeMethodology(snapshot()))

        val report = service.analyze(input())

        assertTrue(report.explanation.contains("категория сложности не измерена"))
        assertFalse(report.explanation.contains("площадь в м² не измерены"))
    }

    @Test
    fun путьЗаменаПопадаетВПричинуОтсутствияНормочасов(): Unit = runBlocking {
        val result = AiAnalysisResult.Complete(
            assessment = assessment(),
            findings = emptyList(),
            positions = listOf(position(areaSqm = BigDecimal("0.40"))),
        )
        val (service, _) = service(FixedAi(result), FakeMethodology(snapshot()))

        val report = service.analyze(input())

        assertTrue(report.explanation.contains("путь «замена»"))
        assertFalse(report.explanation.contains("категория сложности не измерена"))
    }

    @Test
    fun нулеваяРазницаЭтоНеДоплата(): Unit = runBlocking {
        val result = AiAnalysisResult.Complete(assessment = assessment(), findings = emptyList(), positions = listOf(position()))
        val (service, _) = service(FixedAi(result), FakeMethodology(snapshot()))

        val report = service.analyze(input(details = details(paidAmount = "180000", repairEstimate = "180000")))

        assertEquals(ScreeningStatus.NO_DIFFERENCE, report.status)
        assertEquals(0.0, report.rawDifference)
    }

    @Test
    fun площадьБольшеНормативаДаётПутьЗамена(): Unit = runBlocking {
        val result = AiAnalysisResult.Complete(
            assessment = assessment(),
            findings = emptyList(),
            positions = listOf(position(areaSqm = BigDecimal("0.40"))),
        )
        val (service, _) = service(FixedAi(result), FakeMethodology(snapshot()))

        val report = service.analyze(input())

        val ai = assertNotNull(report.aiAssessment)
        // Пустой список означает «расчёт выполнен, замен нет» — при площади 0,40
        // деталь обязана быть в списке заменяемых.
        assertEquals(listOf("заднее крыло"), ai.partsToReplace)
        assertTrue(ids(report).contains("calc-replacement-0"))
        assertTrue(report.findings.single { it.id == "calc-replacement-0" }.description.contains("заднее крыло"))
    }

    @Test
    fun однаПричинаОписываетсяОднажды(): Unit = runBlocking {
        val result = AiAnalysisResult.Complete(
            assessment = assessment(),
            findings = listOf(
                ScreeningFinding("cv-part-unresolved-1", "Повреждение не привязано к детали", "нет пересечения масок", FindingSeverity.MEDIUM),
            ),
            positions = listOf(position(part = null)),
        )
        val (service, _) = service(FixedAi(result), FakeMethodology(snapshot()))

        val report = service.analyze(input())

        assertTrue(ids(report).contains("cv-part-unresolved-1"))
        // Та же причина двумя находками читается как два разных дефекта.
        assertTrue(ids(report).none { it.startsWith("calc-position-") })
    }

    @Test
    fun справочникНеПрочитанИзносNull(): Unit = runBlocking {
        val result = AiAnalysisResult.Complete(assessment = assessment(), findings = emptyList(), positions = listOf(position()))
        val (service, _) = service(FixedAi(result), FakeMethodology(snapshot = null))

        val report = service.analyze(input())

        val ai = assertNotNull(report.aiAssessment)
        assertNull(ai.wearPercent)
        assertNull(ai.partsToReplace)
        assertTrue(report.explanation.contains("справочник `methodology_*` не прочитан"))
        assertTrue(ids(report).any { it.startsWith("calc-") })
    }

    @Test
    fun ошибкаБДПопадаетВОтчёт(): Unit = runBlocking {
        val result = AiAnalysisResult.Complete(assessment = assessment(), findings = emptyList(), positions = listOf(position()))
        val (service, _) = service(FixedAi(result), FakeMethodology(snapshot = null, failure = "connection refused"))

        val report = service.analyze(input())

        val notes = assertNotNull(report.aiAssessment?.notes)
        assertTrue(notes.any { it.contains("Справочник методики не прочитан: ошибка БД") && it.contains("connection refused") })
    }

    @Test
    fun пробелыСправочникаСтановятсяНаходками(): Unit = runBlocking {
        val result = AiAnalysisResult.Complete(assessment = assessment(), findings = emptyList(), positions = listOf(position()))
        val gaps = listOf(
            ReferenceGapRow(
                sectionKey = "rsca_average_prices",
                sectionLabel = "Средняя стоимость ЗЧ, материалов и нормо-часа",
                reason = "ведёт РСА, в репозитории нет",
                sourceRef = "гл. 6",
                status = "unavailable",
            ),
        )
        val (service, _) = service(FixedAi(result), FakeMethodology(snapshot(), gaps))

        val report = service.analyze(input())

        assertTrue(ids(report).contains("methodology-gap-rsca_average_prices"))
        assertTrue(report.findings.single { it.id == "methodology-gap-rsca_average_prices" }.description.contains("гл. 6"))
    }

    @Test
    fun строкиОжидающиеСверкиНеУчаствуютВРасчёте(): Unit = runBlocking {
        val result = AiAnalysisResult.Complete(assessment = assessment(), findings = emptyList(), positions = listOf(position()))
        val (service, _) = service(
            FixedAi(result),
            FakeMethodology(snapshot(unverifiedRows = mapOf("methodology_zero_wear_item" to 105))),
        )

        val report = service.analyze(input())

        val notes = assertNotNull(report.aiAssessment?.notes)
        assertTrue(notes.any { it.contains("methodology_zero_wear_item") && it.contains("ждут человеческой сверки") })
    }

    @Test
    fun датаДтпВФорматеДдМмГгггЧитается(): Unit = runBlocking {
        val result = AiAnalysisResult.Complete(assessment = assessment(), findings = emptyList(), positions = listOf(position()))
        val dates = mutableListOf<LocalDate?>()
        val methodology = object : MethodologyRepository {
            override suspend fun snapshotFor(damageDate: LocalDate?): MethodologySnapshot? {
                dates += damageDate
                return snapshot()
            }

            override suspend fun referenceGaps(): List<ReferenceGapRow> = emptyList()
        }
        val (service, _) = service(FixedAi(result), methodology)

        service.analyze(input(accidentDate = "15.11.2026"))
        assertEquals(LocalDate.of(2026, 11, 15), dates.single())

        service.analyze(input(accidentDate = "не дата"))
        // Нераспознанная дата отдаёт null: редакцию методики нельзя подобрать «на глаз».
        assertEquals(2, dates.size)
        assertNull(dates.last())
    }
}
