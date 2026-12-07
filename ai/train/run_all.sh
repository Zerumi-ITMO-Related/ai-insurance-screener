#!/usr/bin/env bash
# Один шаг для тренировочного бокса (RTX 5070 Ti, WSL2): R0 → данные → R1 → R2 → R3 → R5.
#
# Запуск внутри WSL из клона репозитория:
#   bash ai/train/run_all.sh
#
# Windows-подготовку (драйвер, Ubuntu-24.04, .wslconfig, клон) делает run_all.ps1 —
# он вызывает этот файл, и с ним весь алгоритм действительно в одно действие.
#
# Флаги:
#   --stages r0,data,r1,r2,r3,r5   какие этапы выполнить (по умолчанию все)
#   --imgsz N                      переопределить imgsz для полных прогонов
#   --epochs N                     переопределить число эпох
#   --with-severity                добавить R4: нужен Roboflow-доступ и подтверждённая карта меток
#
# R4 по умолчанию не запускается: метки severity — категории сложности приложения 3
# Положения 755-П, а справочника методики ещё нет.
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

STAGES="r0,data,r1,r2,r3,r5"
WITH_SEVERITY=0
IMGSZ=""
EPOCHS=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --stages) STAGES="$2"; shift 2 ;;
    --imgsz) IMGSZ="$2"; shift 2 ;;
    --epochs) EPOCHS="$2"; shift 2 ;;
    --with-severity) WITH_SEVERITY=1; shift ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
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

stage_r0() {
  say "R0 — проверка окружения (без выхода 0 дальше не идём)"
  python "$TRAIN/verify_env.py"
}

stage_data() {
  say "Данные — CarDD (research-only, в git не кладётся)"
  python "$TRAIN/data/download.py" --dataset cardd
  python "$TRAIN/data/coco_to_yolo.py"
  say "Данные — carparts-seg (AGPL-3.0)"
  python "$TRAIN/data/download.py" --dataset parts
}

train_args=()
[[ -n "$IMGSZ" ]] && train_args+=(--imgsz "$IMGSZ")
[[ -n "$EPOCHS" ]] && train_args+=(--epochs "$EPOCHS")

stage_r1() {
  say "R1 — smoke: 1 эпоха @ imgsz=640, замер пика VRAM"
  python "$TRAIN/train_damage.py" --smoke
  echo "VRAM после smoke: $(gpu_mem)"
  python "$TRAIN/train_parts.py" --smoke
  python - "$RUNS" <<'PY'
import json
import sys
from pathlib import Path

runs = Path(sys.argv[1])
for name in ("damage", "parts"):
  summary = runs / f"{name}-smoke" / "train_summary.json"
  if not summary.exists():
    print(f"! {name}: нет {summary} — smoke не отработал, полный прогон не запускать")
    continue
  data = json.loads(summary.read_text(encoding="utf-8"))
  peak = float(data["peak_vram_gib"])
  print(f"{name}: пик VRAM {peak:.2f} GiB, сек/эпоха {data['epoch_seconds']}")
  if peak > 14:
    print(f"  → полный прогон только с пониженным imgsz: bash ai/train/run_all.sh --stages r2,r3,r5 --imgsz 768")
PY
}

stage_r2() {
  say "R2 — damage detector: CarDD, 6 классов"
  python "$TRAIN/train_damage.py" --name damage ${train_args[@]+"${train_args[@]}"}
}

stage_r3() {
  say "R3 — part detector: carparts-seg, 23 класса (сегментация)"
  python "$TRAIN/train_parts.py" --name parts ${train_args[@]+"${train_args[@]}"}
}

stage_r4() {
  say "R4 — severity: кропы по категориям сложности + мелкий CNN"
  python "$TRAIN/data/download.py" --dataset severity
  python "$TRAIN/data/crops_from_yolo.py"
  python "$TRAIN/train_severity.py" --smoke --confirm-provisional-map
  python "$TRAIN/train_severity.py" --confirm-provisional-map --name severity
}

stage_r5() {
  say "R5 — метрики по каждому классу, confusion matrix, ONNX, MODEL_CARD"
  for task in damage parts; do
    weights="$RUNS/$task/weights/best.pt"
    if [[ -f "$weights" ]]; then
      python "$TRAIN/eval.py" --task "$task" --weights "$weights"
      python "$TRAIN/export_onnx.py" --weights "$weights" --name "$task"
    else
      echo "! Нет $weights — для $task не было полного прогона, этап пропущен"
    fi
  done
  if [[ -f "ai/weights/severity.pt" ]]; then
    python "$TRAIN/eval.py" --task severity --weights ai/weights/severity.pt
  fi
  python "$TRAIN/manifest.py"
}

stages=(r0 data r1 r2 r3)
if [[ "$WITH_SEVERITY" == "1" ]]; then
  stages+=(r4)
fi
stages+=(r5)

for stage in "${stages[@]}"; do
  if wants "$stage"; then
    "stage_$stage"
  else
    say "$stage — пропущен (--stages)"
  fi
done

say "Готово — артефакты"
for artifact in "$RUNS"/env.json "$RUNS"/*-smoke/train_summary.json "$RUNS"/*/train_summary.json \
  "$RUNS"/*-metrics.json "$RUNS"/MODEL_CARD.md ai/exports/*.onnx ai/exports/*-onnx.json ai/weights/*.pt; do
  if [[ -e "$artifact" ]]; then
    printf '  %s\n' "$artifact"
  fi
done
echo
echo "Полный лог: $LOG"
echo "Ни датасеты, ни веса, ни прогоны в git не попадают — коммитить здесь нечего."
echo "Что вернуть в сессию: заполни ai/train/RESULT.md (нужны числа из env.json, train_summary.json и *-metrics.json)."
