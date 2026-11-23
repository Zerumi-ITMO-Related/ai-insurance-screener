import { Check } from 'lucide-react';

type StepperProps = { active: 1 | 2 | 3 };
const steps = ['Данные', 'Документы', 'Результат'];

export function Stepper({ active }: StepperProps) {
  return (
    <div className="stepper" aria-label={`Шаг ${active} из 3`}>
      {steps.map((label, index) => {
        const number = index + 1;
        const done = number < active;
        const current = number === active;
        return (
          <div className={`stepper-item ${current ? 'is-current' : ''} ${done ? 'is-done' : ''}`} key={label}>
            <span className="stepper-dot">{done ? <Check size={14} /> : `0${number}`}</span>
            <span className="stepper-label">{label}</span>
            {index < steps.length - 1 && <span className="stepper-line" />}
          </div>
        );
      })}
    </div>
  );
}
