"""R5: оценка моделей по классам и confusion matrix.

Метрики нужны по каждому классу, а не «среднее mAP»: на CarDD scratch и crack
история даёт 24–33 и 10–16 соответственно, и именно они решают, годится ли
модель для связки damage×part. Метрики статей получены на чужом домене — на
российских фото они будут ниже, поэтому приемка «метрики измерены», а не число.

Графики пишутся в `ai/runs/<task>-eval/` (project=RUNS_DIR): без этого
Ultralytics создаёт `runs/detect/val-2` в корне репозитория, и эти ~14 МБ PNG
однажды уже попали в git.

У сегментационной модели две группы метрик: бокс в `results.box`, маски в
`results.seg` (не `segment` — из-за этого имени маски в сайдкаре были записаны
null, хотя прогон их считал). Confusion matrix Ultralytics: строки —
предсказанный класс, столбцы — класс разметки, последняя строка — пропущенные
разметки (FN), последний столбец — предсказания без разметки (FP). На пороге mAP
(0.001) FP-столбец наполняется мусором, поэтому матрица пересчитывается на
`--matrix-conf` отдельным прогоном — и этот прогон обязан идти с plots=True:
без него Ultralytics не заполняет матрицу вовсе (нулевая матрица — не «ноль
ошибок», а незаполненная).

Запуск (вес по умолчанию — ai/weights/<task>.pt):
  python ai/train/eval.py --task damage-seg --weights ai/runs/damage-seg/weights/best.pt
  python ai/train/eval.py --task parts
  python ai/train/eval.py --task severity
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import CARDD_SEG_DIR, CARPARTS_DIR, RUNS_DIR, SEVERITY_DIR, WEIGHTS_DIR, die, dump_json  # noqa: E402

DOMAIN_NOTE = "метрики на чужом домене (CarDD/carparts-seg); eval на российских фото клиентов ещё не собран"
DEFAULT_WEIGHTS = {
  "damage-seg": WEIGHTS_DIR / "damage-seg.pt",
  "parts": WEIGHTS_DIR / "parts.pt",
  "severity": WEIGHTS_DIR / "severity.pt",
}


def evaluate_yolo(task: str, weights: Path, data: Path, imgsz: int, device: str, conf: float, matrix_conf: float) -> dict:
  try:
    from ultralytics import YOLO
  except ImportError:
    die("Нужен ultralytics: pip install -r ai/train/requirements.txt")

  model = YOLO(str(weights))
  results = model.val(
    data=str(data), imgsz=imgsz, device=device, conf=conf, plots=True, project=RUNS_DIR, name=f"{task}-eval", verbose=False
  )
  names = results.names if isinstance(results.names, dict) else dict(enumerate(results.names))
  box_group = getattr(results, "box", None)
  # Метрики масок лежат в атрибуте `seg` (`SegmentMetrics`), не `segment`: в прошлом
  # прогоне отчитались null именно из-за имени. Если имени нет — печатаем то, что
  # Ultralytics реально вернул, а не молча пишем null.
  mask_group = getattr(results, "seg", None)
  main_group = box_group if box_group is not None else mask_group
  if main_group is None:
    die(f"Ultralytics не вернул метрик для {task}: attributes={sorted(vars(results))}")
  if mask_group is None and getattr(model, "task", "") == "segment":
    print(
      f"! сегментационная модель, но группы метрик масок нет: attributes={sorted(vars(results))} "
      "— проверь имя атрибута в ultralytics/utils/metrics.py"
    )

  def per_class_of(group) -> list[dict]:
    ap50_per_class = getattr(group, "ap50", [])
    ap_per_class = getattr(group, "ap", [])
    rows = []
    for index, name in sorted(names.items()):
      ap50 = ap50_per_class[index] if index < len(ap50_per_class) else None
      ap = ap_per_class[index] if index < len(ap_per_class) else None
      rows.append(
        {
          "class": name,
          "ap50": round(float(ap50), 4) if ap50 is not None and ap50 == ap50 else None,
          "ap": round(float(ap), 4) if ap is not None and ap == ap else None,
        }
      )
    return sorted(rows, key=lambda item: item["class"])

  def group_summary(group) -> dict | None:
    if group is None:
      return None
    return {
      "precision": round(float(group.mp), 4),
      "recall": round(float(group.mr), 4),
      "mAP50": round(float(group.map50), 4),
      "mAP50-95": round(float(group.map), 4),
    }

  confusion = getattr(results, "confusion_matrix", None)
  matrix = getattr(confusion, "matrix", None)
  confusion_labels = getattr(confusion, "labels", None) if confusion is not None else None
  if confusion_labels is None and matrix is not None:
    # Без подписей матрица нечитаема: в прошлом прогоне она ушла в JSON без них.
    confusion_labels = list(names.values()) + ["background"]
  # Матрица на пороге mAP (0.001) заполняется мусором: в прошлом прогоне FP-столбец
  # дал 11416 против 1256 разметок, и точность по нему — 8%. Пересчитываем её на
  # пороге обнаружения отдельным прогоном (mAP от этого не меняется).
  matrix_conf = max(conf, matrix_conf)
  if matrix_conf > conf:
    # plots=True обязателен: Ultralytics заполняет матрицу только под ним
    # (engine/validator.py ставит confusion_matrix.enable = bool(args.plots and names),
    # detect/val.py вызывает process_batch только если args.plots). С plots=False
    # процесс no-op, и матрица пришла бы нулевой вместо реальной.
    matrix_results = model.val(
      data=str(data),
      imgsz=imgsz,
      device=device,
      conf=matrix_conf,
      plots=True,
      project=RUNS_DIR,
      name=f"{task}-eval-matrix",
      verbose=False,
    )
    second = getattr(matrix_results, "confusion_matrix", None)
    second_matrix = getattr(second, "matrix", None)
    if second_matrix is not None and float(np.sum(second_matrix)) > 0:
      confusion = second
      matrix = second_matrix
      confusion_labels = getattr(second, "labels", None) or (list(names.values()) + ["background"])
    else:
      # Пустая матрица — не «ноль ошибок»: оставляем первую и говорим об этом.
      print(f"! матрица при conf={matrix_conf} пустая — оставляю матрицу при conf={conf}")
  summary = {
    "task": task,
    "weights": str(weights),
    "data": str(data),
    "imgsz": imgsz,
    "conf": conf,
    "confusion_conf": matrix_conf,
    "precision": round(float(main_group.mp), 4),
    "recall": round(float(main_group.mr), 4),
    "mAP50": round(float(main_group.map50), 4),
    "mAP50-95": round(float(main_group.map), 4),
    "per_class": per_class_of(main_group),
    "mask": group_summary(mask_group),
    "per_class_mask": per_class_of(mask_group) if mask_group is not None else None,
    "confusion_labels": confusion_labels,
    "confusion_matrix": matrix.tolist() if matrix is not None and hasattr(matrix, "tolist") else matrix,
    # Папка прогона с графиками. Раньше ключ назывался `plots`, и потребитель JSON
    # читал путь как флаг; факт записи графиков здесь не спорный — plots=True стоит
    # выше в обоих прогонах.
    "eval_run_dir": str(getattr(results, "save_dir", "")),
    "note": DOMAIN_NOTE,
  }
  print(f"{task}: mAP50 {summary['mAP50']}, mAP50-95 {summary['mAP50-95']}, P {summary['precision']}, R {summary['recall']}")
  if summary["mask"]:
    print(f"маска: mAP50 {summary['mask']['mAP50']}, mAP50-95 {summary['mask']['mAP50-95']}")
  mask_by_class = {item["class"]: item for item in (summary["per_class_mask"] or [])}
  print(f"По классам (AP@50 бокс / AP бокс / AP@50 маска при conf={conf}):")
  for item in summary["per_class"]:
    print(f"  {item['class']:<16} {item['ap50']} / {item['ap']} / {mask_by_class.get(item['class'], {}).get('ap50')}")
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

  # CUDA здесь не спрашивают: accuracy по val/ — маленькая задача, и Mac обязан
  # проверить весь путь R4 целиком (кропы → эпоха → метрики → веса → оценка →
  # экспорт) до того, как пакет уйдёт на бокс. Тяжёлые прогоны — обучение YOLO и
  # полный прогон severity — остаются на боксе по правилу AGENTS.md.
  if torch.cuda.is_available():
    device = torch.device(device)
  else:
    device = torch.device("cpu")
    print("! CPU: проверка кодового пути eval, не продакшен-оценка (продакшен-прогон — на боксе)")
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
    # Чекпоинт smoke (одна эпоха) обязан быть виден в сводке: иначе accuracy
    # одной эпохи читается как метрика полноценной модели.
    "smoke": bool(checkpoint.get("smoke")),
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
  parser.add_argument("--task", choices=["damage-seg", "parts", "severity"], required=True)
  parser.add_argument("--weights", help=f"веса модели (по умолчанию {DEFAULT_WEIGHTS['damage-seg']} и т.д. из ai/weights/)")
  parser.add_argument("--data", help="yaml датасета (yolo) или каталог ImageFolder (severity)")
  parser.add_argument("--imgsz", type=int, default=1024)
  parser.add_argument("--conf", type=float, default=0.001, help="порог для mAP (0.001 — на нём строится кривая точность/полнота)")
  parser.add_argument(
    "--matrix-conf",
    type=float,
    default=0.25,
    help="порог confusion matrix; если выше --conf, матрица пересчитывается отдельным прогоном",
  )
  parser.add_argument("--batch", type=int, default=128)
  parser.add_argument("--workers", type=int, default=4)
  parser.add_argument("--device", default="0")
  parser.add_argument(
    "--metrics-out",
    help="куда положить сводку (по умолчанию ai/runs/<task>-metrics.json). На Mac проверочный прогон"
    " кладут в temp-каталог: синтетическая сводка в ai/runs неотличима от боевой.",
  )
  args = parser.parse_args()

  weights = Path(args.weights or DEFAULT_WEIGHTS[args.task])
  if args.task == "severity":
    summary = evaluate_severity(weights, Path(args.data or SEVERITY_DIR), args.device if args.device != "0" else "cuda", args.batch, args.workers)
  else:
    default_data = CARDD_SEG_DIR / "dataset.yaml" if args.task == "damage-seg" else CARPARTS_DIR / "dataset.yaml"
    data = Path(args.data or default_data)
    if not data.exists():
      die(f"Нет {data} — скачай датасет (ai/train/data/download.py) и конвертируй его")
    if weights.exists():
      summary = evaluate_yolo(args.task, weights, data, args.imgsz, args.device, args.conf, args.matrix_conf)
    else:
      summary = {
        "task": args.task,
        "weights": str(weights),
        "status": "обучение не завершено: best.pt отсутствует, поэтому метрик нет",
        "note": DOMAIN_NOTE,
      }
      print(f"! {summary['status']}")

  dump_json(Path(args.metrics_out or RUNS_DIR / f"{args.task}-metrics.json"), summary)
  return 0


if __name__ == "__main__":
  sys.exit(main())
