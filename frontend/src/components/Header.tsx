import { ArrowUpRight, ShieldCheck } from 'lucide-react';

type HeaderProps = {
  onHome: () => void;
  onHowItWorks: () => void;
  onStart: () => void;
  showHomeLinks: boolean;
};

export function Header({ onHome, onHowItWorks, onStart, showHomeLinks }: HeaderProps) {
  return (
    <header className="site-header">
      <div className="header-inner">
        <button className="brand" type="button" onClick={onHome} aria-label="Честный ущерб — на главную">
          <span className="brand-mark"><ShieldCheck size={21} strokeWidth={1.8} /></span>
          <span>Честный ущерб</span>
        </button>
        {showHomeLinks && (
          <nav className="header-nav" aria-label="Основная навигация">
            <button onClick={onHowItWorks}>Как это работает</button>
            <a href="#about">О сервисе <ArrowUpRight size={14} /></a>
            <button className="header-start" onClick={onStart}>Рассчитать ущерб <ArrowUpRight size={15} /></button>
          </nav>
        )}
      </div>
    </header>
  );
}
