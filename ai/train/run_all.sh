#!/usr/bin/env bash
# Единственный прогон на тренировочном боксе (RTX 5070 Ti, WSL2): damage-детектор
# с МАСКАМИ (сегментация), потому что калькулятору нужна площадь повреждения, а не
# прямоугольник. Прежний прогон (damage-боксы + parts) закрыт: его модели получены
# и лежат вне git, повторять их не нужно.
#
# Запуск внутри WSL из клона репозитория:
#   bash ai/train/run_all.sh
#
# Windows-подготовку (драйвер, Ubuntu-24.04, .wslconfig, клон) делает run_all.ps1 —
# он вызывает этот файл, и с ним весь алгоритм действительно в одно действие.
#
# Флаги:
#   --stages r0,data,r1,r2,r4,r5,r6  какие этапы выполнить (по умолчанию r0,data,r1,r2,r5:
#                              r4 — по решению человека, r6 — отдельный прогон measure)
#   --imgsz N                  переопределить imgsz для полного прогона damage-seg
#   --epochs N                 переопределить число эпох (damage-seg и severity)
#   --severity-from <путь>     zip или каталог severity-экспорта Roboflow, скачанный
#                              руками: R4 идёт без ROBOFLOW_* переменных окружения
#   --fresh                    удалить выходы прежнего прогона в ai/runs, кроме logs/
#                              и env.json; ai/weights и ai/exports не трогает никогда
#   --pack                     в конце собрать артефакты в tar для возврата на Mac;
#                              без этапа обучения (r2 или r4) архив собирается без
#                              весов и ONNX
#
# r4 (severity) не в списке по умолчанию намеренно: его метки — категории сложности приложения 3
# Положения 755-П, а карта «класс датасета → категория» provisional (configs/severity.yaml),
# поэтому этап запускает человек — тем самым он подтверждает карту, и этап вызывает
# train_severity.py с --confirm-provisional-map. Экспорт 19 классов обязан лежать в
# ai/data/severity-raw (скачан с Roboflow руками: Export → YOLOv5); если он лежит по
# другому пути — --severity-from <zip или каталог>. Запуск: bash ai/train/run_all.sh --stages r0,r4 --pack
#
# Вне рутины здесь: carparts-seg (part-детектор уже обучен и выгружен — train_parts.py
# остаётся на случай переналадки; его сайдкар parts-onnx.json без секции contract,
# поэтому перед использованием в сервисе экспорт надо повторить с --name parts).
#
# Всё, что создаётся (ai/data, ai/runs, ai/weights, ai/exports), в .gitignore —
# прогон не оставляет следов в коммите.

set -euo pipefail

REPO=$(git rev-parse --show-toplevel 2>/dev/null) || {
  echo "run_all.sh запускается из клона репозитория: git rev-parse его не нашёл"
  exit 2
}
cd "$REPO"

TRAIN="ai/train"
RUNS="ai/runs"
LOG_DIR="$RUNS/logs"
mkdir -p "$LOG_DIR"
LOG="$LOG_DIR/run_all_$(date +%Y%m%d-%H%M%S).log"
exec > >(tee -a "$LOG") 2>&1

STAGES="r0,data,r1,r2,r5"
PACK=0
FRESH=0
IMGSZ=""
EPOCHS=""
SEVERITY_FROM=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --stages) STAGES="$2"; shift 2 ;;
    --imgsz) IMGSZ="$2"; shift 2 ;;
    --epochs) EPOCHS="$2"; shift 2 ;;
    --severity-from) SEVERITY_FROM="$2"; shift 2 ;;
    --fresh) FRESH=1; shift ;;
    --pack) PACK=1; shift ;;
    -h|--help) sed -n '2,38p' "$TRAIN/run_all.sh"; exit 0 ;;
    *) echo "неизвестный флаг: $1 (сюда только флаги из --help)"; exit 2 ;;
  esac
done

say() { printf '\n=== %s ===\n' "$*"; }
wants() { [[ ",$STAGES," == *",$1,"* ]]; }
gpu_mem() { nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader 2>/dev/null || echo "nvidia-smi не ответил"; }

