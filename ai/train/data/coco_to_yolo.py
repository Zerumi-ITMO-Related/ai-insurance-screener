"""CarDD (FiftyOne-экспорт с Hugging Face) → YOLO-датасет для Ultralytics.

Два режима:
  обычный      → боксы `class xc yc w h` (в `ai/data/cardd-yolo/`)
  --seg        → полигоны `class x1 y1 x2 y2 …` (в `ai/data/cardd-seg/`)

Полигоны — то, ради чего этот конвертер нужен: damage-модель обучается с масками,
и только маска даёт площадь повреждения в м², а с ней нормо-часы по приложению 3
Положения 755-П. Бокс царапины площадь не даёт вовсе.

Формат экспорта измерен на файлах датасета: аннотации лежат в
`sample["detections"]["detections"]` и `sample["segmentations"]["detections"]`, у
каждой `label` и `bounding_box` — нормализованные `[x, y, w, h]`. Сегментация в
этом экспорте — не полигон, а растровая маска: `mask` это BSON-бинарь
`{"$binary": {"base64": …}}`, внутри zlib-сжатый `.npy` с `dtype=bool` и формой
«кроп по боксу». Форма маски расходится с `round(w·W)` на ±1 пиксель (измерено:
148 расхождений на 402 экземпляра), поэтому маску кладём по её собственной форме,
а не по округлению бокса.

Из маски полигон строится внешним контуром с аппроксимацией (`cv2.findContours` +
`approxPolyDP`), а не выпуклой оболочкой: оболочка завышает площадь маски
(измерено на всех 6211 экземплярах CarDD — по медиане crack ×1.76, scratch ×1.09,
dent ×1.05), а площадь повреждения — вход в нормо-часы по приложению 3
Положения 755-П. Без оболочки растеризованный полигон воспроизводит площадь маски:
отношение по медиане 1.000–1.002 на всех шести классах. Выпуклая оболочка остаётся
только для полигонов, заданных точками.

Имена полей и формы между версиями экспорта меняются, поэтому читаются и точки
полигона (`polygon`/`points`/плоский список чисел/список `[x, y]`), и маска в BSON,
и base64-PNG, и вложенный список чисел. Всё нераспознанное попадает в `report.json`
с образцом того, что увидел код, а не со строкой «формат не поддержан». Если
полигонов не найдено совсем, режим `--seg` останавливается: подставить маски из
боксов означало бы обучить модель на выдуманных масках.

Официальные сплиты статьи (70.4/20.25/9.35) в HF-экспорте не лежат, поэтому
сплит детерминированный по хешу имени файла: одинаковый на любой машине и
воспроизводимый между прогонами. Это зафиксировано в report.json.

Запуск:
  python ai/train/data/coco_to_yolo.py --seg --dry-run --limit 200  # проверка формата разметки
  python ai/train/data/coco_to_yolo.py --seg      # датасет для сегментации
  python ai/train/data/coco_to_yolo.py            # датасет с боксами
  python ai/train/data/coco_to_yolo.py --dry-run  # только отчёт
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import statistics
import sys
import zlib
from collections import Counter
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import (  # noqa: E402
  CARDD_RAW_DIR,
  CARDD_SEG_DIR,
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
MIN_POLYGON_AREA = 1e-7  # трещина тонкая: порог ниже, чем для бокса

# Поля, где FiftyOne-экспорт может положить полигон. Порядок = приоритет.
POLYGON_KEYS = ("polygon", "polygons", "points", "outline", "segmentation")
MASK_SOURCE = "mask (контур)"

MASK_APPROX_EPSILON_PX = 1.0  # контур трещины — тысячи точек: без аппроксимации label-файл раздуется
SECOND_CONTOUR_RATIO = 0.10   # второй контур > 10% крупнейшего: экземпляр разбит, потерю надо видеть
MASK_CLIP_TOLERANCE = 0.02    # доля маски, вылезшая за кадр; выше — пишем в отчёт
MASK_SAMPLE_LIMIT = 3         # сколько образцов неудачной формы показать: именно их не хватало в прошлый раз
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

# Число точек у полигонов, построенных из масок: медиана идёт в report.json как
# контроль, что аппроксимация не оставила трещине сотни точек.
polygon_point_counts: list[int] = []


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
  """Аннотации под полем: FiftyOne кладёт либо список, либо {"detections": [...]},
  либо словарь с тем же именем поля внутри (экспортированный Document)."""
  value = sample.get(key)
  if isinstance(value, list):
    return value
  if isinstance(value, dict):
    for inner in (key, "detections", "objects", "segments"):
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


def points_of(annotation: dict) -> tuple[list[tuple[float, float]] | None, str]:
  """Полигон из любого известной формы; (точки, имя поля, откуда взято) — имя поля идёт в отчёт."""
  for key in POLYGON_KEYS:
    value = annotation.get(key)
    if value is None:
      continue
    if isinstance(value, dict):
      value = value.get("points") or value.get("coordinates")
    if isinstance(value, list) and value and isinstance(value[0], list):
      pairs = [(float(p[0]), float(p[1])) for p in value if isinstance(p, (list, tuple)) and len(p) >= 2]
      if len(pairs) >= 3:
        return pairs, key
    if isinstance(value, list) and len(value) >= 6 and all(isinstance(v, (int, float)) for v in value):
      flat = [float(v) for v in value]
      pairs = list(zip(flat[0::2], flat[1::2]))
      if len(pairs) >= 3:
        return pairs, key
  return None, ""


def shape_of(value: object) -> str:
  """Как выглядит то, что код увидел. Прежняя строка «формат не поддержан» стоила нам
  цикла: она была права, но не говорила, с чем именно мы имеем дело."""
  if isinstance(value, dict):
    keys = ",".join(sorted(str(key) for key in value)[:6])
    inner = value.get("$binary")
    if isinstance(inner, dict):
      return f"BSON dict{{{keys}}}: " + shape_of(inner)
    return f"dict{{{keys}}}"
  if isinstance(value, list):
    if not value:
      return "list пустой"
    return f"list[{len(value)}] из {shape_of(value[0])}"
  if isinstance(value, str):
    return f"str[{len(value)}] «{value[:40]}»"
  return type(value).__name__


def _mask_from_array(array: np.ndarray) -> np.ndarray | None:
  """Массив → bool-маска кадра-кропа. dtype в FiftyOne бывает bool, но встречается и uint8."""
  array = np.squeeze(array)
  if array.ndim != 2:
    return None
  return array.astype(bool) if array.dtype == np.dtype("bool") else array > 0


def decode_mask(value: object) -> tuple[np.ndarray | None, str]:
  """Растровая маска из любой известной формы: (маска кропа, "") либо (None, форма).

  Порядок приоритета: BSON-бинарь FiftyOne (в нём zlib-сжатый `.npy`), base64-PNG,
  несжатый COCO RLE-словарь `{"counts": [int], "size": [h, w]}`, вложенный список чисел.
  Сжатый RLE (`counts` байтовой строкой) тут НЕ раскодировывается: алгоритм COCO
  достаточно коварен, чтобы тихо дать неверную площадь, а площадь идёт в нормо-часы."""
  if isinstance(value, dict):
    binary = value.get("$binary")
    if isinstance(binary, dict):
      value = binary
    if isinstance(value, dict) and isinstance(value.get("base64"), str):
      try:
        payload = base64.b64decode(value["base64"])
      except Exception as exc:  # base64 может быть обрезан или.url-safe
        return None, f"base64 не декодирован ({exc.__class__.__name__}): {shape_of(value)}"
      if payload[:len(PNG_MAGIC)] == PNG_MAGIC:
        return decode_mask(payload)
      try:
        payload = zlib.decompress(payload)
      except zlib.error:
        pass  # не сжатый .npy кладётся как есть
      if payload[:len(PNG_MAGIC)] == PNG_MAGIC:
        return decode_mask(payload)
      try:
        array = np.load(io.BytesIO(payload), allow_pickle=False)
      except Exception as exc:
        return None, f"бинарь не .npy ({exc.__class__.__name__}: {exc}): {shape_of(value)}"
      mask = _mask_from_array(array)
      if mask is None:
        return None, f".npy не 2D-маска (форма {array.shape}, dtype {array.dtype})"
      return mask, ""
    if "counts" in value and "size" in value:
      counts, size = value["counts"], value["size"]
      if isinstance(counts, list) and isinstance(size, list) and len(size) == 2:
        return rle_to_mask([int(item) for item in counts], int(size[0]), int(size[1])), ""
      return None, f"COCO RLE в неизвестной форме: {shape_of(value)}"
    return None, shape_of(value)

  if isinstance(value, str):
    try:
      payload = base64.b64decode(value, validate=True)
    except Exception:
      return None, shape_of(value)
    if payload[:len(PNG_MAGIC)] == PNG_MAGIC:
      try:
        from PIL import Image

        image = Image.open(io.BytesIO(payload)).convert("L")
      except Exception as exc:
        return None, f"PNG не открылся ({exc.__class__.__name__})"
      return np.asarray(image) > 0, ""
    try:
      payload = zlib.decompress(payload)
    except zlib.error:
      pass
    try:
      array = np.load(io.BytesIO(payload), allow_pickle=False)
    except Exception as exc:
      return None, f"строка не base64-PNG и не .npy ({exc.__class__.__name__}): {shape_of(value)}"
    mask = _mask_from_array(array)
    if mask is None:
      return None, f".npy из строки не 2D-маска (форма {array.shape})"
    return mask, ""

  if isinstance(value, list) and value and all(isinstance(row, list) for row in value):
    try:
      array = np.array(value)
    except Exception:
      return None, shape_of(value)
    mask = _mask_from_array(array)
    if mask is None:
      return None, f"вложенный список не 2D-матрица (форма {array.shape})"
    return mask, ""

  return None, shape_of(value)


def rle_to_mask(counts: list[int], height: int, width: int) -> np.ndarray:
  """Несжатый COCO RLE: чередующиеся runs, первый — фон, порядок column-major."""
  total = height * width
  flat = np.zeros(total, dtype=bool)
  position = 0
  filled = False
  for run in counts:
    if position >= total:
      break
    end = min(position + int(run), total)
    if filled:
      flat[position:end] = True
    position = end
    filled = not filled
  return flat.reshape((height, width), order="F")


def place_mask(mask: np.ndarray, bbox: list[float], width: int, height: int) -> tuple[np.ndarray | None, float]:
  """Кладёт кроп-маску в координаты кадра по левому верхнему углу бокса.

  Размер берётся из формы маски, а не из бокса: форма расходится с `round(w·W)` на
  ±1 пиксель (измерено на CarDD: 148 расхождений на 402 экземпляра), и бокс может
  быть нормализован или в пикселях. Возвращает (маска_кадра, доля_обрезанного) —
  обрезок больше `MASK_CLIP_TOLERANCE` означает, что метаданные размера расходятся
  с файлом, и это видно в report.json."""
  norm, _ = to_normalized(bbox, width, height)
  x0, y0 = round(norm[0] * width), round(norm[1] * height)
  mask_height, mask_width = mask.shape
  placed = np.zeros((height, width), dtype=bool)
  skip_left, skip_top = max(0, -x0), max(0, -y0)
  keep_right, keep_bottom = min(mask_width, width - x0), min(mask_height, height - y0)
  if keep_right <= skip_left or keep_bottom <= skip_top:
    return None, 1.0
  placed[max(0, y0):max(0, y0) + (keep_bottom - skip_top), max(0, x0):max(0, x0) + (keep_right - skip_left)] = mask[
    skip_top:keep_bottom, skip_left:keep_right
  ]
  filled = int(mask.sum())
  clipped = 1.0 - int(placed.sum()) / filled if filled else 1.0
  return placed, clipped


def contour_of_mask(mask: np.ndarray) -> tuple[list[tuple[int, int]], bool]:
  """Внешний контур крупнейшей области + признак, что областей несколько.

  Аппроксимация в 1 пиксель обязательна: контур трещины без неё — тысячи точек, и
  label-файл раздуется. Второй контур больше 10% крупнейшего — экземпляр разбит,
  а YOLO-seg принимает один полигон на экземпляр: потерю надо видеть, а не молча
  проглотить."""
  cv2 = _cv2()
  contours, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
  if not contours:
    return [], False
  contours = sorted(contours, key=cv2.contourArea, reverse=True)
  largest = contours[0]
  multi = len(contours) > 1 and cv2.contourArea(contours[1]) > SECOND_CONTOUR_RATIO * cv2.contourArea(largest)
  approx = cv2.approxPolyDP(largest, MASK_APPROX_EPSILON_PX, True)
  points = [(int(point[0][0]), int(point[0][1])) for point in approx]
  if len(points) < 3:  # трещина в 1 пиксель шириной: аппроксимация оставляет только концы
    points = [(int(point[0][0]), int(point[0][1])) for point in largest]
  return points, multi


def _cv2():
  try:
    import cv2

    return cv2
  except ImportError:
    die("Режим --seg требует opencv: pip install -r ai/train/requirements.txt (opencv-python-headless)")


def mask_polygon_of(
  annotation: dict, width: int | None, height: int | None, stats: Counter[str]
) -> tuple[list[tuple[float, float]] | None, str]:
  """Полигон из растровой маски, нормализованный по размеру кадра. Без выпуклой
  оболочки: она завышает площадь (на CarDD по медиане crack ×1.76), а площадь идёт
  в нормо-часы."""
  if width is None or height is None:
    stats["маска, но размера кадра в метаданных нет"] += 1
    return None, "маска есть, а размера кадра нет — кроп некуда положить"
  mask, note = decode_mask(annotation.get("mask"))
  if mask is None:
    return None, note
  stats["mask_decoded"] += 1
  bbox = bbox_of(annotation)
  if bbox is None:
    stats["маска без bounding_box"] += 1
    return None, "маска декодирована, но bounding_box отсутствует — кроп некуда положить"
  placed, clipped = place_mask(mask, bbox, width, height)
  if clipped > MASK_CLIP_TOLERANCE:
    stats["mask_clipped"] += 1
  if placed is None or not placed.any():
    stats["маска целиком вне кадра"] += 1
    return None, f"маска целиком вне кадра (обрезано {clipped:.0%})"
  points, multi = contour_of_mask(placed)
  if multi:
    stats["mask_multi_contour"] += 1
  if len(points) < 3:
    stats["маска вырождена (контур < 3 точек)"] += 1
    return None, f"контур маски даёт {len(points)} точек — полигон не построить"
  stats["mask_polygons"] += 1
  polygon_point_counts.append(len(points))
  return [(x / width, y / height) for x, y in points], ""


def convex_hull(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
  """Оболочка Монте — только для полигонов, заданных ТОЧКАМИ (COCO-полигон может быть
  дырявым, YOLO требует не больше одного невыпуктого многоугольника). Для растровых
  масок оболочку не применяем: она завышает площадь (см. mask_polygon_of)."""
  pts = sorted(set(points))
  if len(pts) < 3:
    return pts

  def cross(o: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

  upper: list[tuple[float, float]] = []
  for p in pts:
    while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
      upper.pop()
    upper.append(p)
  lower: list[tuple[float, float]] = []
  for p in reversed(pts):
    while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
      lower.pop()
    lower.append(p)
  return upper[:-1] + lower[:-1]


def polygon_area(points: list[tuple[float, float]]) -> float:
  total = 0.0
  for index in range(len(points)):
    x1, y1 = points[index]
    x2, y2 = points[(index + 1) % len(points)]
    total += x1 * y2 - x2 * y1
  return abs(total) / 2.0


def normalize_points(points: list[tuple[float, float]], width: int | None, height: int | None) -> tuple[list[tuple[float, float]], bool]:
  if max(max(x for x, _ in points), max(y for _, y in points)) <= 1.0:
    return points, False
  if not width or not height:
    die("Координаты полигона в пикселях, но размера изображения в метаданных нет")
  return [(x / width, y / height) for x, y in points], True


def main() -> int:
  parser = argparse.ArgumentParser(description="CarDD (FiftyOne-экспорт) → YOLO-датасет для Ultralytics")
  parser.add_argument("--src", default=str(CARDD_RAW_DIR), help="каталог с samples.json (по умолчанию CARDD_RAW_DIR)")
  parser.add_argument("--out", help="куда положить датасет (по умолчанию cardd-seg для --seg, иначе cardd-yolo)")
  parser.add_argument(
    "--seg",
    action="store_true",
    help="полигоны вместо боксов — датасет для damage-модели с масками (площадь повреждения)",
  )
  parser.add_argument(
    "--ratios",
    default=",".join(str(SPLIT_RATIOS[name]) for name in ("train", "val", "test")),
    help="доли train,val,test — по умолчанию SPLIT_RATIOS из common.py, сумма обязана быть 1",
  )
  parser.add_argument("--dry-run", action="store_true", help="только отчёт, файлов датасета не писать")
  parser.add_argument(
    "--limit", type=int, help="обработать только первые N записей samples.json — проверка формата без полного прогона"
  )
  args = parser.parse_args()

  try:
    parts = [float(item) for item in args.ratios.split(",")]
  except ValueError:
    die(f"--ratios должен быть тремя числами через запятую, получил {args.ratios}")
  if len(parts) != 3 or abs(sum(parts) - 1.0) > 1e-6:
    die(f"--ratios должен давать сумму 1.0, получил {sum(parts)}")
  ratios = dict(zip(("train", "val", "test"), parts))

  out = Path(args.out or (CARDD_SEG_DIR if args.seg else CARDD_YOLO_DIR)).resolve()
  src = Path(args.src).resolve()
  samples_path = src / "samples.json"
  if not samples_path.exists():
    die(f"Нет {samples_path} — сначала python ai/train/data/download.py --dataset cardd")
  with samples_path.open("r", encoding="utf-8") as handle:
    samples = json.load(handle)
  if isinstance(samples, dict) and isinstance(samples.get("samples"), list):
    samples = samples["samples"]
  if not isinstance(samples, list):
    die("samples.json должен быть списком записей")

  samples_in_source = len(samples)
  if args.limit and args.limit > 0:
    samples = samples[: args.limit]

  skipped: Counter[str] = Counter()
  counts: Counter[str] = Counter()
  images_per_split: Counter[str] = Counter()
  link_modes: Counter[str] = Counter()
  unknown_labels: Counter[str] = Counter()
  polygon_sources: Counter[str] = Counter()
  mask_stats: Counter[str] = Counter()
  mask_decode_failures = 0
  mask_decode_samples: list[str] = []
  segmentation_instances = 0
  pixel_bbox = 0
  pixel_polygon = 0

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

    segmentations = objects_under(sample, "segmentations") or []
    segmentation_instances += len(segmentations)

    if args.seg:
      # Источник разметки: сегментация сама по себе (у FiftyOne Segment есть label);
      # если её нет — детекции с полигоном. Когда label в сегментации отсутствует,
      # берём его по индексу из детекций: FiftyOne строит пару detection↔segmentation.
      paired_detections = objects_under(sample, "detections") or objects_under(sample, "label") or []
      annotations = segmentations if segmentations else paired_detections
      if not annotations:
        skipped["нет поля с аннотациями"] += 1
        continue
      lines: list[str] = []
      for index, annotation in enumerate(annotations):
        if not isinstance(annotation, dict):
          skipped["аннотация не словарь"] += 1
          continue
        label = str(annotation.get("label", "")).strip().lower()
        if not label and annotations is segmentations and index < len(paired_detections):
          paired = paired_detections[index]
          if isinstance(paired, dict):
            label = str(paired.get("label", "")).strip().lower()
        if label not in CLASS_INDEX:
          unknown_labels[label or "<пусто>"] += 1
          skipped["класс вне словаря CarDD"] += 1
          continue
        points, source = points_of(annotation)
        if points is not None:
          polygon_sources[source] += 1
          points, was_pixel = normalize_points(points, width, height)
          pixel_polygon += 1 if was_pixel else 0
          points = [(min(max(x, 0.0), 1.0), min(max(y, 0.0), 1.0)) for x, y in points]
          hull = convex_hull(points)
          if len(hull) < 3 or polygon_area(hull) < MIN_POLYGON_AREA:
            skipped["полигон вырожден (площадь < порога)"] += 1
            continue
          points = hull
        else:
          # Полигона нет — это основной путь CarDD: растровая маска → внешний контур,
          # без выпуклой оболочки (оболочка завышает площадь, а площадь → нормо-часы).
          points, note = mask_polygon_of(annotation, width, height, mask_stats)
          if points is None:
            if annotation.get("mask") is None:
              skipped["нет полигона и нет маски"] += 1
            else:
              mask_decode_failures += 1
              if len(mask_decode_samples) < MASK_SAMPLE_LIMIT:
                mask_decode_samples.append(note)
              skipped["маска есть, но не декодирована"] += 1
            continue
          polygon_sources[MASK_SOURCE] += 1
          if polygon_area(points) < MIN_POLYGON_AREA:
            skipped["полигон вырожден (площадь < порога)"] += 1
            continue
        flat = " ".join(f"{x:.6f} {y:.6f}" for x, y in points)
        lines.append(f"{CLASS_INDEX[label]} {flat}")
        counts[f"{split}/{label}"] += 1
    else:
      annotations = objects_under(sample, "detections") or objects_under(sample, "label")
      if annotations is None:
        skipped["нет поля с аннотациями"] += 1
        continue
      lines = []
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

  if args.seg and sum(counts.values()) == 0:
    detail = f"; что именно в масках: {'; '.join(mask_decode_samples)}" if mask_decode_samples else ""
    die(
      "Режим --seg не нашёл ни одного полигона: в экспорте CarDD нет разметки "
      f"в известной форме (полигоны из полей: {dict(polygon_sources)}, масок декодировано: "
      f"{mask_stats['mask_decoded']}, ошибок декодирования: {mask_decode_failures}, "
      f"пропуски: {dict(skipped)}){detail}. "
      "Проверь keys в ai/data/cardd/samples.json — полигоны нельзя заменять боксами, "
      "иначе маска и площадь будут выдуманы."
    )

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
      "mode": "segmentation (полигоны)" if args.seg else "detection (боксы)",
      "samples_total": len(samples),
      "samples_in_source": samples_in_source,
      "images_written": dict(images_per_split),
      "annotations_written": dict(counts),
      "skipped": dict(skipped),
      "labels_out_of_dictionary": dict(unknown_labels),
      "bbox_in_pixels": pixel_bbox,
      "polygon_sources": dict(polygon_sources),
      "polygon_in_pixels": pixel_polygon,
      "mask_decoded": mask_stats["mask_decoded"],
      "mask_polygons": mask_stats["mask_polygons"],
      "mask_decode_errors": mask_decode_failures,
      "mask_decode_samples": mask_decode_samples,
      "mask_multi_contour": mask_stats["mask_multi_contour"],
      "mask_clipped": mask_stats["mask_clipped"],
      "mask_degenerate": mask_stats["маска вырождена (контур < 3 точек)"],
      "median_polygon_points": round(statistics.median(polygon_point_counts), 1) if polygon_point_counts else None,
      "segmentation_instances_available": segmentation_instances,
      "link_modes": dict(link_modes),
      "split_ratios": ratios,
      "split_rule": "детерминированный по sha256 имени файла; официальные сплиты статьи в HF-экспорте отсутствуют",
      "class_order": DAMAGE_CLASSES,
    },
  )

  print(f"Режим: {'полигоны (маски)' if args.seg else 'боксы'}; изображений: {dict(images_per_split)}; аннотаций: {sum(counts.values())}")
  if args.limit and args.limit > 0 and len(samples) < samples_in_source:
    hint = "" if args.dry_run else " — датасет неполный, для прогона убери --limit"
    print(f"Обработано записей: {len(samples)} из {samples_in_source} (--limit){hint}")
  if polygon_sources:
    print(f"Полигоны взяты из полей: {dict(polygon_sources)}")
  if pixel_polygon:
    print(f"Полигонов в пиксельных координатах (нормализованы по метаданным размера): {pixel_polygon}")
  if pixel_bbox:
    print(f"Боксов в пиксельных координатах (нормализованы по метаданным размера): {pixel_bbox}")
  if mask_stats["mask_polygons"]:
    print(
      f"Полигонов из масок: {mask_stats['mask_polygons']}"
      f" (мульти-контуров: {mask_stats['mask_multi_contour']},"
      f" обрезано по краю кадра: {mask_stats['mask_clipped']},"
      f" вырожденных контуров: {mask_stats['маска вырождена (контур < 3 точек)']})"
    )
    if polygon_point_counts:
      print(f"Точек в полигоне: медиана {statistics.median(polygon_point_counts):.1f}")
  if mask_decode_failures:
    print(f"! Масок, которые не удалось декодировать: {mask_decode_failures}")
    for sample in mask_decode_samples:
      print(f"  форма: {sample}")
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
