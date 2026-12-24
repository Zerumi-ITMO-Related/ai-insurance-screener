package com.honestdamage.screener.database

import com.honestdamage.screener.methodology.ComplexityCategoryRow
import com.honestdamage.screener.methodology.DamageTermRow
import com.honestdamage.screener.methodology.MethodologyEditionRow
import com.honestdamage.screener.methodology.MethodologyRepository
import com.honestdamage.screener.methodology.MethodologySnapshot
import com.honestdamage.screener.methodology.NormHourKind
import com.honestdamage.screener.methodology.NormHourRow
import com.honestdamage.screener.methodology.ReferenceGapRow
import com.honestdamage.screener.methodology.ServiceLifeCoefficientRow
import com.honestdamage.screener.methodology.VerificationStatus
import com.honestdamage.screener.methodology.WearCoefficientRow
import com.honestdamage.screener.methodology.WearRuleRow
import com.zaxxer.hikari.HikariDataSource
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.math.BigDecimal
import java.sql.Connection
import java.sql.Date
import java.sql.ResultSet
import java.time.LocalDate

/**
 * Реализация справочника методики поверх Postgres. Таблицы наполняются только
 * Flyway-миграциями `V2…V14`; здесь читается, но не правится: значения, не
 * подтверждённые человеком, должны оставаться в базе со своим статусом, а не
 * «починяются» на лету.
 */
