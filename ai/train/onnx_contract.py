"""Контракт ONNX для графа, который пришёл без сайдкара.

Экспорт пишет `ai/exports/<name>-onnx.json` сам (export_onnx.py), но граф может
прийти с бокса без контракта: с parts.onnx так и вышло — на боксе его не
переэкспортировали (весов `ai/runs/parts/weights/best.pt` там нет), и сайдекар
остался без секции `contract` и без `nms_in_graph`/`sigmoid_in_graph`. Инференс
обязан читать контракт, а не подразумевать его, поэтому контракт выводится из
самого графа — для этого Ultralytics не нужен, и делается это на Mac.

Что измеримо из графа без Ultralytics:
  * формы и dtype входов/выходов (из графа onnx, иначе из сессии Runtime);
  * `sigmoid_in_graph` — по scores реальных кадров: все значения в [0,1] значит
    sigmoid внутри графа (повторный sigmoid сдвинул бы пороги), отрицательные —
    логиты. Колонки коэффициентов маски (32 канала) в измерение не входят;
  * `nms_in_graph` — false, если output0 это сырая голова якорей: число якорей
    равно сумме (imgsz/stride)² по stride 8/16/32. Граф со встроенным NMS отдаёт
    список детекций, а не сетку якорей.

Имена классов из графа не читаются — их берут из dataset.yaml (--names).

Запуск (на Mac кадры CarDD лежат вне репозитория, датасет — на боксе):
  python ai/train/onnx_contract.py --onnx ai/exports/parts.onnx --names ai/data/carparts-seg/dataset.yaml
  python ai/train/onnx_contract.py --onnx ai/exports/parts.onnx --images <каталог .jpg> --conf 0.25
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import EXPORTS_DIR, die, dump_json, sha256_file  # noqa: E402
from export_onnx import POSTPROCESSING, graph_io  # noqa: E402
from infer.postprocess import DEFAULT_CONF, letterbox, open_session, probe_scores, read_contract  # noqa: E402

STRIDES = (8, 16, 32)
"""Шаги головы YOLO: Ultralytics отдаёт якоря на 1/8, 1/16 и 1/32 входа."""
IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png")


def anchor_count(imgsz: int) -> int:
  return sum((imgsz // stride) ** 2 for stride in STRIDES)


def nms_in_graph(contract, anchors: int) -> tuple[bool, str]:
  """False, если выход — сетка якорей; True только для графа со списком детекций."""
  if anchors == anchor_count(contract.imgsz):
    return False, f"output0 — сетка якорей {anchors} = сумма (imgsz/stride)² по {STRIDES}: NMS вне графа"
  return True, f"output0 отдаёт {anchors} строк, сетки якорей {anchor_count(contract.imgsz)} нет — NMS внутри графа"


def read_names(dataset_yaml: Path) -> list[str]:
  payload = yaml.safe_load(dataset_yaml.read_text(encoding="utf-8")) or {}
  names = payload.get("names")
  if isinstance(names, dict):
    return [str(names[key]) for key in sorted(names)]
  if isinstance(names, list):
    return [str(name) for name in names]
  die(f"в {dataset_yaml} нет секции names — классы не сопоставимы с графом")
  return []  # die не возвращает


def measure_scores(session, contract, frames: list[Path], conf: float) -> dict:
  """Scores на реальных кадрах: диапазон, признак sigmoid, сколько якорей выше порога."""
  minimum: float | None = None
  maximum: float | None = None
  hits: list[int] = []
  for image_path in frames:
    frame = cv2.imread(str(image_path))
    if frame is None:
      continue
    blob, _ = letterbox(frame, contract.imgsz)
    observed = probe_scores(session, contract, blob=blob)
    minimum = observed["min"] if minimum is None else min(minimum, observed["min"])
    maximum = observed["max"] if maximum is None else max(maximum, observed["max"])
    scores = np.asarray(session.run(None, {contract.input_name: blob})[0])[0][4 : 4 + contract.n_classes]
    hits.append(int((scores.max(axis=0) > conf).sum()))
  if minimum is None:
    die(f"ни один кадр из {len(frames)} не прочитался — scores измерить нельзя")
  return {
    "frames": len(frames),
    "min": minimum,
    "max": maximum,
    "in_unit_interval": bool(minimum >= 0.0 and maximum <= 1.0),
    "anchor_hits_above_conf": hits,
    "conf": conf,
  }


def main() -> int:
  parser = argparse.ArgumentParser(description="Вывести ONNX-контракт из графа и дописать его в сайдекар")
  parser.add_argument("--onnx", required=True, help="путь к .onnx")
  parser.add_argument("--names", default="", help="dataset.yaml с классами этого графа (из графа имена не читаются)")
  parser.add_argument("--images", default="", help="каталог кадров для измерения scores")
  parser.add_argument("--conf", type=float, default=DEFAULT_CONF, help=f"порог для счётчика якорей (по умолчанию {DEFAULT_CONF})")
  parser.add_argument("--limit", type=int, default=5, help="сколько кадров прогнать")
  parser.add_argument("--providers", default="CPUExecutionProvider", help="провайдеры ONNX Runtime через запятую")
  parser.add_argument("--dry-run", action="store_true", help="показать контракт, не записывая сайдекар")
  args = parser.parse_args()

  onnx_path = Path(args.onnx)
  if not onnx_path.is_file():
    die(f"ONNX не найден: {onnx_path}")

  providers = [item.strip() for item in args.providers.split(",") if item.strip()]
  session = open_session(onnx_path, providers=providers)
  contract = read_contract(session)
  nms_flag, nms_reason = nms_in_graph(contract, int(session.get_outputs()[0].shape[-1]))

  sidecar_path = EXPORTS_DIR / f"{onnx_path.stem}-onnx.json"
  sidecar: dict = json.loads(sidecar_path.read_text(encoding="utf-8")) if sidecar_path.is_file() else {}
  if sidecar.get("onnx_sha256") and sidecar["onnx_sha256"] != sha256_file(onnx_path):
    die(f"сайдекар {sidecar_path} описывает другой файл: sha256 {sidecar['onnx_sha256'][:16]}… ≠ {sha256_file(onnx_path)[:16]}…")

  report = sidecar
  report.setdefault("name", onnx_path.stem)
  report["onnx"] = str(onnx_path)
  report["onnx_sha256"] = sha256_file(onnx_path)
  report["onnx_bytes"] = onnx_path.stat().st_size
  report["imgsz"] = contract.imgsz
  report["task"] = "segment" if contract.segmentation else "detect"
  report["nms_in_graph"] = nms_flag
  report["nms_check"] = nms_reason
  report["contract"] = graph_io(onnx_path, session)
  report.setdefault("postprocessing_required", POSTPROCESSING if not nms_flag else POSTPROCESSING[:1] + POSTPROCESSING[5:])

  if args.names:
    names = read_names(Path(args.names))
    if len(names) != contract.n_classes:
      die(f"{args.names} даёт {len(names)} классов, граф — {contract.n_classes}")
    report["classes"] = names

  if args.images:
    images_dir = Path(args.images)
    frames = sorted(path for path in images_dir.rglob("*") if path.suffix.lower() in IMAGE_SUFFIXES)[: args.limit]
    if not frames:
      die(f"в {images_dir} нет изображений — sigmoid_in_graph останется не измеренным")
    observed = measure_scores(session, contract, frames, args.conf)
    report["sigmoid_in_graph"] = observed["in_unit_interval"]
    report["scores_range_on_control_frames"] = [observed["min"], observed["max"]]
    report["control_images"] = observed["frames"]
    report["anchor_hits_onnx_before_nms"] = observed["anchor_hits_above_conf"]
    report["sigmoid_check"] = (
      f"scores {observed['min']:.4f}…{observed['max']:.4f} на {observed['frames']} кадрах "
      + ("— внутри [0,1], sigmoid в графе" if observed["in_unit_interval"] else "— вне [0,1], это логиты")
    )
    if not any(observed["anchor_hits_above_conf"]):
      report["control_frames_note"] = (
        f"на этих кадрах обнаружений выше conf={args.conf} нет — диапазон scores измерен, "
        "качество модели на них не проверяется (для part-детектора кадры должны быть из его датасета)"
      )
  else:
    report["sigmoid_in_graph"] = "не измерено: передайте --images"

  report["contract_source"] = (
    "выведен из графа скриптом ai/train/onnx_contract.py: свойства графа (nms_in_graph, "
    "sigmoid_in_graph) измерены на кадрах, а не переписаны из отчёта экспорта"
  )

  if args.dry_run:
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0
  dump_json(sidecar_path, report)

  print(f"{onnx_path}: {contract.imgsz}×{contract.imgsz}, {contract.n_classes} классов"
        f"{', прототипы маски ' + '×'.join(str(item) for item in contract.protos) if contract.protos else ''}")
  print(f"NMS в графе: {nms_flag} — {nms_reason}")
  print(f"sigmoid в графе: {report['sigmoid_in_graph']} ({report.get('sigmoid_check', 'не измерено')})")
  print(f"якорей выше conf={args.conf}: {report.get('anchor_hits_onnx_before_nms', 'не мерилось')}")
  if report.get("control_frames_note"):
    print("! " + report["control_frames_note"])
  print(f"Контракт: {sidecar_path}")
  return 0


if __name__ == "__main__":
  sys.exit(main())