if [[ "$(uname -s)" == "Darwin" ]]; then
  echo "Это macOS: обучение здесь не выполняется (AGENTS.md «Локальность моделей и железо»)."
  echo "Запускай внутри WSL2 на хосте с RTX 5070 Ti — через ai/train/run_all.ps1."
  exit 2
fi

VENV="${AI_VENV:-$HOME/ai-venv}"
if [[ ! -x "$VENV/bin/python" ]]; then
  say "venv: создаю $VENV"
  python3.12 -m venv "$VENV" || {
    echo "Нет python3.12: sudo apt-get install -y python3.12-venv python3-pip"
    exit 3
  }
fi
source "$VENV/bin/activate"
say "Python $(python -V 2>&1) в $VENV"
pip install -q -r "$TRAIN/requirements.txt"

if [[ "$FRESH" == "1" ]]; then
  say "Светлый старт — удаляю выходы прежнего прогона в $RUNS (кроме logs/ и env.json)"
  find "$RUNS" -mindepth 1 -maxdepth 1 ! -name logs ! -name env.json -print -exec rm -rf {} + 2>/dev/null || true
  echo "Веса и экспорты (ai/weights, ai/exports) не тронуты: это результат, а не мусор прогона."
fi

stage_r0() {
  say "R0 — проверка окружения (без выхода 0 дальше не идём)"
  python "$TRAIN/verify_env.py"
}

stage_data() {
  say "Данные — CarDD (research-only, в git не кладётся)"
  python "$TRAIN/data/download.py" --dataset cardd
  # --seg: полигоны CarDD вместо боксов. Без них маска повреждения не существует,
  # а значит нет площади в м² и нормо-часов.
  python "$TRAIN/data/coco_to_yolo.py" --seg
}

train_args=()
[[ -n "$IMGSZ" ]] && train_args+=(--imgsz "$IMGSZ")
[[ -n "$EPOCHS" ]] && train_args+=(--epochs "$EPOCHS")

stage_r1() {
  say "R1 — smoke: 1 эпоха @ imgsz=640, замер пика VRAM"
  python "$TRAIN/train_damage.py" --smoke
  echo "VRAM после smoke: $(gpu_mem)"
  python - "$RUNS" <<'PY'
import json
import sys
from pathlib import Path

summary = Path(sys.argv[1]) / "damage-seg-smoke" / "train_summary.json"
if not summary.exists():
  print(f"! Нет {summary} — smoke не отработал, полный прогон не запускать")
  raise SystemExit(1)
data = json.loads(summary.read_text(encoding="utf-8"))
peak = float(data["peak_vram_gib"])
print(f"damage-seg: пик VRAM {peak:.2f} GiB, сек/эпоха {data['epoch_seconds']}")
if peak > 14:
  print("  → полный прогон только с пониженным imgsz: bash ai/train/run_all.sh --stages r2,r5,r6 --imgsz 768")
PY
}

stage_r2() {
  say "R2 — damage detector с масками: CarDD, 6 классов, сегментация"
  python "$TRAIN/train_damage.py" ${train_args[@]+"${train_args[@]}"}
}

severity_args=()
[[ -n "$EPOCHS" ]] && severity_args+=(--epochs "$EPOCHS")

stage_r4() {
  say "R4 — severity: категория сложности 1/2/3 по кропу повреждения"
  # Этап идёт только по решению человека: он запускает run_all.sh сам, и вызов
  # train_severity.py с --confirm-provisional-map ниже — это и есть то решение
  # (карта «класс датасета → категория» provisional, configs/severity.yaml).
  if [[ -n "$SEVERITY_FROM" ]]; then
    python "$TRAIN/data/download.py" --dataset severity --from "$SEVERITY_FROM"
  elif [[ -f "ai/data/severity-raw/data.yaml" ]] || compgen -G "ai/data/severity-raw/*/data.yaml" > /dev/null; then
    # Экспорт уже лежит локально (его скачали с Roboflow руками): скачивание через
    # API не требуется, и без этой ветки этап падал бы на отсутствующем ключе.
    echo "ai/data/severity-raw уже на месте — скачивание пропущено"
  else
    python "$TRAIN/data/download.py" --dataset severity
  fi
  python "$TRAIN/data/crops_from_yolo.py"
  # Smoke сначала: head трёхклассового классификатора — это пик VRAM и скорость,
  # а set -e не пустит полный прогон, если кропы или CUDA не отработали.
  python "$TRAIN/train_severity.py" --smoke --confirm-provisional-map
  python "$TRAIN/train_severity.py" --confirm-provisional-map ${severity_args[@]+"${severity_args[@]}"}
  python "$TRAIN/eval.py" --task severity
  # Экспорт отдельный от export_onnx.py: здесь torchvision-классификатор, а не
  # Ultralytics-детектор, и контракт сервиса проверяется по форме классификатора.
  python "$TRAIN/export_severity_onnx.py"
  python "$TRAIN/manifest.py"
  echo "Вернуть на Mac: bash ai/train/collect_artifacts.sh --pack"
}

