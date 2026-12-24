package com.honestdamage.screener.screening

import com.honestdamage.screener.calculator.DamagePositionInput
import com.honestdamage.screener.model.AIAssessment
import com.honestdamage.screener.model.AIDamageFinding
import com.honestdamage.screener.model.DamageStatus
import com.honestdamage.screener.model.DocumentKind
import com.honestdamage.screener.model.FindingSeverity
import com.honestdamage.screener.model.ScreeningFinding
import java.math.BigDecimal
import java.util.Locale
import kotlin.math.roundToInt

/** Снимок, который CV-сервис обработал, вместе с его ответом. */
data class AnalyzedPhoto(val attachment: UploadedAttachment, val response: AiAnalyzeResponseWire)

/** Наблюдение вместе со снимком, откуда оно взято. */
data class ObservationOnPhoto(val observation: AiObservationWire, val photo: AnalyzedPhoto)

/**
 * Наблюдения CV-сервиса → `AIAssessment` и findings отчёта.
 *
 * Здесь нет ни арифметики, ни порождений: переносится ровно то, что сервис измерил.
 * Два словаря ниже — закрытые таблицы из AGENTS.md, а не генерация: класс CarDD →
 * термин методики (сверен с приложением 2 к п. 46) и класс детали → русская метка.
 * Чисел, которых сервис не отдаёт, здесь не появляется: стоимость в рублях,
 * нормо-часы, категория сложности и площадь в м² остаются `null`.
 */
object CvAssessmentBuilder {
    const val MODEL_LABEL = "damage-seg + parts-seg (ONNX, этапы [0..3])"
    /** Метка меняется только когда severity действительно отдала категорию: без её
     *  графа отчёт не может называть себя этапом [4]. */
    const val MODEL_LABEL_WITH_SEVERITY = "damage-seg + parts-seg + severity (ONNX, этапы [0..4])"

    /** Словарь категорий приложения 3: значение вне него — не категория, а брак ответа. */
    private val COMPLEXITY_CATEGORIES = setOf(1, 2, 3)

    /**
     * Класс CarDD → термины закрытого словаря видов повреждения (приложение 2 к п. 46).
     * Значения — строки, побайтово совпадающие с `methodology_damage_type.term`
     * (seed `V4`, `human_verified`), а не пересказ: калькулятор ищет термин как ключ,
     * и позиция с неподобранным термином не считается. Классу, которому подходит
     * несколько терминов, список кандидатов остаётся как есть: выбор термина —
     * решение эксперта, а не «похожий» термин, подставленный сервисом.
     */
    private val METHODOLOGY_TERMS = mapOf(
        "dent" to listOf("Вмятина"),
        "scratch" to listOf("Риска"),
        "crack" to listOf("Трещина"),
        // «Разрушение» — разделение элемента на несколько мелких частей или полная
        // потеря формы: разбитое стекло идёт сюда, а не в «Трещина».
        "glass shatter" to listOf("Разрушение"),
        // CarDD «lamp broken» сливает разные термины методики: отрыв фрагмента
        // элемента, выпадение детали с места посадки и разрушение элемента в крошку.
        "lamp broken" to listOf("Отрыв", "Выпадение", "Разрушение"),
    )

    /** В CarDD нет вида повреждения методики для сплюснутого колеса — это внешний признак. */
    private const val TIRE_FLAT_NOTE =
        "вида повреждения методики нет: сплюснутое колесо — внешний признак категории «повреждение колеса»"

    /** Класс детектора деталей (carparts-seg) → русская метка для отчёта. */
    private val PART_LABELS = mapOf(
        "back_bumper" to "задний бампер",
        "back_door" to "задняя дверь",
        "back_glass" to "заднее стекло",
        "back_left_door" to "задняя левая дверь",
        "back_left_light" to "задний левый фонарь",
        "back_light" to "задний фонарь",
        "back_right_door" to "задняя правая дверь",
        "back_right_light" to "задний правый фонарь",
        "front_bumper" to "передний бампер",
        "front_door" to "передняя дверь",
        "front_glass" to "переднее стекло",
        "front_left_door" to "передняя левая дверь",
        "front_left_light" to "передняя левая фара",
        "front_light" to "передняя фара",
        "front_right_door" to "передняя правая дверь",
        "front_right_light" to "передняя правая фара",
        "hood" to "капот",
        "left_mirror" to "левое зеркало",
        "object" to "объект (не деталь кузова)",
        "right_mirror" to "правое зеркало",
        "tailgate" to "дверь багажника",
        "trunk" to "багажник",
        "wheel" to "колесо",
    )

