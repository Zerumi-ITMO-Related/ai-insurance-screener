import { useMemo, useState } from 'react';
import { ArrowLeft, ArrowRight, CheckCircle2, Info } from 'lucide-react';
import type { QuestionnaireFlow, QuestionNode, SurveyAnswer } from '../types';

type QuestionnaireProps = {
  flow: QuestionnaireFlow;
  initialAnswers: SurveyAnswer[];
  onComplete: (answers: SurveyAnswer[]) => void;
  onBack: () => void;
};

type HistoryItem = { nodeId: string; value: string };

function restoreProgress(flow: QuestionnaireFlow, answers: SurveyAnswer[]) {
  const restored: HistoryItem[] = [];
  let cursor = flow.startNodeId;
  let guard = 0;
  while (guard++ < 100) {
    const node = flow.nodes[cursor];
    if (!node) break;
    if (node.type === 'info') {
      if (!node.next) break;
      cursor = node.next;
      continue;
    }
    const answer = answers.find((item) => item.questionId === node.id);
    if (!answer) break;
    restored.push({ nodeId: node.id, value: answer.value });
    const next = node.transitions?.[answer.value] ?? node.next;
    if (!next) break;
    cursor = next;
  }
  return { history: restored, nodeId: cursor };
}

function getAnswerLabel(node: QuestionNode, value: string) {
  return node.options?.find((option) => option.value === value)?.label ?? value;
}

function getLocalDateString(date: Date) {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, '0');
  const day = String(date.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
}

function getQuestionCount(flow: QuestionnaireFlow, nodeId: string, visited = new Set<string>()): number {
  if (visited.has(nodeId) || visited.size >= 100) return 0;
  const current = flow.nodes[nodeId];
  if (!current) return 0;

  const transitions = current.transitions ?? {};
  const hasFallbackTransition = current.next && (
    Object.keys(transitions).length === 0 ||
    current.options?.some((option) => !transitions[option.value])
  );
  const nextIds = [...new Set([...Object.values(transitions), ...(hasFallbackTransition ? [current.next] : [])].filter((id): id is string => Boolean(id)))];
  const nextVisited = new Set(visited).add(nodeId);
  const remaining = nextIds.reduce((maximum, id) => Math.max(maximum, getQuestionCount(flow, id, nextVisited)), 0);
  return (current.type === 'info' ? 0 : 1) + remaining;
}

