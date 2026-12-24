"""Инвентаризация данных на тренировочном боксе — только чтение.

Датасеты в git не попадают (CarDD — research-only, carparts-seg — AGPL-3.0),
поэтому после перерыва состояние бокса неизвестно: «возможно, данные скачаны».
Скрипт меряет фактическое состояние — что лежит, сколько изображений, какие
классы, есть ли полигоны вместо боксов, покрыты ли классы severity-картой —
и пишет сводку в `ai/runs/box-data-inventory.json`, чтобы она вернулась в
репозиторий файлом, а не пересказом.

Ничего не скачивает, не удаляет и не перезаписывает: обход каталогов и чтение
`dataset.yaml` / `data.yaml`. `nvidia-smi` только опрашивает состояние.

Запуск внутри WSL (из корня клона):
  python ai/train/inventory_data.py
  python ai/train/inventory_data.py --json          # только JSON в stdout
  python ai/train/inventory_data.py --extra ~/datasets --extra ~/Downloads
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "data"))

from common import (  # noqa: E402
  CARDD_RAW_DIR,
  CARDD_SEG_DIR,
  CARDD_YOLO_DIR,
  CARPARTS_DIR,
  CONFIGS_DIR,
  DATA_DIR,
  EXPORTS_DIR,
  RUNS_DIR,
  SEVERITY_DIR,
  SEVERITY_RAW_DIR,
  WEIGHTS_DIR,
  die,
  dump_json,
  free_gb,
  load_yaml,
  total_ram_gb,
)
from crops_from_yolo import category_of  # noqa: E402

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
LABEL_EXTS = {".txt"}
LABEL_SAMPLE_CAP = 500
INVENTORY_PATH = RUNS_DIR / "box-data-inventory.json"
SEVERITY_MAP_PATH = CONFIGS_DIR / "severity.yaml"


def count_files(root: Path, exts: set[str]) -> int:
  if not root.exists():
    return 0
  return sum(1 for path in root.rglob("*") if path.is_file() and path.suffix.lower() in exts)


def size_mb(root: Path) -> float:
  if not root.exists():
    return 0.0
  total = 0
  for path in root.rglob("*"):
    if path.is_file():
      try:
        total += path.stat().st_size
      except OSError:
        continue
  return round(total / 1024**2, 1)


def names_of(payload: dict) -> list[str]:
  """Имена классов из `names` — YOLO даёт список или словарь {индекс: имя}."""
  names = payload.get("names")
  if isinstance(names, dict):
    return [str(names[key]) for key in sorted(names)]
  if isinstance(names, list):
    return [str(name) for name in names]
  return []


def polygon_stats(labels_dir: Path) -> dict:
  """Доля строк с полигоном (>4 чисел после класса) против бокса (4 числа).

  Нужно для damage-детектора: калькулятору важна площадь, поэтому разметка с
  одними боксами — это «данных для сегментации нет», даже если изображения есть.
  """
  scanned = 0
  polygon_lines = 0
  box_lines = 0
  if not labels_dir.exists():
    return {"scanned": 0, "polygon_lines": 0, "box_lines": 0, "truncated": False}
  for path in sorted(labels_dir.rglob("*.txt")):
    if scanned >= LABEL_SAMPLE_CAP:
      return {"scanned": scanned, "polygon_lines": polygon_lines, "box_lines": box_lines, "truncated": True}
    scanned += 1
    try:
      lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
      continue
    for line in lines:
      numbers = line.split()[1:]
      if len(numbers) >= 6:
        polygon_lines += 1
      elif len(numbers) == 4:
        box_lines += 1
  return {"scanned": scanned, "polygon_lines": polygon_lines, "box_lines": box_lines, "truncated": False}


def yolo_report(root: Path, label: str) -> dict:
  """Отчёт по YOLO-датасету: имена классов, сплиты, изображения, разметка."""
  if not root.exists():
    return {"path": str(root), "label": label, "exists": False}
  yaml_path = next((root / name for name in ("dataset.yaml", "data.yaml") if (root / name).exists()), None)
  names: list[str] = []
  if yaml_path is not None:
    names = names_of(load_yaml(yaml_path))
  splits: dict[str, dict] = {}
  images_dir = root / "images"
  labels_dir = root / "labels"
  candidates = [split for split in ("train", "val", "valid", "test") if (images_dir / split).exists()]
  for split in candidates:
    split_images = images_dir / split if images_dir.exists() else root / split
    splits[split] = {
      "images": count_files(split_images, IMAGE_EXTS),
      "labels": count_files(labels_dir / split, LABEL_EXTS) if labels_dir.exists() else 0,
    }
    if split in ("train", "val"):
      splits[split].update(polygon_stats(labels_dir / split if labels_dir.exists() else split_images))
  conversion = root / "report.json"
  summary = None
  if conversion.exists() and conversion.stat().st_size < 64 * 1024:
    try:
      summary = json.loads(conversion.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
      summary = None
  return {
    "path": str(root),
    "label": label,
    "exists": True,
    "yaml": str(yaml_path) if yaml_path else None,
    "classes": names,
    "class_count": len(names),
    "images_total": count_files(root, IMAGE_EXTS),
    "labels_total": count_files(root, LABEL_EXTS),
    "size_mb": size_mb(root),
    "structure": "YOLO" if images_dir.exists() else "нет images/ (данных на этом хосте нет)",
    "splits": splits,
    # `report.json` — сводка конвертации, которую бокс возвращает в git. Она
    # остаётся, когда сами изображения и метки на хосте не лежат, и это evidence
    # того, что датасет на боксе был: числа берутся как есть, не пересказом.
    "conversion_report": str(conversion) if summary is not None else None,
    "conversion_summary": summary,
  }


def cardd_raw_report(root: Path) -> dict:
  """Скачанный с HF CarDD (fiftyone): изображения и `samples.json`/`metadata.json`."""
  if not root.exists():
    return {"path": str(root), "exists": False}
  marker = root / "samples.json"
  metadata = root / "metadata.json"
  return {
    "path": str(root),
    "exists": True,
    "images": count_files(root, IMAGE_EXTS),
    "samples_json": marker.exists(),
    "metadata_json": metadata.exists(),
    "size_mb": size_mb(root),
  }


def severity_map_report(raw_names: list[str]) -> dict:
  """Покрытие классов severity-картой из configs/severity.yaml.

  `train_severity.py` и `crops_from_yolo.py` останавливаются на классе, которого
  нет ни в exact_map/prefix_map, ни в no_severity_label, поэтому «unmapped» здесь
  = прогон не запустится, и это надо увидеть до него. Класс из
  no_severity_label — не ошибка: он без метки тяжести и в выборку R4 не идёт.
  """
  if not SEVERITY_MAP_PATH.exists():
    die(f"Нет карты {SEVERITY_MAP_PATH}")
  payload = load_yaml(SEVERITY_MAP_PATH)
  exact = {str(key).lower(): str(value) for key, value in (payload.get("exact_map") or {}).items()}
  prefixes = {str(key).lower(): str(value) for key, value in (payload.get("prefix_map") or {}).items()}
  unlabeled_names = {str(name).strip().lower() for name in (payload.get("no_severity_label") or [])}
  mapped: dict[str, str] = {}
  unlabeled: list[str] = []
  unmapped: list[str] = []
  for name in raw_names:
    category = category_of(name, exact, prefixes)
    if category is not None:
      mapped[name] = category
    elif name.strip().lower() in unlabeled_names:
      unlabeled.append(name)
    else:
      unmapped.append(name)
  return {
    "classes": len(raw_names),
    "mapped": len(mapped),
    "no_severity_label": unlabeled,
    "unmapped": unmapped,
    "categories_covered": sorted(set(mapped.values())),
  }


def severity_crops_report(root: Path) -> dict:
  """Кропы для R4: `ai/data/severity/{train,val,test}/cat{1,2,3}`."""
  if not root.exists():
    return {"path": str(root), "exists": False}
  splits: dict[str, dict[str, int]] = {}
  for split_dir in sorted(p for p in root.iterdir() if p.is_dir()):
    counts = {cls: count_files(split_dir / cls, IMAGE_EXTS) for cls in ("cat1", "cat2", "cat3") if (split_dir / cls).exists()}
    other = sorted(p.name for p in split_dir.iterdir() if p.is_dir() and p.name not in counts)
    splits[split_dir.name] = {"categories": counts, "unknown_dirs": other}
  return {
    "path": str(root),
    "exists": True,
    "splits": splits,
    "images_total": count_files(root, IMAGE_EXTS),
    "size_mb": size_mb(root),
  }


def hf_cache_report() -> dict:
  """HF-кеш: датасеты лежат там, даже когда `ai/data/` пуст (скачали, но не сконвертировали)."""
  home = Path.home()
  cache = Path(os.environ.get("HF_HOME", home / ".cache" / "huggingface"))
  hubs = [cache / "hub", cache / "datasets"]
  found = []
  for hub in hubs:
    if not hub.exists():
      continue
    for entry in sorted(hub.iterdir()):
      if entry.is_dir():
        found.append({"path": str(entry), "size_mb": size_mb(entry)})
  cardd = [entry for entry in found if "cardd" in entry["path"].lower()]
  return {"cache_dir": str(cache), "exists": cache.exists(), "entries": found, "cardd": cardd}


def gpu_report() -> dict:
  """Состояние GPU через `nvidia-smi` — опрос, без изменения состояния."""
  binary = shutil.which("nvidia-smi")
  if binary is None:
    return {"nvidia_smi": None, "note": "nvidia-smi не найден: это не Linux/WSL с драйвером CUDA?"}
  try:
    out = subprocess.run(
      [binary, "--query-gpu=name,driver_version,memory.total,memory.used", "--format=csv,noheader"],
      capture_output=True,
      text=True,
      timeout=20,
      check=True,
    ).stdout.strip()
  except (subprocess.SubprocessError, OSError) as error:
    return {"nvidia_smi": binary, "error": str(error)}
  return {"nvidia_smi": binary, "gpu": out.splitlines()}


def stray_archives(roots: list[Path]) -> list[dict]:
  """Архивы датасетов, которые могли лечь не в `ai/data/` (zip Roboflow, CarDD)."""
  hits = []
  markers = ("cardd", "carpart", "roboflow", "severity", "export")
  for root in roots:
    if not root.exists():
      continue
    for path in sorted(root.glob("*.zip")):
      name = path.name.lower()
      if any(marker in name for marker in markers):
        hits.append({"path": str(path), "size_mb": round(path.stat().st_size / 1024**2, 1)})
  return hits


def methodology_present() -> dict:
  """Есть ли справочник методики в этом клоне: метки severity — категории приложения 3.

  R4 осмыслен только когда справочник перенесён в seed (`V4` — нормо-часы и
  категории, `V9` — человеческая сверка); здесь скрипт меряет наличие файлов,
  а не утверждает по памяти.
  """
  migration_dir = EXPORTS_DIR.parent.parent / "backend" / "src" / "main" / "resources" / "db" / "migration"
  wanted = ("V4__methodology_norm_hours.sql", "V9__methodology_human_verification.sql")
  return {
    "migration_dir": str(migration_dir),
    "exists": migration_dir.exists(),
    "found": [name for name in wanted if (migration_dir / name).exists()],
  }


def conversion_evidence(data: dict, label: str) -> str | None:
  """Сводка конвертации из `report.json`: доказательство, что датасет на боксе был."""
  summary = data.get("conversion_summary")
  if not summary:
    return None
  written = summary.get("images_written") or {}
  images = sum(int(value) for value in written.values()) if isinstance(written, dict) else 0
  parts = [f"{label}: сводка конвертации на месте", f"{images} изображений"]
  if summary.get("mask_polygons"):
    parts.append(f"{summary['mask_polygons']} полигонов (медиана {summary.get('median_polygon_points')} точек)")
  if summary.get("mode"):
    parts.append(f"режим «{summary['mode']}»")
  if summary.get("source"):
    parts.append(f"источник «{summary['source']}»")
  return ", ".join(parts)


def verdicts(report: dict) -> tuple[list[str], list[str], list[str]]:
  """Что доступно по факту, чего не хватает и что подтверждено косвенно — списки, а не догадки."""
  done: list[str] = []
  missing: list[str] = []
  evidence: list[str] = []
  datasets = report["datasets"]

  cardd_seg = datasets["cardd_seg"]
  cardd_yolo = datasets["cardd_yolo"]
  for data, label in ((cardd_seg, "CarDD-seg"), (cardd_yolo, "CarDD-yolo")):
    found = conversion_evidence(data, label)
    if found:
      evidence.append(found)
  if cardd_seg.get("exists") and cardd_seg.get("labels_total", 0) > 0:
    polygon = cardd_seg.get("splits", {}).get("train", {}).get("polygon_lines", 0)
    if polygon:
      done.append("damage-сегментация: полигоны в разметке есть — R2 (--seg) запускается")
    else:
      missing.append("damage-сегментация: в разметке только боксы, полигонов нет → площадь не измерить, нужен переконверт COCO→YOLO-seg")
  elif cardd_yolo.get("exists") and cardd_yolo.get("labels_total", 0) > 0:
    done.append("damage-детектор в боксах: кардд-yolo есть (метки на чужом домене)")
    missing.append("damage-сегментация: нет ai/data/cardd-seg — нужен coco_to_yolo.py --seg")
  else:
    missing.append(
      "CarDD: на этом хосте ни изображений, ни меток → на боксе download.py --dataset cardd + coco_to_yolo.py --seg"
      + ("; сводка конвертации есть, значит датасет там уже скачан" if evidence else "")
    )

  parts = datasets["carparts_seg"]
  if parts.get("exists") and parts.get("class_count", 0) > 0:
    done.append(f"part-детектор: carparts-seg на месте ({parts['class_count']} классов, {parts['images_total']} изображений)")
  else:
    missing.append("carparts-seg: нет ai/data/carparts-seg → download.py --dataset parts")

  severity_raw = datasets["severity_raw"]
  crops = datasets["severity_crops"]
  if crops.get("exists") and crops.get("images_total", 0) > 0:
    done.append(f"severity: кропы есть ({crops['images_total']} изображений) — R4 запускается")
  else:
    if severity_raw.get("exists"):
      missing.append("severity: экспорт Roboflow лежит, кропов нет → crops_from_yolo.py --src <путь>")
    else:
      missing.append(
        "severity: нет ai/data/severity-raw → graded-экспорт Roboflow 19 классов "
        "(universe.roboflow.com/car-damage-detection-cardd/car-damage-severity-detection-cardd, "
        "Export dataset → YOLO darknet; скачивание в download.py не встроено: "
        "download.py --dataset severity --from <zip>) + crops_from_yolo.py"
      )
  if report["severity_map"].get("unmapped"):
    missing.append(
      "severity: классы вне карты и вне no_severity_label в configs/severity.yaml — "
      + ", ".join(report["severity_map"]["unmapped"])
      + " — прогон остановится на них, карту правит человек"
    )
  if not report["methodology"]["found"]:
    missing.append("справочник методики не в этом клоне (нет V4/V9) — метки severity не из чего брать")
  else:
    done.append("справочник методики в клоне (V4 + V9) — метки severity = категории сложности приложения 3")

  if report["models"]["exports"]:
    done.append("ONNX-экспорты на месте: " + ", ".join(report["models"]["exports"]))
  else:
    missing.append("ai/exports пуст: ни одного ONNX для инференса на Mac")

  for entry in report["hf_cache"].get("cardd") or []:
    evidence.append(f"CarDD в HF-кеше: {entry['path']} ({entry['size_mb']} МБ)")
  for entry in report["stray_archives"]:
    evidence.append(f"архив вне ai/data/: {entry['path']} ({entry['size_mb']} МБ)")
  return done, missing, evidence


def main() -> None:
  parser = argparse.ArgumentParser(description="Инвентаризация данных на боксе (только чтение)")
  parser.add_argument("--json", action="store_true", help="только JSON в stdout, без сводки и без записи файла")
  parser.add_argument("--extra", action="append", default=[], help="дополнительный каталог для поиска (повторяется)")
  args = parser.parse_args()

  severity_raw_names: list[str] = []
  severity_raw = SEVERITY_RAW_DIR
  if severity_raw.exists():
    yaml_path = next((p for p in (severity_raw / "data.yaml", severity_raw / "dataset.yaml") if p.exists()), None)
    if yaml_path is None:
      nested = [p for p in severity_raw.iterdir() if p.is_dir() and (p / "data.yaml").exists()]
      if len(nested) == 1:
        yaml_path = nested[0] / "data.yaml"
    if yaml_path is not None:
      severity_raw_names = names_of(load_yaml(yaml_path))

  extra_roots = [Path(value).expanduser() for value in args.extra] or [Path.home(), Path.home() / "datasets"]
  models = {
    "exports": sorted(path.name for path in EXPORTS_DIR.glob("*.onnx")) if EXPORTS_DIR.exists() else [],
    "weights": sorted(path.name for path in WEIGHTS_DIR.glob("*.pt")) if WEIGHTS_DIR.exists() else [],
  }

  report = {
    "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    "host": {
      "hostname": platform.node(),
      "system": platform.system(),
      "python": platform.python_version(),
      "ram_gb": round(total_ram_gb(), 1),
      "cwd": str(Path.cwd()),
      "home": str(Path.home()),
      "free_gb_at_data": round(free_gb(DATA_DIR if DATA_DIR.exists() else DATA_DIR.parent), 1),
    },
    "datasets": {
      "cardd_raw": cardd_raw_report(CARDD_RAW_DIR),
      "cardd_yolo": yolo_report(CARDD_YOLO_DIR, "CarDD → YOLO (боксы)"),
      "cardd_seg": yolo_report(CARDD_SEG_DIR, "CarDD → YOLO-seg (полигоны)"),
      "carparts_seg": yolo_report(CARPARTS_DIR, "carparts-seg"),
      "severity_raw": yolo_report(SEVERITY_RAW_DIR, "Roboflow-экспорт severity"),
      "severity_crops": severity_crops_report(SEVERITY_DIR),
    },
    "severity_map": severity_map_report(severity_raw_names),
    "methodology": methodology_present(),
    "hf_cache": hf_cache_report(),
    "gpu": gpu_report(),
    "stray_archives": stray_archives(extra_roots),
    "models": models,
  }
  report["done"], report["missing"], report["evidence"] = verdicts(report)

  if args.json:
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return

  dump_json(INVENTORY_PATH, report)
  host = report["host"]
  print(f"\nХост: {host['hostname']} · RAM {host['ram_gb']} ГБ · свободно у данных {host['free_gb_at_data']} ГБ")
  for name, gpu in enumerate(report["gpu"].get("gpu") or []):
    print(f"GPU[{name}]: {gpu}")
  print("\nДатасеты:")
  for key, data in report["datasets"].items():
    if not data.get("exists"):
      print(f"  {key}: нет ({data['path']})")
      continue
    splits = data.get("splits") or {}
    summary = ", ".join(f"{split}: {entry.get('images', 0)} изобр." for split, entry in splits.items())
    print(f"  {key}: {data['path']} · {data.get('images_total', 0)} изобр. · {data.get('size_mb', 0)} МБ")
    if summary:
      print(f"      {summary}")
    elif data.get("structure"):
      print(f"      {data['structure']}")
    if data.get("classes"):
      print(f"      классы ({data['class_count']}): {', '.join(data['classes'][:24])}")
  if report["hf_cache"]["cardd"]:
    print("\nCarDD в HF-кеше:")
    for entry in report["hf_cache"]["cardd"]:
      print(f"  {entry['path']} · {entry['size_mb']} МБ")
  if report["stray_archives"]:
    print("\nАрхивы вне ai/data/:")
    for entry in report["stray_archives"]:
      print(f"  {entry['path']} · {entry['size_mb']} МБ")
  if report["evidence"]:
    print("Подтверждено косвенно:")
    for line in report["evidence"]:
      print(f"  ~ {line}")
  print("\nЕсть:")
  for line in report["done"]:
    print(f"  + {line}")
  print("Не хватает:")
  for line in report["missing"]:
    print(f"  - {line}")
  print("\nСкрипт ничего не скачал и не изменил; сводка — файл, его и присылайте обратно.")


if __name__ == "__main__":
  main()