    private val UNRESOLVED_REASONS = mapOf(
        "no_part_detections" to "детектор деталей не нашёл ни одной детали в кадре",
        "no_intersection" to "маска повреждения не пересеклась ни с одной маской детали",
        "containment_below_threshold" to "на детали лежит не больше половины маски повреждения (порог 0,5)",
        "equal_overlap_area" to "равная доля покрытия двумя деталями — выбор остаётся за экспертом",
        "empty_damage_mask" to "маска повреждения пустая",
    )

    fun build(
        analyzed: List<AnalyzedPhoto>,
        skippedFiles: List<UploadedAttachment>,
        documentKinds: List<DocumentKind>,
    ): AiAnalysisResult.Complete {
        val observations = analyzed.flatMap { photo ->
            photo.response.observations.map { ObservationOnPhoto(it, photo) }
        }
        val photos = analyzed.size
        // Калибровка считается один раз на снимок: позиция и строка evidence обязаны
        // смотреть на одно и то же число см/px, а не вычислять его дважды.
        val readings = analyzed.associateWith { photo ->
            RulerArea.readingOf(
                ruler = photo.attachment.ruler,
                frameWidthPx = photo.response.image.width,
                frameHeightPx = photo.response.image.height,
            )
        }
        val verdict = if (observations.isEmpty()) {
            "CV не нашёл повреждений на снимках ($photos)"
        } else {
            val withDamage = analyzed.count { it.response.observations.isNotEmpty() }
            "CV нашёл ${observations.size} повреждений на $withDamage снимках из $photos"
        }

        val items = observations.map { onPhoto ->
            val observation = onPhoto.observation
            AIDamageFinding(
                // `part` в контракте не nullable: неопределённая деталь называется явно,
                // а не подставляется первая подряд.
                part = observation.part?.let { label(it) } ?: "деталь не определена",
                status = if (observation.partStatus == "assigned") DamageStatus.CONFIRMED else DamageStatus.POSSIBLE,
                confidence = observation.damageScore,
                // Термин closed-словаря: одиночный кандидат из таблицы выше. Класс с
                // несколькими терминами, как и `tire flat`, остаётся без термина.
                damageType = methodologyTerm(observation.damageClass),
                // Категория сложности — измерение severity-классификатора, а не класс
                // датасета: без неё позиция остаётся null, и нормо-час не выбирается.
                complexityCategory = complexityCategoryOf(observation)?.toString(),
                damageClass = observation.damageClass,
                evidence = evidenceOf(onPhoto, readings.getValue(onPhoto.photo)),
            )
        }

        val positions = observations.map { onPhoto ->
            val observation = onPhoto.observation
            DamagePositionInput(
                // Позиция считается по детали: неопределённая деталь остаётся null,
                // а не подставляется первая подряд.
                part = observation.part.takeIf { observation.partStatus == "assigned" },
                damageTerm = methodologyTerm(observation.damageClass),
                // Категория сложности — то же измерение, что и в позиции отчёта: площадь
                // и категория берутся из одной позиции, а не вычисляются дважды.
                complexityCategory = complexityCategoryOf(observation),
                // Площадь в м²: CV-сервис её не отдаёт (`area_sqm` всегда null), поэтому она
                // считается из площади маски в px кадра и калибровки по отмеченной линейке
                // (приложение 1 к п. 46). Без отметки — null: калькулятор по позиции отдаёт
                // finding, а не нормо-час «на глаз».
                areaSqm = observation.areaSqm?.let { BigDecimal(it.toString()) }
                    ?: RulerArea.areaSqm(readings.getValue(onPhoto.photo), observation.areaFramePx),
                damageClass = observation.damageClass,
            )
        }

        val notes = buildList {
            analyzed.firstOrNull { it.response.disclaimer.isNotBlank() }?.let { add(it.response.disclaimer) }
            add("Наблюдения CV (этапы [0..3]); нормо-часы, износ и путь «замена» считает " +
                "калькулятор методики (этап [8]) по справочнику `methodology_*`.")
            if (observations.isEmpty()) {
                add("Отсутствие повреждений на снимках не означает их отсутствия на автомобиле: " +
                    "недостаточные или нераспознанные снимки дают такой же результат.")
            }
        }

        return AiAnalysisResult.Complete(
            assessment = AIAssessment(
                // Метка отражает то, что реально отдало числа: без категории severity
                // этап [4] в отчёте не заявляется.
                model = if (observations.any { complexityCategoryOf(it.observation) != null }) {
                    MODEL_LABEL_WITH_SEVERITY
                } else {
                    MODEL_LABEL
                },
                damageVerdict = verdict,
                // Агрегата уверенности у «вердикта» нет: это счётчик наблюдений, а не
                // утверждение модели с вероятностью.
                damageConfidence = null,
                damageItems = items,
                // Рублей в отчёте нет: нормо-часы — это не деньги, а справочника средней
                // стоимости ЗЧ и нормо-часа (гл. 6, ведёт РСА) в сервисе нет.
                repairCostEstimate = null,
                wearPercent = null,
                // Путь «замены» (площадь > 0,30 кв. м) требует площади в м², а её CV не
                // отдаёт до калибровки по масштабной линейке: список замены не объявляется.
                partsToReplace = null,
                notes = notes,
            ),
            findings = buildFindings(analyzed, observations, skippedFiles, documentKinds, readings),
            positions = positions,
        )
    }

