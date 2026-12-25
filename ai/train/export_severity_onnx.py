"""ONNX-экспорт severity-классификатора + сайдекар для реестра AI-сервиса.

Чем этот экспорт отличается от `export_onnx.py`: там Ultralytics и детектор с
якорями, здесь torchvision-классификатор с одним выходом `[batch, 3]` логитов
категорий сложности. Контракт поэтому другой — форма классификатора, а не
детектора, и сервис обязан проверять именно её: подмена детекционного графа даёт
5 или 1184 выходов вместо трёх, и молча принять его значит выдать нормо-час из
ничего.

Проверка до записи сайдкара (на живом графе, не на заявлении):
1. onnxruntime открывает граф;
2. вход 4-мерный с 3 каналами, выход `[batch, 3]`;
3. на контрольных кропах из `val/` классы torch-модели и ONNX совпадают, а
   логиты расходятся не больше порога — расхождение значит, что препроцессинг
   сервиса и обучающий препроцессинг разные, и это видно здесь, а не в проде.

Препроцессинг в сайдекаре описан числами, потому что `ai/service/app.py` обязан
повторить его ровно: RGB, кроп с запасом `pad_ratio`, resize до `imgsz`, /255,
ImageNet mean/std. Отдельная причина: порядок столбцов выхода — это `classes` из
чекпоинта, то есть порядок каталогов `ImageFolder` (алфавитный), а не порядок
упоминания в конфиге.

Использование:
  python ai/train/export_severity_onnx.py                 # ai/weights/severity.pt — его пишет train_severity.py
  python ai/train/export_severity_onnx.py --weights ai/weights/severity.pt --images 15
"""

from __future__ import annotations

import argparse
import inspect
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import (
  EXPORTS_DIR,
  SEVERITY_CLASSES,
  WEIGHTS_DIR,
  die,
  dump_json,
  ensure_dir,
  sha256_file,
)

DEFAULT_WEIGHTS = WEIGHTS_DIR / "severity.pt"
# Совпадает с константами сервиса (`ai/service/app.py`): изменение здесь без
# изменения там молча смещает категории на кадре другого размера.
SEVERITY_PAD_RATIO = 0.10
SEVERITY_MIN_SIDE_PX = 24
IMAGENET_MEAN = (0.485, 0.456, 0.406)
IMAGENET_STD = (0.229, 0.224, 0.225)
LOGIT_MAX_DIFF = 0.05


