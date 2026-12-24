import { useEffect, useRef, useState } from 'react';
import { RotateCcw, X } from 'lucide-react';
import type { RulerCalibration } from '../types';

type Props = {
  file: File;
  value: RulerCalibration | null;
  onSave: (value: RulerCalibration | null) => void;
  onClose: () => void;
};

// Потолки те же, что в `ScreeningMultipartParser.kt`: сообщать пользователю то, что
// отклонит backend, а не другое.
const MIN_CM = 1;
const MAX_CM = 200;
const MIN_PX = 20;

type Point = { x: number; y: number };

function clamp(value: number, max: number): number {
  return Math.max(0, Math.min(max, value));
}

function roundPixels(value: number): number {
  return Math.round(value * 100) / 100;
}

/**
 * Отметка масштабной линейки на снимке. Приложение 1 к п. 46 требует линейку вплотную к
 * детали: без неё маска CV остаётся в пикселях, нормо-час приложения 3 не берётся, и
 * позиция уходит в finding. Отметка — ровно два числа: длина отрезка в сантиметрах и его
 * концы в пикселях исходного снимка (`naturalWidth`/`naturalHeight`). Никаких «типовых
 * см на пиксель» — калибровка либо измерена по линейке, либо её нет.
 */
export function RulerPicker({ file, value, onSave, onClose }: Props) {
  const svgRef = useRef<SVGSVGElement>(null);
  const [url, setUrl] = useState('');
  const [natural, setNatural] = useState<Point | null>(null);
  const [from, setFrom] = useState<Point | null>(value ? { x: value.fromX, y: value.fromY } : null);
  const [to, setTo] = useState<Point | null>(value ? { x: value.toX, y: value.toY } : null);
  const [lengthCm, setLengthCm] = useState(value ? String(value.lengthCm).replace('.', ',') : '');
  const [dragging, setDragging] = useState<'from' | 'to' | null>(null);

  useEffect(() => {
    const objectUrl = URL.createObjectURL(file);
    setUrl(objectUrl);
    return () => URL.revokeObjectURL(objectUrl);
  }, [file]);

  function pixelsOf(event: React.PointerEvent): Point | null {
    const box = svgRef.current?.getBoundingClientRect();
    if (!box || !natural || box.width === 0 || box.height === 0) return null;
    return {
      x: clamp(((event.clientX - box.left) / box.width) * natural.x, natural.x),
      y: clamp(((event.clientY - box.top) / box.height) * natural.y, natural.y),
    };
  }

  function handlePointerDown(event: React.PointerEvent) {
    const point = pixelsOf(event);
    if (!point) return;
    svgRef.current?.setPointerCapture(event.pointerId);
    // Клики по уже отмеченным концам двигают их; первый клик ставит левый конец,
    // второй — правый. Третьего конца у линейки нет.
    if (!from) {
      setFrom(point);
      setDragging('from');
    } else if (!to) {
      setTo(point);
      setDragging('to');
    } else if (event.shiftKey) {
      setTo(point);
      setDragging('to');
    } else {
      setDragging(nearerTo(from, to, point) ?? 'to');
    }
  }

  function nearerTo(from: Point, to: Point, point: Point): 'from' | 'to' {
    return Math.hypot(point.x - from.x, point.y - from.y) <= Math.hypot(point.x - to.x, point.y - to.y)
      ? 'from'
      : 'to';
  }

  function handlePointerMove(event: React.PointerEvent) {
    if (!dragging) return;
    const point = pixelsOf(event);
    if (!point) return;
    if (dragging === 'from') setFrom(point);
    else setTo(point);
  }

  function handlePointerUp() {
    setDragging(null);
  }

  const spanPx = from && to ? Math.hypot(to.x - from.x, to.y - from.y) : 0;
  const parsedCm = Number(lengthCm.trim().replace(',', '.'));
  const problems: string[] = [];
  if (!from || !to) problems.push('Отметьте оба конца линейки.');
  else if (spanPx < MIN_PX) problems.push(`Отмечено ${Math.round(spanPx)} px линейки — нужно не меньше ${MIN_PX} px.`);
  if (!lengthCm.trim() || !Number.isFinite(parsedCm) || parsedCm < MIN_CM || parsedCm > MAX_CM) {
    problems.push(`Длина линейки — число в сантиметрах от ${MIN_CM} до ${MAX_CM}.`);
  }

  function save() {
    if (!from || !to || !natural || problems.length > 0) return;
    onSave({
      lengthCm: parsedCm,
      fromX: roundPixels(from.x),
      fromY: roundPixels(from.y),
      toX: roundPixels(to.x),
      toY: roundPixels(to.y),
      imageWidthPx: natural.x,
      imageHeightPx: natural.y,
    });
    onClose();
  }

  function reset() {
    onSave(null);
    onClose();
  }

  const markerRadius = natural ? Math.max(4, natural.x / 140) : 6;
  const cmPerPx = spanPx > 0 && Number.isFinite(parsedCm) && parsedCm > 0 ? parsedCm / spanPx : null;

  return (
    <div className="ruler-overlay" onKeyDown={(event) => event.key === 'Escape' && onClose()}>
      <div className="ruler-sheet panel" role="dialog" aria-modal="true" aria-label="Отметка масштабной линейки">
        <div className="ruler-head">
          <div>
            <div className="eyebrow">МАСШТАБНАЯ ЛИНЕЙКА · ПРИЛОЖЕНИЕ 1 К П. 46</div>
            <h2 title={file.name}>{file.name}</h2>
          </div>
          <button className="icon-button" onClick={onClose} aria-label="Закрыть отметку"><X size={17} /></button>
        </div>
        <p className="ruler-lead">
          Отметьте концы линейки или другого предмета известной длины, положенного вплотную к детали.
          Без отметки площадь повреждения остаётся в пикселях и нормо-час не берётся.
        </p>
        <div className="ruler-stage">
          {url && (
            <img
              src={url}
              alt={`Снимок ${file.name}`}
              onLoad={(event) => setNatural({ x: event.currentTarget.naturalWidth, y: event.currentTarget.naturalHeight })}
            />
          )}
          {natural && (
            <svg
              ref={svgRef}
              className="ruler-svg"
              viewBox={`0 0 ${natural.x} ${natural.y}`}
              preserveAspectRatio="none"
              onPointerDown={handlePointerDown}
              onPointerMove={handlePointerMove}
              onPointerUp={handlePointerUp}
            >
              {from && to && (
                <line x1={from.x} y1={from.y} x2={to.x} y2={to.y} className="ruler-segment" strokeWidth={markerRadius * 0.6} />
              )}
              {from && <circle cx={from.x} cy={from.y} r={markerRadius} className="ruler-point" />}
              {to && <circle cx={to.x} cy={to.y} r={markerRadius} className="ruler-point" />}
            </svg>
          )}
        </div>
        <div className="ruler-controls">
          <label className="field-label">
            Длина отмеченного отрезка, см
            <em>например 30 — обычная монтажная линейка</em>
            <input
              type="number"
              min={MIN_CM}
              max={MAX_CM}
              step="0.5"
              value={lengthCm}
              placeholder="30"
              onChange={(event) => setLengthCm(event.target.value)}
            />
          </label>
          <div className="ruler-derived">
            <div><span>Отрезок в пикселях</span><strong>{from && to ? Math.round(spanPx) : '—'}</strong></div>
            <div><span>См на пиксель</span><strong>{cmPerPx === null ? '—' : cmPerPx.toFixed(3).replace('.', ',')}</strong></div>
            <div><span>Снимок</span><strong>{natural ? `${natural.x}×${natural.y} px` : 'загружается…'}</strong></div>
          </div>
        </div>
        {problems.length > 0 && <div className="field-error">{problems.join(' ')}</div>}
        <div className="form-actions">
          <button className="button button-ghost" onClick={onClose}>Отмена</button>
          <div className="upload-actions-right">
            {value && (
              <button className="button button-secondary" onClick={reset}>
                <RotateCcw size={16} /> Убрать отметку
              </button>
            )}
            <button className="button button-primary" onClick={save} disabled={problems.length > 0}>Сохранить отметку</button>
          </div>
        </div>
      </div>
    </div>
  );
}