    private fun evidenceOf(onPhoto: ObservationOnPhoto, reading: RulerReading?): List<String> {
        val observation = onPhoto.observation
        val image = onPhoto.photo.response.image

        val term = methodologyTerm(observation.damageClass)
        val candidates = termCandidates(observation.damageClass)
        val damageLine = when {
            observation.damageClass == "tire flat" -> "класс CarDD: tire flat — $TIRE_FLAT_NOTE"
            term != null -> "вид повреждения: ${observation.damageClass} → «$term» (приложение 2 к п. 46)"
            candidates.isNotEmpty() ->
                "вид повреждения: ${observation.damageClass} → терминов методики несколько " +
                    "(${candidates.joinToString(" / ")}), термин не выбран: выбор остаётся за экспертом"
            // Класс вне закрытого словаря: термин не подбирается и не выдумывается.
            else -> "класс CarDD: ${observation.damageClass} — термина методики в словаре нет"
        }

        val binding = if (observation.partStatus == "assigned") {
            "привязка к детали: на детали лежит ${decimal(observation.containment)} маски повреждения, " +
                "перекрытие ${observation.overlapPx} px (IoU ${decimal(observation.iou)}; " +
                "правило связки damage × part: доля > 0,5)"
        } else {
            // Число остаётся даже при неудачной привязке: читатель обязан видеть, насколько
            // measurement не дошёл до порога, а не только название причины.
            "привязка к детали: не выполнена — ${unresolvedReasonOf(observation)}; " +
                "измеренная доля маски повреждения на деталь ${decimal(observation.containment)} " +
                "(правило связки: доля > 0,5), IoU ${decimal(observation.iou)}"
        }

        return listOf(
            damageLine,
            "уверенность damage-модели: ${decimal(observation.damageScore)}",
            binding,
            severityLine(observation),
            "площадь в кадре: ${observation.areaFramePx} px (${decimal(observation.frameRatio)} доли кадра); " +
                areaLine(observation, reading),
            "снимок «${onPhoto.photo.attachment.name}» ${image.width}×${image.height} px, " +
                "бокс ${decimal(observation.box.x)},${decimal(observation.box.y)} " +
                "${decimal(observation.box.w)}×${decimal(observation.box.h)}",
        )
    }

    /**
     * Строка площади. Квадратные метры берутся только из измеренной калибровки: без
     * отметки линейки формулировка остаётся прежней («не отдаётся»), отмеченная и
     * неприменимая линейка называет причину, и ни в одном случае число не выдумывается.
     */
    private fun areaLine(observation: AiObservationWire, reading: RulerReading?): String =
        when (reading) {
            is RulerReading.Calibrated -> {
                val squareMeters = RulerArea.areaSqm(reading, observation.areaFramePx)
                if (squareMeters == null) {
                    "площадь в м² не вычисляется: маска повреждения в кадре 0 px"
                } else {
                    "площадь в м²: ${squareMeters.toPlainString()} по калибровке " +
                        "${String.format(Locale.ROOT, "%.4f", reading.cmPerFramePx)} см/px " +
                        "(линейка ${reading.rulerPxInFrame.roundToInt()} px кадра, приложение 1 к п. 46)"
                }
            }
            is RulerReading.Unusable -> "площадь в м² не применена: ${reading.reason}"
            null ->
                "площадь в м² не отдаётся — калибровки пиксель → м² по масштабной линейке " +
                    "(приложение 1 к п. 46) на этом снимке нет"
        }

