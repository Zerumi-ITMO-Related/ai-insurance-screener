"""Скачивание датасетов для тренировочного бокса.

Датасеты в git не попадают (CarDD — research-only, carparts-seg — AGPL-3.0),
поэтому в репозитории лежит только этот скрипт. Всё кладётся в `ai/data/`
внутри ext4 (WSL), а не в /mnt/c: 9p-доступ к диску C: в разы медленнее.

Запуск (из корня репозитория, внутри venv):
  python ai/train/data/download.py --dataset cardd
  python ai/train/data/download.py --dataset parts
  python ai/train/data/download.py --dataset severity   # Roboflow API (env-переменные)
  python ai/train/data/download.py --dataset severity --from ~/Downloads/export.zip
      # тот же датасет без API-ключа: zip экспорта YOLOv5, скачанный с Roboflow руками
"""

from __future__ import annotations

import argparse
import os
import shutil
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
    safe_extract(zip_path, CARPARTS_DIR)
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


def download_severity(from_path: str | None = None) -> None:
  """Severity-датасет (19-классовой Roboflow-вариант CarDD).

  Два пути: Roboflow API (нужны переменные окружения) или `--from <путь>` —
  zip/каталог, который человек скачал с сайта Roboflow руками (Export → YOLOv5).
  Ключа у нас нет, поэтому второй путь и есть рабочий.
  """
  if from_path:
    src = Path(from_path).expanduser()
    if not src.exists():
      die(f"Нет {src} — передай путь к zip или к уже распакованному экспорту")
    ensure_dir(SEVERITY_RAW_DIR)
    if src.is_file() and src.suffix == ".zip":
      print(f"Распаковываю {src} → {SEVERITY_RAW_DIR}")
      safe_extract(src, SEVERITY_RAW_DIR)
    elif src.is_dir():
      if src.resolve() != SEVERITY_RAW_DIR.resolve():
        # Каталог экспорта копируется, а не требует ручного переноса: на боксе путь
        # к скачанному zip/каталогу известен только человеку, и копирование дешевле
        # объяснения. Копия остаётся в ext4 (ai/data), а не в /mnt/c.
        print(f"Копирую {src} → {SEVERITY_RAW_DIR}")
        shutil.copytree(src, SEVERITY_RAW_DIR, dirs_exist_ok=True)
    else:
      die(f"{src} не zip и не каталог")

    root = SEVERITY_RAW_DIR
    if not (root / "data.yaml").exists():
      # Roboflow кладёт экспорт в подкаталог вида <project>-<N>/ — ищем его.
      subdirs = [p for p in root.iterdir() if (p / "data.yaml").exists()]
      if len(subdirs) == 1:
        root = subdirs[0]
      else:
        die(
          f"В {SEVERITY_RAW_DIR} нет data.yaml (нашло подкаталогов с data.yaml: {len(subdirs)}) — "
          "экспорт не похож на YOLOv5: скачай Export → YOLOv5 и повтори"
        )
    splits = [s for s in ("train", "valid", "val", "test") if (root / "images" / s).exists()]
    if not splits:
      die(f"В {root} нет images/<split> — структура экспорта не ожидаемая")
    print(f"Severity-экспорт на месте: {root}, сплиты: {', '.join(splits)}")
    print("Дальше: python ai/train/data/crops_from_yolo.py --src " + str(root))
    return

  missing = [key for key in ("ROBOFLOW_API_KEY", "ROBOFLOW_WORKSPACE", "ROBOFLOW_PROJECT") if not os.environ.get(key)]
  if missing:
    die(
      "Для severity-датасета не хватает: "
      + ", ".join(missing)
      + "\nВариант без ключа: скачай экспорт с Roboflow (Export → YOLOv5) и запусти"
      + " download.py --dataset severity --from <путь к zip>."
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
  # Тот же поиск подкаталога `<project>-<N>`, что и в ветке `--from`: подсказка
  # обязана давать путь, который crops_from_yolo.py действительно прочитает.
  root = SEVERITY_RAW_DIR
  if not (root / "data.yaml").exists():
    subdirs = [p for p in root.iterdir() if (p / "data.yaml").exists()]
    if len(subdirs) == 1:
      root = subdirs[0]
  print(f"Severity-экспорт на месте: {root}")
  print("Дальше: python ai/train/data/crops_from_yolo.py --src " + str(root))


def main() -> None:
  parser = argparse.ArgumentParser(description="Скачать датасеты в ai/data/")
  parser.add_argument("--dataset", choices=["cardd", "parts", "severity", "all"], default="all")
  parser.add_argument(
    "--from",
    dest="from_path",
    help="для severity: zip или каталог экспорта, скачанный с Roboflow руками (без API-ключа)",
  )
  args = parser.parse_args()

  if args.dataset in ("cardd", "all"):
    download_cardd()
  if args.dataset in ("parts", "all"):
    download_parts()
  if args.dataset == "severity":
    download_severity(args.from_path)


if __name__ == "__main__":
  main()
