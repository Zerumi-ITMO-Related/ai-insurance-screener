"""Мерка предсказанных масок против разметки: смещение площади и ложные маски.

Считает то, что важно для калькулятора, а не «mAP вообще»:
  - recall/precision на пороге обнаружения — рабочая точка сервиса, а не mAP с val;
  - IoU маски предсказание↔разметка на совпавших экземплярах (медиана и полоса
    p10…p90 — по ней видно, выдержит ли связка damage×part свой порог IoU 0.5);
  - площадь предсказанной маски / площадь маски разметки — медиана и полоса p10…p90
    по классам. Именно полоса, а не медиана, идёт в отчёт: нормо-час берётся из
    площади, и смещение систематическое (по разметке CarDD crack ×1.30 на сетке
    supervision, после поднятия до кадра — широкая полоса, а не сдвиг);
  - ложные маски: сколько обнаружений без парной разметки и какую площадь они
    приносят (ложный crack в 200 px сумму не меняет, ложный dent в четверть кадра — меняет).

Прогон идёт по продающемуся пути: ONNX + ai/infer/postprocess.py, без Ultralytics.
Метрики Ultralytics отвечают на «нашёл ли», а не на «насколько верна площадь»,
поэтому они эту мерку не заменяют.

Запуск на тренировочном боксе (данные там же, граф из ai/exports):
  python ai/train/measure_pred_masks.py --onnx ai/exports/damage-seg.onnx --data ai/data/cardd-seg --split test
  python ai/train/measure_pred_masks.py --onnx ai/exports/parts.onnx --data ai/data/carparts-seg --split val
На кадрах CarDD parts.onnx даёт ноль обнаружений (измерено: max score 0.187) — мерить
его надо на его собственных данных, иначе мерка молча посчитает всё ложным.

Вывод — ai/runs/<onnx>-pred-masks.json.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import CARDD_SEG_DIR, EXPORTS_DIR, RUNS_DIR, die, dump_json, sha256_file  # noqa: E402
from infer.postprocess import (  # noqa: E402
  DEFAULT_CONF,
  DEFAULT_IOU,
  DEFAULT_MASK_THRESHOLD,
  box_iou,
  check_sidecar,
  detect,
  mask_iou,
  open_session,
  read_contract,
)

MIN_MATCH_IOU = 0.5
"""Порог породнения предсказания с разметкой (тот же IoU@0.5, что в mAP50): без
достаточного пересечения боксов сравнивать площади нельзя — это разные объекты."""
IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png")


def read_names(dataset_yaml: Path) -> list[str]:
  payload = yaml.safe_load(dataset_yaml.read_text(encoding="utf-8")) or {}
  names = payload.get("names")
  if isinstance(names, dict):
    return [str(names[key]) for key in sorted(names)]
  if isinstance(names, list):
    return [str(name) for name in names]
  die(f"в {dataset_yaml} нет секции names — классы не сопоставимы с графом")
  return []  # die не возвращает


def gt_from_label(label_path: Path, width: int, height: int) -> list[dict]:
  """Разметка YOLO-seg (`class x1 y1 … xn yn`, нормализованные вершины) → маска кадра и описанный прямоугольник."""
  out: list[dict] = []
  for line in label_path.read_text(encoding="utf-8").splitlines():
    values = [float(item) for item in line.split()]
    if len(values) < 7 or (len(values) - 1) % 2:
      continue
    points = np.array([[values[i] * width, values[i + 1] * height] for i in range(1, len(values), 2)], dtype=np.int32)
    mask = np.zeros((height, width), dtype=np.uint8)
    cv2.fillPoly(mask, [points], 1)
    xs, ys = points[:, 0], points[:, 1]
    out.append({
      "class_index": int(values[0]),
      "mask": mask,
      "box": (float(xs.min()), float(ys.min()), float(xs.max() - xs.min()), float(ys.max() - ys.min())),
    })
  return out


def match(detections: list, gt: list[dict]) -> tuple[list[tuple], list, int]:
  """Жадное сопоставление по убыванию confidence: только тот же класс и IoU боксов ≥ MIN_MATCH_IOU."""
  free = list(range(len(gt)))
  pairs: list[tuple] = []
  false_positives: list = []
  for det in sorted(detections, key=lambda d: -d.score):
    best, best_index, best_iou = None, -1, 0.0
    for index in free:
      candidate = gt[index]
      if candidate["class_index"] != det.class_index:
        continue
      value = box_iou(det.box, candidate["box"])
      if value > best_iou:
        best, best_index, best_iou = candidate, index, value
    if best is None or best_iou < MIN_MATCH_IOU:
      false_positives.append(det)
      continue
    free.remove(best_index)
    pairs.append((det, best, best_iou))
  return pairs, false_positives, len(free)


def p(values: list[float], quantile: float) -> float:
  return float(np.percentile(np.asarray(values, dtype=float), quantile)) if values else 0.0


def main() -> int:
  parser = argparse.ArgumentParser(description="Мерка предсказанных масок против разметки (ONNX, без Ultralytics)")
  parser.add_argument("--onnx", default=str(EXPORTS_DIR / "damage-seg.onnx"), help="путь к ONNX-графу")
  parser.add_argument("--data", default=str(CARDD_SEG_DIR), help="каталог датасета Ultralytics (images/, labels/, dataset.yaml)")
  parser.add_argument("--split", default="test", choices=("train", "val", "test"), help="сплит для мерки")
  parser.add_argument("--conf", type=float, default=DEFAULT_CONF, help=f"порог scores (по умолчанию {DEFAULT_CONF})")
  parser.add_argument("--iou", type=float, default=DEFAULT_IOU, help=f"IoU подавления в NMS (по умолчанию {DEFAULT_IOU})")
  parser.add_argument("--limit", type=int, default=0, help="мерить только первые N кадров — быстрый контроль перед полным прогоном")
  parser.add_argument(
    "--providers",
    default="CPUExecutionProvider",
    help="провайдеры ONNX Runtime через запятую; CPU по умолчанию, чтобы числа были воспроизводимы "
    "(на Mac CoreML подключается сам и меняет и время, и значения)",
  )
  parser.add_argument("--out", default="", help="куда положить JSON (по умолчанию ai/runs/<onnx>-pred-masks.json)")
  args = parser.parse_args()

  onnx_path = Path(args.onnx)
  data_dir = Path(args.data)
  dataset_yaml = data_dir / "dataset.yaml"
  images_dir = data_dir / "images" / args.split
  labels_dir = data_dir / "labels" / args.split
  if not onnx_path.is_file():
    die(f"ONNX не найден: {onnx_path} — на боксе он в ai/exports после экспорта")
  if not images_dir.is_dir() or not labels_dir.is_dir():
    die(f"сплита {args.split} нет в {data_dir}: нужны {images_dir} и {labels_dir}")
  if not dataset_yaml.is_file():
    die(f"{dataset_yaml} отсутствует — классы не сопоставимы с графом")

  names = read_names(dataset_yaml)
  sidecar_path = EXPORTS_DIR / f"{onnx_path.stem}-onnx.json"
  sidecar = json.loads(sidecar_path.read_text(encoding="utf-8")) if sidecar_path.is_file() else {}

  providers = [item.strip() for item in args.providers.split(",") if item.strip()]
  session = open_session(onnx_path, providers=providers)
  contract = read_contract(session)
  if contract.n_classes != len(names):
    die(f"граф отдаёт {contract.n_classes} классов, dataset.yaml — {len(names)}: {onnx_path} не соответствует {data_dir}")
  problems = check_sidecar(session, sidecar, onnx_sha256=sha256_file(onnx_path))
  for problem in problems:
    print(f"расхождение контракта: {problem}")
  if problems:
    die("контракт сайдкара расходится с графом — мерка по такому графу неинтерпретируема")

  frames = sorted(path for path in images_dir.iterdir() if path.suffix.lower() in IMAGE_SUFFIXES)
  if args.limit:
    frames = frames[: args.limit]
  if not frames:
    die(f"в {images_dir} нет изображений")

  per_class: dict[str, dict[str, list[float]]] = defaultdict(lambda: {"box_iou": [], "mask_iou": [], "area_ratio": []})
  fp_area: dict[str, list[float]] = defaultdict(list)
  gt_per_class: dict[str, int] = defaultdict(int)
  fp_frames: dict[str, int] = defaultdict(int)
  gt_count = det_count = fp_count = missed = unreadable = 0
  elapsed = 0.0

  for position, image_path in enumerate(frames):
    frame = cv2.imread(str(image_path))
    if frame is None:
      unreadable += 1
      continue
    height, width = frame.shape[:2]
    label_path = labels_dir / f"{image_path.stem}.txt"
    gt = gt_from_label(label_path, width, height) if label_path.is_file() else []
    gt_count += len(gt)
    for entry in gt:
      if 0 <= entry["class_index"] < len(names):
        gt_per_class[names[entry["class_index"]]] += 1

    started = time.perf_counter()
    detections = detect(session, frame, contract=contract, conf=args.conf, iou=args.iou)
    elapsed += time.perf_counter() - started
    det_count += len(detections)

    pairs, false_positives, unmatched = match(detections, gt)
    for det, truth, box_iou_value in pairs:
      name = names[det.class_index]
      per_class[name]["box_iou"].append(box_iou_value)
      per_class[name]["mask_iou"].append(mask_iou(det.mask, truth["mask"]))
      gt_area = int(truth["mask"].sum())
      per_class[name]["area_ratio"].append(det.area_frame_px / gt_area if gt_area else 0.0)
    for det in false_positives:
      name = names[det.class_index]
      fp_count += 1
      fp_area[name].append(float(det.area_frame_px))
      fp_frames[name] += 1
    missed += unmatched

    if position % 50 == 0:
      print(f"{image_path.name}: предсказаний {len(detections)}, разметки {len(gt)}", flush=True)

  measured = len(frames) - unreadable
  matched_total = sum(len(stats["mask_iou"]) for stats in per_class.values())
  report = {
    "onnx": str(onnx_path),
    "onnx_sha256": sha256_file(onnx_path),
    "dataset": str(data_dir),
    "split": args.split,
    "conf": args.conf,
    "nms_iou": args.iou,
    "mask_threshold": DEFAULT_MASK_THRESHOLD,
    "providers": providers,
    "match_iou": MIN_MATCH_IOU,
    "imgsz": contract.imgsz,
    "segmentation": contract.segmentation,
    "mask_stride": contract.mask_stride if contract.segmentation else None,
    "frames": measured,
    "frames_unreadable": unreadable,
    "gt_instances": gt_count,
    "detections": det_count,
    "matched": matched_total,
    "missed_gt": missed,
    "false_positives": fp_count,
    # Recall/precision на пороге сервиса, а не mAP: на conf 0.001 mAP выше и этой
    # рабочей точки не обещает, а отчёт строится именно на ней.
    "recall_at_conf": round(matched_total / gt_count, 4) if gt_count else None,
    "precision_at_conf": round(matched_total / det_count, 4) if det_count else None,
    "seconds_per_frame": round(elapsed / max(1, measured), 3),
    "classes": {
      name: {
        "gt_instances": gt_per_class[name],
        "matched": len(per_class[name]["mask_iou"]),
        "recall_at_conf": round(len(per_class[name]["mask_iou"]) / gt_per_class[name], 4) if gt_per_class[name] else None,
        "false_positives": len(fp_area[name]),
        "false_positive_frames": fp_frames[name],
        "box_iou_median": round(p(per_class[name]["box_iou"], 50), 4),
        "mask_iou_median": round(p(per_class[name]["mask_iou"], 50), 4),
        "mask_iou_p10": round(p(per_class[name]["mask_iou"], 10), 4),
        "mask_iou_p90": round(p(per_class[name]["mask_iou"], 90), 4),
        "area_ratio_median": round(p(per_class[name]["area_ratio"], 50), 4),
        "area_ratio_p10": round(p(per_class[name]["area_ratio"], 10), 4),
        "area_ratio_p90": round(p(per_class[name]["area_ratio"], 90), 4),
        "false_positive_area_median_px": round(p(fp_area[name], 50), 1),
        "false_positive_area_p90_px": round(p(fp_area[name], 90), 1),
      }
      for name in names
    },
  }
  out_path = Path(args.out) if args.out else RUNS_DIR / f"{onnx_path.stem}-pred-masks.json"
  dump_json(out_path, report)

  print(f"\nкадров {measured}, разметки {gt_count}, предсказаний {det_count}, совпало {report['matched']}, "
        f"пропущено {missed}, ложных {fp_count}, {report['seconds_per_frame']} с/кадр")
  print(f"recall {report['recall_at_conf']}, precision {report['precision_at_conf']} при conf={args.conf}")
  print(f"{'класс':<16} {'GT':>5} {'совпало':>8} {'recall':>7} {'FP':>5} {'IoU маски':>10} {'IoU p10…p90':>15} "
        f"{'площадь/GT':>11} {'площадь p10…p90':>15} {'медиана FP, px':>14}")
  for name in names:
    stats = report["classes"][name]
    recall = "-" if stats["recall_at_conf"] is None else f"{stats['recall_at_conf']:.3f}"
    mask_iou_range = f"[{stats['mask_iou_p10']:.3f}…{stats['mask_iou_p90']:.3f}]"
    area_range = f"[{stats['area_ratio_p10']:.3f}…{stats['area_ratio_p90']:.3f}]"
    print(f"{name:<16} {stats['gt_instances']:>5} {stats['matched']:>8} {recall:>7} "
          f"{stats['false_positives']:>5} {stats['mask_iou_median']:>10.3f} {mask_iou_range:>15} "
          f"{stats['area_ratio_median']:>11.3f} {area_range:>15} "
          f"{stats['false_positive_area_median_px']:>14.0f}")
  print(f"отчёт: {out_path}")
  return 0


if __name__ == "__main__":
  sys.exit(main())