stage_r5() {
  say "R5 — метрики по каждому классу, confusion matrix, ONNX, MODEL_CARD"
  weights="$RUNS/damage-seg/weights/best.pt"
  if [[ ! -f "$weights" ]]; then
    echo "! Нет $weights — полного прогона R2 не было; этап пропущен"
    return 0
  fi
  python "$TRAIN/eval.py" --task damage-seg --weights "$weights"
  # NMS в граф не кладём: экспорт с nms=True на Blackwell/CPU падает чаще, чем
  # работает. Граф отдаёт сырые якоря, постобработка — на стороне сервиса, и
  # это записано в damage-seg-onnx.json (nms_in_graph, sigmoid_in_graph, формы).
  python "$TRAIN/export_onnx.py" --weights "$weights" --name damage-seg
  python "$TRAIN/manifest.py"
}

stage_r6() {
  say "R6 — мерка предсказанных масок против разметки (площадь и ложные маски)"
  # Считается по ONNX, а не по весам: мерка обязана измерять именно тот путь,
  # который пойдёт в сервис. Результат — ai/runs/damage-seg-pred-masks.json,
  # из него берётся полоса ошибки площади для crack.
  onnx="ai/exports/damage-seg.onnx"
  if [[ ! -f "$onnx" ]]; then
    echo "! Нет $onnx — экспорт R5 не выполнен; этап пропущен"
    return 0
  fi
  python "$TRAIN/measure_pred_masks.py" --onnx "$onnx" --data ai/data/cardd-seg --split test
}

stages=(r0 data r1 r2 r4 r5 r6)
for stage in "${stages[@]}"; do
  if wants "$stage"; then
    "stage_$stage"
  else
    say "$stage — пропущен (--stages)"
  fi
done

say "Готово — артефакты"
for artifact in "$RUNS"/env.json "$RUNS"/damage-seg-smoke/train_summary.json "$RUNS"/damage-seg/train_summary.json \
  "$RUNS"/damage-seg-metrics.json "$RUNS"/damage-seg-pred-masks.json "$RUNS"/MODEL_CARD.md \
  "$RUNS"/severity-metrics.json ai/data/severity/report.json \
  ai/exports/damage-seg.onnx ai/exports/damage-seg-onnx.json \
  ai/exports/severity.onnx ai/exports/severity-onnx.json \
  ai/weights/damage-seg.pt ai/weights/severity.pt "$RUNS/damage-seg/weights/best.pt"; do
  if [[ -e "$artifact" ]]; then
    printf '  %s\n' "$artifact"
  fi
done
echo
echo "Полный лог: $LOG"
echo "Ни датасеты, ни веса, ни прогоны в git не попадают — коммитить здесь нечего."

if [[ "$PACK" == "1" ]]; then
  if wants r2 || wants r4; then
    bash "$TRAIN/collect_artifacts.sh" --pack
  else
    bash "$TRAIN/collect_artifacts.sh" --pack --no-weights
  fi
elif wants r2 || wants r4; then
  echo "Вернуть результат на Mac: bash ai/train/collect_artifacts.sh --pack"
else
  # Обучения в этом прогоне не было (мерки r5/r6): весов и ONNX на Mac уже есть,
  # поэтому архив собирают без моделей — иначе сотни МБ ради сотен КБ сводок.
  echo "Вернуть только отчёты на Mac: bash ai/train/collect_artifacts.sh --pack --no-weights"
fi