    private fun buildFindings(
        analyzed: List<AnalyzedPhoto>,
        observations: List<ObservationOnPhoto>,
        skippedFiles: List<UploadedAttachment>,
        documentKinds: List<DocumentKind>,
        readings: Map<AnalyzedPhoto, RulerReading?>,
    ): List<ScreeningFinding> {
        val findings = mutableListOf<ScreeningFinding>()

        observations.filter { it.observation.partStatus != "assigned" }.forEachIndexed { index, onPhoto ->
            findings += ScreeningFinding(
                id = "cv-part-unresolved-${index + 1}",
                title = "Повреждение не привязано к детали",
                description = "${methodologyTermOrClass(onPhoto.observation)} на снимке " +
                    "«${onPhoto.photo.attachment.name}»: ${unresolvedReasonOf(onPhoto.observation)}. " +
                    "Нормо-час по такой позиции не выбирается — деталь обязан определить эксперт.",
                severity = FindingSeverity.MEDIUM,
            )
        }

        // Класс датасета, покрывающий несколько терминов методики: позиция остаётся
        // без термина, и это отдельный finding — иначе отчёт молчит о нерешённом выборе.
        observations.map { it.observation.damageClass }.distinct()
            .filter { termCandidates(it).isNotEmpty() }
            .forEachIndexed { index, damageClass ->
                findings += ScreeningFinding(
                    id = "cv-term-ambiguous-${index + 1}",
                    title = "Вид повреждения требует выбора термина",
                    description = "класс CV «$damageClass» покрывает несколько терминов приложения 2 " +
                        "(${termCandidates(damageClass).joinToString(" / ")}): нормо-час по такой позиции " +
                        "не выбирается, термин обязан определить эксперт.",
                    severity = FindingSeverity.MEDIUM,
                )
            }

        // Отмеченная линейка, которую нельзя применить: finding обязателен — без него
        // отметка на снимке читается как измерение, а площади в м² у позиции нет.
        analyzed.forEachIndexed { index, photo ->
            val unusable = readings[photo] as? RulerReading.Unusable ?: return@forEachIndexed
            findings += ScreeningFinding(
                id = "cv-ruler-unusable-${index + 1}",
                title = "Линейка отмечена, но калибровка не применена",
                description = "снимок «${photo.attachment.name}»: ${unusable.reason}. " +
                    "Площадь в м² по этому снимку не вычисляется, поэтому нормо-час по позиции не берётся.",
                severity = FindingSeverity.MEDIUM,
            )
        }

        // Категория сложности — второе из двух чисел, по которым берётся нормо-час
        // (строка приложения 3 = площадь × категория). Группировка по причине, а не по
        // наблюдению: три позиции с одной причиной — один finding, а не три одинаковых.
        // Категория вне словаря (severity != null, но не 1/2/3) имеет отдельный finding
        // ниже — в группе «не определена» она удвоила бы одно и то же замечание.
        observations.filter { it.observation.severity == null }
            .groupBy { severityAbsenceReason(it.observation) }
            .entries
            .toList()
            .forEachIndexed { index, entry ->
                val reason = entry.key
                val group = entry.value
                val where = group.joinToString(", ") {
                    "${methodologyTermOrClass(it.observation)} на «${it.photo.attachment.name}»"
                }
                findings += ScreeningFinding(
                    id = "cv-severity-missing-${index + 1}",
                    title = "Категория сложности не определена",
                    description = "$where: $reason. Нормо-час приложения 3 выбирается по площади " +
                        "и категории сложности, поэтому по таким позициям он не считается: категорию " +
                        "обязан дать severity-классификатор (этап [4]) или определить эксперт.",
                    severity = FindingSeverity.MEDIUM,
                )
            }

        // Категория вне словаря 1/2/3: позиция не считается, и это отдельный finding —
        // молча отбросить значение значило бы потерять брак ответа сервиса.
        observations.filter { it.observation.severity != null && complexityCategoryOf(it.observation) == null }
            .forEachIndexed { index, onPhoto ->
                findings += ScreeningFinding(
                    id = "cv-severity-out-of-range-${index + 1}",
                    title = "CV вернул категорию вне словаря методики",
                    description = "Сервис вернул категорию ${onPhoto.observation.severity} для " +
                        "${methodologyTermOrClass(onPhoto.observation)} на снимке " +
                        "«${onPhoto.photo.attachment.name}», а словарь приложения 3 — 1, 2, 3. " +
                        "Значение не использовано: нормо-час по нему не выбирается.",
                    severity = FindingSeverity.MEDIUM,
                )
            }

        analyzed.flatMap { it.response.findings }.forEachIndexed { index, finding ->
            findings += ScreeningFinding(
                id = "cv-service-${index + 1}",
                title = "Замечание CV-сервиса",
                description = finding,
                severity = FindingSeverity.INFO,
            )
        }

        val blockers = analyzed.flatMap { it.response.calculatorBlockers }.distinct()
        findings += ScreeningFinding(
            id = "calculator-no-prices",
            title = "Стоимость ремонта в рублях не рассчитана",
            description = "Калькулятор единой методики (этап [8]) считает нормо-часы, износ и путь «замена» " +
                "по справочнику `methodology_*`, но рублей в отчёте нет: справочника средней стоимости ЗЧ, " +
                "материалов и нормо-часа (гл. 6, ведёт РСА) в репозитории нет. Выплата и оценка ремонта — " +
                "числа, введённые пользователем." +
                (if (blockers.isEmpty()) "" else " Блокировки CV-сервиса: ${blockers.joinToString("; ")}."),
            severity = FindingSeverity.INFO,
        )

        if (documentKinds.isNotEmpty()) {
            findings += ScreeningFinding(
                id = "ocr-not-connected",
                title = "Документы не распознаются",
                description = "OCR (этап [5]) не подключён: поля актов, расчётов и счетов не извлечены " +
                    "(" + documentKinds.joinToString(", ") { it.name.lowercase() } + "). " +
                    "Сверка выплаты с актом возможна только после подключения OCR и сверки полей человеком.",
                severity = FindingSeverity.INFO,
            )
        }

        if (skippedFiles.isNotEmpty()) {
            findings += ScreeningFinding(
                id = "cv-skipped-files",
                title = "Файлы не переданы в CV",
                description = "В CV-анализ передаются только изображения; не переданы: " +
                    skippedFiles.joinToString(", ") { "${it.name} (${it.contentType})" },
                severity = FindingSeverity.INFO,
            )
        }

        return findings
    }

