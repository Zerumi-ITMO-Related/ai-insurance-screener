package com.honestdamage.screener.screening

import com.honestdamage.screener.model.AttachmentMetadata
import com.honestdamage.screener.model.CaseDetails
import com.honestdamage.screener.model.DocumentKind
import com.honestdamage.screener.model.ScreeningReport
import com.honestdamage.screener.model.SurveyAnswer

data class ScreeningInput(
    val answers: List<SurveyAnswer>,
    val details: CaseDetails,
    val attachments: List<UploadedAttachment>,
)

data class UploadedAttachment(
    val name: String,
    val kind: DocumentKind,
    val contentType: String,
    val bytes: ByteArray,
)

data class ScreeningCaseRecord(
    val report: ScreeningReport,
    val answers: List<SurveyAnswer>,
    val details: CaseDetails,
    val attachmentKinds: List<DocumentKind>,
)
