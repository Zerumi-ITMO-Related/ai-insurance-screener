"""Экспорт обученной модели в ONNX и контрольный прогон на ONNX Runtime.

Продский инференс решён через ONNX Runtime fp16, поэтому с Train-бокса модель
уезжает не .pt, а .onnx: код Ultralytics остаётся в обучении, рантайм — ONNX Runtime.
Это техническое требование (CPU/MPS на Mac, отделение обучения от инференса), а не
лицензионный изолятор. Экспорт — отдельный шаг после eval, а не часть train.

Рядом с .onnx обязательно лежит `<name>-onnx.json` — это контракт сервиса, а не
отчёт о красоте. В нём записаны имена и формы входов/выходов, dtype, и два
свойства графа, на которых confidence ломается незаметно:
  * `nms_in_graph`  — есть ли NMS внутри графа; если нет, постобработка обязана
    быть на стороне сервиса (иначе каждый кадр отдаёт сотни перекрывающихся боксов);
  * `sigmoid_in_graph` — применён ли sigmoid к scores. У damage-детектора прошлого
    прогона sigmoid был, у parts — нет (значения от −2.49). Один и тот же порог,
    применённый к ним одинаково, даёт разную чувствительность. Значение здесь
    измеряется на реальных кадрах, а не переписывается из документации.

Запуск:
  python ai/train/export_onnx.py --name damage-seg        # ai/weights/damage-seg.pt
  python ai/train/export_onnx.py --name parts --imgsz 1024
  python ai/train/export_onnx.py --weights ai/runs/parts/weights/best.pt --name parts
"""

from __future__ import annotations

import argparse
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import DATA_DIR, EXPORTS_DIR, WEIGHTS_DIR, die, dump_json, ensure_dir, sha256_file  # noqa: E402

CONF = 0.25
DEFAULT_WEIGHTS = {"damage-seg": WEIGHTS_DIR / "damage-seg.pt", "parts": WEIGHTS_DIR / "parts.pt"}
POSTPROCESSING = [
  "letterbox: масштаб и смещение сохранить, а не вычитать из выхода",
  "scores: порог confidence (учитывая sigmoid_in_graph)",
  "xywh в пикселях входа → xyxy",
  "clip по рамке кадра",
  "NMS (если nms_in_graph=false)",
  "обратный пересчёт в координаты исходного кадра через масштаб/смещение letterbox",
  "segmentation: коэффициенты маски × прототипы, обрезка по боксу, порог 0.5 на маску",
]


def pick_images(limit: int) -> list[Path]:
  images = sorted(DATA_DIR.glob("**/*.jpg"))[:limit]
  if not images:
    die(f"В {DATA_DIR} нет .jpg для контрольного прогона — сначала download.py")
  return images


def graph_io(target: Path, session) -> dict:
  """Формы входов/выходов: сначала из графа (onnx), иначе из сессии Runtime."""
  outputs = [{"name": item.name, "shape": list(item.shape), "dtype": item.type} for item in session.get_outputs()]
  inputs = [{"name": item.name, "shape": list(item.shape), "dtype": item.type} for item in session.get_inputs()]
  try:
    import onnx
  except ImportError:
    return {"inputs": inputs, "outputs": outputs, "graph_source": "onnxruntime session"}
  graph = onnx.load(str(target))
  from onnx import TensorProto  # noqa: F401

  def tensor_type(value) -> dict:
    element = value.type.tensor_type
    shape = [dim.dim_value if dim.HasField("dim_value") else (dim.dim_param or None) for dim in element.shape.dim]
    dtype = {1: "float32", 10: "float16", 7: "int64", 6: "int32"}.get(element.elem_type, str(element.elem_type))
    return {"name": value.name, "shape": shape, "dtype": dtype}

  return {
    "inputs": [tensor_type(item) for item in graph.graph.input],
    "outputs": [tensor_type(item) for item in graph.graph.output],
    "graph_source": "onnx graph",
    "opset": graph.opset_import[0].version if graph.opset_import else None,
  }


