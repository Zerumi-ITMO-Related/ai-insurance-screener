"""Общие пути, словари классов и утилиты пакета обучения.

Модуль намеренно зависит только от stdlib (плюс pyyaml для конфигов), чтобы
`verify_env.py` и скрипты данных можно было запускать до установки torch.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

TRAIN_DIR = Path(__file__).resolve().parent
AI_DIR = TRAIN_DIR.parent
DATA_DIR = AI_DIR / "data"
RUNS_DIR = AI_DIR / "runs"
WEIGHTS_DIR = AI_DIR / "weights"
EXPORTS_DIR = AI_DIR / "exports"
CONFIGS_DIR = TRAIN_DIR / "configs"

CARDD_RAW_DIR = DATA_DIR / "cardd"
CARDD_YOLO_DIR = DATA_DIR / "cardd-yolo"
CARDD_SEG_DIR = DATA_DIR / "cardd-seg"
CARPARTS_DIR = DATA_DIR / "carparts-seg"
SEVERITY_RAW_DIR = DATA_DIR / "severity-raw"
SEVERITY_DIR = DATA_DIR / "severity"

# Словарь CarDD (HF `harpreetsahota/CarDD`, metadata.json → info.categories).
# Порядок здесь = порядок классов в YOLO-разметке; менять только вместе с configs/damage.yaml.
DAMAGE_CLASSES = ["dent", "scratch", "crack", "glass shatter", "lamp broken", "tire flat"]

# Метки severity: категория сложности по приложению 3 Положения ЦБ РФ № 755-П.
SEVERITY_CLASSES = ["cat1", "cat2", "cat3"]

SPLIT_RATIOS = {"train": 0.70, "val": 0.20, "test": 0.10}


def ensure_dir(path: Path) -> Path:
  path.mkdir(parents=True, exist_ok=True)
  return path


def die(message: str, code: int = 1) -> None:
  """Остановка с явным списком проблемы: скрипт не должен «додумывать»."""
  print(message, file=sys.stderr)
  sys.exit(code)


def load_yaml(path: Path) -> dict:
  try:
    import yaml  # pyyaml
  except ImportError:
    die("Нужен pyyaml: pip install pyyaml")
  if not path.exists():
    die(f"Нет конфига {path}")
  with path.open("r", encoding="utf-8") as handle:
    return yaml.safe_load(handle) or {}


def dump_json(path: Path, payload: dict) -> None:
  ensure_dir(path.parent)
  with path.open("w", encoding="utf-8") as handle:
    json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
  print(f"Записано: {path}")


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
  digest = hashlib.sha256()
  with path.open("rb") as handle:
    while True:
      block = handle.read(chunk)
      if not block:
        break
      digest.update(block)
  return digest.hexdigest()


def sha256_tree(root: Path, exts: set[str] | None = None) -> str:
  """Стабильный хеш дерева по (относительный путь, хеш файла) в сортировке по пути."""
  digest = hashlib.sha256()
  files = sorted(p for p in root.rglob("*") if p.is_file())
  if exts is not None:
    files = [p for p in files if p.suffix.lower() in exts]
  for path in files:
    digest.update(str(path.relative_to(root)).encode("utf-8"))
    digest.update(bytes.fromhex(sha256_file(path)))
  return digest.hexdigest()


def split_bucket(stem: str) -> float:
  """Детерминированный сплит по хешу имени файла: одинаковый результат на любой машине."""
  hexdigest = hashlib.sha256(stem.encode("utf-8")).hexdigest()
  return int(hexdigest[:8], 16) / 0xFFFFFFFF


def split_of(stem: str, ratios: dict[str, float] | None = None) -> str:
  ratios = ratios or SPLIT_RATIOS
  total = sum(ratios.values())
  if total <= 0:
    die("Сумма долей сплита должна быть > 0")
  value = split_bucket(stem) * total
  acc = 0.0
  for name, share in ratios.items():
    acc += share
    if value < acc:
      return name
  return list(ratios)[-1]


def link_or_copy(src: Path, dst: Path) -> str:
  """Жёсткая ссылка (не жрёт место), копирование как запасной вариант."""
  ensure_dir(dst.parent)
  if dst.exists():
    return "exists"
  try:
    os.link(src, dst)
    return "hardlink"
  except OSError:
    shutil.copy2(src, dst)
    return "copy"


def free_gb(path: Path) -> float:
  usage = shutil.disk_usage(path if path.exists() else path.parent)
  return usage.free / 1024**3


def total_ram_gb() -> float:
  try:
    pages = os.sysconf("SC_PHYS_PAGES")
    page_size = os.sysconf("SC_PAGE_SIZE")
    return pages * page_size / 1024**3
  except (ValueError, OSError):
    return 0.0


def cpu_count() -> int:
  return os.cpu_count() or 1
