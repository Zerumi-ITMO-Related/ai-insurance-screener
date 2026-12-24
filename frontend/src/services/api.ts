import { localQuestionnaire } from '../data/questionnaire';
import type {
  DocumentKind,
  InsuranceType,
  QuestionnaireFlow,
  ScreeningPayload,
  ScreeningReport,
  SurveyAnswer,
} from '../types';

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '');

function isQuestionnaireFlow(value: unknown): value is QuestionnaireFlow {
  if (!value || typeof value !== 'object') return false;
  const flow = value as Partial<QuestionnaireFlow>;
  return Boolean(
    flow.schemaVersion &&
      flow.startNodeId &&
      flow.nodes &&
      typeof flow.nodes === 'object' &&
      flow.nodes[flow.startNodeId],
  );
}

export async function loadQuestionnaire(): Promise<{ flow: QuestionnaireFlow; source: 'backend' | 'local' }> {
  if (API_BASE_URL) {
    try {
      const response = await fetch(`${API_BASE_URL}/api/questionnaire`, {
        headers: { Accept: 'application/json' },
      });
      if (!response.ok) throw new Error(`Questionnaire API returned ${response.status}`);
      const json: unknown = await response.json();
      if (!isQuestionnaireFlow(json)) throw new Error('Questionnaire API returned an invalid flow');
      return { flow: json, source: 'backend' };
    } catch (error) {
      console.warn('Could not load backend questionnaire; using the local fallback.', error);
    }
  }
  return { flow: localQuestionnaire, source: 'local' };
}

function asNumber(value: string): number | null {
  const parsed = Number(value.replace(/\s/g, '').replace(',', '.'));
  return value.trim() && Number.isFinite(parsed) && parsed >= 0 ? parsed : null;
}

function answerValue(answers: SurveyAnswer[], questionId: string): string | undefined {
  return answers.find((answer) => answer.questionId === questionId)?.value;
}

function settlementStatus(answers: SurveyAnswer[]): string | undefined {
  return answers.find((answer) => answer.questionId.endsWith('-settlement'))?.value
    ?? answerValue(answers, 'settlement-status');
}

function resolveRoute(answers: SurveyAnswer[], selectedInsuranceType?: InsuranceType): string {
  const participantCount = answerValue(answers, 'participants');
  const liability = answerValue(answers, participantCount === 'two' ? 'two-liability' : 'multi-liability');
  const roadEvent = answerValue(answers, 'single-pothole') === 'yes';
  const singleIdentified = answerValue(answers, 'single-identified') === 'yes';
  const policyType = selectedInsuranceType
    ? selectedInsuranceType === 'CASCO' ? 'casco' : 'osago'
    : answerValue(answers, 'policy-type');
  const hasCasco = policyType ? policyType === 'casco' : answerValue(answers, 'has-casco') === 'yes';

  if (roadEvent) return hasCasco ? 'Проверить покрытие по КАСКО; отдельно оценить ответственность владельца дороги' : 'Повреждение дороги: отдельно оценить ответственность владельца дороги';
  if (policyType === 'unknown') return 'Уточнить вид полиса и решение страховой по обращению';
  if (participantCount === 'one') {
    if (hasCasco) return 'Проверить условия покрытия и решение страховой по КАСКО';
    if (singleIdentified) return 'Возможное требование по ОСАГО другого участника; проверить доказательства и документы';
    return 'Основание для страхового возмещения пока неочевидно — требуется уточнение';
  }
  if (liability === 'other' || liability === 'no') {
    return hasCasco
      ? 'Проверить выбранное урегулирование по КАСКО и документы другого участника'
      : 'В первую очередь проверить урегулирование по ОСАГО другого участника';
  }
  if (liability === 'me' || liability === 'yes') return hasCasco ? 'В первую очередь проверить покрытие по КАСКО' : 'По введённым данным выплата по ОСАГО за собственный ущерб неочевидна';
  return hasCasco ? 'Проверить покрытие по КАСКО и учесть распределение ответственности' : 'Уточнить распределение ответственности и основание обращения по ОСАГО';
}

function expectedDocuments(answers: SurveyAnswer[]): DocumentKind[] {
  const status = settlementStatus(answers);
  const expected: DocumentKind[] = ['damage_photos', 'policy'];
  if (status === 'paid' || status === 'refused' || status === 'repair') {
    expected.push('insurance_calculation', 'inspection_act');
  }
  if (status === 'paid') expected.push('payment_confirmation');
  if (status === 'repair') expected.push('repair_order');
  return expected;
}