class PostgresMethodologyRepository(
    private val dataSource: HikariDataSource,
) : MethodologyRepository {
    override suspend fun snapshotFor(damageDate: LocalDate?): MethodologySnapshot? =
        withContext(Dispatchers.IO) {
            dataSource.connection.use { connection ->
                val edition = findEdition(connection, damageDate) ?: return@use null
                MethodologySnapshot(
                    edition = edition,
                    wearRule = loadWearRule(connection, edition.id),
                    damageTerms = loadDamageTerms(connection, edition.id),
                    complexityCategories = loadComplexityCategories(connection, edition.id),
                    normHours = loadNormHours(connection, edition.id),
                    wearCoefficients = loadWearCoefficients(connection, edition.id),
                    serviceLifeCoefficients = loadServiceLifeCoefficients(connection, edition.id),
                    unverifiedRows = countUnverifiedRows(connection, edition.id),
                )
            }
        }

    override suspend fun referenceGaps(): List<ReferenceGapRow> = withContext(Dispatchers.IO) {
        dataSource.connection.use { connection ->
            connection.prepareStatement(
                """
                SELECT section_key, section_label, reason, source_ref, status
                FROM methodology_reference_gap
                ORDER BY id
                """.trimIndent(),
            ).use { statement ->
                statement.executeQuery().list { row ->
                    ReferenceGapRow(
                        sectionKey = row.getString("section_key"),
                        sectionLabel = row.getString("section_label"),
                        reason = row.getString("reason"),
                        sourceRef = row.getString("source_ref"),
                        status = row.getString("status"),
                    )
                }
            }
        }
    }

    /**
     * Редакция по дате ДТП. Если дата неизвестна, а редакций несколько, выбрать
     * нельзя — калькулятор обязан остановиться на `null`, а не взять «последнюю».
     */
    private fun findEdition(connection: Connection, damageDate: LocalDate?): MethodologyEditionRow? {
        if (damageDate == null) {
            val editions = queryEditions(
                connection,
                """
                SELECT id, document_number, edition_label, adopted_on, effective_from, effective_to, source_ref
                FROM methodology_edition
                WHERE status = ?
                ORDER BY effective_from DESC
                """.trimIndent(),
                damageDate,
            )
            return editions.singleOrNull()
        }
        return queryEditions(
            connection,
            """
            SELECT id, document_number, edition_label, adopted_on, effective_from, effective_to, source_ref
            FROM methodology_edition
            WHERE status = ? AND effective_from <= ? AND (effective_to IS NULL OR effective_to >= ?)
            ORDER BY effective_from DESC
            LIMIT 1
            """.trimIndent(),
            damageDate,
        ).firstOrNull()
    }

    private fun queryEditions(
        connection: Connection,
        sql: String,
        damageDate: LocalDate?,
    ): List<MethodologyEditionRow> = connection.prepareStatement(sql).use { statement ->
        statement.setString(1, VerificationStatus.HUMAN_VERIFIED.name.lowercase())
        var index = 2
        if (damageDate != null) {
            statement.setDate(index++, Date.valueOf(damageDate))
            statement.setDate(index++, Date.valueOf(damageDate))
        }
        statement.executeQuery().list { row ->
            MethodologyEditionRow(
                id = row.getInt("id"),
                documentNumber = row.getString("document_number"),
                editionLabel = row.getString("edition_label"),
                adoptedOn = row.getDate("adopted_on").toLocalDate(),
                effectiveFrom = row.getDate("effective_from").toLocalDate(),
                effectiveTo = row.getDate("effective_to")?.toLocalDate(),
                sourceRef = row.getString("source_ref"),
            )
        }
    }

    private fun loadWearRule(connection: Connection, editionId: Int): WearRuleRow? =
        connection.prepareStatement(
            """
            SELECT rule_key, formula_text, max_wear_percent, source_ref
            FROM methodology_wear_rule
            WHERE edition_id = ? AND status = ?
            ORDER BY rule_key
            LIMIT 1
            """.trimIndent(),
        ).use { statement ->
            statement.setInt(1, editionId)
            statement.setString(2, VerificationStatus.HUMAN_VERIFIED.name.lowercase())
            statement.executeQuery().list { row ->
                WearRuleRow(
                    ruleKey = row.getString("rule_key"),
                    formulaText = row.getString("formula_text"),
                    maxWearPercent = row.getBigDecimal("max_wear_percent"),
                    sourceRef = row.getString("source_ref"),
                )
            }.firstOrNull()
        }

    private fun loadDamageTerms(connection: Connection, editionId: Int): List<DamageTermRow> =
        connection.prepareStatement(
            """
            SELECT ordinal, term, characteristic, source_ref
            FROM methodology_damage_type
            WHERE edition_id = ? AND status = ?
            ORDER BY ordinal
            """.trimIndent(),
        ).use { statement ->
            statement.setInt(1, editionId)
            statement.setString(2, VerificationStatus.HUMAN_VERIFIED.name.lowercase())
            statement.executeQuery().list { row ->
                DamageTermRow(
                    ordinal = row.getInt("ordinal"),
                    term = row.getString("term"),
                    characteristic = row.getString("characteristic"),
                    sourceRef = row.getString("source_ref"),
                )
            }
        }

    private fun loadComplexityCategories(connection: Connection, editionId: Int): List<ComplexityCategoryRow> =
        connection.prepareStatement(
            """
            SELECT complexity_category, definition, source_ref
            FROM methodology_complexity_category
            WHERE edition_id = ? AND status = ?
            ORDER BY complexity_category
            """.trimIndent(),
        ).use { statement ->
            statement.setInt(1, editionId)
            statement.setString(2, VerificationStatus.HUMAN_VERIFIED.name.lowercase())
            statement.executeQuery().list { row ->
                ComplexityCategoryRow(
                    complexityCategory = row.getInt("complexity_category"),
                    definition = row.getString("definition"),
                    sourceRef = row.getString("source_ref"),
                )
            }
        }

    private fun loadNormHours(connection: Connection, editionId: Int): List<NormHourRow> =
        connection.prepareStatement(
            """
            SELECT kind, ordinal, area_sqm, complexity_category, norm_hours, source_ref
            FROM methodology_norm_hour
            WHERE edition_id = ? AND status = ?
            ORDER BY kind, ordinal
            """.trimIndent(),
        ).use { statement ->
            statement.setInt(1, editionId)
            statement.setString(2, VerificationStatus.HUMAN_VERIFIED.name.lowercase())
            statement.executeQuery().list { row ->
                NormHourRow(
                    kind = NormHourKind.valueOf(row.getString("kind").uppercase()),
                    ordinal = row.getInt("ordinal"),
                    areaSqm = row.getBigDecimal("area_sqm"),
                    complexityCategory = row.getInt("complexity_category"),
                    normHours = row.getBigDecimal("norm_hours"),
                    sourceRef = row.getString("source_ref"),
                )
            }
        }

    private fun loadWearCoefficients(connection: Connection, editionId: Int): List<WearCoefficientRow> =
        connection.prepareStatement(
            """
            SELECT ordinal, vehicle_category, vehicle_label, group_key, brand_label, delta_t, delta_l, source_ref
            FROM methodology_wear_coefficient
            WHERE edition_id = ? AND status = ?
            ORDER BY ordinal
            """.trimIndent(),
        ).use { statement ->
            statement.setInt(1, editionId)
            statement.setString(2, VerificationStatus.HUMAN_VERIFIED.name.lowercase())
            statement.executeQuery().list { row ->
                WearCoefficientRow(
                    ordinal = row.getInt("ordinal"),
                    vehicleCategory = row.getString("vehicle_category"),
                    vehicleLabel = row.getString("vehicle_label"),
                    groupKey = row.getString("group_key"),
                    brandLabel = row.getString("brand_label"),
                    deltaT = row.getBigDecimal("delta_t"),
                    deltaL = row.getBigDecimal("delta_l"),
                    sourceRef = row.getString("source_ref"),
                )
            }
        }

    private fun loadServiceLifeCoefficients(
        connection: Connection,
        editionId: Int,
    ): List<ServiceLifeCoefficientRow> = connection.prepareStatement(
        """
        SELECT vehicle_class, vehicle_label, years_label, service_years_from, service_years_to, coefficient, source_ref
        FROM methodology_service_life_coefficient
        WHERE edition_id = ? AND status = ?
        ORDER BY vehicle_class, service_years_from
        """.trimIndent(),
    ).use { statement ->
        statement.setInt(1, editionId)
        statement.setString(2, VerificationStatus.HUMAN_VERIFIED.name.lowercase())
        statement.executeQuery().list { row ->
            ServiceLifeCoefficientRow(
                vehicleClass = row.getString("vehicle_class"),
                vehicleLabel = row.getString("vehicle_label"),
                yearsLabel = row.getString("years_label"),
                serviceYearsFrom = row.getInt("service_years_from"),
                serviceYearsTo = row.getInt("service_years_to").takeIf { !row.wasNull() },
                coefficient = row.getBigDecimal("coefficient"),
                sourceRef = row.getString("source_ref"),
            )
        }
    }

    // Статусы считаются по всем таблицам справочника: калькулятор по числу строк
    // понимает, что раздел есть, но человеческой сверки не дождался, и отдаёт null с finding.
    private fun countUnverifiedRows(connection: Connection, editionId: Int): Map<String, Int> {
        val tables = listOf(
            "methodology_wear_rule",
            "methodology_damage_type",
            "methodology_complexity_category",
            "methodology_norm_hour",
            "methodology_wear_coefficient",
            "methodology_service_life_coefficient",
            "methodology_individual_wear_factor",
            "methodology_zero_wear_item",
            "methodology_average_mileage",
            "methodology_volume_coefficient",
        )
        val sql = tables.joinToString("\nUNION ALL\n") {
            "SELECT '$it' AS table_name, count(*) AS rows_count FROM $it WHERE edition_id = ? AND status <> ?"
        }
        return connection.prepareStatement(sql).use { statement ->
            var index = 1
            tables.forEach {
                statement.setInt(index++, editionId)
                statement.setString(index++, VerificationStatus.HUMAN_VERIFIED.name.lowercase())
            }
            statement.executeQuery().list { row ->
                val count = row.getInt("rows_count")
                row.getString("table_name") to count
            }.filter { it.second > 0 }.toMap()
        }
    }
}

private inline fun <T> ResultSet.list(transform: (ResultSet) -> T): List<T> {
    val result = mutableListOf<T>()
    while (next()) {
        result += transform(this)
    }
    close()
    return result
}
