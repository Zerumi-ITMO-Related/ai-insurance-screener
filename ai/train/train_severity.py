"""R4: severity-классификатор — мелкий CNN по кропу с обученным только head.

Метки — категория сложности 1/2/3 по приложению 3 Положения ЦБ РФ № 755-П
(cats: cat1/cat2/cat3), НЕ light/moderate/severe: нормо-час берётся из таблицы
«площадь × категория», поэтому CV обязана выдавать ровно категорию.

Карта классов датасета → категории в configs/severity.yaml пока provisional,
поэтому прогон требует явного флага --confirm-provisional-map: метки тяжести
существуют только вместе со справочником методики.

Запуск (на боксе с RTX 5070 Ti):
  python ai/train/train_severity.py --smoke --confirm-provisional-map   # 1 эпоха: пик VRAM и скорость
  python ai/train/train_severity.py --confirm-provisional-map

Имя прогона (--name) задаёт ai/runs/<name>/, ai/runs/<name>-metrics.json и
ai/weights/<name>.pt; smoke берёт <name>-smoke — иначе его эпоха легла бы в
ai/weights/severity.pt, и eval посчитал бы метрики smoke-прогона метриками
полной модели. Метрики полной модели: ai/runs/severity-metrics.json.

--allow-cpu — проверка кодового пути на Mac (цепочка R4 на синтетике до того,
как пакет уйдёт на бокс): training-прогон на M1 по-прежнему запрещён AGENTS.md.
"""

from __future__ import annotations

import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import RUNS_DIR, SEVERITY_CLASSES, SEVERITY_DIR, WEIGHTS_DIR, die, dump_json, ensure_dir  # noqa: E402

IMAGENET_MEAN = (0.485, 0.456, 0.406)
IMAGENET_STD = (0.229, 0.224, 0.225)
# Статус карты «класс датасета → категория» едет в чекпоинте, а не выводится из
# догадок: eval и ONNX-экспорт обязаны говорить то же, что подтвердил прогон
# флагом --confirm-provisional-map.
MAP_STATUS = "provisional (configs/severity.yaml, подтверждено --confirm-provisional-map)"


def build_transforms(imgsz: int):
  from torchvision import transforms

  return transforms.Compose(
    [
      transforms.Resize((imgsz, imgsz)),
      transforms.ToTensor(),
      transforms.Normalize(IMAGENET_MEAN, IMAGENET_STD),
    ]
  )


def build_loaders(data: Path, imgsz: int, batch: int, workers: int):
  import torch
  from torch.utils.data import DataLoader
  from torchvision import transforms
  from torchvision.datasets import ImageFolder

  train_dir, val_dir = data / "train", data / "val"
  if not train_dir.exists() or not val_dir.exists():
    die(f"В {data} нужны подкаталоги train/ и val/ — сделай кропы: python ai/train/data/crops_from_yolo.py")

  found = {d.name for d in train_dir.iterdir() if d.is_dir()}
  unknown = found - set(SEVERITY_CLASSES)
  if unknown:
    die(f"Неизвестные метки в {train_dir}: {sorted(unknown)}. Ожидается {SEVERITY_CLASSES}")
  if not found:
    die(f"{train_dir} пустой")

  train_tf = transforms.Compose(
    [
      transforms.RandomResizedCrop(imgsz, scale=(0.7, 1.0)),
      transforms.ColorJitter(brightness=0.2, contrast=0.2, saturation=0.2),
      transforms.ToTensor(),
      transforms.Normalize(IMAGENET_MEAN, IMAGENET_STD),
    ]
  )
  eval_tf = build_transforms(imgsz)
  # pin_memory имеет смысл только под CUDA; на CPU DataLoader под ней предупреждает.
  pin = torch.cuda.is_available()
  loaders = {
    "train": DataLoader(ImageFolder(train_dir, train_tf), batch_size=batch, shuffle=True, num_workers=workers, pin_memory=pin),
    "val": DataLoader(ImageFolder(val_dir, eval_tf), batch_size=batch, shuffle=False, num_workers=workers, pin_memory=pin),
  }
  counts = Counter(str(label_path.parent.name) for label_path in train_dir.rglob("*.jpg"))
  return loaders, counts


