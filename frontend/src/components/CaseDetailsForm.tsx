import { useState } from 'react';
import { ArrowLeft, ArrowRight, Check } from 'lucide-react';
import type { CaseDetails, InsuranceType, SurveyAnswer } from '../types';
import { getSurveyRouteSummary } from '../services/api';

type Props = {
  initialValue: CaseDetails;
  answers: SurveyAnswer[];
  onBack: () => void;
  onEditPolicy: () => void;
  onContinue: (value: CaseDetails) => void;
};

const damageOptions = ['Передний бампер', 'Задний бампер', 'Капот', 'Левая фара', 'Правая фара', 'Крыло', 'Дверь', 'Стекло', 'Подвеска', 'Другое'];

export function CaseDetailsForm({ initialValue, answers, onBack, onEditPolicy, onContinue }: Props) {
  const [value, setValue] = useState<CaseDetails>(initialValue);
  const [error, setError] = useState('');
  const route = getSurveyRouteSummary(answers, value.insuranceType);
  const policyAnswer = answers.find((answer) => answer.questionId === 'policy-type');
  const canChangePolicy = !policyAnswer || policyAnswer.value === 'unknown';

  function update<K extends keyof CaseDetails>(key: K, next: CaseDetails[K]) {
    setValue((current) => ({ ...current, [key]: next }));
  }

  function toggleDamage(damage: string) {
    update('damages', value.damages.includes(damage)
      ? value.damages.filter((item) => item !== damage)
      : [...value.damages, damage]);
  }

  function submit() {
    if (!value.vehicleMake.trim() || !value.vehicleModel.trim()) {
      setError('Укажите марку и модель автомобиля.');
      return;
    }
    setError('');
    onContinue(value);
  }

  return (
    <div className="content-wrap">
      <div className="page-heading compact-heading">
        <div className="eyebrow">ШАГ 1 ИЗ 3 · ДАННЫЕ</div>
        <h1>Уточните данные автомобиля и страхования</h1>
        <p className="page-lead">Укажите известные данные. Необязательные суммы можно оставить пустыми.</p>
      </div>
      <div className="details-layout">
        <section className="panel details-panel">
          <div className="form-section">
            <div className="form-section-heading">
              <span className="section-number">01</span>
              <div><h2>{value.insuranceType === 'OSAGO' ? 'Сведения по ОСАГО' : 'Сведения по КАСКО'}</h2><p>{value.insuranceType === 'OSAGO'
                ? 'Сверьте выплату по ОСАГО со сметой ремонта. Лимиты и порядок расчёта требуют отдельной проверки.'
                : 'Сумму, франшизу и форму возмещения по КАСКО сверяют с условиями вашего договора.'}</p></div>
            </div>
            {canChangePolicy ? (
              <div className="segmented-control" role="group" aria-label="Тип страхования">
                {(['OSAGO', 'CASCO'] as InsuranceType[]).map((type) => (
                  <button type="button" key={type} className={value.insuranceType === type ? 'active' : ''} onClick={() => update('insuranceType', type)}>
                    {type === 'OSAGO' ? 'ОСАГО' : 'КАСКО'}
                    {value.insuranceType === type && <Check size={15} />}
                  </button>
                ))}
              </div>
            ) : (
              <div className="policy-fixed"><span>В опросе выбрано <strong>{value.insuranceType === 'OSAGO' ? 'ОСАГО' : 'КАСКО'}</strong></span><button type="button" onClick={onEditPolicy}>Изменить ответ</button></div>
            )}
            <div className="form-grid two-cols">
              <label className="field-label"><span>{value.insuranceType === 'OSAGO' ? 'Страховая компания по делу' : 'Ваша страховая компания'}</span><input value={value.insurer} onChange={(event) => update('insurer', event.target.value)} placeholder="Название компании" /></label>
              {value.insuranceType === 'CASCO' && <label className="field-label"><span>Франшиза, ₽ <em>если есть</em></span><input inputMode="decimal" value={value.franchise} onChange={(event) => update('franchise', event.target.value)} placeholder="0" /></label>}
              <label className="field-label"><span>{value.insuranceType === 'OSAGO' ? 'Выплата по ОСАГО, ₽' : 'Возмещение по КАСКО, ₽'} <em>если уже известно</em></span><input inputMode="decimal" value={value.paidAmount} onChange={(event) => update('paidAmount', event.target.value)} placeholder="Введите сумму из решения" /></label>
              <label className="field-label"><span>Стоимость ремонта, ₽ <em>если есть смета</em></span><input inputMode="decimal" value={value.repairEstimate} onChange={(event) => update('repairEstimate', event.target.value)} placeholder="Например, 1 050 000" /></label>
            </div>
          </div>
          <div className="form-section">
            <div className="form-section-heading">
              <span className="section-number">02</span>
              <div><h2>Автомобиль</h2><p>VIN и госномер пока не обязательны.</p></div>
            </div>
            <div className="form-grid vehicle-grid">
              <label className="field-label"><span>Марка</span><input value={value.vehicleMake} onChange={(event) => update('vehicleMake', event.target.value)} placeholder="Volkswagen" /></label>
              <label className="field-label"><span>Модель</span><input value={value.vehicleModel} onChange={(event) => update('vehicleModel', event.target.value)} placeholder="Polo" /></label>
              <label className="field-label"><span>Год выпуска</span><input inputMode="numeric" value={value.vehicleYear} onChange={(event) => update('vehicleYear', event.target.value)} placeholder="2014" /></label>
            </div>
          </div>
          <div className="form-section last-section">
            <div className="form-section-heading">
              <span className="section-number">03</span>
              <div><h2>Повреждения</h2><p>Отметьте то, что уже удалось установить.</p></div>
            </div>
            <div className="chip-list">
              {damageOptions.map((damage) => (
                <button type="button" key={damage} className={`select-chip ${value.damages.includes(damage) ? 'active' : ''}`} onClick={() => toggleDamage(damage)}>
                  {value.damages.includes(damage) && <Check size={13} />}{damage}
                </button>
              ))}
            </div>
          </div>
          {error && <p className="field-error">{error}</p>}
          <div className="form-actions">
            <button className="button button-ghost" onClick={onBack}><ArrowLeft size={16} /> Назад к вопросам</button>
            <button className="button button-primary" onClick={submit}>Перейти к документам <ArrowRight size={17} /></button>
          </div>
        </section>
        <aside className="side-stack">
          <div className="panel side-panel">
            <h3>Предварительный маршрут</h3>
            <p>{route}</p>
            <div className="route-divider" />
            <p className="muted-small">Маршрут основан только на ваших ответах. Он не подтверждает право на выплату и может измениться после изучения документов.</p>
          </div>
          <div className="notice notice-teal">
            <strong>Можно пропустить неизвестное</strong>
            <p>Оставьте необязательные поля пустыми. Мы отметим пробелы в отчёте и подскажем, что запросить у страховой.</p>
          </div>
        </aside>
      </div>
    </div>
  );
}