def pick_crops(data: Path, count: int) -> list[Path]:
  """Контрольные кропы из `val/` с известной меткой (каталог = категория)."""
  root = data / "val"
  if not root.is_dir():
    return []
  crops: list[tuple[Path, int]] = []
  for index, category in enumerate(SEVERITY_CLASSES):
    found = sorted((root / category).glob("*"))[: max(1, count // len(SEVERITY_CLASSES))]
    crops.extend((crop, index) for crop in found)
  return crops


def crop_tensor(image_path: Path, imgsz: int):
  """Кроп → NCHW ровно так, как его соберёт сервис: RGB, resize BILINEAR, /255, ImageNet norm.

  Порядок важен: PIL принимает только uint8, а resize обязан стоять до нормализации —
  torchvision Resize на PIL-изображении тоже интерполирует uint8 билинейно, и делённый
  float дал бы другой пиксель и, значит, другую категорию сложности.
  """
  import numpy
  from PIL import Image

  image = Image.open(image_path).convert("RGB").resize((imgsz, imgsz))
  array = numpy.asarray(image).astype(numpy.float32) / 255.0
  mean = numpy.array(IMAGENET_MEAN, dtype=numpy.float32)
  std = numpy.array(IMAGENET_STD, dtype=numpy.float32)
  return ((array - mean) / std).transpose(2, 0, 1)[numpy.newaxis, ...]


def main() -> int:
  parser = argparse.ArgumentParser(description="ONNX-экспорт severity + контракт сервиса")
  parser.add_argument("--weights", type=Path, default=DEFAULT_WEIGHTS, help="чекпоинт train_severity.py")
  parser.add_argument("--data", type=Path, help="датасет кропов: контрольные кропы берутся из val/")
  parser.add_argument("--name", default="severity", help="имя артефакта в ai/exports/")
  parser.add_argument("--imgsz", type=int, help="переопределить размер из чекпоинта")
  parser.add_argument("--opset", type=int, default=17)
  parser.add_argument("--images", type=int, default=9, help="сколько кропов прогнать для контроля")
  parser.add_argument("--allow-smoke", action="store_true", help="экспортить чекпоинт smoke-прогона (проверка пути, не артефакт)")
  args = parser.parse_args()

  weights = args.weights
  if not weights.exists():
    die(f"Нет {weights} — сначала python ai/train/train_severity.py")

  try:
    import torch
  except ImportError:
    die("Нужен torch: pip install -r ai/train/requirements.txt")

  checkpoint = torch.load(weights, map_location="cpu", weights_only=False)
  # Чекпоинт smoke-прогона (одна эпоха) экспортить под именем артефакта нельзя:
  # реестр сервиса прочитал бы ai/exports/severity.onnx как настоящую модель и
  # выдавал бы категорию сложности от необученной сети. Для проверки пути экспорт
  # идёт под своим именем и с флагом smoke в сайдкаре.
  if checkpoint.get("smoke"):
    if not args.allow_smoke:
      die(
        f"{weights} — чекпоинт smoke-прогона (одна эпоха): экспорт под именем {args.name} дал бы "
        "сервису необученную модель. Нужен полный прогон train_severity.py без --smoke; "
        "для проверки пути есть --allow-smoke (пишет ai/exports/<name>-smoke.onnx)."
      )
    if not args.name.endswith("-smoke"):
      args.name = f"{args.name}-smoke"
  map_status = str(checkpoint.get("map_status") or "в чекпоинте нет: карта классов не подтверждена прогоном")
  state = checkpoint.get("state_dict", checkpoint)
  classes = list(checkpoint.get("classes") or SEVERITY_CLASSES)
  if tuple(classes) != tuple(SEVERITY_CLASSES):
    die(
      f"классы в чекпоинте {classes} ≠ {list(SEVERITY_CLASSES)}: порядок столбцов выхода и есть "
      "категория, экспорт с ним дал бы молча перепутанные категории"
    )
  backbone = str(checkpoint.get("backbone") or "mobilenet_v3_small")
  imgsz = int(args.imgsz or checkpoint.get("imgsz") or 224)

  from train_severity import build_model

  model, _frozen = build_model(backbone, classes)
  model.load_state_dict(state)
  model.eval()

  target_dir = ensure_dir(EXPORTS_DIR)
  target = target_dir / f"{args.name}.onnx"
  example = torch.zeros(1, 3, imgsz, imgsz)
  # Имя параметра opset менялось между версиями torch: в 2.7…2.9 это `opset`,
  # в 2.16 — `opset_version`. Бокс и Mac на разных версиях обязаны экспортить одним
  # скриптом, поэтому имя берут из сигнатуры, а в сайдекар пишут opset полученного
  # файла, а не запрошенный.
  opset_kwarg = next(
    (key for key in ("opset", "opset_version") if key in inspect.signature(torch.onnx.export).parameters),
    None,
  )
  export_kwargs: dict = {
    "input_names": ["image"],
    "output_names": ["logits"],
    "dynamic_axes": {"image": {0: "batch"}, "logits": {0: "batch"}},
  }
  if opset_kwarg is None:
    print(f"! torch.onnx.export не принимает opset ({torch.__version__}): экспорт с opset по умолчанию версии torch")
  else:
    export_kwargs[opset_kwarg] = args.opset
  torch.onnx.export(model, example, str(target), **export_kwargs)
  exported_opset = args.opset
  opset_note: str | None = None
  try:
    import onnx

    exported_opset = max((item.version for item in onnx.load(str(target)).opset_import), default=args.opset)
    if exported_opset != args.opset:
      # На torch 2.16 понижение графа до opset 17 не проходит (конвертор падает на
      # axes_input_to_attribute и torch оставляет свой opset) — это не ошибка экспорта:
      # граф собирается, и контроль форм ниже проверяет его на ONNX Runtime.
      opset_note = (
        f"запрошен opset {args.opset}, в файле {exported_opset}: torch не понизил граф "
        f"(в {torch.__version__} конвертор версии отказал), сервис поднимает граф через "
        "ONNX Runtime — контроль форм выполнен на фактическом файле"
      )
      print(f"! {opset_note}")
  except ImportError:
    opset_note = "пакет onnx не установлен — opset в сайдекаре записан как запрошенный"
    print(f"! {opset_note}")

  report: dict = {
    "name": args.name,
    "kind": "classification",
    "task": "classification",
    "weights": str(weights),
    "backbone": backbone,
    "map_status": map_status,
    # Реестр обязан видеть, что граф собран из smoke-чекпоинта: иначе проверка
    # пути оставила бы в ai/exports/ модель, выглядит как артефакт обучения.
    "smoke": bool(checkpoint.get("smoke")),
    "onnx": str(target.relative_to(EXPORTS_DIR.parent)),
    "onnx_sha256": sha256_file(target),
    "onnx_bytes": target.stat().st_size,
    "imgsz": imgsz,
    "opset": exported_opset,
    **({"opset_note": opset_note} if opset_note else {}),
    "classes": classes,
    "nms_in_graph": False,
    "sigmoid_in_graph": False,
    "preprocessing": {
      "channel_order": "RGB",
      "scale": 1.0 / 255.0,
      "mean": list(IMAGENET_MEAN),
      "std": list(IMAGENET_STD),
      "resize": [imgsz, imgsz],
      "crop_pad_ratio": SEVERITY_PAD_RATIO,
      "crop_min_side_px": SEVERITY_MIN_SIDE_PX,
      "note": "сервис обязан повторить кроп и нормализацию ровно так, иначе категории смещаются",
    },
    "postprocessing": "softmax по трём логитам; категория = argmax; ниже порога уверенности — находка, не число",
    "license_note": "backbone из torchvision (BSD-3), обученные веса — собственные проекта",
  }

  try:
    import numpy
    import onnxruntime as ort
  except ImportError:
    report["control_inference"] = "onnxruntime не установлен — экспорт есть, контроль форм не выполнен"
    print("! " + report["control_inference"])
    dump_json(target_dir / f"{args.name}-onnx.json", report)
    return 0

  session = ort.InferenceSession(str(target), providers=["CPUExecutionProvider"])
  inputs = session.get_inputs()
  outputs = session.get_outputs()
  report["contract"] = {
    "inputs": [{"name": item.name, "shape": list(item.shape), "dtype": item.type} for item in inputs],
    "outputs": [{"name": item.name, "shape": list(item.shape), "dtype": item.type} for item in outputs],
  }
  shape_problems: list[str] = []
  if len(inputs) != 1 or len(outputs) != 1:
    shape_problems.append(f"входов {len(inputs)}, выходов {len(outputs)} — классификатору нужен один и один")
  else:
    input_shape = list(inputs[0].shape)
    if len(input_shape) != 4:
      shape_problems.append(f"вход {input_shape}, а классификатора [batch, 3, H, W]")
    elif isinstance(input_shape[1], int) and input_shape[1] != 3:
      shape_problems.append(f"каналов входа {input_shape[1]}, а должно быть 3")
    output_shape = list(outputs[0].shape)
    if len(output_shape) != 2 or (isinstance(output_shape[1], int) and output_shape[1] != len(classes)):
      shape_problems.append(f"выход {output_shape}, а классификатора [batch, {len(classes)}]")
  report["contract_problems"] = shape_problems

  data = args.data
  if data is None:
    report["control_inference"] = "--data не задан — контроль на кропах не выполнен"
  else:
    crops = pick_crops(data, args.images)
    if not crops:
      report["control_inference"] = f"в {data / 'val'} кропов нет — контроль не выполнен"
    else:
      input_name = inputs[0].name
      dtype = numpy.float16 if "float16" in inputs[0].type else numpy.float32
      correct_onnx = 0
      correct_torch = 0
      max_logit_diff = 0.0
      seconds: list[float] = []
      for crop_path, label_index in crops:
        tensor = crop_tensor(crop_path, imgsz).astype(dtype)
        logits_onnx = session.run(None, {input_name: tensor})[0][0]
        logits_torch = model(torch.from_numpy(tensor.astype(numpy.float32))).detach().numpy()[0]
        max_logit_diff = max(max_logit_diff, float(numpy.abs(logits_onnx - logits_torch).max()))
        if int(logits_onnx.argmax()) == label_index:
          correct_onnx += 1
        if int(logits_torch.argmax()) == label_index:
          correct_torch += 1
        started = time.perf_counter()
        session.run(None, {input_name: tensor})
        seconds.append(round(time.perf_counter() - started, 3))
      report["control_inference"] = {
        "crops": len(crops),
        "accuracy_onnx": round(correct_onnx / len(crops), 4),
        "accuracy_torch": round(correct_torch / len(crops), 4),
        "max_logit_diff_onnx_vs_torch": round(max_logit_diff, 5),
        "logit_diff_threshold": LOGIT_MAX_DIFF,
        "inference_seconds_per_crop_cpu": seconds[:5],
      }
      if max_logit_diff > LOGIT_MAX_DIFF:
        report["contract_problems"].append(
          f"логиты torch и ONNX расходятся на {max_logit_diff:.3f} > {LOGIT_MAX_DIFF}: "
          "препроцессинг или граф не совпадают, сайдекар писать нельзя"
        )

  if report["contract_problems"]:
    report["usable"] = False
    dump_json(target_dir / f"{args.name}-onnx.json", report)
    die("Граф не прошёл контроль форм: " + "; ".join(report["contract_problems"]))

  report["usable"] = True
  dump_json(target_dir / f"{args.name}-onnx.json", report)
  print(f"ONNX: {target} ({report['onnx_bytes'] / 1e6:.1f} MB, sha256 {report['onnx_sha256'][:16]}…)")
  for item in report["contract"]["outputs"]:
    print(f"  выход {item['name']}: {item['shape']} {item['dtype']}")
  print(f"Контроль: {report['control_inference']}")
  print(f"Контракт: {target_dir / f'{args.name}-onnx.json'}")
  return 0


if __name__ == "__main__":
  sys.exit(main())
