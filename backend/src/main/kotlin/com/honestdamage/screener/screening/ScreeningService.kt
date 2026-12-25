package com.honestdamage.screener.screening

import com.honestdamage.screener.calculator.CalculationInput
import com.honestdamage.screener.calculator.DamagePositionInput
import com.honestdamage.screener.calculator.PositionOutcome
import com.honestdamage.screener.calculator.CalculatedPosition
import com.honestdamage.screener.calculator.CalculationResult
import com.honestdamage.screener.calculator.RepairCalculator
import com.honestdamage.screener.calculator.VehicleInput
import com.honestdamage.screener.methodology.MethodologyRepository
import com.honestdamage.screener.methodology.MethodologySnapshot
import com.honestdamage.screener.methodology.ReferenceGapRow
import com.honestdamage.screener.model.AIAssessment
import com.honestdamage.screener.model.AssessmentPosition
import com.honestdamage.screener.model.FindingSeverity
import com.honestdamage.screener.model.InsuranceType
import com.honestdamage.screener.model.ScreeningFinding
import com.honestdamage.screener.model.ScreeningReport
import com.honestdamage.screener.model.ScreeningStatus
import java.time.Clock
import java.time.Instant
import java.time.LocalDate
import java.time.format.DateTimeFormatter
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/**
 * Сборка отчёта: `ScreeningReport` из вводных данных, результата AI-анализа и
 * расчёта по единой методике (этап [8]).
 *
 * Граница ответственности (AGENTS.md «AI-конвейер»): CV отдаёт наблюдения, суммы и
 * сравнение — здесь, а нормо-часы, износ и путь «замена» — в `RepairCalculator` по
 * справочнику `methodology_*`. Сравнение — это арифметика над двумя числами, которые
 * ввёл пользователь (`repairEstimate − paidAmount`), а не вывод методики: недоплата
 * как заключение требует рублей, которых без справочника РСА (гл. 6) не существует,
 * поэтому отчёт называет разницу «разницей», а не «недоплатой».
 */