    private fun unresolvedReasonOf(observation: AiObservationWire): String =
        UNRESOLVED_REASONS[observation.unresolvedReason]
            ?: observation.unresolvedReason
            ?: "причина не указана"

    /** Категория сложности: только значение из словаря приложения 3, иначе null. */
    private fun complexityCategoryOf(observation: AiObservationWire): Int? =
        observation.severity?.takeIf { it in COMPLEXITY_CATEGORIES }

    private fun severityAbsenceReason(observation: AiObservationWire): String =
        observation.severityReason
            ?: observation.severity?.let { "сервис вернул категорию $it вне словаря 1/2/3" }
            ?: "severity-классификатор не вернул категорию"

    /** Строка аудита позиции: категория с уверенностью, либо причина, почему её нет. */
    private fun severityLine(observation: AiObservationWire): String {
        val category = complexityCategoryOf(observation)
        if (category != null) {
            val definition = observation.severityDefinition?.let { " — ${it}" } ?: ""
            return "категория сложности: $category (уверенность ${decimal(observation.severityConfidence ?: 0.0)}, " +
                "severity-классификатор по кропу$definition; приложение 3 к п. 46)"
        }
        return "категория сложности не определена: ${severityAbsenceReason(observation)}"
    }

    /** Термин методики, только когда классу соответствует ровно один термин словаря. */
    private fun methodologyTerm(damageClass: String): String? =
        METHODOLOGY_TERMS[damageClass]?.singleOrNull()

    /** Кандидаты, когда класс покрывает несколько терминов: выбрать обязан эксперт. */
    private fun termCandidates(damageClass: String): List<String> =
        METHODOLOGY_TERMS[damageClass]?.takeIf { it.size > 1 } ?: emptyList()

    private fun methodologyTermOrClass(observation: AiObservationWire): String =
        methodologyTerm(observation.damageClass) ?: observation.damageClass

    private fun label(part: String): String = PART_LABELS[part] ?: part

    private fun decimal(value: Double): String = String.format(Locale.ROOT, "%.3f", value)
}
