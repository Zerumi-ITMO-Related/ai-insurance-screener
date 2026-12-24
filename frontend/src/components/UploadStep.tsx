import { useCallback, useRef, useState } from 'react';
import { ArrowLeft, ArrowRight, FileText, Image as ImageIcon, Ruler, UploadCloud, X, CheckCircle2, AlertCircle } from 'lucide-react';
import type { Attachment, DocumentKind } from '../types';
import { RulerPicker } from './RulerPicker';

type Props = {
  attachments: Attachment[];
  onBack: () => void;
  onChange: (attachments: Attachment[]) => void;
  onAnalyze: () => void;
};

const kinds: { value: DocumentKind; label: string }[] = [
  { value: 'insurance_calculation', label: 'Расчёт страховой выплаты' },
  { value: 'inspection_act', label: 'Акт осмотра / дефектовка' },
  { value: 'policy', label: 'Полис и правила страхования' },
  { value: 'payment_confirmation', label: 'Подтверждение выплаты' },
  { value: 'repair_estimate', label: 'Смета / независимая оценка' },
  { value: 'repair_order', label: 'Заказ-наряд / документы СТО' },
  { value: 'damage_photos', label: 'Фотографии повреждений' },
  { value: 'other', label: 'Другой документ' },
];

function defaultKind(file: File): DocumentKind {
  if (file.type.startsWith('image/')) return 'damage_photos';
  const name = file.name.toLowerCase();
  if (name.includes('полис') || name.includes('договор')) return 'policy';
  if (name.includes('акт') || name.includes('осмотр')) return 'inspection_act';
  if (name.includes('расчет') || name.includes('расчёт') || name.includes('калькуляц')) return 'insurance_calculation';
  if (name.includes('платеж') || name.includes('платёж') || name.includes('выплат')) return 'payment_confirmation';
  return 'other';
}

