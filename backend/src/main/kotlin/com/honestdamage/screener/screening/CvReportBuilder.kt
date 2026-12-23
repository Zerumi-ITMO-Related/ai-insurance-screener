package com.honestdamage.screener.screening

import com.honestdamage.screener.model.AIAssessment
import com.honestdamage.screener.model.AIDamageFinding
import com.honestdamage.screener.model.CVAssessment
import com.honestdamage.screener.model.CvBox
import com.honestdamage.screener.model.CvObservation
import com.honestdamage.screener.model.DamageStatus
import com.honestdamage.screener.model.FindingSeverity
import com.honestdamage.screener.model.ScreeningFinding
import com.honestdamage.screener.model.ScreeningReport
import com.honestdamage.screener.model.ScreeningStatus
import java.time.Instant

/**
 * Отчёт из CV-наблюдений AI-сервиса.
 *
 * Сумм в нём нет по построению: нормо-часы требуют площадь в кв. м (калибровки
 * «пиксель → м²» по масштабной линейке нет), рубли требуют справочник средней
 * стоимости ЗЧ и нормо-часа (гл. 6, ведёт РСА) — его в репозитории нет. Статус
 * поэтому `insufficient`, `rawDifference` — null, причина — явный finding.
 */
object CvReportBuilder {
    fun build(
        caseNumber: String,
        createdAt: Instant,
        input: ScreeningInput,
        response: AiAnalyzeResponseWire,
    ): ScreeningReport {
        val details = input.details
        val assigned = response.observations.count { it.partStatus == CV_PART_ASSIGNED }

        return ScreeningReport(
            caseNumber = caseNumber,
            createdAt = createdAt,
            status = ScreeningStatus.INSUFFICIENT,
            routeLabel = "CV-распознавание без расчёта",
            paidAmount = parseAmount(details.paidAmount),
            repairEstimate = parseAmount(details.repairEstimate),
            rawDifference = null,
            findings = buildFindings(response),
            missingDocuments = emptyList(),
            vehicleLabel = vehicleLabel(details),
            insuranceType = details.insuranceType,
            franchise = details.franchise,
            demoMode = false,
            explanation = explain(response, assigned),
            aiAssessment = buildAssessment(response, assigned),
        )
    }

    private fun buildFindings(response: AiAnalyzeResponseWire): List<ScreeningFinding> {
        val findings = mutableListOf<ScreeningFinding>()

        findings += ScreeningFinding(
            id = "cv-01",
            severity = FindingSeverity.HIGH,
            title = "Расчёт стоимости не выполнен",
            description = response.calculatorBlockers.joinToString(" ").ifBlank {
                "Калькулятор методики не активен."
            },
            impact = "Сумма ремонта и разница с выплатой не рассчитаны: в отчёте нет ни одного выдуманного числа.",
        )

        if (response.observations.isEmpty()) {
            findings += ScreeningFinding(
                id = "cv-02",
                severity = FindingSeverity.INFO,
                title = "Повреждений на снимках не обнаружено",
                description = "Ни одно детектирование не превысило порог уверенности damage-детектора. " +
                    "Это не вывод «повреждений нет»: детектор обучен на CarDD, перенос на фотографии " +
                    "клиентов не измерен (доменный сдвиг).",
                impact = "Распознавание не даёт позиций для методики.",
            )
        }

        if (response.findings.isNotEmpty()) {
            findings += ScreeningFinding(
                id = "cv-03",
                severity = FindingSeverity.MEDIUM,
                title = "Замечания CV-конвейера",
                description = response.findings.joinToString(" "),
                impact = "Часть позиций методики не может быть собрана из этих наблюдений.",
            )
        }

        if (response.photoErrors.isNotEmpty()) {
            val details = response.photoErrors.joinToString("; ") { error ->
                "снимок ${error.photoIndex + 1}: ${error.message ?: "ошибка не описана"}"
            }
            findings += ScreeningFinding(
                id = "cv-04",
                severity = FindingSeverity.INFO,
                title = "Снимки, которые AI-сервис не обработал",
                description = details,
                impact = "Распознавание неполное: обработано ${response.photosAnalyzed} из ${response.photosTotal}.",
            )
        }

        return findings
    }

    private fun buildAssessment(response: AiAnalyzeResponseWire, assigned: Int): AIAssessment =
        AIAssessment(
            damageVerdict = verdict(response, assigned),
            damageItems = response.observations.map { observation ->
                AIDamageFinding(
                    part = observation.part ?: "деталь не привязана",
                    damageType = observation.methodologyTerm
                        ?: "термин методики не назначен (класс CarDD: ${observation.damageClass})",
                    severity = severityLabel(observation.complexityCategory),
                    status = if (observation.partStatus == CV_PART_ASSIGNED) {
                        DamageStatus.CONFIRMED
                    } else {
                        DamageStatus.POSSIBLE
                    },
                    confidence = observation.damageScore,
                    evidence = listOf(
                        "CarDD: ${observation.damageClass}",
                        "снимок ${observation.photoIndex + 1}",
                        "IoU связки: ${observation.iou}",
                        "перекрытие масок: ${observation.overlapPx} px²",
                        "площадь в кадре: ${observation.areaFramePx} px² (в м² не переведена)",
                    ),
                )
            },
            cv = CVAssessment(
                status = response.status,
                photosTotal = response.photosTotal,
                photosAnalyzed = response.photosAnalyzed,
                observations = response.observations.map { observation ->
                    CvObservation(
                        photoIndex = observation.photoIndex,
                        damageClass = observation.damageClass,
                        methodologyTerm = observation.methodologyTerm,
                        complexityCategory = observation.complexityCategory,
                        damageScore = observation.damageScore,
                        part = observation.part,
                        partStatus = observation.partStatus,
                        partScore = observation.partScore,
                        iou = observation.iou,
                        overlapPx = observation.overlapPx,
                        areaFramePx = observation.areaFramePx,
                        box = CvBox(
                            x1 = observation.box.x1,
                            y1 = observation.box.y1,
                            x2 = observation.box.x2,
                            y2 = observation.box.y2,
                        ),
                    )
                },
            ),
        )

    private fun verdict(response: AiAnalyzeResponseWire, assigned: Int): String {
        if (response.observations.isEmpty()) {
            return "Damage-детектор не нашёл повреждений на распознанных снимках."
        }
        val unassigned = response.observations.size - assigned
        val classes = response.observations
            .groupingBy { it.damageClass }
            .eachCount()
            .entries
            .joinToString(", ") { (damageClass, count) -> "$damageClass × $count" }
        return "Распознано ${response.observations.size} наблюдений ($classes), " +
            "деталь привязана к ${assigned}${if (unassigned > 0) ", без детали — $unassigned" else ""}."
    }

    private fun explain(response: AiAnalyzeResponseWire, assigned: Int): String {
        val blockers = response.calculatorBlockers.joinToString(" ").ifBlank { "причина не описана"}
        return "AI-сервис обработал ${response.photosAnalyzed} из ${response.photosTotal} снимков; " +
            "наблюдений: ${response.observations.size}, деталь привязана в ${assigned}. " +
            "Расчёт стоимости не выполнен: $blockers " +
            "Сумма ремонта и разница с выплатой в отчёте отсутствуют — вместо числа там findings."
    }

    /** Термин методики, а не «light/moderate/severe»: severity — категория сложности приложения 3. */
    private fun severityLabel(complexityCategory: Int?): String =
        complexityCategory?.let { "категория сложности $it" } ?: "категория сложности не определена"
}