function analyzeCaseLocally(payload: ScreeningPayload): ScreeningReport {
  const paidAmount = asNumber(payload.details.paidAmount);
  const repairEstimate = asNumber(payload.details.repairEstimate);
  const rawDifference = paidAmount !== null && repairEstimate !== null ? repairEstimate - paidAmount : null;
  const missingDocuments = expectedDocuments(payload.answers).filter(
    (kind) => !payload.attachments.some((attachment) => attachment.kind === kind),
  );
  const findings = [] as ScreeningReport['findings'];

  if (repairEstimate === null) {
    findings.push({
      id: 'missing-repair-estimate',
      title: 'Нет второй суммы для сравнения',
      description: 'Добавьте расчёт ремонта страховой или независимую смету. Пока нельзя даже арифметически сопоставить выплату и стоимость восстановления.',
      severity: 'medium',
    });
  }
  if (paidAmount === null && ['paid', 'repair', 'refused'].includes(settlementStatus(payload.answers) ?? '')) {
    findings.push({
      id: 'missing-paid-amount',
      title: 'Не указана сумма решения или выплаты',
      description: 'Укажите сумму из решения страховой или платёжного документа. Значение можно будет сверить с загруженным файлом после подключения распознавания.',
      severity: 'medium',
    });
  }
  if (missingDocuments.length > 0) {
    findings.push({
      id: 'missing-documents',
      title: 'Для проверки не хватает документов',
      description: `Не прикреплены: ${missingDocuments.map(documentLabel).join(', ')}. Без них часть проверок будет недоступна.`,
      severity: 'medium',
    });
  }
  if (payload.details.damages.length > 0) {
    findings.push({
      id: 'damage-reconciliation',
      title: 'Сверьте каждый повреждённый элемент с актом осмотра',
      description: `Вы указали: ${payload.details.damages.join(', ')}. Проверьте, что каждый из этих элементов отражён в акте и расчёте страховой. В локальном режиме фотографии не анализируются.`,
      severity: 'info',
    });
  }
  if (rawDifference !== null && rawDifference > 0) {
    findings.push({
      id: 'raw-difference',
      title: 'Суммы различаются — требуется правовая и методическая сверка',
      description: 'Разница рассчитана только как стоимость ремонта минус сумма выплаты. Она не учитывает лимиты, франшизу, износ, исключения, форму возмещения и условия полиса, поэтому не является оценкой недоплаты.',
      severity: 'high',
    });
  }
  if (findings.length === 0) {
    findings.push({
      id: 'initial-check',
      title: 'Первичных данных достаточно для следующего этапа проверки',
      description: 'Это не подтверждает корректность выплаты. После подключения серверного распознавания и проверочных правил отчёт будет дополнен сверкой документов и расчётов.',
      severity: 'info',
    });
  }

  const status = rawDifference === null ? 'insufficient' : rawDifference > 0 ? 'review' : 'no_difference';
  return {
    caseNumber: `DEMO-${Math.floor(1000 + Math.random() * 9000)}`,
    createdAt: new Date().toISOString(),
    status,
    routeLabel: resolveRoute(payload.answers, payload.details.insuranceType),
    paidAmount,
    repairEstimate,
    rawDifference,
    findings,
    missingDocuments,
    vehicleLabel: [payload.details.vehicleMake, payload.details.vehicleModel].filter(Boolean).join(' ') || 'Автомобиль не указан',
    insuranceType: payload.details.insuranceType,
    franchise: asNumber(payload.details.franchise),
    demoMode: true,
    explanation: 'Локальный режим: файлы не распознаются, а суммы берутся из полей, заполненных пользователем. Серверный анализ не подключён.',
  };
}

function documentLabel(kind: DocumentKind): string {
  const labels: Record<DocumentKind, string> = {
    insurance_calculation: 'расчёт страховой',
    inspection_act: 'акт осмотра',
    policy: 'полис и правила страхования',
    payment_confirmation: 'подтверждение выплаты',
    repair_estimate: 'смета ремонта',
    repair_order: 'заказ-наряд',
    damage_photos: 'фотографии повреждений',
    other: 'другие документы',
  };
  return labels[kind];
}

async function screeningErrorMessage(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { error?: { code?: string; message?: string } };
    if (body?.error?.message) return body.error.message;
  } catch {
    // Тело не JSON (прокси, таймаут): остаётся код статуса.
  }
  return `Сервис вернул ${response.status}`;
}

export async function analyzeCase(payload: ScreeningPayload): Promise<ScreeningReport> {
  if (!API_BASE_URL) return analyzeCaseLocally(payload);

  const formData = new FormData();
  formData.append('answers', JSON.stringify(payload.answers));
  formData.append('details', JSON.stringify(payload.details));
  formData.append(
    'attachments',
    // Ключ `ruler` обязателен и при пустом значении: `explicitNulls = true` на backend
    // отклоняет отсутствующий ключ, а «не отмечено» — это не калибровка по умолчанию.
    JSON.stringify(payload.attachments.map((attachment) => ({ name: attachment.file.name, kind: attachment.kind, ruler: attachment.ruler })))
  );
  payload.attachments.forEach((attachment) => formData.append('files', attachment.file, attachment.file.name));

  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}/api/screenings/analyze`, { method: 'POST', body: formData });
  } catch (error) {
    // Сервис недоступен: считаем отчёт локально, чтобы сценарий не обрывался на последнем шаге.
    console.warn('Could not reach the screening API; using the local fallback.', error);
    return analyzeCaseLocally(payload);
  }

  // Ошибку валидатора (4xx) подменять локальным отчётом нельзя: запрос отвергнут, и
  // локальный расчёт показал бы выводы, которых сервис не делал. 5xx — сбой сервиса,
  // там локальный отчёт честно помечен как demoMode.
  if (!response.ok) {
    if (response.status >= 500) {
      console.warn('Screening API failed; using the local fallback.', response.status);
      return analyzeCaseLocally(payload);
    }
    throw new Error(await screeningErrorMessage(response));
  }
  return (await response.json()) as ScreeningReport;
}

export function getSurveyRouteSummary(answers: SurveyAnswer[], insuranceType?: InsuranceType): string {
  return resolveRoute(answers, insuranceType);
}
