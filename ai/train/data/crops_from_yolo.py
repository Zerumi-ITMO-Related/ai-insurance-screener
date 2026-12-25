"""Кропы для severity-классификатора: YOLO-экспорт → ImageFolder по категориям сложности.

Метки берёт из configs/severity.yaml (класс датасета → категория 1/2/3 по
приложению 3 Положения 755-П). Класс из `no_severity_label` пропускается с
счётчиком: вид повреждения (приложение 2) метку тяжести не даёт, додумывать её
нельзя. Класс вне карты и вне этого списка — остановка со списком.
На выходе `<--out>/{train,val,test}/cat{N}/*.jpg` (по умолчанию `ai/data/severity`)
и `<--out>/report.json` — сводка, по которой видно, что датасет на боксе был.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import (  # noqa: E402
  CONFIGS_DIR,
  SEVERITY_DIR,
  SEVERITY_RAW_DIR,
  die,
  dump_json,
  ensure_dir,
  load_yaml,
)


def category_of(name: str, exact: dict[str, str], prefixes: dict[str, str]) -> str | None:
  lowered = name.strip().lower()
  if lowered in exact:
    return exact[lowered]
  for prefix, category in prefixes.items():
    if lowered.startswith(prefix.lower()):
      return category
  return None


def read_names(data_yaml: Path) -> dict[int, str]:
  payload = load_yaml(data_yaml)
  names = payload.get("names") or {}
  if isinstance(names, list):
    return {i: str(name) for i, name in enumerate(names)}
  return {int(i): str(name) for i, name in names.items()}


def locate_split(src: Path, split: str) -> tuple[Path, Path] | None:
  """Roboflow и Ultralytics раскладывают экспорт по-разному: ищем оба варианта."""
  aliases = (split, "valid") if split == "val" else (split,)
  for name in aliases:
    candidates = (
      (src / "images" / name, src / "labels" / name),
      (src / name / "images", src / name / "labels"),
    )
    for images_dir, labels_dir in candidates:
      if images_dir.is_dir() and labels_dir.is_dir():
        return images_dir, labels_dir
  return None


def main() -> None:
  parser = argparse.ArgumentParser(description="YOLO-экспорт severity → ImageFolder")
  parser.add_argument("--src", default=str(SEVERITY_RAW_DIR), help="каталог экспорта Roboflow/Ultralytics")
  parser.add_argument(
    "--out",
    default=str(SEVERITY_DIR),
    help="корень ImageFolder (по умолчанию ai/data/severity; на боксе датасеты держат в ext4, а не в репозитории)",
  )
  parser.add_argument("--pad", type=float, default=0.10, help="запас вокруг бокса в долях от размера бокса")
  parser.add_argument("--min-side", type=int, default=24, help="отбросить кроп с меньшей стороной меньше N px")
  args = parser.parse_args()

  try:
    from PIL import Image
  except ImportError:
    die("Нужен pillow: pip install pillow")

  src = Path(args.src)
  out_root = Path(args.out)
  data_yaml = src / "data.yaml"
  if not data_yaml.exists():
    # Roboflow кладёт экспорт в подкаталог вида `<project>-<N>/`. download.py находит
    # его сам и печатает `--src <подкаталог>`, но цепочка обязана работать и с
    # путём верхнего уровня: без этого прогон рвётся сразу после скачивания zip.
    subdirs = [p for p in src.iterdir() if (p / "data.yaml").exists()] if src.is_dir() else []
    if len(subdirs) == 1:
      src = subdirs[0]
      data_yaml = src / "data.yaml"
    else:
      die(
        f"Нет {data_yaml} — сначала python ai/train/data/download.py --dataset severity"
        + (f" (подкаталогов с data.yaml нашло {len(subdirs)}: передай один как --src)" if subdirs else "")
      )

  config = load_yaml(CONFIGS_DIR / "severity.yaml")
  exact = {str(key).strip().lower(): str(value) for key, value in (config.get("exact_map") or {}).items()}
  prefixes = {str(key).strip().lower(): str(value) for key, value in (config.get("prefix_map") or {}).items()}
  unlabeled_names = {str(name).strip().lower() for name in (config.get("no_severity_label") or [])}
  names = read_names(data_yaml)
  if not names:
    die(f"В {data_yaml} нет поля names со списком классов — экспорт не похож на YOLO: проверь структуру")

  counts: Counter[str] = Counter()
  unmapped: Counter[str] = Counter()
  unlabeled: Counter[str] = Counter()
  skipped: Counter[str] = Counter()

  found_splits: list[str] = []
  for split in ("train", "val", "test"):
    located = locate_split(src, split)
    if located is None:
      continue
    found_splits.append(split)
    images_dir, labels_dir = located
    for label_path in sorted(labels_dir.glob("*.txt")):
      image_path = images_dir / f"{label_path.stem}.jpg"
      if not image_path.exists():
        image_path = images_dir / f"{label_path.stem}.png"
      if not image_path.exists():
        skipped["нет изображения"] += 1
        continue
      width, height = Image.open(image_path).size
      pixels = Image.open(image_path).convert("RGB")
      for idx, line in enumerate(label_path.read_text(encoding="utf-8").splitlines()):
        parts = line.split()
        if len(parts) < 5:
          skipped["строка не YOLO"] += 1
          continue
        class_id = int(float(parts[0]))
        name = names.get(class_id)
        if name is None:
          skipped["класс id вне data.yaml"] += 1
          continue
        category = category_of(name, exact, prefixes)
        if category is None:
          if name.strip().lower() in unlabeled_names:
            unlabeled[name] += 1
          else:
            unmapped[name] += 1
          continue
        xc, yc, w, h = (float(v) for v in parts[1:5])
        pad_x, pad_y = w * args.pad, h * args.pad
        left = max(0, int((xc - w / 2 - pad_x) * width))
        top = max(0, int((yc - h / 2 - pad_y) * height))
        right = min(width, int((xc + w / 2 + pad_x) * width))
        bottom = min(height, int((yc + h / 2 + pad_y) * height))
        if right - left < args.min_side or bottom - top < args.min_side:
          skipped["мелкий кроп"] += 1
          continue
        out = out_root / split / category / f"{label_path.stem}_{idx}.jpg"
        ensure_dir(out.parent)
        pixels.crop((left, top, right, bottom)).save(out, quality=92)
        counts[f"{split}/{category}"] += 1

  if not found_splits:
    die(
      f"В {src} не нашёл сплитов: жду images/ и labels/ в вариантах "
      f"src/<train|valid|test>/images или src/images/<split>. Верхний уровень: "
      + ", ".join(sorted(p.name for p in src.iterdir())[:12])
    )

  if unmapped:
    die(
      "Эти классы датасета ни в exact_map/prefix_map, ни в no_severity_label — "
      "реши их в configs/severity.yaml (метку тяжести додумывать нельзя: если класс "
      "о тяжести молчит, добавь его в no_severity_label) и повтори:\n"
      + "\n".join(f"  {name}: {n}" for name, n in sorted(unmapped.items()))
    )

  if not counts:
    die(
      "Ни одного кропа: в этом экспорте нет graded-классов (minor-*/moderate-*/severe-*) "
      "или все они отброшены как мелкие — проверь структуру экспорта и configs/severity.yaml"
    )

  report = {
    "source": str(src),
    "out": str(out_root),
    "splits_found": found_splits,
    "labels": "категории сложности 1/2/3 по приложению 3 Положения ЦБ РФ № 755-П",
    "map_status": "provisional — карта из docs/ai-damage-research-notes.md §5, окончательная со справочником методики",
    "crops": dict(counts),
    "skipped": dict(skipped),
    "unmapped_classes": dict(unmapped),
    "unlabeled_classes": dict(unlabeled),
    "pad": args.pad,
    "min_side": args.min_side,
  }
  dump_json(out_root / "report.json", report)
  print(f"Кропов: {dict(counts)}")
  if unlabeled:
    print(
      "Без метки тяжести (не попали в выборку, метку по виду повреждения не подставляем): "
      + ", ".join(f"{name}: {n}" for name, n in sorted(unlabeled.items()))
    )
  if skipped:
    print(f"Пропущено: {dict(skipped)}")
  train_per_class = {c: sum(v for k, v in counts.items() if k.startswith("train/") and k.endswith(f"/{c}")) for c in ("cat1", "cat2", "cat3")}
  empty = [c for c, n in train_per_class.items() if n == 0]
  if empty:
    die(
      "В train нет кропов для " + ", ".join(empty) + ": обучение трёхклассового severity невозможно. "
      "Проверь graded-классы датасета — либо в этом экспорте категории 1/2/3 не представлены"
    )
  per_class = {c: sum(v for k, v in counts.items() if k.endswith(f"/{c}")) for c in ("cat1", "cat2", "cat3")}
  if per_class and min(per_class.values()) * 5 < max(per_class.values()):
    print(f"Дисбаланс классов: {per_class} — при обучении включать взвешенную функцию потерь")
  print("Дальше: python ai/train/train_severity.py --smoke --confirm-provisional-map")


if __name__ == "__main__":
  main()
