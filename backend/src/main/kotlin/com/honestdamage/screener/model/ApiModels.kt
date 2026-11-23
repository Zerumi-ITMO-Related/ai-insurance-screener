package com.honestdamage.screener.model

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

@Serializable
enum class InsuranceType {
    OSAGO,
    CASCO,
}

@Serializable
enum class DocumentKind {
    @SerialName("insurance_calculation")
    INSURANCE_CALCULATION,

    @SerialName("inspection_act")
    INSPECTION_ACT,

    @SerialName("policy")
    POLICY,

    @SerialName("payment_confirmation")
    PAYMENT_CONFIRMATION,

    @SerialName("repair_estimate")
    REPAIR_ESTIMATE,

    @SerialName("repair_order")
    REPAIR_ORDER,

    @SerialName("damage_photos")
    DAMAGE_PHOTOS,

    @SerialName("other")
    OTHER,
}

@Serializable
data class QuestionOption(
    val value: String,
    val label: String,
    val description: String? = null,
)

@Serializable
data class QuestionNode(
    val id: String,
    val type: QuestionType,
    val title: String,
    val description: String? = null,
    val placeholder: String? = null,
    val required: Boolean = false,
    val options: List<QuestionOption>? = null,
    val transitions: Map<String, String>? = null,
    val next: String? = null,
    val actionLabel: String? = null,
)

@Serializable
enum class QuestionType {
    @SerialName("text")
    TEXT,

    @SerialName("date")
    DATE,

    @SerialName("single_select")
    SINGLE_SELECT,

    @SerialName("info")
    INFO,
}

@Serializable
data class QuestionnaireFlow(
    val schemaVersion: String,
    val startNodeId: String,
    val nodes: Map<String, QuestionNode>,
)

@Serializable
data class SurveyAnswer(
    val questionId: String,
    val questionTitle: String,
    val value: String,
    val label: String,
)

@Serializable
data class CaseDetails(
    val insuranceType: InsuranceType,
    val insurer: String,
    val paidAmount: String,
    val repairEstimate: String,
    val vehicleMake: String,
    val vehicleModel: String,
    val vehicleYear: String,
    val franchise: String,
    val damages: List<String>,
)

@Serializable
data class AttachmentMetadata(
    val name: String,
    val kind: DocumentKind,
)

@Serializable
data class ScreeningFinding(
    val id: String,
    val title: String,
    val description: String,
    val severity: FindingSeverity,
    val source: String? = null,
)

@Serializable
enum class FindingSeverity {
    @SerialName("high")
    HIGH,

    @SerialName("medium")
    MEDIUM,

    @SerialName("info")
    INFO,
}

@Serializable
enum class ScreeningStatus {
    @SerialName("review")
    REVIEW,

    @SerialName("insufficient")
    INSUFFICIENT,

    @SerialName("no_difference")
    NO_DIFFERENCE,
}

@Serializable
data class AIDamageFinding(
    val part: String,
    val status: DamageStatus,
    val confidence: Double? = null,
    val evidence: List<String>? = null,
)

@Serializable
enum class DamageStatus {
    @SerialName("confirmed")
    CONFIRMED,

    @SerialName("possible")
    POSSIBLE,

    @SerialName("not_detected")
    NOT_DETECTED,
}

@Serializable
data class AIAssessment(
    val damageVerdict: String? = null,
    val damageConfidence: Double? = null,
    val damageItems: List<AIDamageFinding>? = null,
    val repairCostEstimate: RepairCostEstimate? = null,
    val model: String? = null,
)

@Serializable
data class RepairCostEstimate(
    val min: Double,
    val max: Double,
)

@Serializable
data class ScreeningReport(
    val caseNumber: String,
    val createdAt: String,
    val status: ScreeningStatus,
    val routeLabel: String,
    val paidAmount: Double?,
    val repairEstimate: Double?,
    val rawDifference: Double?,
    val findings: List<ScreeningFinding>,
    val missingDocuments: List<DocumentKind>,
    val vehicleLabel: String,
    val insuranceType: InsuranceType,
    val franchise: Double?,
    val demoMode: Boolean,
    val explanation: String,
    val aiAssessment: AIAssessment? = null,
)

@Serializable
data class ApiError(
    val code: String,
    val message: String,
)

@Serializable
data class ErrorEnvelope(
    val error: ApiError,
)
