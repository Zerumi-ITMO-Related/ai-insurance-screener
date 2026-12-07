"""Скачивание датасетов для тренировочного бокса.

Датасеты в git не попадают (CarDD — research-only, carparts-seg — AGPL-3.0),
поэтому в репозитории лежит только этот скрипт. Всё кладётся в `ai/data/`
внутри ext4 (WSL), а не в /mnt/c: 9p-доступ к диску C: в разы медленнее.

Запуск (из корня репозитория, внутри venv):
  python ai/train/data/download.py --dataset cardd
  python ai/train/data/download.py --dataset parts
  python ai/train/data/download.py --dataset severity   # нужны env-переменные Roboflow
"""

from __future__ import annotations

import argparse
import os
import sys
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import (  # noqa: E402
  CARDD_RAW_DIR,
  CARPARTS_DIR,
  SEVERITY_RAW_DIR,
  TRAIN_DIR,
  die,
  ensure_dir,
  free_gb,
  load_yaml,
)

CARDD_REPO = "harpreetsahota/CarDD"
CARDD_PATTERNS = [
  "data/*",
  "samples.json",
  "metadata.json",
  "fiftyone.yml",
  "README.md",
  "CarDD_license.pdf",
]
CARPARTS_ZIP = "https://github.com/ultralytics/assets/releases/download/v0.0.0/carparts-seg.zip"


def safe_extract(zip_path: Path, target: Path) -> None:
  """Распаковка с проверкой на zip-slip (пусть снаружи target)."""
  with zipfile.ZipFile(zip_path) as archive:
    for member in archive.namelist():
      dest = (target / member).resolve()
      if not str(dest).startswith(str(target.resolve())):
        die(f"Небезопасный путь в архиве: {member}")
    archive.extractall(target)


def download_cardd() -> None:
  try:
    from huggingface_hub import snapshot_download
  except ImportError:
    die("Нужен huggingface_hub: pip install huggingface_hub")

  ensure_dir(CARDD_RAW_DIR)
  if free_gb(CARDD_RAW_DIR) < 15:
    die(f"Свободно меньше 15 ГБ ({free_gb(CARDD_RAW_DIR):.1f} ГБ): датасет не поместится")

  print(f"Скачиваю {CARDD_REPO} → {CARDD_RAW_DIR}")
  snapshot_download(
    repo_id=CARDD_REPO,
    repo_type="dataset",
    local_dir=str(CARDD_RAW_DIR),
    allow_patterns=CARDD_PATTERNS,
  )
  images = list((CARDD_RAW_DIR / "data").glob("*.jpg"))
  if not images:
    die(f"В {CARDD_RAW_DIR / 'data'} нет .jpg — структура датасета изменилась")
  if not (CARDD_RAW_DIR / "samples.json").exists():
    die("Нет samples.json — метки не найдены, конвертер нечего читать")
  print(f"Изображений: {len(images)}")
  print("Дальше: python ai/train/data/coco_to_yolo.py")


def download_parts() -> None:
  ensure_dir(CARPARTS_DIR.parent)
  zip_path = CARPARTS_DIR.parent / "carparts-seg.zip"
  if not (CARPARTS_DIR / "images" / "train").exists():
    print(f"Скачиваю {CARPARTS_ZIP}")
    with urllib.request.urlopen(CARPARTS_ZIP) as response, zip_path.open("wb") as handle:
      handle.write(response.read())
    safe_extract(zip_path, CARPARTS_DIR.parent)
    zip_path.unlink(missing_ok=True)

  # Структура архива: carparts-seg/images/{train,val,test} + carparts-seg/labels/...
  for split in ("train", "val"):
    if not (CARPARTS_DIR / "images" / split).exists():
      die(f"Нет {CARPARTS_DIR / 'images' / split} — структура архива не ожидаемая")

  names = load_yaml(TRAIN_DIR / "configs" / "parts.yaml")["names"]
  dataset_yaml = CARPARTS_DIR / "dataset.yaml"
  lines = [f"path: {CARPARTS_DIR}", "train: images/train", "val: images/val", "test: images/test", "names:"]
  lines += [f"  {i}: {name}" for i, name in names.items()]
  dataset_yaml.write_text("\n".join(lines) + "\n", encoding="utf-8")
  print(f"Записан {dataset_yaml} ({len(names)} классов)")
  print("Дальше: python ai/train/train_parts.py --smoke")


def download_severity() -> None:
  """Severity-датасет (19-классовой Roboflow-вариант CarDD) требует доступ к проекту."""
  missing = [key for key in ("ROBOFLOW_API_KEY", "ROBOFLOW_WORKSPACE", "ROBOFLOW_PROJECT") if not os.environ.get(key)]
  if missing:
    die(
      "Для severity-датасета не хватает: "
      + ", ".join(missing)
      + "\nЗадай переменные окружения (workspace/project из Roboflow) и повтори."
      + "\nЕсли проекта нет — R4 не запускается: метки severity это категории сложности"
      + " приложения 3, их надо взять из справочника методики, а не из догадок."
    )
  try:
    from roboflow import Roboflow
  except ImportError:
    die("Нужен roboflow: pip install roboflow")

  ensure_dir(SEVERITY_RAW_DIR)
  client = Roboflow(api_key=os.environ["ROBOFLOW_API_KEY"])
  project = client.workspace(os.environ["ROBOFLOW_WORKSPACE"]).project(os.environ["ROBOFLOW_PROJECT"])
  version = project.version(project.versions[-1].id)
  print(f"Экспортирую {os.environ['ROBOFLOW_WORKSPACE']}/{os.environ['ROBOFLOW_PROJECT']} v{version.version} как YOLO")
  version.download("yolov5", model_format="yolov5", location=str(SEVERITY_RAW_DIR))
  print(f"Дальше: python ai/train/data/crops_from_yolo.py")


def main() -> None:
  parser = argparse.ArgumentParser(description="Скачать датасеты в ai/data/")
  parser.add_argument("--dataset", choices=["cardd", "parts", "severity", "all"], default="all")
  args = parser.parse_args()

  if args.dataset in ("cardd", "all"):
    download_cardd()
  if args.dataset in ("parts", "all"):
    download_parts()
  if args.dataset == "severity":
    download_severity()


if __name__ == "__main__":
  main()
