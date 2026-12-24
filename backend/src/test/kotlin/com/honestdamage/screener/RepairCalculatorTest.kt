package com.honestdamage.screener

import com.honestdamage.screener.calculator.CalculationInput
import com.honestdamage.screener.calculator.DamagePositionInput
import com.honestdamage.screener.calculator.PositionOutcome
import com.honestdamage.screener.calculator.RepairCalculator
import com.honestdamage.screener.calculator.VehicleInput
import com.honestdamage.screener.methodology.ComplexityCategoryRow
import com.honestdamage.screener.methodology.DamageTermRow
import com.honestdamage.screener.methodology.MethodologyEditionRow
import com.honestdamage.screener.methodology.MethodologySnapshot
import com.honestdamage.screener.methodology.NormHourKind
import com.honestdamage.screener.methodology.NormHourRow
import com.honestdamage.screener.methodology.WearCoefficientRow
import com.honestdamage.screener.methodology.WearRuleRow
import java.math.BigDecimal
import java.time.LocalDate
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertIs
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/**
 * Калькулятор проверяется на синтетическом снимке справочника: значения таблиц
 * читаются из Postgres, а правила выбора строки — из кода, и именно правила здесь
 * и проверяются.
 */
class RepairCalculatorTest {
    private val calculator = RepairCalculator()

    private fun snapshot(
        normHours: List<NormHourRow>,
        wearCoefficients: List<WearCoefficientRow>,
        unverifiedRows: Map<String, Int> = emptyMap(),
        wearRule: WearRuleRow? = WearRuleRow(
            ruleKey = "wear_formula",
            formulaText = "Н_из = 100 × (1 − e^(−(ΔТ·Т + ΔL·Пр)))",
            maxWearPercent = BigDecimal("50.00"),
            sourceRef = "п. 4.1",
        ),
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
        wearRule = wearRule,
        damageTerms = listOf(
            DamageTermRow(1, "вмятина кузовной детали", "категории 1–2", "приложение 2"),
            DamageTermRow(2, "риска", "категория 1", "приложение 2"),
        ),
        complexityCategories = listOf(
            ComplexityCategoryRow(1, "повреждения без нарушения геометрии", "приложение 3"),
            ComplexityCategoryRow(2, "повреждения с деформацией", "приложение 3"),
            ComplexityCategoryRow(3, "разрушение детали", "приложение 3"),
        ),
        normHours = normHours,
        wearCoefficients = wearCoefficients,
        serviceLifeCoefficients = emptyList(),
        unverifiedRows = unverifiedRows,
    )

    private fun bodyRows(): List<NormHourRow> = listOf(
        NormHourRow(NormHourKind.BODY_REPAIR, 1, BigDecimal("0.01"), 1, BigDecimal("1.20"), "приложение 3, строка 1"),
        NormHourRow(NormHourKind.BODY_REPAIR, 5, BigDecimal("0.05"), 1, BigDecimal("2.40"), "приложение 3, строка 5"),
        NormHourRow(NormHourKind.BODY_REPAIR, 30, BigDecimal("0.30"), 1, BigDecimal("9.60"), "приложение 3, строка 30"),
        NormHourRow(NormHourKind.BODY_REPAIR, 31, BigDecimal("0.01"), 2, BigDecimal("2.00"), "приложение 3, строка 31"),
    )

    private fun coefficients(): List<WearCoefficientRow> = listOf(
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
        WearCoefficientRow(
            ordinal = 2,
            vehicleCategory = "passenger",
            vehicleLabel = "легковые",
            groupKey = "other_passenger",
            brandLabel = "Прочие легковые автомобили",
            deltaT = BigDecimal("0.145"),
            deltaL = BigDecimal("0.0030"),
            sourceRef = "приложение 4",
        ),
        WearCoefficientRow(
            ordinal = 3,
            vehicleCategory = "truck",
            vehicleLabel = "грузовые",
            groupKey = "truck_any",
            brandLabel = "Независимо от марки",
            deltaT = BigDecimal("0.055"),
            deltaL = BigDecimal("0.0020"),
            sourceRef = "приложение 4",
        ),
        WearCoefficientRow(
            ordinal = 4,
            vehicleCategory = "truck",
            vehicleLabel = "грузовые",
            groupKey = "truck_foreign_non_cis",
            brandLabel = "Иностранных изготовителей, кроме стран СНГ, независимо от марки",
            deltaT = BigDecimal("0.040"),
            deltaL = BigDecimal("0.0018"),
            sourceRef = "приложение 4",
        ),
    )

