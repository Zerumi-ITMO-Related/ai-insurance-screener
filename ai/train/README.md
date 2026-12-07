# `ai/train/` — пакет обучения CV-моделей

Здесь всё, что нужно для обучения damage/part/severity-моделей на хосте с NVIDIA
RTX 5070 Ti. MacBook Air M1 для обучения не используется: 16 ГБ общей памяти,
7 GPU-ядер, пассивное охлаждение (троттлинг через десятки минут) — на нём только
разработка и локальный инференс.

Основная инструкция для запуска: **`SETUP_WINDOWS.md`**. Порядок прогонов и
приемка — ниже. Весь алгоритм в одно действие: на Windows запустить
**`ai/train/run_all.ps1`** (он проверяет драйвер, доводит WSL и вызывает
`run_all.sh` внутри Ubuntu).

## Что обучается и зачем

| Модель | Датасет | Выход | Место в конвейере |
|---|---|---|---|
| damage detector | CarDD (6 классов) | класс, bbox, conf | этап [1] |
| part detector | carparts-seg (23 класса, сегментация) | деталь, маска | этап [2] |
| severity classifier | кропы + карта классов | **категория сложности 1/2/3** (приложение 3 Положения 755-П) | этап [4] |

Тип повреждения для отчёта — не класс датасета, а термин из closed-словаря
методики (приложение 2): маппинг `dent → вмятина`, `scratch → риска`,
`crack → трещина` и т. д. живёт в коде калькулятора, не генерируется моделью.

Площадь в м² — **не модель**: её считает калибровочный модуль по вертикальной
масштабной линейке из приложения 1. Без линейки калькулятор отдаёт `null`.

## Файлы

| Файл | Назначение |
|---|---|
| `SETUP_WINDOWS.md` | установка WSL2 + CUDA + venv, отказоустойчивость, частые сбои |
| `run_all.ps1` | Windows: проверка драйвера/WSL, `.wslconfig`, клон, запуск `run_all.sh` — всё в одну команду |
| `run_all.sh` | WSL: R0 → данные → smoke → R2 → R3 → R5 с логом в `ai/runs/logs/` |
| `wslconfig.example` | `.wslconfig` хоста: 24 ГБ памяти WSL, иначе лимит 16 ГБ при 32 ГБ RAM |
| `requirements.txt` | зависимости, cu128-индекс прописан в файле |
| `verify_env.py` | R0: CUDA/архитектура sm_120, VRAM, RAM, диск, smoke-forward → `ai/runs/env.json` |
| `data/download.py` | CarDD с Hugging Face, carparts-seg с GitHub, severity с Roboflow |
| `data/coco_to_yolo.py` | CarDD (FiftyOne-экспорт) → YOLO-датасет + `report.json` со счётчиками |
| `data/crops_from_yolo.py` | severity-экспорт → кропы по категориям сложности |
| `configs/damage.yaml`, `configs/parts.yaml` | словари классов |
| `configs/severity.yaml` | карта «класс датасета → категория сложности» (provisional) |
| `train_damage.py`, `train_parts.py` | YOLO11-m / YOLO11-m-seg через `yolo_run.py` |
| `train_severity.py` | frozen backbone, обучается только head |
| `eval.py` | метрики по классам + confusion matrix → `ai/runs/<task>-metrics.json` |
| `export_onnx.py` | экспорт в ONNX + контрольный прогон на ONNX Runtime |
| `manifest.py` | `MODEL_CARD.md`: хеши весов и датасетов, гиперпараметры, метрики |
| `RESULT.md` | отчёт, который бокс возвращает обратно |

`ai/data/`, `ai/runs/`, `ai/weights/`, `ai/exports/` в git не коммитятся: CarDD
research-only, carparts-seg и Ultralytics AGPL-3.0, веса — артефакты прогона.

## Порядок прогонов

```
R0  verify_env.py                      → выход 0, иначе окружение чинить
R1  train_*  --smoke                   → 1 эпоха: пик VRAM и сек/эпоха
R2  train_damage.py                    → CarDD, mAP по каждому из 6 классов
R3  train_parts.py                     → carparts-seg, сегментация 23 классов
R4  data/download.py --dataset severity + data/crops_from_yolo.py → кропы по категориям
    train_severity.py                  → только при наличии датасета и подтверждённой карты меток
R5  eval.py (--task damage/parts/severity) + export_onnx.py + manifest.py → метрики, ONNX, MODEL_CARD.md
```

Порядок целиком выполняет `run_all.sh` — руками эти команды можно гонять только
когда нужен один этап. `--smoke` пишет в `ai/runs/<name>-smoke/`, поэтому пути к
`ai/runs/<name>/weights/best.pt` из документации не съезжают.

Правила, которые пакет настаивает соблюдать:

- **Smoke перед каждым полным прогоном.** Пик VRAM больше ~14 GiB при 16 GiB GPU → снижать `imgsz`/`batch`, а не терпеть swap.
- **Данные вне git**, в ext4 (`ai/data/` внутри домашнего каталога WSL), HF-кеш тоже там.
- **`cache=False`** в Ultralytics: кеш 2 816 фото высокого разрешения съедает память целиком; `workers` 4–6.
- **Метрики по классам, не «в среднем».** Приемка — «метрики измерены по каждому классу»: фиксированных планок нет, потому что метрики статей (AP ≈ 57; scratch 24–33; crack 10–16) относятся к чужому домену.
- **Модель не выдумывает числа.** Класс без maps в `configs/severity.yaml` — остановка со списком; позиция без детали после связки IoU → `unresolved` и `null` в калькуляторе.
- **Severity зависит от методики.** Её метки — категории сложности приложения 3, поэтому R4 осмыслен после справочника 755-П; без него прогон требует явного `--confirm-provisional-map`.

## Что известно о пределах

- CarDD/carparts-seg — не российские фото клиентов: доменный сдвиг большой, продакшен-метрики до eval-набора из реальных обращений не заявляем.
- CarDD — research-only; carparts-seg и Ultralytics — AGPL-3.0. Для закрытого коммерческого продукта это отдельный юридический вопрос (собственные данные / изоляция инференса в ONNX / покупка данных).
- Итоговую сумму считает детерминированный калькулятор по справочнику 755-П и справочным ценам, не модель.
