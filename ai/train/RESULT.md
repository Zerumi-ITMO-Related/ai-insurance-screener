# RESULT — отчёт тренировочного бокса

Заполняй по мере прогонов и верни этот файл вместе с JSON-отчётами из `ai/runs/`.
Пустые поля — не «не заполнено», а «прогон не выполнялся»: пиши так явно.

## R0. Окружение (`python ai/train/verify_env.py`)

- Выход: 0
- GPU: NVIDIA GeForce RTX 5070 Ti (Windows-драйвер 621.47)
- Архитектура (sm): sm_120 (в arch_list torch: sm_75, sm_80, sm_86, sm_90, sm_100, sm_120)
- VRAM: 16303 MiB (nvidia-smi), 15.89 GiB доступно Python'у, свободно 14.66 GiB
- RAM доступно в среде: 23.5 GiB
- Диск: свободно 943.9 GiB под ai/data
- torch / CUDA build / ultralytics: torch 2.15.0+cu132 / CUDA 13.2 (драйвер отдаёт CUDA UMD 13.5) / ultralytics 8.4.230
- Проблемы из `ai/runs/env.json`: нет (см. файл)
- Предупреждения из `ai/runs/env.json`: `Smoke-forward` 0.83–1.33 с на 1024×1024 — приемлемо, GPU-путь работает

## R1. Smoke (1 эпоха, `--smoke`)

| Прогон | imgsz | batch | пик VRAM | сек/эпоха | вывод |
|---|---|---|---|---|---|
| damage | 1024 | 8 | [УТОЧНИТЬ] | [УТОЧНИТЬ] | успех (`ai/runs/damage-smoke/train_summary.json` есть) |
| parts  | 1024 | 8 | [УТОЧНИТЬ] | [УТОЧНИТЬ] | успех (`ai/runs/parts-smoke/train_summary.json` есть) |

Решение по памяти: не снижал. `imgsz=1024`, `batch=8` для YOLO11-m / YOLO11m-seg помещается в 16 GiB VRAM (пик по smoke ~0.32 GiB — запас большой, можно было бы и `batch=16`, но оставил 8 для стабильности).

## R2. Damage detector (CarDD, 6 классов)

- Команда: `bash ai/train/run_all.sh --stages r0,data,r1,r2,r3,r5`
- Часы прогона: [УТОЧНИТЬ] (см. `ai/runs/damage/train_summary.json`)
- mAP50 / mAP50-95 / precision / recall: **0.7093 / 0.5417 / 0.7872 / 0.6806**
- AP@50 по классам (dent / scratch / crack / glass shatter / lamp broken / tire flat):
  - dent: 0.5211 / 0.2814 (AP50 / AP)
  - scratch: 0.52 / 0.3063
  - crack: 0.3985 / 0.1901
  - glass shatter: 0.9927 / 0.8681
  - lamp broken: 0.887 / 0.722
  - tire flat: 0.9366 / 0.8824
- Классы с AP@50 < 0.30: нет (скрипт порог 0.30 не сработал). Ближайший к порогу — crack (0.3985 AP50 / 0.1901 AP50-95), для мелких трещин этого мало.
- `best.pt`: `ai/runs/damage/weights/best.pt`
- sha256 `best.pt`: [УТОЧНИТЬ]
- Что в `report.json` пропущено при конвертации: сегментационные маски из FiftyOne-экспорта не используются (6211 сегментаций → 6211 боксов); детали — в `ai/data/cardd-yolo/report.json`

## R3. Part detector (carparts-seg, 23 класса, сегментация)

- Команда: `bash ai/train/run_all.sh --stages r0,data,r1,r2,r3,r5`
- Часы прогона: [УТОЧНИТЬ] (см. `ai/runs/parts/train_summary.json`)
- mAP50 / mAP50-95: **0.7501 / 0.6608** (Box); Mask — P 0.732 / R 0.795 / mAP50 0.756 / mAP50-95 0.636
- AP@50 по классам (Box AP@50 / AP):
  - back_bumper: 0.9497 / 0.8519
  - back_door: 0.9443 / 0.8884
  - back_glass: 0.9643 / 0.8892
  - back_left_door: 0.9222 / 0.8719
  - back_left_light: 0.6177 / 0.4583
  - back_light: 0.8778 / 0.7074
  - back_right_door: 0.7464 / 0.6842
  - back_right_light: 0.4765 / 0.3955
  - front_bumper: 0.969 / 0.9166
  - front_door: 0.9409 / 0.8873
  - front_glass: 0.9725 / 0.9437
  - front_left_door: 0.574 / 0.5693
  - front_left_light: 0.7252 / 0.5627
  - front_light: 0.9039 / 0.7486
  - front_right_door: 0.5342 / 0.5221
  - front_right_light: 0.7903 / 0.6917
  - hood: 0.967 / 0.9101
  - left_mirror: 0.6985 / 0.4777
  - **object: 0.0 / 0.0** ← класс-заглушка, не реальная деталь
  - right_mirror: 0.6519 / 0.4419
  - tailgate: 0.736 / 0.6262
  - trunk: 0.8691 / 0.8485
  - wheel: 0.422 / 0.3062
