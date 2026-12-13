export type Stage = 'home' | 'survey' | 'details' | 'upload' | 'analyzing' | 'report';

export type InsuranceType = 'OSAGO' | 'CASCO';
export type SettlementStatus = 'paid' | 'repair' | 'refused' | 'pending' | 'not_applied';
export type DocumentKind =
  | 'insurance_calculation'
  | 'inspection_act'
  | 'policy'
  | 'payment_confirmation'
  | 'repair_estimate'
  | 'repair_order'
  | 'damage_photos'
  | 'other';

export type QuestionOption = {
  value: string;
  label: string;
  description?: string;
};

export type QuestionNode = {
  id: string;
  type: 'text' | 'date' | 'single_select' | 'info';
  title: string;
  description?: string;
  placeholder?: string;
  required?: boolean;
  options?: QuestionOption[];
  transitions?: Record<string, string>;
  next?: string;
  actionLabel?: string;
};

export type QuestionnaireFlow = {
  schemaVersion: string;
  startNodeId: string;
  nodes: Record<string, QuestionNode>;
};

export type SurveyAnswer = {
  questionId: string;
  questionTitle: string;
  value: string;
  label: string;
};

/**
 * Категория (вид) ТС — closed-словарь приложения 4 к п. 46 Положения ЦБ РФ № 755-П.
 * Значения совпадают с `SerialName` enum `VehicleCategory` в backend и с колонкой
 * `vehicle_category` справочника `methodology_wear_coefficient`.
 */
export type VehicleCategory =
  | 'passenger'
  | 'truck'
  | 'bus'
  | 'trolleybus_tram'
  | 'trailer_truck'
  | 'trailer_passenger'
  | 'motorcycle'
  | 'moped'
  | 'special'
  | 'bicycle';

export type CaseDetails = {
  insuranceType: InsuranceType;
  insurer: string;
  paidAmount: string;
  repairEstimate: string;
  vehicleMake: string;
  vehicleModel: string;
  vehicleYear: string;
  franchise: string;
  damages: string[];
  vehicleCategory: VehicleCategory | null;
  mileageKm: number | null;
};

export type Attachment = {
  id: string;
  file: File;
  kind: DocumentKind;
};

export type ScreeningPayload = {
  answers: SurveyAnswer[];
  details: CaseDetails;
  attachments: Attachment[];
};

export type FindingSeverity = 'high' | 'medium' | 'info';

export type ScreeningFinding = {
  id: string;
  title: string;
  description: string;
  severity: FindingSeverity;
  source?: string;
};

export type AIDamageFinding = {
  part: string;
  status: 'confirmed' | 'possible' | 'not_detected';
  confidence?: number;
  evidence?: string[];
};

export type AIAssessment = {
  damageVerdict?: string;
  damageConfidence?: number;
  damageItems?: AIDamageFinding[];
  repairCostEstimate?: { min: number; max: number };
  model?: string;
};

export type ScreeningReport = {
  caseNumber: string;
  createdAt: string;
  status: 'review' | 'insufficient' | 'no_difference';
  routeLabel: string;
  paidAmount: number | null;
  repairEstimate: number | null;
  rawDifference: number | null;
  findings: ScreeningFinding[];
  missingDocuments: DocumentKind[];
  vehicleLabel: string;
  insuranceType: InsuranceType;
  franchise: number | null;
  demoMode: boolean;
  explanation: string;
  aiAssessment?: AIAssessment;
};