def main() -> int:
  parser = argparse.ArgumentParser(description="ONNX-экспорт + контрольный инференс + контракт сервиса")
  parser.add_argument("--weights", help=f"веса (по умолчанию {', '.join(f'{k}: {v}' for k, v in DEFAULT_WEIGHTS.items())})")
  parser.add_argument("--name", required=True, help="имя артефакта: damage-seg / parts / severity")
  parser.add_argument("--imgsz", type=int, default=1024)
  parser.add_argument("--half", action="store_true", help="fp16 (через quantize=16; требуется GPU с поддержкой)")
  parser.add_argument("--dynamic", action="store_true", help="динамические размеры входа")
  parser.add_argument(
    "--nms",
    action="store_true",
    help="встроить NMS в граф (nms=True). Без него граф отдаёт сырые якоря, и постобработка — на сервисе",
  )
  parser.add_argument("--images", type=int, default=5, help="сколько кадров прогнать для контроля")
  args = parser.parse_args()

  weights = Path(args.weights or DEFAULT_WEIGHTS.get(args.name, Path("<не задано>")))
  if not weights.exists():
    die(f"Нет {weights} — сначала обучение (train_damage.py / train_parts.py)")

  try:
    from ultralytics import YOLO
  except ImportError:
    die("Нужен ultralytics: pip install -r ai/train/requirements.txt")

  model = YOLO(str(weights))
  export_options: dict = {"imgsz": args.imgsz, "dynamic": args.dynamic, "simplify": True}
  if args.half:
    # fp16 только когда он реально запрошен: всегда передаваемый `half` печатал
    # warning в каждом прогоне, а Ultralytics 8.4 помечает его как deprecated —
    # тот же режим задаётся через quantize=16.
    export_options["quantize"] = 16
  if args.nms:
    try:
      exported = Path(model.export(format="onnx", nms=True, **export_options))
    except Exception as error:  # noqa: BLE001
      die(
        f"Ultralytics не смог экспортировать с nms=True: {type(error).__name__}: {error}. "
        "Тогда экспортируй без --nms и реализуй NMS на стороне сервиса — экспорт без NMS "
        "не означает «постобработка не нужна»."
      )
  else:
    exported = Path(model.export(format="onnx", **export_options))

  target = ensure_dir(EXPORTS_DIR) / f"{args.name}.onnx"
  shutil.copy2(exported, target)
  if weights.parent != WEIGHTS_DIR:
    # ai/weights/ в git не попадает, поэтому на свежем клоне бокса каталога нет:
    # в прошлом прогоне экспорт упал здесь с FileNotFoundError уже после экспорта.
    shutil.copy2(weights, ensure_dir(WEIGHTS_DIR) / f"{args.name}.pt")

  report: dict = {
    "name": args.name,
    "weights": str(weights),
    "onnx": str(target),
    "onnx_sha256": sha256_file(target),
    "onnx_bytes": target.stat().st_size,
    "imgsz": args.imgsz,
    "half": args.half,
    "dynamic": args.dynamic,
    "nms_in_graph": args.nms,
    "classes": list(model.names.values()),
    "task": str(model.task),
    "postprocessing_required": POSTPROCESSING if not args.nms else POSTPROCESSING[:1] + POSTPROCESSING[5:],
  }

  try:
    import numpy
    import onnxruntime as ort
  except ImportError:
    report["control_inference"] = "onnxruntime не установлен — экспорт есть, контроль и контракт форм не выполнены"
    print("! " + report["control_inference"])
    dump_json(EXPORTS_DIR / f"{args.name}-onnx.json", report)
    return 0

  session = ort.InferenceSession(str(target), providers=["CPUExecutionProvider"])
  report["contract"] = graph_io(target, session)
  input_name = session.get_inputs()[0].name
  input_dtype = numpy.float16 if "float16" in session.get_inputs()[0].type else numpy.float32

  try:
    from ultralytics.data.utils import letterbox
  except ImportError:
    try:
      from ultralytics.utils.ops import letterbox
    except ImportError:
      letterbox = None

  counts_torch: list[int] = []
  anchors_onnx: list[int | None] = []
  scores_min: float | None = None
  scores_max: float | None = None
  seconds_per_frame: list[float] = []
  class_rows = 4 + len(model.names)

  for image in pick_images(args.images):
    torch_predictions = model.predict(source=str(image), imgsz=args.imgsz, conf=CONF, verbose=False)
    counts_torch.append(len(torch_predictions[0].boxes) if torch_predictions else 0)

    try:
      from PIL import Image

      pil = Image.open(image).convert("RGB")
      if letterbox is not None:
        frame_bgr = letterbox(numpy.asarray(pil)[:, :, ::-1], new_shape=(args.imgsz, args.imgsz), auto=False)[0]
      else:
        frame_bgr = numpy.asarray(pil.resize((args.imgsz, args.imgsz)))[:, :, ::-1]
      frame = frame_bgr.transpose(2, 0, 1).astype(input_dtype)[numpy.newaxis, ...] / 255.0
    except Exception as error:  # noqa: BLE001
      report[f"skip_{image.name}"] = f"{type(error).__name__}: {error}"
      continue

    started = time.perf_counter()
    outputs = session.run(None, {input_name: frame})
    seconds_per_frame.append(round(time.perf_counter() - started, 3))
    output = outputs[0]
    if output.ndim == 3 and output.shape[1] >= class_rows:
      scores = output[0][4:class_rows, :]
      anchors_onnx.append(int((scores.max(axis=0) > CONF).sum()))
      scores_min = float(scores.min()) if scores_min is None else min(scores_min, float(scores.min()))
      scores_max = float(scores.max()) if scores_max is None else max(scores_max, float(scores.max()))
    else:
      anchors_onnx.append(None)

  if scores_min is None:
    report["sigmoid_in_graph"] = "не измерено: выход не похож на [1, 4+классов, якоря]"
  elif scores_min >= 0.0 and scores_max <= 1.0:
    report["sigmoid_in_graph"] = True
  else:
    report["sigmoid_in_graph"] = False
  report["scores_range_on_control_frames"] = [scores_min, scores_max]
  report["inference_seconds_per_frame_cpu2"] = seconds_per_frame
  report["control_images"] = args.images
  report["detections_torch_after_nms"] = counts_torch
  report["anchor_hits_onnx_before_nms"] = anchors_onnx
  report["note"] = (
    "Если nms_in_graph=false, ONNX-счётчик считает якоря до NMS и потому больше torch-счётчика: "
    "сравнивать порядок величин, а не равенство. Резкое расхождение (0 vs много) — проблема препроцессинга, "
    "а не «допустить». Свойства графа (nms/sigmoid) измеряются здесь и читаются сервисом из этого файла."
  )
  dump_json(EXPORTS_DIR / f"{args.name}-onnx.json", report)

  print(f"ONNX: {target} ({report['onnx_bytes'] / 1e6:.1f} MB, sha256 {report['onnx_sha256'][:16]}…)")
  for item in report["contract"]["outputs"]:
    print(f"  выход {item['name']}: {item['shape']} {item['dtype']}")
  print(f"NMS в графе: {report['nms_in_graph']}; sigmoid в графе: {report['sigmoid_in_graph']} (диапазон scores {scores_min}…{scores_max})")
  print(f"Контроль на {report['control_images']} кадрах: torch (после NMS) {counts_torch}, onnx (до NMS) {anchors_onnx}, {seconds_per_frame} с/кадр")
  print(f"Контракт: {EXPORTS_DIR / f'{args.name}-onnx.json'}")
  return 0


if __name__ == "__main__":
  sys.exit(main())
