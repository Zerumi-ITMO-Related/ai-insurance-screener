package com.honestdamage.screener.database

import com.honestdamage.screener.model.DocumentKind
import com.honestdamage.screener.screening.ScreeningCaseRecord
import com.honestdamage.screener.screening.ScreeningRepository
import com.zaxxer.hikari.HikariDataSource
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json

class PostgresScreeningRepository(
    private val dataSource: HikariDataSource,
    private val json: Json,
) : ScreeningRepository {
    override suspend fun save(record: ScreeningCaseRecord) {
        withContext(Dispatchers.IO) {
            dataSource.connection.use { connection ->
                connection.prepareStatement(
                    """
                    INSERT INTO screening_cases (
                        case_number,
                        created_at,
                        answers,
                        case_details,
                        attachment_kinds,
                        report
                    ) VALUES (?, ?::timestamptz, ?::jsonb, ?::jsonb, ?::jsonb, ?::jsonb)
                    """.trimIndent(),
                ).use { statement ->
                    statement.setString(1, record.report.caseNumber)
                    statement.setString(2, record.report.createdAt)
                    statement.setString(3, json.encodeToString(record.answers))
                    statement.setString(4, json.encodeToString(record.details))
                    statement.setString(5, json.encodeToString<List<DocumentKind>>(record.attachmentKinds))
                    statement.setString(6, json.encodeToString(record.report))
                    statement.executeUpdate()
                }
            }
        }
    }
}