HEAD_PREFIXES = ("fc.", "classifier.")


def build_model(name: str, classes: list[str]):
  """Замораживает backbone и заменяет head на len(classes) выходов."""
  import torch.nn as nn
  from torchvision import models

  model = models.get_model(name, weights="DEFAULT")
  if hasattr(model, "fc"):
    model.fc = nn.Linear(model.fc.in_features, len(classes))
  elif hasattr(model, "classifier"):
    model.classifier[-1] = nn.Linear(model.classifier[-1].in_features, len(classes))
  else:
    die(f"У модели {name} не нашёл head (fc или classifier) — возьми resnet18")

  frozen = 0
  for param_name, parameter in model.named_parameters():
    trainable = param_name.startswith(HEAD_PREFIXES)
    parameter.requires_grad = trainable
    frozen += 0 if trainable else 1
  if frozen == 0:
    die(f"У модели {name} не нашёл замороженных слоёв: head не определён")
  return model, frozen


def main() -> int:
  import argparse

  parser = argparse.ArgumentParser(description="Severity: frozen backbone, обучается только head")
  parser.add_argument("--data", default=str(SEVERITY_DIR))
  parser.add_argument("--model", default="resnet18", help="resnet18 / efficientnet_b0")
  parser.add_argument("--epochs", type=int, default=30)
  parser.add_argument("--batch", type=int, default=128)
  parser.add_argument("--imgsz", type=int, default=224)
  parser.add_argument("--lr", type=float, default=1e-3)
  parser.add_argument("--workers", type=int, default=4)
  parser.add_argument("--device", default="cuda")
  parser.add_argument(
    "--allow-cpu",
    action="store_true",
    help="проверить кодовый путь на CPU (Mac): это не training-прогон — обучение на M1 запрещено AGENTS.md",
  )
  parser.add_argument("--seed", type=int, default=20261207)
  parser.add_argument("--name", default="severity")
  parser.add_argument("--smoke", action="store_true", help="1 эпоха: проверка памяти и скорости")
  parser.add_argument("--confirm-provisional-map", action="store_true")
  args = parser.parse_args()

  if not args.confirm_provisional_map:
    die(
      "Метки severity — категории сложности приложения 3, и их карта сейчас provisional.\n"
      "Подтверди осознанность флагом --confirm-provisional-map (или дождись справочника методики)."
    )

  try:
    import torch  # noqa: F401
    import torchvision  # noqa: F401
  except ImportError:
    die("Нужен torchvision: pip install -r ai/train/requirements.txt")

  torch.manual_seed(args.seed)
  if torch.cuda.is_available():
    device = torch.device(args.device)
  elif args.allow_cpu:
    # Нужен, чтобы цепочка R4 была прогнана целиком до бокса: бокс получает
    # уже проверенный скрипт, а не первый запуск. Это проверка пути (кропы →
    # эпоха → метрики → веса), а не обучение: на MacBook Air M1 обучение
    # запрещено — троттлинг через десятки минут и swap вместо краха.
    device = torch.device("cpu")
    print("! CPU: проверка кодового пути, не обучение (обучение — на боксе с RTX 5070 Ti)")
  else:
    die(
      f"CUDA нет: обучение только на боксе с RTX 5070 Ti (WSL2, torch cu128). "
      "На MacBook Air M1 прогоны не выполняются — там разработка и локальный инференс. "
      "Проверить кодовый путь без CUDA можно флагом --allow-cpu."
    )
  data = Path(args.data)
  loaders, counts = build_loaders(data, args.imgsz, args.batch, args.workers)
  classes = sorted(loaders["train"].dataset.classes)
  if loaders["val"].dataset.classes != classes:
    die(
      f"val/ содержит другие метки, чем train/: {loaders['val'].dataset.classes} vs {classes}."
      " Индексы классов сдвинутся и метрики будут врёт — добавь в val/ снимки каждой категории."
    )
  model, frozen = build_model(args.model, classes)
  model.to(device)

  weights = torch.tensor(
    [counts.get(cls, 0) or 1 for cls in classes], dtype=torch.float32, device=device
  )
  weights = weights.sum() / weights
  criterion = torch.nn.CrossEntropyLoss(weight=weights)
  trainable = [p for p in model.parameters() if p.requires_grad]
  optimizer = torch.optim.Adam(trainable, lr=args.lr)
  scaler = torch.amp.GradScaler(device.type, enabled=device.type == "cuda")

  if args.smoke:
    # Smoke пишется под своим именем: с общим его эпоха легла бы в
    # ai/weights/severity.pt, и eval посчитал бы метрики smoke метриками полной модели.
    args.name = f"{args.name}-smoke"
  epochs = 1 if args.smoke else args.epochs
  best_accuracy = 0.0
  history: list[dict] = []
  peak_gib = 0.0

  for epoch in range(epochs):
    start = time.perf_counter()
    model.train()
    losses: list[float] = []
    for images, labels in loaders["train"]:
      images, labels = images.to(device), labels.to(device)
      optimizer.zero_grad(set_to_none=True)
      with torch.autocast(device_type=device.type, enabled=device.type == "cuda"):
        logits = model(images)
        loss = criterion(logits, labels)
      scaler.scale(loss).backward()
      scaler.step(optimizer)
      scaler.update()
      losses.append(float(loss.item()))

    model.eval()
    correct = total = 0
    predictions: list[int] = []
    targets: list[int] = []
    with torch.no_grad():
      for images, labels in loaders["val"]:
        images = images.to(device)
        logits = model(images)
        batch_predicted = logits.argmax(dim=1).cpu().tolist()
        batch_targets = labels.tolist()
        predictions += batch_predicted
        targets += batch_targets
        correct += sum(1 for p, t in zip(batch_predicted, batch_targets) if p == t)
        total += len(batch_targets)

    accuracy = correct / total if total else 0.0
    if device.type == "cuda":
      peak_gib = max(peak_gib, torch.cuda.max_memory_allocated() / 1024**3)
    if accuracy > best_accuracy:
      best_accuracy = accuracy
      ensure_dir(WEIGHTS_DIR)
      torch.save(
        {
          "state_dict": model.state_dict(),
          "classes": classes,
          "backbone": args.model,
          "imgsz": args.imgsz,
          "mean": IMAGENET_MEAN,
          "std": IMAGENET_STD,
          "map_status": MAP_STATUS,
          "smoke": args.smoke,
        },
        WEIGHTS_DIR / f"{args.name}.pt",
      )
    history.append(
      {"epoch": epoch, "loss": sum(losses) / max(len(losses), 1), "val_accuracy": round(accuracy, 4), "seconds": round(time.perf_counter() - start, 1)}
    )
    print(f"epoch {epoch + 1}/{epochs}: loss {history[-1]['loss']:.4f}, val acc {accuracy:.4f}, {history[-1]['seconds']:.1f} с, пик {peak_gib:.2f} GiB")

  from sklearn.metrics import confusion_matrix, classification_report

  metrics = {
    "task": "severity",
    "labels": "категории сложности 1/2/3 по приложению 3 Положения ЦБ РФ № 755-П",
    "map_status": MAP_STATUS,
    "model": args.model,
    "frozen_parameters": frozen,
    "trainable_parameters": sum(p.numel() for p in trainable),
    "classes": classes,
    "train_counts": dict(counts),
    "best_val_accuracy": round(best_accuracy, 4),
    "peak_vram_gib": round(peak_gib, 2),
    "history": history,
    "confusion_matrix": confusion_matrix(targets, predictions).tolist(),
    "classification_report": classification_report(targets, predictions, target_names=classes, digits=3, zero_division=0),
    "weights": str(WEIGHTS_DIR / f"{args.name}.pt"),
    "smoke": args.smoke,
  }
  dump_json(RUNS_DIR / f"{args.name}-metrics.json", metrics)
  print(metrics["classification_report"])
  print(f"Лучшая точность: {best_accuracy:.4f}; веса: {WEIGHTS_DIR / f'{args.name}.pt'}")
  return 0


if __name__ == "__main__":
  sys.exit(main())