    private fun vehicle(
        category: String? = "passenger",
        brand: String? = "Toyota",
        accidentDate: LocalDate? = LocalDate.of(2026, 6, 1),
        vehicleYear: Int? = 2024,
        mileageKm: Int? = 1_000,
    ): VehicleInput = VehicleInput(
        vehicleCategoryKey = category,
        brandLabel = brand,
        accidentDate = accidentDate,
        vehicleYear = vehicleYear,
        mileageKm = mileageKm,
    )

    private fun position(
        part: String? = "капот",
        damageTerm: String? = "вмятина кузовной детали",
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

    @Test
    fun `norm hour is taken from the table row for the exact area`() {
        val result = calculator.calculate(
            snapshot(bodyRows(), coefficients()),
            CalculationInput(listOf(position()), vehicle()),
        )

        val outcome = result.positions.single().outcome
        assertIs<PositionOutcome.Repair>(outcome)
        assertEquals(BigDecimal("2.40"), outcome.normHours)
        assertEquals("приложение 3, строка 5", outcome.sourceRef)
        assertNull(outcome.roundedUpFromArea)
        assertEquals(BigDecimal("2.40"), result.totalNormHours)
    }

    @Test
    fun `area between table nodes rounds up and the rounding stays visible`() {
        val result = calculator.calculate(
            snapshot(bodyRows(), coefficients()),
            CalculationInput(listOf(position(areaSqm = BigDecimal("0.02"))), vehicle()),
        )

        val outcome = result.positions.single().outcome
        assertIs<PositionOutcome.Repair>(outcome)
        assertEquals(BigDecimal("2.40"), outcome.normHours)
        assertEquals(BigDecimal("0.02"), outcome.roundedUpFromArea)
    }

    @Test
    fun `area above the appendix limit goes to the replacement path`() {
        val result = calculator.calculate(
            snapshot(bodyRows(), coefficients()),
            CalculationInput(listOf(position(areaSqm = BigDecimal("0.45"))), vehicle()),
        )

        val outcome = result.positions.single().outcome
        assertIs<PositionOutcome.Replacement>(outcome)
        assertTrue(outcome.reason.contains("0.30"))
        assertNull(result.totalNormHours)
    }

    @Test
    fun `position without a measured complexity category is not calculated`() {
        val result = calculator.calculate(
            snapshot(bodyRows(), coefficients()),
            CalculationInput(listOf(position(complexityCategory = null)), vehicle()),
        )

        val outcome = result.positions.single().outcome
        assertIs<PositionOutcome.NotCalculated>(outcome)
        assertTrue(outcome.reason.contains("severity"))
        assertNull(result.totalNormHours)
    }

    @Test
    fun `position without a bound part is not calculated`() {
        val result = calculator.calculate(
            snapshot(bodyRows(), coefficients()),
            CalculationInput(listOf(position(part = null)), vehicle()),
        )

        assertIs<PositionOutcome.NotCalculated>(result.positions.single().outcome)
        assertNull(result.totalNormHours)
    }

    @Test
    fun `wear is computed from the chosen brand group, years and mileage`() {
        val result = calculator.calculate(
            snapshot(bodyRows(), coefficients()),
            CalculationInput(
                listOf(position()),
                vehicle(brand = "Nissan", accidentDate = LocalDate.of(2026, 6, 1), vehicleYear = 2025, mileageKm = 1_000),
            ),
        )

        // ΔТ=0,045 · 1 год + ΔL=0,0015 · 1 тыс. км = 0,0465 → 100 × (1 − e^(−0,0465)) = 4,54%.
        // Пробег входит в формулу в тысячах километров (п. 4.1), а не в километрах одометра.
        val wear = result.wear
        assertEquals(BigDecimal("4.54"), wear.percent)
        assertTrue(wear.reasons.isEmpty())
        assertTrue(wear.sourceRefs.any { it.contains("ΔТ=0.045") && it.contains("ΔL=0.0015") })
    }

    @Test
    fun `wear is capped at the ceiling of 50 percent of the part value`() {
        val result = calculator.calculate(
            snapshot(bodyRows(), coefficients()),
            CalculationInput(
                listOf(position()),
                vehicle(brand = "Nissan", accidentDate = LocalDate.of(2026, 6, 1), vehicleYear = 2010, mileageKm = 400_000),
            ),
        )

        // ΔТ=0,045 · 16 лет + ΔL=0,0015 · 400 тыс. км = 1,32 → 73,32%, но износ не может
        // превышать 50% стоимости детали — потолок применяется и остаётся в notes.
        val wear = result.wear
        assertEquals(BigDecimal("50.00"), wear.percent)
        assertTrue(wear.reasons.any { it.contains("потолком п. 4.1") })
    }

    @Test
    fun `wear on a realistic mileage is not pinned to the ceiling`() {
        val result = calculator.calculate(
            snapshot(bodyRows(), coefficients()),
            CalculationInput(
                listOf(position()),
                vehicle(brand = "Toyota", accidentDate = LocalDate.of(2026, 6, 1), vehicleYear = 2019, mileageKm = 78_000),
            ),
        )

        // ΔТ=0,045 · 7 лет + ΔL=0,0015 · 78 тыс. км = 0,432 → 35,08%. Если подставить
        // километры как есть, экспонента насыщается и износ на любом реальном пробеге
        // молча равен потолку — этот тест фиксирует единицу `Пр`.
        val wear = result.wear
        assertEquals(BigDecimal("35.08"), wear.percent)
        assertTrue(wear.reasons.isEmpty())
    }

    @Test
    fun `wear stays uncapped while the exponent is small`() {
        val result = calculator.calculate(
            snapshot(
                bodyRows(),
                listOf(
                    WearCoefficientRow(
                        ordinal = 1,
                        vehicleCategory = "passenger",
                        vehicleLabel = "легковые",
                        groupKey = "japan",
                        brandLabel = "Toyota",
                        deltaT = BigDecimal("0.05"),
                        deltaL = BigDecimal("0.0001"),
                        sourceRef = "приложение 4",
                    ),
                ),
            ),
            CalculationInput(
                listOf(position()),
                vehicle(brand = "Toyota", accidentDate = LocalDate.of(2026, 6, 1), vehicleYear = 2025, mileageKm = 1_000),
            ),
        )

        // ΔТ=0,05 · 1 год + ΔL=0,0001 · 1 тыс. км = 0,0501 → 100 × (1 − e^(−0,0501)) = 4,89% ниже потолка 50%.
        assertEquals(BigDecimal("4.89"), result.wear.percent)
        assertTrue(result.wear.reasons.isEmpty())
        assertTrue(result.wear.formulaText!!.contains("Н_из"))
    }

    @Test
    fun `unknown passenger brand falls back to the appendix group for other passenger cars`() {
        val result = calculator.calculate(
            snapshot(bodyRows(), coefficients()),
            CalculationInput(listOf(position()), vehicle(brand = "Zotye")),
        )

        assertTrue(result.wear.sourceRefs.any { it.contains("ΔТ=0.145") })
    }

    @Test
    fun `truck brand cannot pick between the two appendix groups`() {
        val result = calculator.calculate(
            snapshot(bodyRows(), coefficients()),
            CalculationInput(listOf(position()), vehicle(category = "truck", brand = "Volvo")),
        )

        assertNull(result.wear.percent)
        assertTrue(result.wear.reasons.any { it.contains("решение эксперта") })
    }

    @Test
    fun `missing mileage blocks wear and names the unverified appendix`() {
        val result = calculator.calculate(
            snapshot(bodyRows(), coefficients(), unverifiedRows = mapOf("methodology_average_mileage" to 172)),
            CalculationInput(listOf(position()), vehicle(mileageKm = null)),
        )

        assertNull(result.wear.percent)
        assertTrue(result.wear.reasons.any { it.contains("needs_verification") })
        assertTrue(result.notes.any { it.contains("methodology_average_mileage") })
    }

    @Test
    fun `missing accident date blocks wear instead of guessing today`() {
        val result = calculator.calculate(
            snapshot(bodyRows(), coefficients()),
            CalculationInput(listOf(position()), vehicle(accidentDate = null)),
        )

        assertNull(result.wear.percent)
        assertTrue(result.wear.reasons.any { it.contains("дата ДТП") })
    }

    @Test
    fun `calculation without a snapshot reports no calculation`() {
        val result = calculator.calculate(null, CalculationInput(listOf(position()), vehicle()))

        assertNull(result.editionLabel)
        assertNull(result.totalNormHours)
        assertNull(result.wear.percent)
        assertTrue(result.notes.any { it.contains("Справочник методики не прочитан") })
    }

    @Test
    fun `total norm hours requires every position to be calculated`() {
        val result = calculator.calculate(
            snapshot(bodyRows(), coefficients()),
            CalculationInput(
                listOf(position(), position(part = "переднее стекло", complexityCategory = null)),
                vehicle(),
            ),
        )

        assertEquals(2, result.positions.size)
        assertNull(result.totalNormHours)
        assertNotNull(result.notes.firstOrNull { it.contains("не посчитаны") })
    }
}
