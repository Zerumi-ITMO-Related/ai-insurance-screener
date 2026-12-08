"""Общий бегун Ultralytics для damage и parts — оба с сегментацией.

Правило из AGENTS.md: любой прогон начинается со smoke в 1 эпоху с замером пика
VRAM и сек/эпоха. Если пик выше запаса GPU — снижать imgsz/batch, а не «терпеть»
swap. Это же правило реализовано здесь: `--smoke` ставит 1 эпоху и imgsz=640 и
печатает экстраполяцию на полный прогон.

Не вызывать напрямую: train_damage.py и train_parts.py задают пресет.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import CARDD_SEG_DIR, CARPARTS_DIR, RUNS_DIR, die, dump_json, load_yaml  # noqa: E402

PRESETS = {
  "damage": {
    "config": "configs/damage.yaml",
    "generated": CARDD_SEG_DIR / "dataset.yaml",
    "model": "yolo11m-seg.pt",
    # Маска, а не бокс: калькулятору нужна площадь повреждения в м², а бокс
    # царапины площади не даёт. Датасет собирается с --seg.
    "segmentation": True,
    # Отдельное имя каталога: прежний боксовый прогон лежал в ai/runs/damage/,
    # и Ultralytics выдал бы «damage2» вместо понятного результата.
    "default_name": "damage-seg",
    "prepare": "python ai/train/data/download.py --dataset cardd\n  python ai/train/data/coco_to_yolo.py --seg",
    "smoke_imgsz": 640,
    "imgsz": 1024,
    "epochs": 100,
    "batch": 8,
  },
  "parts": {
    "config": "configs/parts.yaml",
    "generated": CARPARTS_DIR / "dataset.yaml",
    "model": "yolo11m-seg.pt",
    "segmentation": True,
    "default_name": "parts",
    "prepare": "python ai/train/data/download.py --dataset parts",
    "smoke_imgsz": 640,
    "imgsz": 1024,
    "epochs": 100,
    "batch": 8,
  },
}


def labels_are_segmentation(data_yaml: Path) -> bool | None:
  """Форма разметки датасета: у полигона в строке >5 токенов, у бокса ровно 5.
  None — разметки не найдено, тогда разберётся Ultralytics."""
  root = data_yaml.parent
  try:
    configured = load_yaml(data_yaml).get("path")
    if configured:
      root = Path(configured)
  except SystemExit:  # pyyaml не установлен — ориентируемся на соседний каталог
    pass
  labels = root / "labels"
  if not labels.exists():
    return None
  for txt in sorted(labels.rglob("*.txt"))[:1]:
    lines = txt.read_text(encoding="utf-8").strip().splitlines()
    if not lines:
      return None
    return len(lines[0].split()) > 5
  return None


def require_segmentation(preset: dict, data_yaml: Path) -> None:
  if preset["segmentation"] and labels_are_segmentation(data_yaml) is False:
    die(
      f"{data_yaml} размечен боксами (5 токенов в строке), а пресет `{preset['config']}` требует "
      f"полигоны: маска из бокса площадь не даёт, и нормо-часов не будет. Пересобери датасет:\n  {preset['prepare']}"
    )


def resolve_data(preset: dict, explicit: str | None) -> Path:
  if explicit:
    path = Path(explicit)
    if not path.exists():
      die(f"Нет {path}")
    require_segmentation(preset, path)
    return path
  if preset["generated"].exists():
    require_segmentation(preset, preset["generated"])
    return preset["generated"]
  die(f"Нет {preset['generated']}. Собери датасет:\n  {preset['prepare']}")
  return Path()


def peak_gib() -> float:
  try:
    import torch

    if torch.cuda.is_available():
      return torch.cuda.max_memory_allocated() / 1024**3
  except Exception:  # noqa: BLE001
    pass
  return 0.0


def epoch_seconds(save_dir: Path) -> float | None:
  """Среднее время эпохи из results.csv Ultralytics (колонка time)."""
  csv = save_dir / "results.csv"
  if not csv.exists():
    return None
  lines = csv.read_text(encoding="utf-8").strip().splitlines()
  if len(lines) < 2:
    return None
  header = [h.strip() for h in lines[0].split(",")]
  try:
    index = header.index("time")
  except ValueError:
    return None
  values: list[float] = []
  for line in lines[1:]:
    cells = line.split(",")
    if len(cells) > index:
      try:
        values.append(float(cells[index].strip()))
      except ValueError:
        continue
  if not values:
    return None
  # Ultralytics пишет накопленное время — берём прирост последнего epoch.
  return values[-1] / len(values)


def run(preset_name: str, argv: list[str]) -> int:
  import argparse

  preset = PRESETS[preset_name]
  parser = argparse.ArgumentParser(description=f"Обучение {preset_name} (Ultralytics YOLO)")
  parser.add_argument("--data", help="yaml датасета; по умолчанию сгенерированный после скачивания")
  parser.add_argument("--model", default=preset["model"], help="вес Ultralytics, например yolo11m.pt")
  parser.add_argument("--epochs", type=int, default=preset["epochs"])
  parser.add_argument("--imgsz", type=int, default=preset["imgsz"])
  parser.add_argument("--batch", type=int, default=preset["batch"])
  parser.add_argument("--device", default="0")
  parser.add_argument("--workers", type=int, default=6, help="4–6: больше не значит быстрее на 32 GiB RAM")
  parser.add_argument("--seed", type=int, default=20261207)
  parser.add_argument("--patience", type=int, default=30, help="ранний стоп по плато")
  parser.add_argument("--name", default=preset.get("default_name", preset_name))
  parser.add_argument("--resume", action="store_true", help="продолжить последний прогон того же имени")
  parser.add_argument(
    "--smoke",
    action="store_true",
    help="1 эпоха @ imgsz=640: замер пика VRAM и сек/эпоха перед полным прогоном",
  )
  parser.add_argument(
    "--freeze",
    type=int,
    default=0,
    help="заморозить первые N слоёв backbone — полезно, когда данных мало",
  )
  args = parser.parse_args(argv)

  data = resolve_data(preset, args.data)
  epochs = 1 if args.smoke else args.epochs
  imgsz = preset["smoke_imgsz"] if args.smoke else args.imgsz
  # Smoke пишет в отдельный каталог: иначе полный прогон того же имени получил бы
  # суффикс «2», и пути к best.pt в документации разошлись бы с реальностью.
  run_name = f"{args.name}-smoke" if args.smoke else args.name

  try:
    from ultralytics import YOLO
  except ImportError:
    die("Нужен ultralytics: pip install -r ai/train/requirements.txt")

  import torch

  if str(args.device).isdigit() and not torch.cuda.is_available():
    die(
      f"--device={args.device} требует CUDA, а её нет. Обучение только на боксе с RTX 5070 Ti "
      "(WSL2, torch cu128) — на MacBook Air M1 прогоны не выполняются."
    )

  model = YOLO(args.model)
  start = time.perf_counter()
  results = model.train(
    data=str(data),
    epochs=epochs,
    imgsz=imgsz,
    batch=args.batch,
    device=args.device,
    workers=args.workers,
    seed=args.seed,
    patience=args.patience,
    cache=False,  # кеш 2816 фото высокого разрешения съедает память целиком
    resume=args.resume,
    freeze=args.freeze or None,
    project=str(RUNS_DIR),
    name=run_name,
    plots=True,
    val=True,
  )
  elapsed = time.perf_counter() - start

  save_dir = Path(getattr(results, "save_dir", RUNS_DIR / run_name))
  per_epoch = epoch_seconds(save_dir)
  peak = peak_gib()

  raw_metrics = getattr(results, "results_dict", None) or {}
  metrics = {}
  for key, value in raw_metrics.items():
    try:
      metrics[key] = round(float(value), 4)
    except (TypeError, ValueError):
      metrics[key] = str(value)

  summary = {
    "preset": preset_name,
    "data": str(data),
    "model": args.model,
    "epochs": epochs,
    "imgsz": imgsz,
    "batch": args.batch,
    "workers": args.workers,
    "seed": args.seed,
    "freeze": args.freeze,
    "smoke": args.smoke,
    "wall_seconds": round(elapsed, 1),
    "epoch_seconds": round(per_epoch, 2) if per_epoch else None,
    "peak_vram_gib": round(peak, 2),
    "save_dir": str(save_dir),
    "metrics": metrics,
  }
  dump_json(save_dir / "train_summary.json", summary)

  print(f"Пик VRAM: {peak:.2f} GiB; время {elapsed:.0f} с; сек/эпоха {per_epoch or 'нет данных'}")
  if peak > 14.0:
    print("! Пик больше 14 GiB при 16 GiB GPU: снижай imgsz (1024→768) или batch, а не жди чуда")
  if args.smoke and per_epoch:
    full = per_epoch * preset["epochs"]
    print(
      f"Экстраполяция полного прогона ({preset['epochs']} эпох @ imgsz={preset['imgsz']}): "
      f"≈{full / 3600:.1f} ч. imgsz=1024 дороже, чем 640: умножь на ~2–3"
    )
    print(f"Дальше: python ai/train/train_{preset_name}.py --name {args.name}")
  return 0


if __name__ == "__main__":
  die("Используй train_damage.py или train_parts.py")