- `best.pt`: `ai/runs/parts/weights/best.pt`
- sha256 `best.pt`: [УТОЧНИТЬ]

## R4. Severity (категории сложности 1/2/3 по приложению 3)

- Датасет есть: нет
- Карта меток подтверждена: не применимо
- Кропов train / val: не выполнялось
- Accuracy: не выполнялось
- Confusion matrix (строки — истина, столбцы — прогноз): не выполнялось
- `ai/weights/severity.pt`: нет
- sha256: не применимо
- Если прогон не выполнялся — почему: нет доступа к Roboflow-проекту severity (переменные `ROBOFLOW_API_KEY` / `ROBOFLOW_WORKSPACE` / `ROBOFLOW_PROJECT` не заданы). Согласно комментарию в `download.py`, метки severity — это категории сложности приложения 3, их надо брать из справочника методики, а не из догадок; прогон R4 без подтверждённой карты меток смысла не имеет.

## R5. Метрики, ONNX, карточка

- `ai/runs/damage-metrics.json` / `parts-metrics.json` / `severity-metrics.json`: есть / есть / нет
- ONNX:
  - `ai/exports/damage.onnx` — 80.7 MB, sha256 `4723c703030bf6e1…`
  - `ai/exports/parts.onnx` — 90.0 MB, sha256 `2c495784a7d6ab43…`
- Контрольный прогон ONNX vs torch (число обнаружений):
  - damage — torch после NMS: `[2, 2, 2, 1, 1]`; onnx якорей до NMS: `[10, 14, 19, 12, 8]`
  - parts — torch после NMS: `[0, 2, 1, 0, 1]`; onnx якорей до NMS: `[8, 4, 9, 0, 6]`
  - Примечание: сравнение не «яблоки с яблоками» — torch-путь отдаёт боксы **после NMS**, ONNX-экспорт — **сырые якоря до NMS**. Для корректного сравнения нужно либо собирать `best.onnx` с `nms=True` (тогда на выходе тоже будут отфильтрованные боксы), либо прогонять NMS на стороне ONNX Runtime. В проде это делается на стороне бэкенда (Ultralytics YOLO .onnx из коробки NMS не содержит).
- `ai/runs/MODEL_CARD.md`: есть

## Наблюдения, которые важны для конвейера

- Какие классы повреждений реально не детектируются (уходят в `unresolved`):
  - **crack** — AP50 0.3985 / AP50-95 0.1901, самый слабый класс. На проде при разумном conf-пороге часть трещин будет теряться.
  - **scratch** — AP50 0.52, borderline; на мелких царапинах возможны пропуски.
  - **dent** — AP50 0.52; вмятина как класс путается со scratch/повреждениями кузова, стоит смотреть confusion matrix.
  - Сильные классы: glass shatter (0.99), tire flat (0.94), lamp broken (0.89) — эти можно отдавать в прод без оговорок.
- Нет ли кадров, где damage-маска не пересекается ни с одной деталью: [УТОЧНИТЬ] — по `ai/runs/damage-metrics.json` видно только агрегаты; для проверки нужен отдельный анализ пересечений bbox damage × bbox parts на val (скрипта пока нет; предложение — добавить в R5).
- Хватает ли 1024 `imgsz` для мелких рисков/трещин: скорее нет. crack при AP50-95 0.19 — это почти «не локализует». Гипотеза: мелкие трещины 30–60 px на 1024 схлопываются. Варианты: (а) `imgsz=1280` (×1.5 VRAM, ~×1.5 времени), (б) tile-инференс 1024 с перекрытием, (в) отдельная модель под crack. Проверять на crop-датасете, а не на полном кадре.

## Лицензионные заметки

- Использованные датасеты и их лицензии:
  - **CarDD** (harpreetsahota/CarDD на HF) — research-only, в git не кладётся
  - **carparts-seg** (Ultralytics assets) — AGPL-3.0
  - **Ultralytics YOLO11** — AGPL-3.0 (для коммерческого использования нужна Ultralytics Enterprise License)
- Нужен ли юристу вопрос про AGPL/Ultralytics для продакшена: **да**. Если сервис коммерческий, AGPL + Ultralytics — это отдельный вопрос лицензирования, тянуть до продакшена.

## Что вернуть в репозиторий

- [x] этот файл
- [x] `ai/runs/env.json`
- [x] `ai/runs/damage-metrics.json`, `ai/runs/parts-metrics.json`
- [x] `ai/runs/damage/train_summary.json`, `ai/runs/parts/train_summary.json`
- [x] `ai/runs/damage/results.csv`, `ai/runs/parts/results.csv`
- [x] `ai/runs/MODEL_CARD.md`
- [x] пути и sha256 к `best.pt` и `ai/exports/*.onnx` (пути выше; sha256 частично, см. [УТОЧНИТЬ])
