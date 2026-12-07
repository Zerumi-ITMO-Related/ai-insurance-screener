"""Экспорт обученной модели в ONNX и контрольный прогон на ONNX Runtime.

Продский инференс решён через ONNX Runtime fp16, поэтому с Train-бокса модель
уезжает не .pt, а .onnx: AGPL-код Ultralytics остаётся в обучении, инференс
изолирован. Экспорт — отдельный шаг после eval, а не часть train.

Запуск:
  python ai/train/export_onnx.py --weights ai/runs/damage/weights/best.pt --name damage
  python ai/train/export_onnx.py --weights ai/runs/parts/weights/best.pt --name parts --imgsz 1024
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import DATA_DIR, EXPORTS_DIR, die, dump_json, ensure_dir, sha256_file

CONF = 0.25


def pick_images(limit: int) -> list[Path]:
  images = sorted(DATA_DIR.glob("**/*.jpg"))[:limit]
  if not images:
    die(f"В {DATA_DIR} нет .jpg для контрольного прогона — сначала download.py")
  return images


def main() -> int:
  parser = argparse.ArgumentParser(description="ONNX-экспорт + контрольный инференс")
  parser.add_argument("--weights", required=True)
  parser.add_argument("--name", required=True, help="имя артефакта: damage / parts")
  parser.add_argument("--imgsz", type=int, default=1024)
  parser.add_argument("--half", action="store_true", help="fp16 (требуется GPU с поддержкой)")
  parser.add_argument("--dynamic", action="store_true", help="динамические размеры входа")
  parser.add_argument("--images", type=int, default=5, help="сколько кадров прогнать для контроля")
  args = parser.parse_args()

  weights = Path(args.weights)
  if not weights.exists():
    die(f"Нет {weights} — сначала обучение (train_damage.py / train_parts.py)")

  try:
    from ultralytics import YOLO
  except ImportError:
    die("Нужен ultralytics: pip install -r ai/train/requirements.txt")

  model = YOLO(str(weights))
  exported = Path(model.export(format="onnx", imgsz=args.imgsz, half=args.half, dynamic=args.dynamic, simplify=True))
  target = ensure_dir(EXPORTS_DIR) / f"{args.name}.onnx"
  shutil.copy2(exported, target)

  report: dict = {
    "name": args.name,
    "weights": str(weights),
    "onnx": str(target),
    "onnx_sha256": sha256_file(target),
    "onnx_bytes": target.stat().st_size,
    "imgsz": args.imgsz,
    "half": args.half,
    "dynamic": args.dynamic,
  }

  try:
    import numpy
    import onnxruntime as ort
  except ImportError:
    report["control_inference"] = "onnxruntime не установлен — экспорт есть, контроль не выполнен"
    print("! " + report["control_inference"])
    dump_json(EXPORTS_DIR / f"{args.name}-onnx.json", report)
    return 0

  session = ort.InferenceSession(str(target), providers=["CPUExecutionProvider"])
  input_name = session.get_inputs()[0].name
  input_dtype = numpy.float16 if "float16" in session.get_inputs()[0].type else numpy.float32
  counts_torch: list[int] = []
  anchors_onnx: list[int | None] = []
  try:
    from ultralytics.data.utils import letterbox
  except ImportError:
    try:
      from ultralytics.utils.ops import letterbox
    except ImportError:
      letterbox = None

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

    output = session.run(None, {input_name: frame})[0]
    class_rows = 4 + len(model.names)
    if output.ndim == 3 and output.shape[1] >= class_rows:
      anchors_onnx.append(int((output[0][4:class_rows, :].max(axis=0) > CONF).sum()))
    else:
      anchors_onnx.append(None)

  report["control_images"] = args.images
  report["detections_torch_after_nms"] = counts_torch
  report["anchor_hits_onnx_before_nms"] = anchors_onnx
  report["note"] = (
    "ONNX-счётчик считает якоря до NMS, поэтому он больше torch-счётчика: сравнивать порядок величин, "
    "а не равенство. Резкое расхождение (0 vs много) — проверка препроцессинга, а не «допустить»."
  )
  dump_json(EXPORTS_DIR / f"{args.name}-onnx.json", report)

  print(f"ONNX: {target} ({report['onnx_bytes'] / 1e6:.1f} MB, sha256 {report['onnx_sha256'][:16]}…)")
  print(f"Контроль на {report['control_images']} кадрах: torch (после NMS) {counts_torch}, onnx якорей (до NMS) {anchors_onnx}")
  return 0


if __name__ == "__main__":
  sys.exit(main())
