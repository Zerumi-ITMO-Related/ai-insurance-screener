package com.honestdamage.screener.screening

import java.util.UUID

/**
 * Генератор номера кейса. Формат `CASE-XXXXXXXX` зафиксирован контрактом отчёта
 * (`ScreeningReport.caseNumber`) и тестом; `screening_cases.case_number` — PK по этим
 * восьми символам, то есть есть риск коллизии (AGENTS.md «Известные ограничения»).
 * Расширять формат здесь нельзя: это отдельное решение с миграцией, а не побочный
 * эффект связки.
 */
interface CaseNumberGenerator {
    fun next(): String
}

/** Первые 8 hex-символов UUID v4 — как в исходном каркасе. */
class UUIDCaseNumberGenerator : CaseNumberGenerator {
    override fun next(): String = "CASE-" + UUID.randomUUID().toString().take(8).uppercase()
}