export function Questionnaire({ flow, initialAnswers, onComplete, onBack }: QuestionnaireProps) {
  const [restored] = useState(() => restoreProgress(flow, initialAnswers));
  const [nodeId, setNodeId] = useState(restored.nodeId);
  const [history, setHistory] = useState<HistoryItem[]>(restored.history);
  const [draft, setDraft] = useState('');
  const [error, setError] = useState('');

  const node = flow.nodes[nodeId];
  const answers = useMemo<SurveyAnswer[]>(() => history.flatMap((entry) => {
    const previousNode = flow.nodes[entry.nodeId];
    if (!previousNode || previousNode.type === 'info') return [];
    return [{ questionId: previousNode.id, questionTitle: previousNode.title, value: entry.value, label: getAnswerLabel(previousNode, entry.value) }];
  }), [flow, history]);

  if (!node) {
    return (
      <div className="panel error-panel">
        <h2>Не удалось открыть вопрос</h2>
        <p>В опросе есть ссылка на отсутствующий узел. Проверьте JSON-сценарий на сервере.</p>
        <button className="button button-secondary" onClick={onBack}>Вернуться</button>
      </div>
    );
  }

  const isComplete = node.id === 'complete';
  const canSubmit = node.type === 'info' ? true : draft.trim().length > 0;
  const answeredCount = history.length;
  const questionsFromCurrentNode = getQuestionCount(flow, node.id);
  const projectedTotal = answeredCount + questionsFromCurrentNode;
  const currentQuestionNumber = questionsFromCurrentNode === 0 ? answeredCount : answeredCount + 1;
  const remainingQuestionCount = Math.max(0, getQuestionCount(flow, node.id) - (node.type === 'info' ? 0 : 1));

  function chooseRelativeDate(daysAgo: number) {
    const date = new Date();
    date.setHours(12, 0, 0, 0);
    date.setDate(date.getDate() - daysAgo);
    setDraft(getLocalDateString(date));
    setError('');
  }

  function moveDate(days: number) {
    const date = draft ? new Date(`${draft}T12:00:00`) : new Date();
    date.setDate(date.getDate() + days);
    const today = getLocalDateString(new Date());
    const nextDate = getLocalDateString(date);
    setDraft(nextDate > today ? today : nextDate);
    setError('');
  }

  function submitAnswer(value: string) {
    if (node.type !== 'info' && node.required !== false && !value.trim()) {
      setError('Ответьте на вопрос, чтобы продолжить.');
      return;
    }
    if (node.type === 'date' && value > getLocalDateString(new Date())) {
      setError('Дата ДТП не может быть в будущем.');
      return;
    }
    setError('');
    const nextHistory = node.type === 'info' ? history : [...history, { nodeId: node.id, value }];
    if (isComplete) {
      onComplete(answers);
      return;
    }
    const nextId = node.type === 'info'
      ? node.next
      : node.transitions?.[value] ?? node.next;
    if (!nextId || !flow.nodes[nextId]) {
      setHistory(nextHistory);
      onComplete(nextHistory.flatMap((entry) => {
        const q = flow.nodes[entry.nodeId];
        return q && q.type !== 'info' ? [{ questionId: q.id, questionTitle: q.title, value: entry.value, label: getAnswerLabel(q, entry.value) }] : [];
      }));
      return;
    }
    setHistory(nextHistory);
    setNodeId(nextId);
    setDraft('');
  }

  function goBack() {
    if (history.length === 0) {
      onBack();
      return;
    }
    const previousHistory = history.slice(0, -1);
    const previous = history[history.length - 1];
    setHistory(previousHistory);
    setNodeId(previous.nodeId);
    setDraft(previous.value);
    setError('');
  }

  return (
    <div className="content-wrap flow-wrap">
      <div className="flow-heading-row">
        <div>
          <div className="eyebrow">ПРЕДВАРИТЕЛЬНЫЕ ВОПРОСЫ</div>
          <h1>Сначала разберёмся в обстоятельствах</h1>
          <p className="page-lead">Опрос подстраивается под ваши ответы. Фотографии и документы попросим только после него.</p>
        </div>
        <div className="question-progress-summary">
          <div className="question-count"><span>{String(currentQuestionNumber).padStart(2, '0')}</span><small>/ {String(projectedTotal).padStart(2, '0')}</small></div>
          <span className="question-remaining">{questionsFromCurrentNode === 0
            ? 'Вопросы собраны'
            : remainingQuestionCount > 0 ? `Осталось до ${remainingQuestionCount} вопросов` : 'Последний вопрос'}</span>
        </div>
      </div>

      <div className="flow-layout">
        <section className="panel question-panel">
          <div className="question-panel-top">
            <span className="question-kicker">Уточнение обстоятельств</span>
            <span className="question-progress">{answeredCount > 0 ? `Ответов: ${answeredCount}` : 'Займёт пару минут'}</span>
          </div>
          <div className="question-content" key={node.id}>
            {node.type === 'info' ? (
              <div className="info-question">
                <div className="info-icon"><Info size={23} /></div>
                <h2>{node.title}</h2>
                <p>{node.description}</p>
              </div>
            ) : (
              <>
                <h2>{node.title}</h2>
                {node.description && <p className="question-description">{node.description}</p>}
                {node.type === 'text' && (
                  <label className="field-label field-spaced">
                    <span>Место происшествия</span>
                    <input
                      autoFocus
                      value={draft}
                      onChange={(event) => { setDraft(event.target.value); setError(''); }}
                      placeholder={node.placeholder ?? 'Введите ответ'}
                      onKeyDown={(event) => { if (event.key === 'Enter') submitAnswer(draft); }}
                    />
                  </label>
                )}
                {node.type === 'date' && (
                  <div className="date-field field-spaced">
                    <label className="date-label" htmlFor="accident-date">Дата ДТП</label>
                    <div className="date-input-row">
                      <button className="date-step-button" type="button" onClick={() => moveDate(-1)} aria-label="На день раньше"><ArrowLeft size={16} /></button>
                      <input id="accident-date" autoFocus type="date" max={getLocalDateString(new Date())} value={draft} onChange={(event) => { setDraft(event.target.value); setError(''); }} />
                      <button className="date-step-button" type="button" onClick={() => moveDate(1)} disabled={draft === getLocalDateString(new Date())} aria-label="На день позже"><ArrowRight size={16} /></button>
                    </div>
                    <div className="date-shortcuts" aria-label="Быстрый выбор даты">
                      {[['Сегодня', 0], ['Вчера', 1], ['Неделю назад', 7]].map(([label, days]) => {
                        const date = new Date();
                        date.setDate(date.getDate() - Number(days));
                        const dateValue = getLocalDateString(date);
                        return <button key={label} type="button" className={draft === dateValue ? 'active' : ''} aria-pressed={draft === dateValue} onClick={() => chooseRelativeDate(Number(days))}>{label}</button>;
                      })}
                    </div>
                  </div>
                )}
                {node.type === 'single_select' && (
                  <div className="option-list field-spaced" role="group" aria-label={node.title}>
                    {node.options?.map((option) => (
                      <button
                        key={option.value}
                        type="button"
                        className={`option-card ${draft === option.value ? 'selected' : ''}`}
                        onClick={() => { setDraft(option.value); setError(''); }}
                        aria-pressed={draft === option.value}
                      >
                        <span className="option-radio" aria-hidden="true"><span /></span>
                        <span className="option-text">
                          <strong>{option.label}</strong>
                          {option.description && <small>{option.description}</small>}
                        </span>
                      </button>
                    ))}
                  </div>
                )}
              </>
            )}
          </div>
          {error && <p className="field-error">{error}</p>}
          <div className="question-actions">
            <button className="button button-ghost" onClick={goBack}><ArrowLeft size={16} /> Назад</button>
            <button className="button button-primary" onClick={() => submitAnswer(draft)} disabled={!canSubmit}>
              {isComplete ? 'Перейти к данным автомобиля' : node.actionLabel ?? 'Продолжить'}
              {isComplete ? <CheckCircle2 size={17} /> : <ArrowRight size={17} />}
            </button>
          </div>
        </section>

        <aside className="side-stack">
          <div className="panel side-panel">
            <h3>Зачем нужен опрос?</h3>
            <p>Одинарное ДТП, столкновение двух машин и массовая авария — разные ситуации с разными основаниями для возмещения.</p>
            <div className="side-check"><CheckCircle2 size={17} /><span>Подскажем, какие документы пригодятся именно в вашем случае.</span></div>
            <div className="side-check"><CheckCircle2 size={17} /><span>Не будем считать ответственность установленной без подтверждения.</span></div>
          </div>
          <div className="notice notice-neutral">
            <strong>Важно</strong>
            <p>Ответы нужны для предварительной маршрутизации. Они не заменяют постановления, документы страховой или юридическую оценку.</p>
          </div>
        </aside>
      </div>
    </div>
  );
}
