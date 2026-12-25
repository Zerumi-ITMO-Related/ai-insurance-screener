import { useMemo } from 'react';
import { AlertCircle, ArrowLeft, CheckCircle2, Download, FileDown, FileWarning, Info, Printer, RotateCcw } from 'lucide-react';
import type { AIDamageFinding, AssessmentPosition, CaseDetails, ScreeningReport, SurveyAnswer } from '../types';

type Props = { report: ScreeningReport; answers: SurveyAnswer[]; details: CaseDetails; onBack: () => void; onRestart: () => void };

const currency = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 0 });
// Нормо-часы и площадь — из справочника с двумя знаками и из калибровки с четырьмя:
// формат не округляет число методики и не печатает лишние нули.
const decimals = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 4 });
const money = (value: number | null) => value === null ? '—' : `${currency.format(value)} ₽`;
const statusCopy = {
  review: { label: 'Суммы различаются', icon: AlertCircle, tone: 'warning' },
  insufficient: { label: 'Недостаточно данных для сравнения', icon: FileWarning, tone: 'neutral' },
  no_difference: { label: 'Выплата равна смете или выше', icon: CheckCircle2, tone: 'success' },
} as const;

function severityIcon(severity: string) {
  if (severity === 'high') return <AlertCircle size={18} />;
  if (severity === 'medium') return <FileWarning size={18} />;
  return <Info size={18} />;
}

function damageStatusLabel(status: AIDamageFinding['status']) {
  const labels = {
    confirmed: 'подтверждено по фото',
    possible: 'нужна проверка',
    not_detected: 'не обнаружено',
  };
  return labels[status];
}

// Исход позиции расчёта: число нормо-часа и путь выбирает калькулятор, а не модель.
function positionOutcomeLabel(outcome: AssessmentPosition['outcome']) {
  const labels = {
    repair: 'ремонт по таблице нормо-часов',
    replacement: 'путь «замена», решение за экспертом',
    not_calculated: 'не посчитана',
  };
  return labels[outcome];
}