class ScreeningService(
    private val repository: ScreeningRepository,
    private val aiAnalysisService: AiAnalysisService,
    private val caseNumberGenerator: CaseNumberGenerator,
    private val methodologyRepository: MethodologyRepository,
    private val calculator: RepairCalculator = RepairCalculator(),
    private val clock: Clock = Clock.systemUTC(),
) {
    suspend fun analyze(input: ScreeningInput): ScreeningReport {
        val now = Instant.now(clock)
        val caseNumber = caseNumberGenerator.next()

        val report = when (val result = aiAnalysisService.analyze(input)) {
            is AiAnalysisResult.Complete -> completeReport(caseNumber, now, input, result)
            AiAnalysisResult.Unavailable ->
                placeholderReport(caseNumber, now, input, "AI-анализ не подключён")
            is AiAnalysisResult.Failed ->
                placeholderReport(caseNumber, now, input, result.reason)
        }

        repository.save(
            ScreeningCaseRecord(
                report = report,
                answers = input.answers,
                details = input.details,
                attachmentKinds = input.attachments.map { it.kind },
            ),
        )
        return report
    }

    /**
     * AI отработал: в отчёте есть оценка (`aiAssessment`), расчёт по методике
     * (`wearPercent`, путь «замена») и её пробелы, но нет рублей — деньги требует
     * справочник средней стоимости ЗЧ и нормо-часа (гл. 6, ведёт РСА), которого в
     * репозитории нет.
     */
    private suspend fun completeReport(
        caseNumber: String,
        createdAt: Instant,
        input: ScreeningInput,
        result: AiAnalysisResult.Complete,
    ): ScreeningReport {
        val paidAmount = parseAmount(input.details.paidAmount)
        val repairEstimate = parseAmount(input.details.repairEstimate)
        val rawDifference = if (paidAmount != null && repairEstimate != null) {
            repairEstimate - paidAmount
        } else {
            null
        }

        val accidentDate = accidentDateOf(input)
        val methodology = loadMethodology(accidentDate)
        val calculation = calculator.calculate(
            methodology.snapshot,
            CalculationInput(
                positions = result.positions,
                vehicle = VehicleInput(
                    vehicleCategoryKey = input.details.vehicleCategory?.wireName,
                    brandLabel = input.details.vehicleMake.takeIf { it.isNotBlank() },
                    accidentDate = accidentDate,
                    vehicleYear = parseYear(input.details.vehicleYear),
                    mileageKm = input.details.mileageKm,
                ),
            ),
        )

        return ScreeningReport(
            caseNumber = caseNumber,
            createdAt = createdAt.toString(),
            status = when {
                rawDifference == null -> ScreeningStatus.INSUFFICIENT
                rawDifference <= 0.0 -> ScreeningStatus.NO_DIFFERENCE
                else -> ScreeningStatus.REVIEW
            },
            routeLabel = routeLabelOf(input),
            paidAmount = paidAmount,
            repairEstimate = repairEstimate,
            rawDifference = rawDifference,
            findings = result.findings + calculation.findings() + referenceGapFindings(methodology.referenceGaps),
            // Список обязательных документов по ОСАГО и КАСКО в репозитории не зафиксирован
            // (требования приложения 1 касаются снимков, а не документов), поэтому список
            // недостающего остаётся пустым: называть документ отсутствующим можно только
            // по зафиксированному требованию.
            missingDocuments = emptyList(),
            vehicleLabel = vehicleLabel(input.details),
            insuranceType = input.details.insuranceType,
            franchise = parseAmount(input.details.franchise),
            demoMode = false,
            explanation = explanationOf(calculation),
            aiAssessment = result.assessment.foldIn(calculation, methodology.error),
        )
    }

    /**
     * Снимок справочника и список пробелов читаются по дате ДТП blocking-запросом в
     * `Dispatchers.IO`: ошибка БД не рвёт отчёт, а становится явной причиной — без
     * справочника калькулятор возвращает `null` с примечанием, а не выдуманное число.
     */
    private suspend fun loadMethodology(accidentDate: LocalDate?): MethodologyData {
        val result = runCatching {
            withContext(Dispatchers.IO) {
                methodologyRepository.snapshotFor(accidentDate) to methodologyRepository.referenceGaps()
            }
        }
        return MethodologyData(
            snapshot = result.getOrNull()?.first,
            referenceGaps = result.getOrNull()?.second ?: emptyList(),
            // Ошибка БД должна попасть в отчёт: без неё «справочник не прочитан» выглядит
            // как отсутствие данных, а не как сбой соединения.
            error = result.exceptionOrNull()?.let { "${it::class.simpleName}: ${it.message?.take(200)}" },
        )
    }

    private data class MethodologyData(
        val snapshot: MethodologySnapshot?,
        /** Разделы методики, которых в справочнике нет («не перенесено» ≠ «в методике нет»). */
        val referenceGaps: List<ReferenceGapRow>,
        val error: String?,
    )

    /**
     * Расчёт в отчёте: износ и путь «замена» — в `aiAssessment`, причины и пробелы —
     * отдельными findings. Пустой список заменяемых деталей означает «расчёт выполнен,
     * замен нет»; `null` — «расчёт не выполнялся».
     */
    private fun AIAssessment.foldIn(calculation: CalculationResult, snapshotError: String?): AIAssessment =
        copy(
            wearPercent = calculation.wear.percent?.toDouble(),
            partsToReplace = calculation.replaceParts(),
            positions = calculation.positionReports(),
            notes = (notes ?: emptyList()) + calculation.notes +
                listOfNotNull(snapshotError?.let { "Справочник методики не прочитан: ошибка БД — $it" }),
        )

    /**
     * Позиции расчёта в отчёте: без них нормо-час доходит до читателя, а строка
     * приложения 3, из которой он взят, — нет, и эксперту не сверить число с таблицей.
     * Причина отказа считается текстом самого исхода, поэтому в отчёте не может остаться
     * причина, которую калькулятор не выдавал.
     */
    private fun CalculationResult.positionReports(): List<AssessmentPosition>? =
        if (editionLabel == null) {
            null
        } else {
            positions.map { position ->
                val repair = position.outcome as? PositionOutcome.Repair
                AssessmentPosition(
                    part = position.part,
                    damageTerm = position.damageTerm,
                    damageClass = position.damageClass,
                    complexityCategory = position.complexityCategory,
                    areaSqm = position.areaSqm?.toDouble(),
                    outcome = when (position.outcome) {
                        is PositionOutcome.Repair -> "repair"
                        is PositionOutcome.Replacement -> "replacement"
                        is PositionOutcome.NotCalculated -> "not_calculated"
                    },
                    normHours = repair?.normHours?.toDouble(),
                    roundedUpFromArea = repair?.roundedUpFromArea?.toDouble(),
                    sourceRef = repair?.sourceRef,
                    reason = (position.outcome as? PositionOutcome.Replacement)?.reason
                        ?: (position.outcome as? PositionOutcome.NotCalculated)?.reason,
                )
            }
        }

    /**
     * Находимки калькулятора. Причина «деталь не определена» уже описана finding'ом CV
     * (`cv-part-unresolved-*`), поэтому она не повторяется: два одинаковых текста в
     * отчёте читатель принимает за два разных дефекта.
     */
    private fun CalculationResult.findings(): List<ScreeningFinding> {
        val findings = mutableListOf<ScreeningFinding>()

        positions.forEachIndexed { index, position ->
            val reason = (position.outcome as? PositionOutcome.NotCalculated)?.reason ?: return@forEachIndexed
            // Связка damage × part уже описана finding'ом `cv-part-unresolved-*`: повторять
            // её тем же текстом нельзя — читатель примет за два разных дефекта.
            if (reason.startsWith("деталь не определена")) return@forEachIndexed
            findings += ScreeningFinding(
                id = "calc-position-$index",
                title = "Позиция не посчитана по методике",
                description = "${positionLabel(position)}: $reason",
                severity = FindingSeverity.MEDIUM,
            )
        }

        positions.forEachIndexed { index, position ->
            val replacement = position.outcome as? PositionOutcome.Replacement ?: return@forEachIndexed
            findings += ScreeningFinding(
                id = "calc-replacement-$index",
                title = "Норматива ремонта нет — практичнее замена детали",
                description = "${positionLabel(position)}: ${replacement.reason}. " +
                    "Решение о замене остаётся за экспертом; затраты на замену берутся из каталога " +
                    "или справочника РСА и без цены отдают null.",
                severity = FindingSeverity.MEDIUM,
            )
        }

        wear.reasons.forEachIndexed { index, reason ->
            findings += ScreeningFinding(
                id = "calc-wear-$index",
                title = "Износ посчитан не полностью",
                description = reason,
                severity = if (wear.percent == null) FindingSeverity.MEDIUM else FindingSeverity.INFO,
            )
        }

        return findings
    }

    /** Метка позиции для текста finding'а: деталь · термин методики, класс CV — если термина нет. */
    private fun positionLabel(position: CalculatedPosition): String {
        val part = position.part ?: "деталь не определена"
        val term = position.damageTerm ?: position.damageClass ?: "вид повреждения не определён"
        return "$part · $term"
    }

    /**
     * Пробелы справочника в отчёте: без них «рублей нет» выглядит как решение методики,
     * а не как отсутствующий внешний справочник (гл. 6, ведёт РСА).
     */
    private fun referenceGapFindings(gaps: List<ReferenceGapRow>): List<ScreeningFinding> =
        gaps.map { gap ->
            ScreeningFinding(
                id = "methodology-gap-${gap.sectionKey}",
                title = "Справочник не перенесён — сумма не выводится",
                description = "${gap.sectionLabel}: ${gap.reason} (${gap.sourceRef})",
                severity = FindingSeverity.MEDIUM,
            )
        }

    /**
     * Дата ДТП из опроса (узел `when`, вопрос буквально формулирует зачем: «учитывать
     * применимые на тот момент правила`). Формат — ISO из `<input type="date">`, либо
     * `дд.мм.гггг`. Нераспознанная дата отдаёт `null`: редакция методики и срок
     * эксплуатации не подбираются «на глаз».
     */
    private fun accidentDateOf(input: ScreeningInput): LocalDate? {
        val value = input.answers.firstOrNull { it.questionId == "when" }?.value?.trim()?.takeIf { it.isNotEmpty() }
            ?: return null
        val iso = runCatching { LocalDate.parse(value, DateTimeFormatter.ISO_LOCAL_DATE) }
        if (iso.isSuccess) return iso.getOrNull()
        return runCatching { LocalDate.parse(value, DateTimeFormatter.ofPattern("dd.MM.yyyy")) }
            .getOrNull()
    }

    /** Год ТС: только четыре цифры, иначе срок эксплуатации не считается. */
    private fun parseYear(value: String): Int? {
        val digits = value.trim()
        if (digits.length != 4 || !digits.all { it.isDigit() }) return null
        val year = digits.toInt()
        return if (year in 1900..2100) year else null
    }

    private fun explanationOf(calculation: CalculationResult): String {
        val methodology = if (calculation.editionLabel == null) {
            "Расчёт по единой методике (этап [8]) не выполнен: справочник `methodology_*` не прочитан."
        } else {
            "Расчёт по единой методике (этап [8]) выполнен по редакции «${calculation.editionLabel}». " +
                "Нормо-часы: ${calculation.totalNormHours ?: "не выбраны — ${uncalculatedReasonsOf(calculation)}"}. " +
                "Износ: ${calculation.wear.percent?.let { "$it%" } ?: "не рассчитан"}."
        }
        return methodology + " Стоимости в рублях в отчёте нет: нормо-час — это не деньги, а справочник " +
            "средней стоимости ЗЧ, материалов и нормо-часа (гл. 6, ведёт РСА) в репозитории отсутствует. " +
            "Разница — арифметика двух сумм, введённых пользователем, а не заключение о недоплате. " +
            "Оценка ориентировочная и требует сверки экспертом."
    }

    /**
     * Причина «нормо-часы не выбраны» обязана называть то измерение, которого
     * действительно нет. С калибровкой пиксель → м² по отрезку известной длины площадь
     * уже приходит из CV, и прежняя формулировка («категория сложности и площадь в м²
     * не измерены») утверждала блокировку, которой нет: читатель искал бы дефект снимков
     * вместо severity-классификатора. Тексты берутся из исходов самих позиций, поэтому
     * в отчёте не может остаться причина, которую калькулятор не выдавал.
     */
    private fun uncalculatedReasonsOf(calculation: CalculationResult): String {
        val reasons = calculation.positions
            .mapNotNull { (it.outcome as? PositionOutcome.NotCalculated)?.reason }
            .distinct()
        val replacements = calculation.positions.count { it.outcome is PositionOutcome.Replacement }
        val parts = reasons.toMutableList()
        if (replacements > 0) {
            parts += "часть позиций выше предела приложения 3 — путь «замена», ремонтных нормо-часов в методике нет"
        }
        return parts.joinToString("; ").ifBlank { "ни одна позиция не посчитана по методике" }
    }

    /**
     * AI не отработал: отчёт честно говорит, что ничего не распознавалось. Суммы
     * пользователя сохраняются как введённые, `rawDifference` остаётся `null` — без
     * распознавания сравнивать нечего, а `aiAssessment` тут не появляется вовсе.
     */
    private fun placeholderReport(
        caseNumber: String,
        createdAt: Instant,
        input: ScreeningInput,
        reason: String,
    ): ScreeningReport =
        ScreeningReport(
            caseNumber = caseNumber,
            createdAt = createdAt.toString(),
            status = ScreeningStatus.INSUFFICIENT,
            routeLabel = routeLabelOf(input),
            paidAmount = parseAmount(input.details.paidAmount),
            repairEstimate = parseAmount(input.details.repairEstimate),
            rawDifference = null,
            findings = listOf(
                ScreeningFinding(
                    id = "analysis-unavailable",
                    title = "AI-анализ не выполнен",
                    description = "Ответы и данные дела сохранены. Документы и фотографии не " +
                        "распознавались; оценка, сравнение сумм и рекомендации не сформированы. " +
                        "Причина: $reason",
                    severity = FindingSeverity.INFO,
                ),
            ),
            missingDocuments = emptyList(),
            vehicleLabel = vehicleLabel(input.details),
            insuranceType = input.details.insuranceType,
            franchise = parseAmount(input.details.franchise),
            demoMode = false,
            explanation = "AI-анализ не выполнен ($reason). Этот placeholder не является оценкой " +
                "страховой выплаты и не анализирует содержимое файлов.",
        )

    /**
     * Маршрут в отчёте — метка полиса и последний ответ опроса. В графе нет id узлов для
     * «маршрута» (`SurveyAnswer` несёт только `questionId`), поэтому здесь метка ответа,
     * а не восстановленный путь по графу.
     */
    private fun routeLabelOf(input: ScreeningInput): String {
        val insurance = when (input.details.insuranceType) {
            InsuranceType.OSAGO -> "ОСАГО"
            InsuranceType.CASCO -> "КАСКО"
        }
        val lastAnswer = input.answers.lastOrNull()?.label?.takeIf { it.isNotBlank() }
        return if (lastAnswer == null) insurance else "$insurance · $lastAnswer"
    }
}
