# RESULT — отчёт тренировочного бокса

Заполняй по мере прогонов и верни этот файл вместе с JSON-отчётами из `ai/runs/`.
Пустые поля — не «не заполнено», а «прогон не выполнялся»: пиши так явно.

## R0. Окружение (`python ai/train/verify_env.py`)

- Выход: 0 / nonzero
- GPU:
- Архитектура (sm):
- VRAM:
- RAM доступно в среде:
- Диск:
- torch / CUDA build / ultralytics:
- Проблемы из `ai/runs/env.json`:
- Предупреждения из `ai/runs/env.json`:

## R1. Smoke (1 эпоха, `--smoke`)

| Прогон | imgsz | batch | пик VRAM | сек/эпоха | вывод |
|---|---|---|---|---|---|
| damage | | | | | |
| parts | | | | | |

Решение по памяти (снижал ли `imgsz`/`batch`, и почему):

## R2. Damage detector (CarDD, 6 классов)

- Команда:
- Часы прогона:
- mAP50 / mAP50-95 / precision / recall:
- AP@50 по классам (dent / scratch / crack / glass shatter / lamp broken / tire flat):
- Классы с AP@50 < 0.30:
- `best.pt`:
- sha256 `best.pt`:
- Что в `report.json` пропущено при конвертации:

## R3. Part detector (carparts-seg, 23 класса, сегментация)

- Команда:
- Часы прогона:
- mAP50 / mAP50-95:
- AP@50 по классам:
- `best.pt`:
- sha256 `best.pt`:

## R4. Severity (категории сложности 1/2/3 по приложению 3)

- Датасет есть: да / нет
- Карта меток подтверждена: да / provisional (`--confirm-provisional-map`)
- Кропов train / val:
- Accuracy:
- Confusion matrix (строки — истина, столбцы — прогноз):
- `ai/weights/severity.pt`:
- sha256:
- Если прогон не выполнялся — почему:

## R5. Метрики, ONNX, карточка

- `ai/runs/damage-metrics.json` / `parts-metrics.json` / `severity-metrics.json`: есть / нет
- ONNX: путь, размер, sha256
- Контрольный прогон ONNX vs torch (число обнаружений):
- `ai/runs/MODEL_CARD.md`: есть / нет

## Наблюдения, которые важны для конвейера

- Какие классы повреждений реально не детектируются (уходят в `unresolved`):
- Нет ли кадров, где damage-маска не пересекается ни с одной деталью:
- Хватает ли 1024 `imgsz` для мелких рисков/трещин:

## Лицензионные заметки

- Использованные датасеты и их лицензии:
- Нужен ли юристу вопрос про AGPL/Ultralytics для продакшена: да / нет

## Что вернуть в репозиторий

- [ ] этот файл
- [ ] `ai/runs/env.json`
- [ ] `ai/runs/*-metrics.json`
- [ ] `ai/runs/*/train_summary.json` и `ai/runs/*/results.csv`
- [ ] `ai/runs/MODEL_CARD.md`
- [ ] пути и sha256 к `best.pt` и `ai/exports/*.onnx` (сами файлы не коммитятся)
