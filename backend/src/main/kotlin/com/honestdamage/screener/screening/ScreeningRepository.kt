package com.honestdamage.screener.screening

interface ScreeningRepository {
    suspend fun save(record: ScreeningCaseRecord)
}