function formatSize(bytes: number) {
  return bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} КБ` : `${(bytes / 1024 / 1024).toFixed(1).replace('.', ',')} МБ`;
}

export function UploadStep({ attachments, onBack, onChange, onAnalyze }: Props) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState('');
  // Снимок, для которого открыта отметка линейки (id вложения), либо null.
  const [rulerTarget, setRulerTarget] = useState<string | null>(null);

  const addFiles = useCallback((files: FileList | File[]) => {
    const incoming = Array.from(files);
    const valid = incoming.filter((file) => {
      const isAllowed = file.type === 'application/pdf' || file.type.startsWith('image/');
      if (!isAllowed) setError(`${file.name}: поддерживаются только PDF и изображения.`);
      else if (file.size > 20 * 1024 * 1024) setError(`${file.name}: максимальный размер файла — 20 МБ.`);
      return isAllowed && file.size <= 20 * 1024 * 1024;
    });
    if (valid.length) {
      setError('');
      onChange([...attachments, ...valid.map((file) => ({ id: crypto.randomUUID(), file, kind: defaultKind(file), ruler: null }))]);
    }
  }, [attachments, onChange]);

  function updateKind(id: string, kind: DocumentKind) {
    // Линейка имеет смысл только на фото повреждений: на другом типе backend её отклоняет,
    // поэтому отметка снимается вместе со сменой типа, а не доживает до ошибки 400.
    onChange(attachments.map((item) =>
      item.id === id ? { ...item, kind, ruler: kind === 'damage_photos' ? item.ruler : null } : item
    ));
  }

  function saveRuler(id: string, ruler: Attachment['ruler']) {
    onChange(attachments.map((item) => (item.id === id ? { ...item, ruler } : item)));
  }

  function remove(id: string) {
    onChange(attachments.filter((item) => item.id !== id));
  }

  const imageCount = attachments.filter((item) => item.file.type.startsWith('image/')).length;
  const docCount = attachments.length - imageCount;
  const rulerAttachment = rulerTarget ? attachments.find((item) => item.id === rulerTarget) ?? null : null;

  return (
    <div className="content-wrap">
      <div className="page-heading">
        <div className="eyebrow">ШАГ 2 ИЗ 3 · ДОКУМЕНТЫ</div>
        <h1>Добавьте документы и фотографии</h1>
        <p className="page-lead">Добавьте материалы по делу. В локальном режиме сохраняются только файлы и их типы — содержимое не распознаётся.</p>
      </div>
      <div className="upload-layout">
        <section className="panel upload-panel">
          <div
            className={`dropzone ${dragging ? 'is-dragging' : ''}`}
            onDragOver={(event) => { event.preventDefault(); setDragging(true); }}
            onDragLeave={() => setDragging(false)}
            onDrop={(event) => { event.preventDefault(); setDragging(false); addFiles(event.dataTransfer.files); }}
            onClick={() => inputRef.current?.click()}
            role="button"
            tabIndex={0}
            onKeyDown={(event) => { if (event.key === 'Enter' || event.key === ' ') inputRef.current?.click(); }}
          >
            <div className="dropzone-icon"><UploadCloud size={26} /></div>
            <strong>Перетащите файлы сюда</strong>
            <span>или выберите их на устройстве</span>
            <small>PDF, JPG, PNG · до 20 МБ на файл</small>
            <input ref={inputRef} hidden type="file" multiple accept="application/pdf,image/jpeg,image/png,image/webp" onChange={(event) => event.target.files && addFiles(event.target.files)} />
          </div>
          {error && <div className="upload-error"><AlertCircle size={16} />{error}</div>}
          <div className="attached-heading">
            <h2>Прикреплённые файлы <span>{attachments.length}</span></h2>
            <div className="file-summary">{docCount} документов · {imageCount} фото</div>
          </div>
          {attachments.length === 0 ? (
            <div className="empty-files">
              <FileText size={25} />
              <strong>Пока нет файлов</strong>
              <span>Добавьте расчёт страховой, акт осмотра и фотографии повреждений.</span>
            </div>
          ) : (
            <div className="file-list">
              {attachments.map((attachment) => {
                const isImage = attachment.file.type.startsWith('image/');
                return (
                  <div className="file-row" key={attachment.id}>
                    <div className={`file-icon ${isImage ? 'image-file' : 'pdf-file'}`}>{isImage ? <ImageIcon size={18} /> : <FileText size={18} />}</div>
                    <div className="file-main">
                      <strong title={attachment.file.name}>{attachment.file.name}</strong>
                      <small>{formatSize(attachment.file.size)} · Добавлен</small>
                    </div>
                    <label className="file-kind-select">
                      <span className="sr-only">Тип файла</span>
                      <select value={attachment.kind} onChange={(event) => updateKind(attachment.id, event.target.value as DocumentKind)}>
                        {kinds.map((kind) => <option key={kind.value} value={kind.value}>{kind.label}</option>)}
                      </select>
                    </label>
                    {isImage && attachment.kind === 'damage_photos' && (
                      <button
                        className={`ruler-tag ${attachment.ruler ? 'is-set' : ''}`}
                        onClick={() => setRulerTarget(attachment.id)}
                        title={attachment.ruler ? 'Отметка линейки сохранена' : 'Отметить линейку: без неё площадь в м² не вычисляется'}
                      >
                        <Ruler size={14} />
                        {attachment.ruler ? `${attachment.ruler.lengthCm} см` : 'линейка'}
                      </button>
                    )}
                    <button className="icon-button" onClick={() => remove(attachment.id)} aria-label={`Удалить ${attachment.file.name}`}><X size={17} /></button>
                  </div>
                );
              })}
            </div>
          )}
          <div className="upload-footnote"><CheckCircle2 size={16} /> Файлы хранятся в текущей сессии браузера и не отправляются без подключённого API.</div>
          <div className="form-actions">
            <button className="button button-ghost" onClick={onBack}><ArrowLeft size={16} /> Назад</button>
            <div className="upload-actions-right">
              {attachments.length === 0 && <button className="button button-secondary" onClick={onAnalyze}>Продолжить без файлов</button>}
              <button className="button button-primary" onClick={onAnalyze} disabled={attachments.length === 0}>Запустить проверку <ArrowRight size={17} /></button>
            </div>
          </div>
        </section>
        <aside className="side-stack">
          <div className="panel side-panel">
            <h3>Какие документы важны</h3>
            <div className="doc-checklist">
              <div><span className="doc-priority priority-required">ОБЯЗАТЕЛЬНО</span><strong>Расчёт страховой выплаты</strong></div>
              <div><span className="doc-priority">ЖЕЛАТЕЛЬНО</span><strong>Акт осмотра / дефектовка</strong></div>
              <div><span className="doc-priority">ЖЕЛАТЕЛЬНО</span><strong>Фото автомобиля и повреждений</strong></div>
              <div><span className="doc-priority">ДОПОЛНИТЕЛЬНО</span><strong>Полис и правила страхования</strong></div>
              <div><span className="doc-priority">ДОПОЛНИТЕЛЬНО</span><strong>Платёжное поручение или смета СТО</strong></div>
            </div>
          </div>
          <div className="notice notice-blue">
            <strong>Обработка файлов</strong>
            <p>Для распознавания документов и анализа фотографий потребуется подключённый backend. Сейчас содержимое файлов не читается.</p>
          </div>
          <div className="notice notice-neutral"><strong>Персональные данные</strong><p>Перед загрузкой можно закрыть паспортные данные, адреса и другие сведения, не относящиеся к страховому случаю.</p></div>
        </aside>
      </div>
      {rulerAttachment && (
        <RulerPicker
          file={rulerAttachment.file}
          value={rulerAttachment.ruler}
          onSave={(ruler) => saveRuler(rulerAttachment.id, ruler)}
          onClose={() => setRulerTarget(null)}
        />
      )}
    </div>
  );
}
