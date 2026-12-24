# SETUP: тренировочный бокс (Windows + RTX 5070 Ti, обучение в WSL2)

Инструкция для хоста с NVIDIA RTX 5070 Ti 16 GiB, 32 ГБ RAM, ≥200 ГБ на диске.
Обучение идёт внутри WSL2 (Ubuntu 24.04): датасеты и кеш в ext4, а не в `/mnt/c` —
9p-доступ к диску C: в разы медленнее и он же источник «обучение стоит».

Драйвер CUDA ставится **на Windows**, внутри WSL его ставить не надо (пакеты
`cuda-drivers` в Ubuntu внутри WSL ломают конфигурацию).

## 0. Один запуск вместо всего файла

```powershell
powershell -ExecutionPolicy Bypass -File ai\train\run_all.ps1
```

Он проверяет драйвер и то, что WSL видит GPU, создаёт `.wslconfig` если его нет,
клонировает этот репозиторий внутрь WSL (в ext4), ставит пакеты и venv, и запускает
`ai/train/run_all.sh`: R0 → данные → smoke → R2 → R3 → eval + ONNX + `MODEL_CARD.md`.
Остальные разделы — это ручной путь и разбор сбоев; с `-Setup` скрипт доустанавливает
дистрибутив и пакеты, а драйвер NVIDIA он не ставит (только руками).

После smoke полный прогон с пониженным `imgsz`, если пик VRAM вышел за 14 GiB:

```powershell
powershell -ExecutionPolicy Bypass -File ai\train\run_all.ps1 -Stages r2,r3,r5 -Imgsz 768
```

## 1. Хост: драйвер и WSL2

1. Драйвер NVIDIA ветки 570+ — нужен **CUDA 12.8+**, иначе Blackwell (sm_120)
   не поддерживается и обучение не запустится.
2. `wsl --update` (нужен WSL2 с поддержкой GPU).
3. `wsl --install -d Ubuntu-24.04` (если дистрибутива нет).
4. `.wslconfig` в `C:\Users\<ты>\` — скопируй `ai/train/wslconfig.example`
   (`memory=24GB`, `processors=<число ядер>`, `swap=16GB`) и выполни `wsl --shutdown`.
5. Сон отключить: план электропитания Windows «Максимальная производительность»,
   перевод в спящий режим — «Никогда». Прогон длится часы.
6. На время прогона закрой другие GPU-задачи (в том числе локальный инференс):
   свободная VRAM должна быть вся у обучения.

## 2. WSL: базовые пакеты и проверка GPU

```bash
sudo apt update && sudo apt install -y python3.12 python3.12-venv python3-pip git
python3.12 --version        # должен быть 3.12.x
nvidia-smi                  # WSL обязан видеть GPU; если нет — проблема драйвера на Windows
```

Если `nvidia-smi` внутри WSL не показывает RTX 5070 Ti — дальше ничего не
запустится, чини драйвер/WSL, а не скрипты.

## 3. Репозиторий и venv

Репозиторий клонируется в домашний каталог WSL (ext4):

```bash
cd ~
git clone <адрес репозитория> ai-insurance-screener
cd ai-insurance-screener
python3.12 -m venv ~/venvs/train
source ~/venvs/train/bin/activate
pip install --upgrade pip
pip install -r ai/train/requirements.txt
```

В `requirements.txt` уже прописан `--extra-index-url …/whl/cu128`, поэтому pip
возьмёт CUDA-сборку torch. Проверь, что он не поставил `torch` с CPU-индексом:
`python -c "import torch; print(torch.__version__, torch.version.cuda)"`.

## 4. R0 — проверка окружения (обязательно до обучения)

```bash
python ai/train/verify_env.py
```

Он отвечает на три вопроса: CUDA есть и сборка torch собрана под `sm_120`; сколько
VRAM/RAM/диска реально доступно; проходит ли forward YOLO11-m и сколько весит.
Выход 0 = можно обучать. Цифры остаются в `ai/runs/env.json` — никуда их
переносить не нужно, отчёт-файла в пакете нет.

Частые отказы:

| Симптом | Причина | Что делать |
|---|---|---|
| `torch.cuda.is_available() == False` | драйвер CUDA не на Windows, или torch без CUDA | драйвер на хосте; переустановить torch из cu128-индекса |
| `Сборка torch поддерживает sm_120 — нет` | torch собран без Blackwell | `pip install --force-reinstall torch --extra-index-url https://download.pytorch.org/whl/cu128` |
| RAM внутри среды ~16 ГБ при 32 ГБ на хосте | лимит WSL2, не нехватка памяти | `.wslconfig` + `wsl --shutdown` |
| Свободно < 60 ГБ | датасеты и прогоны не поместятся | освободи диск; данные должны быть в ext4 |
| Значительная часть VRAM занята | другой процесс держит GPU | закрой инференс/игру перед прогоном |

## 5. Данные (в git не коммитятся)

Сначала — что уже есть: `python ai/train/inventory_data.py`. Он только читает и
ничего не скачивает: показывает изображения и метки в `ai/data/`, полигоны против
боксов, имена классов и покрытие severity-картой, CarDD в HF-кеше и архивы рядом,
а сводку кладёт в `ai/runs/box-data-inventory.json` — этот файл и присылай обратно
вместо пересказа. Сводки конвертации (`report.json`) остаются в git, поэтому по ним
видно, что датасет на боксе был, даже когда сами файлы не на этом хосте.

