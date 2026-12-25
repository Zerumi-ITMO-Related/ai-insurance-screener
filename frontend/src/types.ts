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

/**
 * Отметка масштабной линейки на снимке: концы отрезка известной длины в пикселях
 * исходного снимка. Зеркало `RulerCalibration` из `ApiModels.kt`. Координаты — в пикселях
 * `naturalWidth`/`naturalHeight`, а не в размерах показа: бэкенд сверяет их с кадром
 * CV-сервиса и при расхождении калибровку снимает.
 */
export type RulerCalibration = {
  lengthCm: number;
  fromX: number;
  fromY: number;
  toX: number;
  toY: number;
  imageWidthPx: number;
  imageHeightPx: number;
};

export type Attachment = {
  id: string;
  file: File;
  kind: DocumentKind;
  /** Калибровка пиксель → м²; `null` — линейку не отмечали, площадь в м² не вычисляется. */
  ruler: RulerCalibration | null;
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
  // Вид повреждения — термин closed-словаря приложения 2 к п. 46, а не класс датасета.
  damageType?: string;
  // Категория сложности этого термина из приложения 3, как напечатана в источнике («1–2»).
  complexityCategory?: string;
  // Класс CV как есть (CarDD) — для аудита маппинга, не для вывода эксперту.
  damageClass?: string;
  evidence?: string[];
};

export type AIAssessment = {
  damageVerdict?: string;
  damageConfidence?: number;
  damageItems?: AIDamageFinding[];
  repairCostEstimate?: { min: number; max: number };
  // Износ Н_из по формуле п. 4.1, проценты. null — калькулятор не считал справочник.
  wearPercent?: number;
  // Позиции, где ремонт по таблице нормо-часов не применим (площадь > 0,30 кв. м):
  // путь «замена», решение за экспертом. null — расчёт не выполнялся.
  partsToReplace?: string[];
  // Позиции расчёта по детали: нормо-часы и строка справочника, из которой они взяты.
  // null — расчёт не выполнялся; пустой массив — расчёт выполнен и позиций нет.
  positions?: AssessmentPosition[] | null;
  // Дисклеймеры и пробелы, которые сервис вернул вместе с оценкой.
  notes?: string[];
  model?: string;
};

// Одна позиция расчёта (этап [7]): измерение, исход и цитата строки справочника.
// Отсутствие числа — null с явной причиной, а не среднее по классу.
export type AssessmentPosition = {
  part: string | null;
  damageTerm: string | null;
  damageClass: string | null;
  complexityCategory: number | null;
  areaSqm: number | null;
  outcome: 'repair' | 'replacement' | 'not_calculated';
  normHours?: number | null;
  roundedUpFromArea?: number | null;
  sourceRef?: string | null;
  reason?: string | null;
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
