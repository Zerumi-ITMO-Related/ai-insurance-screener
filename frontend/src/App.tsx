import { useEffect, useState, type ReactNode } from 'react';
import { ArrowRight, ClipboardList, FileCheck2, ShieldCheck, Sparkles, Timer } from 'lucide-react';
import { Header } from './components/Header';
import { Stepper } from './components/Stepper';
import { Questionnaire } from './components/Questionnaire';
import { CaseDetailsForm } from './components/CaseDetailsForm';
import { UploadStep } from './components/UploadStep';
import { ReportView } from './components/ReportView';
import { analyzeCase, loadQuestionnaire } from './services/api';
import type { Attachment, CaseDetails, QuestionnaireFlow, ScreeningReport, Stage, SurveyAnswer } from './types';
import './styles.css';

const initialDetails: CaseDetails = {
  insuranceType: 'OSAGO', insurer: '', paidAmount: '', repairEstimate: '', vehicleMake: '', vehicleModel: '', vehicleYear: '', franchise: '', damages: [], vehicleCategory: null, mileageKm: null,
};

function ProgressShell({ active, children }: { active: 1 | 2 | 3; children: ReactNode }) {
  return <><div className="progress-area"><Stepper active={active} /></div>{children}</>;
}

export default function App() {
  const [stage, setStage] = useState<Stage>('home');
  const [flow, setFlow] = useState<QuestionnaireFlow | null>(null);
  const [questionSource, setQuestionSource] = useState<'backend' | 'local'>('local');
  const [answers, setAnswers] = useState<SurveyAnswer[]>([]);
  const [details, setDetails] = useState<CaseDetails>(initialDetails);
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  const [report, setReport] = useState<ScreeningReport | null>(null);
  const [analysisError, setAnalysisError] = useState('');

  useEffect(() => {
    let cancelled = false;
    loadQuestionnaire().then(({ flow: loadedFlow, source }) => {
      if (!cancelled) { setFlow(loadedFlow); setQuestionSource(source); }
    });
    return () => { cancelled = true; };
  }, []);


  function startCase() {
    setAnswers([]); setDetails(initialDetails); setAttachments([]); setReport(null); setAnalysisError(''); setStage('survey');
  }

  async function runAnalysis() {
    setStage('analyzing'); setAnalysisError('');
    try {
      const result = await analyzeCase({ answers, details, attachments });
      setReport(result);
      setStage('report');
    } catch (error) {
      setAnalysisError(error instanceof Error ? error.message : 'Не удалось выполнить проверку.');
      setStage('upload');
    }
  }

  function navigateHome() { setStage('home'); }
  function scrollHow() { document.getElementById('how-it-works')?.scrollIntoView({ behavior: 'smooth' }); }
  function returnToPreviousQuestion() {
    setAnswers((current) => current.slice(0, -1));
    setStage('survey');
  }
  function editPolicyAnswer() {
    setAnswers((current) => {
      const policyIndex = current.findIndex((answer) => answer.questionId === 'policy-type');
      return policyIndex < 0 ? current : current.slice(0, policyIndex);
    });
    setStage('survey');
  }

  return (
    <div className="app-shell">
      <Header onHome={navigateHome} onHowItWorks={scrollHow} onStart={startCase} showHomeLinks={stage === 'home'} />
      {stage === 'home' && (
        <>
          <main className="landing content-wrap">
            <section className="hero-section">
              <div className="hero-copy">
                <h1>Страховая выплатила меньше, чем стоит ремонт?</h1>
                <p>Сервис поможет узнать реальную стоимость ремонта. Если выплата уже есть, сравните её. Если нет - узнайте расчет до визита в страховую.</p>
                <div className="hero-actions">
                  <button className="button button-primary hero-button" onClick={startCase}>Рассчитать ущерб <ArrowRight size={18} /></button>
                </div>
                <div className="hero-meta"><Timer size={15} /> На заполнение потребуется 15 минут</div>
              </div>
              <div className="panel hero-preview">
                <div className="preview-heading">
                  <div><div className="eyebrow">ПРИМЕР СВЕРКИ</div><h2>Volkswagen Polo · 2014</h2></div>
                </div>
                <div className="preview-table" role="table" aria-label="Пример сравнения расчёта страховой и стоимости ремонта">
                  <div className="preview-table-head" role="row"><span role="columnheader">Повреждение</span><span role="columnheader">Оценка страховой</span><span role="columnheader">Стоимость ремонта</span></div>
                  <div role="row"><span role="cell">Задний бампер</span><span role="cell">21 600 ₽</span><span role="cell">29 000 ₽</span></div>
                  <div role="row"><span role="cell">Крышка багажника</span><span role="cell">19 800 ₽</span><span role="cell">28 500 ₽</span></div>
                  <div role="row"><span role="cell">Задний фонарь</span><span role="cell">14 200 ₽</span><span role="cell">18 900 ₽</span></div>
                  <div role="row"><span role="cell">Материалы и работы</span><span role="cell">62 800 ₽</span><span role="cell">78 300 ₽</span></div>
                </div>
                <div className="preview-totals" role="table" aria-label="Итого по расчёту страховой и смете ремонта">
                  <div className="preview-total-row" role="row"><strong role="rowheader">Итого</strong><strong role="cell">118 400 ₽</strong><strong role="cell">154 700 ₽</strong></div>
                  <div className="preview-delta"><span>Разница</span><strong>36 300 ₽</strong></div>
                </div>
                <p className="preview-caption">Пример оформления. Чтобы сделать свой расчёт, нажмите «Рассчитать ущерб».</p>
              </div>
            </section>

            <section className="how-section" id="how-it-works">
              <div className="section-heading"><div className="eyebrow">КАК ЭТО РАБОТАЕТ</div><h2>Понятно на каждом шаге</h2></div>
              <div className="feature-grid">
                <article className="panel feature-card"><span className="feature-number">01</span><div><h3>Ответьте на вопросы</h3><p>Уточним обстоятельства ДТП и возможный механизм возмещения.</p></div><ClipboardList size={22} /></article>
                <div className="feature-connector" aria-hidden="true"><ArrowRight size={21} /></div>
                <article className="panel feature-card"><span className="feature-number">02</span><div><h3>Загрузите документы</h3><p>Расчёт выплаты, акт осмотра, полис и фотографии повреждений.</p></div><FileCheck2 size={22} /></article>
                <div className="feature-connector" aria-hidden="true"><ArrowRight size={21} /></div>
                <article className="panel feature-card"><span className="feature-number">03</span><div><h3>Получите отчёт</h3><p>Увидите расхождения, недостающие сведения и следующие шаги.</p></div><ShieldCheck size={22} /></article>
              </div>
            </section>
          </main>
          <footer className="site-footer content-wrap" id="about">Сервис помогает предварительно оценить страховую выплату, но не гарантирует юридический результат и не заменяет независимую экспертизу.</footer>
        </>
      )}

      {stage === 'survey' && (
        <ProgressShell active={1}>
          {flow ? <Questionnaire flow={flow} initialAnswers={answers} onBack={navigateHome} onComplete={(value) => {
            setAnswers(value);
            const policyType = value.find((answer) => answer.questionId === 'policy-type')?.value;
            if (policyType === 'osago' || policyType === 'casco') {
              setDetails((current) => ({ ...current, insuranceType: policyType === 'casco' ? 'CASCO' : 'OSAGO' }));
            }
            setStage('details');
          }} /> : <div className="content-wrap loading-state"><Sparkles size={22} /><p>Готовим вопросы…</p></div>}
          <div className="content-wrap source-hint"><span className={questionSource === 'backend' ? 'source-dot connected' : 'source-dot'} /> {questionSource === 'backend' ? 'Опрос получен от сервера' : 'Используется локальный сценарий — подключите API, чтобы получать вопросы с backend'}</div>
        </ProgressShell>
      )}

      {stage === 'details' && (
        <ProgressShell active={1}>
          <CaseDetailsForm initialValue={details} answers={answers} onBack={returnToPreviousQuestion} onEditPolicy={editPolicyAnswer} onContinue={(value) => { setDetails(value); setStage('upload'); }} />
        </ProgressShell>
      )}

      {stage === 'upload' && (
        <ProgressShell active={2}>
          <UploadStep attachments={attachments} onBack={() => setStage('details')} onChange={setAttachments} onAnalyze={runAnalysis} />
          {analysisError && <div className="content-wrap"><div className="notice notice-error">{analysisError}</div></div>}
        </ProgressShell>
      )}

      {stage === 'analyzing' && (
        <div className="content-wrap analyzing-wrap">
          <div className="panel analyzing-card">
            <div className="analysis-orbit"><Sparkles size={28} /></div>
            <div className="eyebrow">АНАЛИЗ МАТЕРИАЛОВ</div>
            <h1>Собираем предварительный отчёт</h1>
            <p>Подготавливаем данные дела и формируем результат.</p>
            <div className="analysis-steps"><span className="active"><span className="spinner" /> Формирование отчёта</span></div>
            <div className="progress-track" role="progressbar" aria-label="Подготовка отчёта"><span /></div>
          </div>
        </div>
      )}

      {stage === 'report' && report && <ReportView report={report} answers={answers} details={details} onBack={() => setStage('upload')} onRestart={startCase} />}
    </div>
  );
}