```bash
python ai/train/inventory_data.py                     # состояние данных перед скачиванием
python ai/train/data/download.py --dataset cardd       # ~2 816 фото CarDD + samples.json
python ai/train/data/coco_to_yolo.py --seg             # полигоны → ai/data/cardd-seg/ + report.json
python ai/train/data/download.py --dataset parts       # carparts-seg, 23 класса деталей (вне рутины)
```

`coco_to_yolo.py --seg` конвертирует **полигоны**, а не боксы: без масок у
damage-детектора нет площади, а значит нет и нормо-часов. Экземпляры с меньше
чем 3 точками или выходящие за границы кадра не молча выбрасываются, а попадают
в `report.json` со счётчиком; если «классы вне словаря» непустые — это сигнал,
что датасет изменился, а не «мелочь».

Собственные фото клиентов не загружай: пока нет eval-набора из реальных
обращений и согласия, метрики на них не измеряют.

Severity-датасет — отдельный шаг и он опционален (см. R4): его метки — категории
сложности приложения 3 Положения 755-П. Справочник уже перенесён в seed и сверен
человеком (`V4` + `V9`: категории 1/2/3 и нормо-часы), поэтому метки есть — не
хватает самого датасета с graded-классами (`minor-*`/`moderate-*`).

## 6. Прогоны: R1 → R5

Рутина сейчас — damage-детектор **с масками**: `train_damage.py` уже сегментационный
(YOLO11-m-seg), отдельного флага нет; он отвергает боксовый датасет явно, поэтому
конвертер обязательно запускать с `--seg`. Part-детектор уже обучен и выгружен,
severity не запускается, потому что на боксе нет датасета с graded-классами (метки
есть — справочник приложения 3 в seed): они вне рутины, команды ниже оставлены для
переналадки и для R4.

Каждый прогон начинается со smoke в 1 эпоху: замер пика VRAM и сек/эпоха. Если пик
выше ~14 GiB при 16 GiB GPU — снижай `imgsz` (1024 → 768) или `batch`, а не терпи swap.

```bash
# R1 — smoke: 1 эпоха @ imgsz=640, замер памяти и скорости
python ai/train/train_damage.py --smoke

# R2 — damage detector с масками, CarDD-полигоны, 6 классов
python ai/train/train_damage.py                       # resume после обрыва: --resume

# R5 — метрики по классам + confusion matrix, затем ONNX и карточка модели
python ai/train/eval.py --task damage-seg --weights ai/runs/damage-seg/weights/best.pt
python ai/train/export_onnx.py --weights ai/runs/damage-seg/weights/best.pt --name damage-seg
python ai/train/manifest.py
```

Прогон переживает обрыв: `--resume` продолжает последний прогон того же `--name`.

Переналадка part-детектора (вне рутины): `train_parts.py --smoke`, затем
`train_parts.py --name parts`, `eval.py --task parts`, `export_onnx.py --name parts`.

Severity (вне рутины, требует решение человека):

```bash
python ai/train/data/download.py --dataset severity    # Roboflow API, если ключ есть
python ai/train/data/download.py --dataset severity --from <путь к zip/директории>   # без ключа
python ai/train/data/crops_from_yolo.py --src <путь к экспорту>
python ai/train/train_severity.py --smoke --confirm-provisional-map
python ai/train/train_severity.py --confirm-provisional-map --name severity
python ai/train/eval.py --task severity --weights ai/weights/severity.pt
python ai/train/export_onnx.py --weights ai/weights/severity.pt --name severity
```

## 7. Что вернуть с бокса

Если нужно только понять состояние бокса, ничего на нём не меняя:
`python ai/train/inventory_data.py` и прислать `ai/runs/box-data-inventory.json`
(данные и классы) — он не скачивает и не пишет ничего, кроме этой сводки.

Одно действие для результатов прогона: `bash ai/train/collect_artifacts.sh --pack` — он показывает
инвентарь и кладёт архив в `~/` и в `C:\Users\Public\`. В архив идут модели
(`ai/exports/*.onnx` с sidecar-JSON, `ai/weights/*.pt`), сводные отчёты
(`env.json`, `*-metrics.json`, `*/results.csv`, `*/args.yaml`, `MODEL_CARD.md`),
логи и `report.json` конвертеров. `last.pt` и дубли `best.onnx` не собираются.

Отчёт-файла (`RESULT.md`) в пакете нет: сводный текст уже успел трижды
противоречить артефактам, поэтому цифры читаются из JSON и CSV напрямую.

Метрики читаются по классам, а не «в среднем»: приемка — «метрики измерены по
каждому классу». Значения из статей (AP ≈ 57, scratch 24–33, crack 10–16) — чужой
домен, на российские фото они не переносятся, поэтому фиксированной планки нет.

## 8. Лицензии (не «потом»)

- CarDD — **research-only**: обучение для исследования можно, продакшен на нём нельзя.
- carparts-seg и Ultralytics — **AGPL-3.0**: при сетевом использовании закрытого
  продукта требуется открытие кода. Выходы: обучить на разрешённых/собственных
  данных, вынести инференс в ONNX и изолировать от AGPL-кода, купить данные.
- В git не попадают ни датасеты (`ai/data/`), ни веса (`ai/weights/`, `ai/runs/`).