function downloadJson(filename: string, value: unknown) {
  const blob = new Blob([JSON.stringify(value, null, 2)], { type: 'application/json;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 0);
}

export function ReportView({ report, answers, details, onBack, onRestart }: Props) {
  const formattedDate = useMemo(() => new Intl.DateTimeFormat('ru-RU', { dateStyle: 'long', timeStyle: 'short' }).format(new Date(report.createdAt)), [report.createdAt]);
  const status = statusCopy[report.status];
  const StatusIcon = status.icon;
  const aiAssessment = report.aiAssessment;
  const damageItems = aiAssessment?.damageItems ?? [];
  const hasDamageVerdict = Boolean(aiAssessment?.damageVerdict?.trim() || damageItems.length);
  const repairCostEstimate = aiAssessment?.repairCostEstimate;
  const availableRepairEstimate = repairCostEstimate &&
    Number.isFinite(repairCostEstimate.min) &&
    Number.isFinite(repairCostEstimate.max) &&
    repairCostEstimate.min >= 0 &&
    repairCostEstimate.max >= repairCostEstimate.min
      ? repairCostEstimate
      : null;
  const hasRepairEstimate = availableRepairEstimate !== null;
  const confidence = aiAssessment?.damageConfidence;
  const hasConfidence = typeof confidence === 'number' && Number.isFinite(confidence) && confidence >= 0 && confidence <= 1;
  const wearPercent = aiAssessment?.wearPercent;
  const hasWearPercent = typeof wearPercent === 'number' && Number.isFinite(wearPercent) && wearPercent >= 0 && wearPercent <= 100;
  const partsToReplace = aiAssessment?.partsToReplace ?? [];
  // `null` — расчёт по методике не выполнялся; пустой массив — выполнен и позиций нет.
  const positions = aiAssessment?.positions ?? null;
  const hasPositions = positions !== null;
  const notes = aiAssessment?.notes ?? [];
  const caseSlug = report.caseNumber.toLowerCase();

  function downloadReport() {
    downloadJson(`case-${caseSlug}.json`, { report, answers, details });
  }

  function downloadDamageVerdict() {
    if (!hasDamageVerdict) return;
    downloadJson(`case-${caseSlug}-damage-verdict.json`, {
      caseNumber: report.caseNumber,
      verdict: aiAssessment?.damageVerdict,
      damageItems,
      confidence: hasConfidence ? confidence ?? null : null,
      model: aiAssessment?.model ?? null,
      notes: notes.length > 0 ? notes : null,
      createdAt: report.createdAt,
    });
  }

  function downloadRepairEstimate() {
    if (!hasRepairEstimate) return;
    downloadJson(`case-${caseSlug}-repair-estimate.json`, {
      caseNumber: report.caseNumber,
      currency: 'RUB',
      estimate: availableRepairEstimate,
      wearPercent: hasWearPercent ? wearPercent ?? null : null,
      partsToReplace: partsToReplace.length > 0 ? partsToReplace : null,
      model: aiAssessment?.model ?? null,
      createdAt: report.createdAt,
    });
  }

  function downloadMethodologyCalculation() {
    if (!hasPositions) return;
    downloadJson(`case-${caseSlug}-methodology.json`, {
      caseNumber: report.caseNumber,
      model: aiAssessment?.model ?? null,
      wearPercent: hasWearPercent ? wearPercent ?? null : null,
      positions,
      partsToReplace: partsToReplace.length > 0 ? partsToReplace : null,
      // Редакция методики в отчёте живёт в пояснении: без неё выгруженный расчёт
      // нельзя привязать к сроку действия справочника.
      explanation: report.explanation,
      createdAt: report.createdAt,
    });
  }

  return (
    <main className="report-main">
      <div className="print-brand">Честный ущерб <span>·</span> Предварительная сверка</div>
      <div className="report-breadcrumb">Дело <span>/</span> {report.caseNumber}</div>
      <div className="report-title-row">
        <div>
          <div className="report-status"><StatusIcon size={16} className={status.tone} />{status.label}</div>
          <h1>Предварительная сверка</h1>
          <p className="report-date">{report.vehicleLabel} · Сформировано {formattedDate}</p>
        </div>
        <div className="report-buttons">
          <button className="button button-primary" onClick={() => window.print()}><Printer size={16} /> Сохранить в PDF</button>
          <button className="button button-secondary" onClick={downloadReport}><Download size={16} /> Выгрузить данные</button>
          <button className="button button-secondary" onClick={onRestart}><RotateCcw size={16} /> Новое дело</button>
        </div>
      </div>

      <section className="report-hero panel">
        <div className="report-number-block">
          <div className="eyebrow">РАЗНИЦА МЕЖДУ УКАЗАННЫМИ СУММАМИ</div>
          <strong>{report.rawDifference === null ? 'Нет данных для сравнения' : report.rawDifference < 0 ? `−${money(Math.abs(report.rawDifference))}` : money(report.rawDifference)}</strong>
          <p>{report.rawDifference === null
            ? 'Укажите сумму выплаты и стоимость ремонта, чтобы увидеть арифметическое сравнение.'
            : report.rawDifference < 0
              ? 'Указанная выплата выше сметы на эту сумму.'
              : 'Это разница между введённой стоимостью ремонта и выплатой, а не подтверждённая недоплата.'}</p>
        </div>
        <div className="report-index">
          <span>Полис и маршрут проверки</span>
          <strong>{report.insuranceType === 'OSAGO' ? 'ОСАГО' : 'КАСКО'}</strong>
          <p>{report.routeLabel}</p>
        </div>
      </section>

      <section className="panel comparison-card">
        <div className="report-section-heading">
          <div><div className="eyebrow">ИСХОДНЫЕ ДАННЫЕ</div><h2>Суммы и дело</h2></div>
          {report.demoMode && <span className="report-mode">Локальный режим</span>}
        </div>
        <div className="report-data-grid">
          <div className="amount-pair">
            <div><span>Выплата / решение страховой</span><strong>{money(report.paidAmount)}</strong></div>
            <div><span>Стоимость ремонта</span><strong>{money(report.repairEstimate)}</strong></div>
          </div>
          {report.paidAmount !== null && report.repairEstimate !== null && (
            <div className="comparison-visual">
              <div className="comparison-bar" aria-label="Относительное сравнение сумм"><span style={{ width: `${Math.max(2, Math.min(100, report.paidAmount / Math.max(report.paidAmount, report.repairEstimate, 1) * 100))}%` }} /></div>
              <span>Введённые суммы; не учитывает состав работ и условия полиса</span>
            </div>
          )}
          <dl className="case-facts">
            <div><dt>Автомобиль</dt><dd>{report.vehicleLabel}</dd></div>
            <div><dt>Год выпуска</dt><dd>{details.vehicleYear || '—'}</dd></div>
            <div><dt>Страховая</dt><dd>{details.insurer || '—'}</dd></div>
            {report.insuranceType === 'CASCO' && <div><dt>Франшиза</dt><dd>{money(report.franchise)}</dd></div>}
            <div><dt>Номер дела</dt><dd>{report.caseNumber}</dd></div>
          </dl>
        </div>
        <p className="comparison-note">Сравнение основано на суммах, введённых пользователем. Оно не учитывает износ, лимиты, франшизу, условия договора и форму возмещения.</p>
      </section>

      <section className="panel ai-assessment-card">
        <div className="report-section-heading">
          <div><div className="eyebrow">АНАЛИЗ ФОТО И РАСЧЁТ</div><h2>Оценка повреждений</h2></div>
          <span className={`ai-state ${hasDamageVerdict || hasRepairEstimate ? 'available' : ''}`}>{hasDamageVerdict || hasRepairEstimate ? 'Есть результат анализа' : 'Анализ не подключён'}</span>
        </div>
        <div className="ai-assessment-grid">
          <div className="ai-result">
            <span className="ai-result-label">Вердикт по повреждениям</span>
            <strong>{hasDamageVerdict ? aiAssessment?.damageVerdict?.trim() || `Проверено элементов: ${damageItems.length}` : 'Нет результата'}</strong>
            {damageItems.length > 0 && (
              <ul className="ai-damage-list">
                {damageItems.map((item, index) => (
                  <li key={`${item.part}-${index}`}>
                    <strong>{item.part}</strong><span>{damageStatusLabel(item.status)}</span>
                    {item.damageType && <span>{item.damageType}{item.complexityCategory ? ` · категория ${item.complexityCategory}` : ''}</span>}
                    {item.damageClass && <small>Класс модели: {item.damageClass}</small>}
                    {item.evidence && item.evidence.length > 0 && <small>{item.evidence.join(' · ')}</small>}
                  </li>
                ))}
              </ul>
            )}
            <p>{hasDamageVerdict
              ? typeof confidence === 'number' && Number.isFinite(confidence) && confidence >= 0 && confidence <= 1 ? `Уверенность модели: ${Math.round(confidence * 100)}%.` : 'Оценка получена от подключённого сервиса анализа.'
              : report.demoMode ? 'В локальном режиме фотографии не анализируются.' : 'Сервис не вернул оценку повреждений для этого дела.'}</p>
            <button className="button button-secondary" onClick={downloadDamageVerdict} disabled={!hasDamageVerdict} title={hasDamageVerdict ? 'Скачать результат модели' : 'Появится после подключения анализа фотографий'}><FileDown size={16} /> Выгрузить вердикт</button>
          </div>
          <div className="ai-result">
            <span className="ai-result-label">Ориентир стоимости ремонта</span>
            <strong>{availableRepairEstimate ? `${money(availableRepairEstimate.min)} — ${money(availableRepairEstimate.max)}` : 'Нет оценки'}</strong>
            <p>{hasRepairEstimate ? 'Диапазон, рассчитанный по результатам анализа.' : 'Смету можно указать вручную. AI-оценка появится после подключения модели.'}</p>
            {hasWearPercent && <p className="ai-methodology-line">Износ детали по п. 4.1 единой методики: {wearPercent!.toFixed(1)}%.</p>}
            {partsToReplace.length > 0 && (
              <p className="ai-methodology-line">Ремонт по таблице нормо-часов не применим (площадь &gt; 0,30 кв. м) — путь «замена», решение за экспертом: {partsToReplace.join(', ')}.</p>
            )}
            <button className="button button-secondary" onClick={downloadRepairEstimate} disabled={!hasRepairEstimate} title={hasRepairEstimate ? 'Скачать диапазон оценки ремонта' : 'Появится после подключения модели расчёта'}><FileDown size={16} /> Выгрузить оценку ремонта</button>
          </div>
        </div>
        {hasPositions && (
          <div className="ai-positions">
            <span className="ai-result-label">Позиции расчёта по единой методике</span>
            {positions!.length === 0 ? (
              <p className="ai-methodology-line">Расчёт по справочнику выполнен, позиций по детали нет.</p>
            ) : (
              <ul className="ai-damage-list">
                {positions!.map((position, index) => (
                  <li key={`${position.part ?? 'unresolved'}-${index}`}>
                    <strong>{position.part ?? 'деталь не определена'}</strong>
                    <span>{positionOutcomeLabel(position.outcome)}</span>
                    {position.damageTerm && <span>{position.damageTerm}{position.complexityCategory ? ` · категория ${position.complexityCategory}` : ''}</span>}
                    {position.normHours != null && <span>{decimals.format(position.normHours)} нормо-ч</span>}
                    <span>{position.areaSqm != null ? `${decimals.format(position.areaSqm)} кв. м` : 'площадь в м² не откалибрована'}</span>
                    {position.sourceRef && <small>{position.sourceRef}</small>}
                    {position.normHours != null && position.roundedUpFromArea != null && <small>площадь {decimals.format(position.roundedUpFromArea)} округлена вверх до узла таблицы</small>}
                    {position.reason && <small>{position.reason}</small>}
                  </li>
                ))}
              </ul>
            )}
            <p className="ai-methodology-line">Нормо-час — это не деньги: справочник средней стоимости ЗЧ, материалов и нормо-часа (гл. 6, ведёт РСА) в проекте отсутствует.</p>
            <button className="button button-secondary" onClick={downloadMethodologyCalculation}><FileDown size={16} /> Выгрузить расчёт методики</button>
          </div>
        )}
        {notes.length > 0 && (
          <ul className="ai-notes">
            {notes.map((note, index) => <li key={index}>{note}</li>)}
          </ul>
        )}
      </section>

      <section className="panel findings-card">
        <div className="report-section-heading">
          <div><div className="eyebrow">ПО ДАННЫМ ДЕЛА</div><h2>Что проверить</h2></div>
          <span className="finding-count">{report.findings.length}</span>
        </div>
        <div className="findings-list">
          {report.findings.map((finding) => (
            <article className={`finding-item severity-${finding.severity}`} key={finding.id}>
              <span className="finding-icon">{severityIcon(finding.severity)}</span>
              <div><strong>{finding.title}</strong><p>{finding.description}</p>{finding.source && <small>{finding.source}</small>}</div>
            </article>
          ))}
        </div>
      </section>

      <section className="next-steps-card">
        <div className="eyebrow">СЛЕДУЮЩИЕ ШАГИ</div>
        <h2>Что сделать дальше</h2>
        <ol>
          <li>Запросить у страховой полный расчёт и акт осмотра.</li>
          <li>Сопоставить каждое повреждение с актом, расчётом и фотографиями.</li>
          <li>Проверить франшизу, лимиты и способ возмещения по выбранному полису.</li>
          <li>Если расхождения сохраняются, обратиться за независимой оценкой.</li>
        </ol>
        {report.missingDocuments.length > 0 && <p className="missing-note">Для части проверок не хватает документов: {report.missingDocuments.length}.</p>}
      </section>

      <div className="report-disclaimer">
        <strong>Ограничения.</strong> {report.explanation} Этот отчёт не устанавливает нарушение со стороны страховщика, не подтверждает право на доплату и не заменяет независимую экспертизу.
      </div>
      <div className="report-footer-actions">
        <button className="button button-ghost" onClick={onBack}><ArrowLeft size={16} /> Вернуться к документам</button>
        <button className="button button-primary" onClick={onRestart}>Проверить другой случай</button>
      </div>
    </main>
  );
}
