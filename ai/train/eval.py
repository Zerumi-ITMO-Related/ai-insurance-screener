"""R5: оценка моделей по классам и confusion matrix.

Метрики нужны по каждому классу, а не «среднее mAP»: на CarDD scratch и crack
история даёт 24–33 и 10–16 соответственно, и именно они решают, годится ли
модель для связки damage×part. Метрики статей получены на чужом домене — на
российских фото они будут ниже, поэтому приемка «метрики измерены», а не число.

Запуск:
  python ai/train/eval.py --task damage   --weights ai/runs/damage/weights/best.pt
  python ai/train/eval.py --task parts    --weights ai/runs/parts/weights/best.pt
  python ai/train/eval.py --task severity --weights ai/weights/severity.pt
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import CARDD_YOLO_DIR, CARPARTS_DIR, RUNS_DIR, SEVERITY_DIR, die, dump_json

DOMAIN_NOTE = "метрики на чужом домене (CarDD/carparts-seg); eval на российских фото клиентов ещё не собран"


def evaluate_yolo(task: str, weights: Path, data: Path, imgsz: int, device: str) -> dict:
  try:
    from ultralytics import YOLO
  except ImportError:
    die("Нужен ultralytics: pip install -r ai/train/requirements.txt")

  model = YOLO(str(weights))
  results = model.val(data=str(data), imgsz=imgsz, device=device, plots=True, verbose=False)
  metric_group = getattr(results, "segment", None) or getattr(results, "box", None)
  if metric_group is None:
    die(f"Ultralytics не вернул метрик для {task}")

  names = results.names if isinstance(results.names, dict) else dict(enumerate(results.names))
  ap50_per_class = getattr(metric_group, "ap50", [])
  ap_per_class = getattr(metric_group, "ap", [])
  per_class = []
  for index, name in sorted(names.items()):
    ap50 = ap50_per_class[index] if index < len(ap50_per_class) else None
    ap = ap_per_class[index] if index < len(ap_per_class) else None
    per_class.append(
      {
        "class": name,
        "ap50": round(float(ap50), 4) if ap50 is not None and ap50 == ap50 else None,
        "ap": round(float(ap), 4) if ap is not None and ap == ap else None,
      }
    )

  confusion = getattr(results, "confusion_matrix", None)
  matrix = getattr(confusion, "matrix", None)
  summary = {
    "task": task,
    "weights": str(weights),
    "data": str(data),
    "imgsz": imgsz,
    "precision": round(float(metric_group.precision), 4),
    "recall": round(float(metric_group.recall), 4),
    "mAP50": round(float(metric_group.map50), 4),
    "mAP50-95": round(float(metric_group.map), 4),
    "per_class": sorted(per_class, key=lambda item: item["class"]),
    "confusion_labels": getattr(confusion, "labels", None),
    "confusion_matrix": matrix.tolist() if matrix is not None and hasattr(matrix, "tolist") else matrix,
    "save_dir": str(getattr(results, "save_dir", "")),
    "note": DOMAIN_NOTE,
  }
  print(f"{task}: mAP50 {summary['mAP50']}, mAP50-95 {summary['mAP50-95']}, P {summary['precision']}, R {summary['recall']}")
  print("По классам (AP@50 / AP):")
  for item in summary["per_class"]:
    print(f"  {item['class']:<16} {item['ap50']} / {item['ap']}")
  weak = [item["class"] for item in summary["per_class"] if (item["ap50"] or 0) < 0.30]
  if weak:
    print(f"! Классы с AP@50 < 0.30: {weak} — для них позиция уйдёт как unresolved/null, а не угадана")
  return summary


def evaluate_severity(weights: Path, data: Path, device: str, batch: int, workers: int) -> dict:
  try:
    import torch
    from torch.utils.data import DataLoader
    from torchvision import transforms
    from torchvision.datasets import ImageFolder
  except ImportError:
    die("Нужен torchvision: pip install -r ai/train/requirements.txt")

  if not torch.cuda.is_available():
    die("CUDA нет: оценка модели с весами выполняется на боксе с RTX 5070 Ti")
  if not weights.exists():
    die(f"Нет {weights}")
  checkpoint = torch.load(weights, map_location="cpu", weights_only=False)
  classes = checkpoint["classes"]
  mean, std = checkpoint.get("mean"), checkpoint.get("std")

  import train_severity as severity_module

  model, _ = severity_module.build_model(checkpoint["backbone"], classes)
  model.load_state_dict(checkpoint["state_dict"])
  model.eval().to(device)

  tf = transforms.Compose(
    [transforms.Resize((checkpoint.get("imgsz", 224), checkpoint.get("imgsz", 224))), transforms.ToTensor(), transforms.Normalize(mean, std)]
  )
  val_dir = data / "val"
  if not val_dir.exists():
    die(f"Нет {val_dir}")
  dataset = ImageFolder(val_dir, tf)
  if sorted(dataset.classes) != sorted(classes):
    die(f"Метки val ({dataset.classes}) не совпадают с обученными ({classes})")

  loader = DataLoader(dataset, batch_size=batch, shuffle=False, num_workers=workers)
  predictions: list[int] = []
  targets: list[int] = []
  with torch.no_grad():
    for images, labels in loader:
      logits = model(images.to(device))
      predictions += logits.argmax(dim=1).cpu().tolist()
      targets += labels.tolist()

  from sklearn.metrics import classification_report, confusion_matrix

  report = classification_report(targets, predictions, target_names=classes, digits=3, zero_division=0)
  summary = {
    "task": "severity",
    "labels": "категории сложности 1/2/3 по приложению 3 Положения ЦБ РФ № 755-П",
    "map_status": checkpoint.get("map_status", "provisional (configs/severity.yaml)"),
    "weights": str(weights),
    "backbone": checkpoint["backbone"],
    "classes": classes,
    "accuracy": round(sum(1 for p, t in zip(predictions, targets) if p == t) / max(len(targets), 1), 4),
    "confusion_matrix": confusion_matrix(targets, predictions).tolist(),
    "classification_report": report,
    "samples": len(targets),
    "note": DOMAIN_NOTE,
  }
  print(f"severity: accuracy {summary['accuracy']} на {summary['samples']} кропах")
  print(report)
  return summary


def main() -> int:
  parser = argparse.ArgumentParser(description="Оценка модели: метрики по классам + confusion matrix")
  parser.add_argument("--task", choices=["damage", "parts", "severity"], required=True)
  parser.add_argument("--weights", required=True)
  parser.add_argument("--data", help="yaml датасета (yolo) или каталог ImageFolder (severity)")
  parser.add_argument("--imgsz", type=int, default=1024)
  parser.add_argument("--batch", type=int, default=128)
  parser.add_argument("--workers", type=int, default=4)
  parser.add_argument("--device", default="0")
  args = parser.parse_args()

  weights = Path(args.weights)
  if args.task == "severity":
    summary = evaluate_severity(weights, Path(args.data or SEVERITY_DIR), args.device if args.device != "0" else "cuda", args.batch, args.workers)
  else:
    default_data = CARDD_YOLO_DIR / "dataset.yaml" if args.task == "damage" else CARPARTS_DIR / "dataset.yaml"
    data = Path(args.data or default_data)
    if not data.exists():
      die(f"Нет {data} — скачай датасет (ai/train/data/download.py) и конвертируй его")
    if weights.exists():
      summary = evaluate_yolo(args.task, weights, data, args.imgsz, args.device)
    else:
      summary = {
        "task": args.task,
        "weights": str(weights),
        "status": "обучение не завершено: best.pt отсутствует, поэтому метрик нет",
        "note": DOMAIN_NOTE,
      }
      print(f"! {summary['status']}")

  dump_json(RUNS_DIR / f"{args.task}-metrics.json", summary)
  return 0


if __name__ == "__main__":
  sys.exit(main())
