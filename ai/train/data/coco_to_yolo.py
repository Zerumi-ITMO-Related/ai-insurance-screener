"""CarDD (FiftyOne-экспорт с Hugging Face) → YOLO-датасет для Ultralytics.

На выходе: `ai/data/cardd-yolo/images/{train,val,test}` (жёсткие ссылки на
скачанные .jpg, лишнего места не занимает), `labels/{train,val,test}/*.txt`,
`dataset.yaml` с абсолютным путём и `report.json` со статистикой.

Формат экспорта подтверждён по `metadata.json` датасета: аннотации лежат в
`sample["detections"]["detections"]`, у каждой `label` и `bounding_box` —
словарь `{x, y, width, height}` в нормализованных координатах от левого верхнего
угла. YOLO хочет `class xc yc w h` (центр), отсюда пересчёт. Разные версии
экспорта меняют имена полей, поэтому чтение терпит словарь, список и пиксельные
координаты — но всё, что не распознано, попадает в `report.json`, а не молча
теряется.

Официальные сплиты статьи (70.4/20.25/9.35) в HF-экспорте не лежат, поэтому
сплит детерминированный по хешу имени файла: одинаковый на любой машине и
воспроизводимый между прогонами. Это зафиксировано в report.json.

Запуск: python ai/train/data/coco_to_yolo.py [--dry-run] [--ratios 0.7,0.2,0.1]
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import (  # noqa: E402
  CARDD_RAW_DIR,
  CARDD_YOLO_DIR,
  DAMAGE_CLASSES,
  SPLIT_RATIOS,
  die,
  dump_json,
  ensure_dir,
  link_or_copy,
  split_of,
)

CLASS_INDEX = {name: i for i, name in enumerate(DAMAGE_CLASSES)}
MIN_AREA = 1e-6


def media_path_of(sample: dict, src: Path) -> Path | None:
  """FiftyOne кладёт путь в `image.filename`; старые экспорты — в `filepath`/`media_path`."""
  candidates: list[str] = []
  image = sample.get("image")
  if isinstance(image, dict) and image.get("filename"):
    candidates.append(str(image["filename"]))
  for key in ("filepath", "media_path"):
    if isinstance(sample.get(key), str):
      candidates.append(sample[key])
  for raw in candidates:
    path = Path(raw)
    for probe in (path, src / path.name, src / "data" / path.name, src / path):
      if probe.exists():
        return probe
  return None


def size_of(sample: dict) -> tuple[int | None, int | None]:
  image = sample.get("image")
  if isinstance(image, dict) and image.get("width") and image.get("height"):
    return int(image["width"]), int(image["height"])
  metadata = sample.get("metadata") or {}
  return metadata.get("width"), metadata.get("height")


def objects_under(sample: dict, key: str) -> list[dict] | None:
  """Аннотации под полем: FiftyOne кладёт либо список, либо {"detections": [...]}."""
  value = sample.get(key)
  if isinstance(value, list):
    return value
  if isinstance(value, dict):
    for inner in ("detections", "objects"):
      if isinstance(value.get(inner), list):
        return value[inner]
  return None


def bbox_of(annotation: dict) -> list[float] | None:
  """bbox как словарь {x,y,width,height} (FiftyOne) или как список из четырёх чисел."""
  value = annotation.get("bounding_box")
  if value is None:
    value = annotation.get("bbox")
  if isinstance(value, dict):
    required = ("x", "y", "width", "height")
    if all(key in value for key in required):
      return [float(value[key]) for key in required]
    return None
  if isinstance(value, list) and len(value) == 4:
    return [float(item) for item in value]
  return None


def to_normalized(bbox: list[float], width: int | None, height: int | None) -> tuple[list[float], bool]:
  """Нормализованные координаты проходят как есть; пиксельные переводим по размеру кадра."""
  if max(bbox) <= 1.0:
    return bbox, False
  if not width or not height:
    die(f"Координаты в пикселях ({bbox}), но размер изображения в метаданных отсутствует")
  return [bbox[0] / width, bbox[1] / height, bbox[2] / width, bbox[3] / height], True


def main() -> int:
  parser = argparse.ArgumentParser(description="CarDD (FiftyOne-экспорт) → YOLO-датасет для Ultralytics")
  parser.add_argument("--src", default=str(CARDD_RAW_DIR), help="каталог с samples.json (по умолчанию CARDD_RAW_DIR)")
  parser.add_argument("--out", default=str(CARDD_YOLO_DIR), help="куда положить YOLO-датасет (по умолчанию CARDD_YOLO_DIR)")
  parser.add_argument(
    "--ratios",
    default=",".join(str(SPLIT_RATIOS[name]) for name in ("train", "val", "test")),
    help="доли train,val,test — по умолчанию SPLIT_RATIOS из common.py, сумма обязана быть 1",
  )
  parser.add_argument("--dry-run", action="store_true", help="только отчёт, файлов датасета не писать")
  args = parser.parse_args()

  try:
    parts = [float(item) for item in args.ratios.split(",")]
  except ValueError:
    die(f"--ratios должен быть тремя числами через запятую, получил {args.ratios}")
  if len(parts) != 3 or abs(sum(parts) - 1.0) > 1e-6:
    die(f"--ratios должен давать сумму 1.0, получил {sum(parts)}")
  ratios = dict(zip(("train", "val", "test"), parts))

  src = Path(args.src).resolve()
  out = Path(args.out).resolve()
  samples_path = src / "samples.json"
  if not samples_path.exists():
    die(f"Нет {samples_path} — сначала python ai/train/data/download.py --dataset cardd")
  with samples_path.open("r", encoding="utf-8") as handle:
    samples = json.load(handle)
  if isinstance(samples, dict) and isinstance(samples.get("samples"), list):
    samples = samples["samples"]
  if not isinstance(samples, list):
    die("samples.json должен быть списком записей")

  skipped: Counter[str] = Counter()
  counts: Counter[str] = Counter()
  images_per_split: Counter[str] = Counter()
  link_modes: Counter[str] = Counter()
  unknown_labels: Counter[str] = Counter()
  segmentation_instances = 0
  pixel_bbox = 0

  if not args.dry_run:
    for split in ("train", "val", "test"):
      ensure_dir(out / "images" / split)
      ensure_dir(out / "labels" / split)

  for sample in samples:
    if not isinstance(sample, dict):
      skipped["запись не словарь"] += 1
      continue

    image = media_path_of(sample, src)
    if image is None:
      skipped["изображение не найдено"] += 1
      continue
    stem, name = image.stem, image.name
    split = split_of(stem, ratios)
    width, height = size_of(sample)

    segmentations = objects_under(sample, "segmentations")
    if segmentations:
      segmentation_instances += len(segmentations)

    annotations = objects_under(sample, "detections")
    if annotations is None:
      annotations = objects_under(sample, "label")
    if annotations is None:
      skipped["нет поля с аннотациями"] += 1
      continue

    lines: list[str] = []
    for annotation in annotations:
      if not isinstance(annotation, dict):
        skipped["аннотация не словарь"] += 1
        continue
      label = str(annotation.get("label", "")).strip().lower()
      if label not in CLASS_INDEX:
        unknown_labels[label or "<пусто>"] += 1
        skipped["класс вне словаря CarDD"] += 1
        continue
      bbox = bbox_of(annotation)
      if bbox is None:
        skipped["нет bounding_box"] += 1
        continue
      bbox, was_pixel = to_normalized(bbox, width, height)
      pixel_bbox += 1 if was_pixel else 0
      x, y, w, h = bbox
      if w <= 0 or h <= 0:
        skipped["нулевой размер бокса"] += 1
        continue
      x, y = min(max(x, 0.0), 1.0), min(max(y, 0.0), 1.0)
      w, h = min(w, 1.0 - x), min(h, 1.0 - y)
      if w * h < MIN_AREA:
        skipped["слишком мелкий бокс"] += 1
        continue
      lines.append(f"{CLASS_INDEX[label]} {x + w / 2:.6f} {y + h / 2:.6f} {w:.6f} {h:.6f}")
      counts[f"{split}/{label}"] += 1

    if not lines:
      skipped["изображение без пригодных аннотаций"] += 1
      continue

    images_per_split[split] += 1
    if args.dry_run:
      continue
    link_modes[link_or_copy(image, out / "images" / split / name)] += 1
    (out / "labels" / split / f"{stem}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")

  if not args.dry_run:
    yaml_lines = [f"path: {out}", "train: images/train", "val: images/val", "test: images/test", "names:"]
    yaml_lines += [f"  {index}: {name}" for index, name in enumerate(DAMAGE_CLASSES)]
    (out / "dataset.yaml").write_text("\n".join(yaml_lines) + "\n", encoding="utf-8")
    report_path = out / "report.json"
  else:
    report_path = ensure_dir(out) / "report.dry-run.json"

  dump_json(
    report_path,
    {
      "source": "harpreetsahota/CarDD (FiftyOne-экспорт)",
      "license": "research-only — только исследование, в git не коммитить",
      "samples_total": len(samples),
      "images_written": dict(images_per_split),
      "annotations_written": dict(counts),
      "skipped": dict(skipped),
      "labels_out_of_dictionary": dict(unknown_labels),
      "bbox_in_pixels": pixel_bbox,
      "segmentation_instances_available": segmentation_instances,
      "link_modes": dict(link_modes),
      "split_ratios": ratios,
      "split_rule": "детерминированный по sha256 имени файла; официальные сплиты статьи в HF-экспорте отсутствуют",
      "class_order": DAMAGE_CLASSES,
    },
  )

  print(f"Изображений: {dict(images_per_split)}; аннотаций: {sum(counts.values())}")
  if pixel_bbox:
    print(f"Боксов в пиксельных координатах (нормализованы по метаданным размера): {pixel_bbox}")
  if segmentation_instances:
    print(f"Сегментаций в экспорте: {segmentation_instances} — для damage-детектора используются боксы")
  if skipped:
    print(f"Пропущено: {dict(skipped)}")
  if unknown_labels:
    print(f"Классы вне словаря CarDD (проверь, не изменился ли датасет): {dict(unknown_labels)}")
  print(f"Отчёт: {report_path}")
  if not args.dry_run:
    print("Дальше: python ai/train/train_damage.py --smoke")
  return 0


if __name__ == "__main__":
  sys.exit(main())
