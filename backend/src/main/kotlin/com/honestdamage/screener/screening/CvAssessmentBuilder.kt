package com.honestdamage.screener.screening

import com.honestdamage.screener.model.AIAssessment
import com.honestdamage.screener.model.AIDamageFinding
import com.honestdamage.screener.model.DamageStatus
import com.honestdamage.screener.model.DocumentKind
import com.honestdamage.screener.model.FindingSeverity
import com.honestdamage.screener.model.ScreeningFinding
import java.util.Locale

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

    /** Класс CarDD → термин закрытого словаря видов повреждения (приложение 2 к п. 46). */
    private val METHODOLOGY_TERMS = mapOf(
        "dent" to "вмятина кузовной детали",
        "scratch" to "риска",
        "crack" to "трещина или разлом детали кузова",
        "glass shatter" to "разрушение (трещина, разлом, пробоина) стеклянной или пластмассовой детали окна, фары, фонаря",
        "lamp broken" to "отрыв, выпадение или разрушение элемента конструкции кузова",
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
        "iou_below_threshold" to "IoU маски повреждения с маской детали не выше 0,5",
        "equal_overlap_area" to "равное перекрытие с двумя деталями — выбор остаётся за экспертом",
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
                // Термин closed-словаря из таблицы выше; `tire flat` термина не имеет.
                damageType = METHODOLOGY_TERMS[observation.damageClass],
                // Категория сложности — из справочника `methodology_complexity_category`,
                // а не из кода: слой чтения справочника ещё не написан, поэтому позиция
                // остаётся с null, а не с категорией «по классу датасета».
                complexityCategory = null,
                damageClass = observation.damageClass,
                evidence = evidenceOf(onPhoto),
            )
        }

        val notes = buildList {
            analyzed.firstOrNull { it.response.disclaimer.isNotBlank() }?.let { add(it.response.disclaimer) }
            add("Отчёт собран по наблюдениям CV (этапы [0..3]); расчёт по единой методике — этап [8] — не подключён.")
            if (observations.isEmpty()) {
                add("Отсутствие повреждений на снимках не означает их отсутствия на автомобиле: " +
                    "недостаточные или нераспознанные снимки дают такой же результат.")
            }
        }

        return AiAnalysisResult.Complete(
            assessment = AIAssessment(
                model = MODEL_LABEL,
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
            findings = buildFindings(analyzed, observations, skippedFiles, documentKinds),
        )
    }

    private fun evidenceOf(onPhoto: ObservationOnPhoto): List<String> {
        val observation = onPhoto.observation
        val image = onPhoto.photo.response.image

        val term = METHODOLOGY_TERMS[observation.damageClass]
        val damageLine = when {
            observation.damageClass == "tire flat" -> "класс CarDD: tire flat — $TIRE_FLAT_NOTE"
            term != null -> "вид повреждения: ${observation.damageClass} → «$term» (приложение 2 к п. 46)"
            // Класс вне закрытого словаря: термин не подбирается и не выдумывается.
            else -> "класс CarDD: ${observation.damageClass} — термина методики в словаре нет"
        }

        val binding = if (observation.partStatus == "assigned") {
            "привязка к детали: IoU ${decimal(observation.iou)}, перекрытие ${observation.overlapPx} px " +
                "(правило связки damage × part: IoU > 0,5)"
        } else {
            "привязка к детали: не выполнена — ${unresolvedReasonOf(observation)}"
        }

        return listOf(
            damageLine,
            "уверенность damage-модели: ${decimal(observation.damageScore)}",
            binding,
            "площадь в кадре: ${observation.areaFramePx} px (${decimal(observation.frameRatio)} доли кадра); " +
                "площадь в м² не отдаётся — калибровки пиксель → м² по масштабной линейке (приложение 1) нет",
            "снимок «${onPhoto.photo.attachment.name}» ${image.width}×${image.height} px, " +
                "бокс ${decimal(observation.box.x)},${decimal(observation.box.y)} " +
                "${decimal(observation.box.w)}×${decimal(observation.box.h)}",
        )
    }

    private fun buildFindings(
        analyzed: List<AnalyzedPhoto>,
        observations: List<ObservationOnPhoto>,
        skippedFiles: List<UploadedAttachment>,
        documentKinds: List<DocumentKind>,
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
            id = "calculator-blocked",
            title = "Стоимость ремонта не рассчитана",
            description = "Калькулятор по единой методике (этап [8]) не подключён, поэтому расхождений сумм в " +
                "отчёте нет: выплата и оценка ремонта — числа, введённые пользователем." +
                (if (blockers.isEmpty()) "" else " Блокировки сервиса: ${blockers.joinToString("; ")}."),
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

    private fun methodologyTermOrClass(observation: AiObservationWire): String =
        METHODOLOGY_TERMS[observation.damageClass] ?: observation.damageClass

    private fun label(part: String): String = PART_LABELS[part] ?: part

    private fun decimal(value: Double): String = String.format(Locale.ROOT, "%.3f", value)
}
