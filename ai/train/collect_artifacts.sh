#!/usr/bin/env bash
# Инвентаризация результатов прогона на тренировочном боксе.
#
# Нужен, когда артефакты остались на боксе (weights/ и exports/ в git не коммитятся):
# скрипт показывает, что реально есть, и — с --pack — собирает их в один архив
# на диск Windows, чтобы забрать их на Mac без повторного обучения.
#
# Запуск внутри WSL:
#   bash ai/train/collect_artifacts.sh                  # только показать
#   bash ai/train/collect_artifacts.sh --pack           # показать + собрать архив
#   bash ai/train/collect_artifacts.sh --pack --no-weights
#     архив только с отчётами: для прогонов мерок (r5/r6), где весов и ONNX не
#     обучают — с моделями такой архив весит сотни МБ ради сотен КБ сводок.
set -uo pipefail

REPO="${REPO:-$HOME/ai-insurance-screener}"
PACK=0
MODELS=1
while [ $# -gt 0 ]; do
  case "$1" in
    --pack) PACK=1 ;;
    --no-weights) MODELS=0 ;;
    --repo) REPO="${2:?--repo требует путь}"; shift ;;
    *) echo "Неизвестный аргумент: $1 (ждёт --pack, --no-weights или --repo <путь>)"; exit 1 ;;
  esac
  shift
done

if [ ! -d "$REPO" ]; then
  echo "Каталога репозитория нет: $REPO (запусти из каталога клона или передай --repo <путь>)"
  exit 1
fi
cd "$REPO"

hash_of() { sha256sum "$1" 2>/dev/null | cut -c1-16; }

show_section() {
  local title="$1"
  shift
  echo "== $title"
  local found=0
  for path in "$@"; do
    if [ -e "$path" ]; then
      found=1
      printf '  %-52s %8s  %s\n' "$path" "$(du -h "$path" | cut -f1)" "$(hash_of "$path")"
    fi
  done
  [ "$found" -eq 0 ] && echo "  (ничего)"
  return 0
}

echo "Репозиторий: $REPO"
echo "Ветка/коммит: $(git rev-parse --abbrev-ref HEAD 2>/dev/null) $(git rev-parse --short HEAD 2>/dev/null)"
echo "Незакоммиченное: $(git status --porcelain 2>/dev/null | wc -l) файл(ов)"
echo

show_section "Модели для инференса (главное)" \
  ai/exports/damage-seg.onnx ai/exports/damage-seg-onnx.json \
  ai/exports/parts.onnx ai/exports/parts-onnx.json \
  ai/exports/severity.onnx ai/exports/severity-onnx.json \
  ai/weights/damage-seg.pt ai/weights/parts.pt ai/weights/severity.pt \
  ai/runs/damage-seg/weights/best.pt ai/runs/parts/weights/best.pt \
  ai/runs/severity/weights/best.pt

echo
show_section "Сводные отчёты (сравни с тем, что в git)" \
  ai/runs/env.json ai/runs/damage-metrics.json ai/runs/parts-metrics.json \
  ai/runs/damage-seg-metrics.json ai/runs/severity-metrics.json \
  ai/runs/damage-seg-pred-masks.json ai/runs/parts-pred-masks.json \
  ai/runs/MODEL_CARD.md ai/runs/damage-seg/results.csv ai/runs/parts/results.csv \
  ai/runs/damage-seg/train_summary.json ai/runs/parts/train_summary.json \
  ai/runs/damage-seg/args.yaml ai/runs/parts/args.yaml \
  ai/runs/logs

echo
show_section "Данные на диске" \
  ai/data/cardd/yolo ai/data/parts ai/data/severity ai/data/cardd/raw \
  "$HOME/datasets"

echo
echo "== Что обучено, но не выгружено"
for model in damage parts damage-seg severity; do
  best="ai/runs/$model/weights/best.pt"
  onnx="ai/exports/$model.onnx"
  if [ -f "$best" ] && [ ! -f "$onnx" ]; then
    echo "  $model: веса есть ($best), ONNX нет → нужен export_onnx.py"
  elif [ -f "$best" ] && [ -f "$onnx" ]; then
    echo "  $model: веса и ONNX есть"
  fi
done

echo
echo "== Все веса/ONNX, которые вообще есть (пути могли отличаться от ожидаемых)"
found_any=0
while IFS= read -r path; do
  found_any=1
  printf '  %-58s %8s  %s\n' "$path" "$(du -h "$path" | cut -f1)" "$(hash_of "$path")"
done < <(find "$REPO" "$HOME/datasets" -maxdepth 6 \
  \( -name '*.pt' -o -name '*.onnx' -o -name '*.torchscript' -o -name '*.engine' \) \
  -not -path '*/.venv/*' -not -path '*/site-packages/*' 2>/dev/null | sort)
[ "$found_any" -eq 0 ] && echo "  (ничего)"

if [ "$PACK" -eq 1 ]; then
  STAGE="$(mktemp -d)"
  ARCHIVE_NAME="ai-artifacts-$(date +%Y%m%d-%H%M).tar.gz"
  for path in \
    ai/exports/*.json \
    ai/runs/*.json ai/runs/*.md \
    ai/runs/*/results.csv ai/runs/*/train_summary.json ai/runs/*/args.yaml \
    ai/runs/logs/*.log ai/data/severity/report.json \
    ai/data/cardd-seg/report.json ai/data/cardd-yolo/report.json; do
    [ -e "$path" ] && mkdir -p "$STAGE/$(dirname "$path")" && cp -a "$path" "$STAGE/$path"
  done
  # Только модели: last.pt (промежуточный вес) и best.onnx рядом с best.pt (дубль
  # экспорта) в архив не идут — с ними архив удваивается ни за что.
  if [ "$MODELS" -eq 1 ]; then
    while IFS= read -r path; do
      mkdir -p "$STAGE/$(dirname "$path")" && cp -a "$path" "$STAGE/$path"
    done < <(find ai/exports ai/weights -maxdepth 1 \( -name '*.onnx' -o -name '*.pt' \) 2>/dev/null | sort)
    while IFS= read -r path; do
      [ -e "$STAGE/$path" ] && continue
      mkdir -p "$STAGE/$(dirname "$path")" && cp -a "$path" "$STAGE/$path"
      echo "  добавил веса из прогона, которых нет в ai/weights: $path"
    done < <(find ai/runs -maxdepth 3 -name 'best.pt' -not -name 'last.pt' 2>/dev/null | sort)
  else
    echo "  --no-weights: весов и ONNX в архиве нет — только сводные отчёты"
  fi
  if [ -z "$(ls -A "$STAGE" 2>/dev/null)" ]; then
    echo "Собирать нечего: ни весов, ни ONNX, ни отчётов не найдено."
    rm -rf "$STAGE"
    exit 1
  fi
  tar -czf "$HOME/$ARCHIVE_NAME" -C "$STAGE" ai
  rm -rf "$STAGE"
  if [ -d /mnt/c/Users/Public ]; then
    cp "$HOME/$ARCHIVE_NAME" /mnt/c/Users/Public/ \
      && echo "Копия для Windows: C:\\Users\\Public\\$ARCHIVE_NAME"
  fi
  echo
  echo "Архив: $HOME/$ARCHIVE_NAME ($(du -h "$HOME/$ARCHIVE_NAME" | cut -f1))"
  echo "Перенести на Mac: scp -P <порт> user@<host>:~/$ARCHIVE_NAME ~/Downloads/"
  echo "или из PowerShell: wsl -d Ubuntu-24.04 -- cp ~/$ARCHIVE_NAME /mnt/c/Users/Public/"
fi
