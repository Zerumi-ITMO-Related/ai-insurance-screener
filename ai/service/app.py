"""AI-сервис «Честный ущерб»: FastAPI поверх выгруженных ONNX-моделей.

Ответ-service по правилам проекта:
* модели читаются из реестра `ai/exports/*.json`, контракт берётся из сайдкара, а не
  подразумевается (`postprocess.check_sidecar`);
* сервис никогда не выдаёт выдуманное число: нормо-часы и рубли здесь не считаются —
  severity-классификатора нет, площади в м² нет, справочника РСА нет. Поле
  `calculator` всегда `null` с явным списком причин;
* очередь задач — PostgreSQL с `SELECT … FOR UPDATE SKIP LOCKED` (воркеров ровно
  столько, сколько GPU). Здесь приём кадра синхронно: воркеров ноль, один процесс за
  раз, и `/health` это честно отражает.

Два статуса ответов различаются нарочно: модели не поднялись → 503 `ai_unavailable`
(инфраструктура), модели поднялись, но ничего не увидели → 200 со `status=no_damage`
(факт об изображении, а не отказ).
"""

from __future__ import annotations

import hashlib
import os
import threading
import time
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import JSONResponse

from ai.infer.postprocess import (
  ContractError,
  Detection,
  check_sidecar,
  detect,
  open_session,
  read_contract,
)
from ai.service.binding import bind_damages_to_parts

# Корень пакета `ai/`: от него читаются exports/*.onnx и сайтыкары. По умолчанию
# выводится из расположения этого файла — один источник пути, а не два. Контейнер
# задаёт его явно (ai/Dockerfile: AI_PACKAGE_ROOT=/repo/ai).
PACKAGE_ROOT = Path(os.environ.get("AI_PACKAGE_ROOT") or Path(__file__).resolve().parents[1])


def _graph_path(manifest: dict) -> Path:
  """Путь до графа из сайтыкара, применительно к этому пакету.

  Сайдекар пишет путь машины, на которой делалась выгрузка: абсолютный путь бокса
  (`/home/…`) или относительный путь репозитория (`ai/exports/…`). Ни один из них
  не является путём этого пакета, поэтому перебираются кандидаты в фиксированном
  порядке и берёт первый существующий. Назначение при этом не угадывается: роль
  задаётся списком `MANIFESTS`, а контрольная сумма из сайтыкара сверяется с
  найденным файлом — подмена дала бы расхождение, а не тихую подстановку.
  """
  declared = Path(str(manifest.get("onnx") or ""))
  candidates = [declared]
  candidates.append(PACKAGE_ROOT / declared)
  candidates.append(PACKAGE_ROOT.parent / declared)
  if declared.name:
    candidates.append(PACKAGE_ROOT / "exports" / declared.name)
  for candidate in candidates:
    if candidate.is_file():
      return candidate
  raise FileNotFoundError(
    f"граф {declared.name or declared} не найден ни по одному из путей: "
    + ", ".join(str(c) for c in candidates)
  )
CV_CONF = float(os.environ.get("AI_CV_CONF", "0.25"))
CV_NMS_IOU = float(os.environ.get("AI_CV_NMS_IOU", "0.7"))
CV_MAX_BYTES = int(os.environ.get("AI_CV_MAX_BYTES", str(20 * 1024 * 1024)))
CV_ALLOWED_TYPES = {
  "image/jpeg": ".jpg",
  "image/png": ".png",
  "image/webp": ".webp",
}
# Инференс на MacBook Air M1 — один процесс за раз; CoreML даёт drift, CPU детерминирован.
CV_PROVIDERS = [p.strip() for p in os.environ.get("AI_ONNX_PROVIDERS", "CPUExecutionProvider").split(",") if p.strip()]

# Роль → сайдекар экспорта. Имя файла — контракт, а не удобство: подмена ролей местами
# молча отдаёт деталь вместо повреждения.
MANIFESTS = {
  "damage_seg": "exports/damage-seg-onnx.json",
  "parts_seg": "exports/parts-onnx.json",
}

_severity_gap = "severity-классификатора (категория сложности 1/2/3 по приложению 3) нет в реестре экспортов"


class Model:
  """Граф + его сайдекар. `ready` ложно, если контракт не совпал или граф не открылся."""

  def __init__(self, role: str, manifest_rel: str) -> None:
    self.role = role
    self.manifest_path = PACKAGE_ROOT / manifest_rel
    self.session = None
    self.contract = None
    self.classes: list[str] = []
    self.problems: list[str] = []
    self.error: str | None = None
    self.graph_path: str | None = None

  @property
  def ready(self) -> bool:
    return self.session is not None and not self.problems and not self.error

  def load(self) -> None:
    if not self.manifest_path.exists():
      self.error = f"сайдекар не найден: {self.manifest_path}"
      return
    manifest = _read_json(self.manifest_path)
    try:
      onnx_path = _graph_path(manifest)
    except FileNotFoundError as exc:
      self.error = str(exc)
      return
    sha256 = hashlib.sha256(onnx_path.read_bytes()).hexdigest()
    try:
      self.session = open_session(onnx_path, providers=CV_PROVIDERS)
      self.contract = read_contract(self.session)
    except ContractError as exc:
      self.error = str(exc)
      return
    except Exception as exc:  # ORT бросает свой тип: статус обязан быть читаемым, а не 500
      self.error = f"{type(exc).__name__}: {exc}"
      return
    self.classes = list(manifest.get("classes", []))
    self.graph_path = str(onnx_path)
    self.problems = check_sidecar(self.session, manifest, onnx_sha256=sha256)

  def detect(self, image) -> list[Detection]:
    return detect(self.session, image, contract=self.contract, conf=CV_CONF, iou=CV_NMS_IOU)

  def status(self) -> dict:
    return {
      "role": self.role,
      "ready": self.ready,
      "error": self.error,
      "contract_problems": self.problems,
      "classes": self.classes,
      "imgsz": None if self.contract is None else self.contract.imgsz,
      "segmentation": None if self.contract is None else self.contract.segmentation,
    }


class Pipeline:
  """Реестр моделей. Грузится один раз лениво и держит инференс в одном потоке."""

  def __init__(self) -> None:
    self.models = {role: Model(role, manifest) for role, manifest in MANIFESTS.items()}
    self._lock = threading.Lock()
    self._loaded = False

  def ensure_loaded(self) -> None:
    if self._loaded:
      return
    with self._lock:
      if not self._loaded:
        for model in self.models.values():
          model.load()
        self._loaded = True

  def unavailable_reason(self) -> str | None:
    self.ensure_loaded()
    problems = [
      f"{model.role}: {model.error or '; '.join(model.problems)}"
      for model in self.models.values()
      if not model.ready
    ]
    return "; ".join(problems) if problems else None

  def run(self, image, frame_size: tuple[int, int]) -> list:
    """Кадр BGR → связанные наблюдения. Инференс сериализован: один процесс за раз."""
    self.ensure_loaded()
    with self._lock:
      damages = self.models["damage_seg"].detect(image)
      parts = self.models["parts_seg"].detect(image)
    return bind_damages_to_parts(
      damages, parts, frame_size,
      self.models["damage_seg"].classes, self.models["parts_seg"].classes,
    )


pipeline = Pipeline()

app = FastAPI(
  title="Честный ущерб — AI-сервис",
  version="0.1.0",
  description="CV-этапы [0..3] над ONNX-экспортами. Расчёт суммы не выполняется.",
)


@app.exception_handler(ContractError)
async def contract_error_handler(_, exc: ContractError) -> JSONResponse:
  return JSONResponse(status_code=503, content={"error": {"code": "ai_contract", "message": str(exc)}})


@app.get("/health")
def health() -> dict:
  """Готовность по факту: грузит модели при первом запросе и печатает расхождения."""
  pipeline.ensure_loaded()
  return {
    "status": "ok" if all(model.ready for model in pipeline.models.values()) else "degraded",
    "models": [model.status() for model in pipeline.models.values()],
    "providers": CV_PROVIDERS,
    "gaps": [
      _severity_gap,
      "калибровки пиксель → м² по масштабной линейке (приложение 1) нет — площадь в м² не отдаётся",
      "справочника средней стоимости ЗЧ, материалов и нормо-часа (гл. 6, РСА) нет — рублей нет",
    ],
  }


@app.post("/analyze")
async def analyze(file: UploadFile = File(...)) -> JSONResponse:
  """Один кадр → наблюдения CV. Нормо-часы и рубли не возвращаются никогда."""
  content_type = (file.content_type or "").lower()
  if content_type not in CV_ALLOWED_TYPES:
    raise HTTPException(
      status_code=415,
      detail={"code": "unsupported_media_type",
              "message": f"принимаются image/jpeg, image/png, image/webp, получено {content_type or 'без content-type'}"},
    )

  payload = await file.read(CV_MAX_BYTES + 1)
  await file.close()
  if len(payload) > CV_MAX_BYTES:
    raise HTTPException(status_code=413,
                        detail={"code": "file_too_large", "message": f"лимит {CV_MAX_BYTES} байт"})

  import cv2  # локальный импорт: /health не требует OpenCV, если моделей нет

  image = cv2.imdecode(_to_bgr(payload, content_type), cv2.IMREAD_COLOR)
  if image is None:
    raise HTTPException(status_code=422,
                        detail={"code": "undecodable_image", "message": "кадр не декодирован"})
  frame_size = (int(image.shape[1]), int(image.shape[0]))

  reason = pipeline.unavailable_reason()
  if reason is not None:
    raise HTTPException(status_code=503,
                        detail={"code": "ai_unavailable", "message": reason})

  started = time.perf_counter()
  observations = pipeline.run(image, frame_size)
  elapsed_ms = round((time.perf_counter() - started) * 1000, 1)

  status = "ok" if observations else "no_damage"
  findings: list[str] = []
  if not observations:
    findings.append("детектор повреждений не нашёл ни одного объекта выше порога "
                    f"{CV_CONF} — это факт об изображении, а не отказ сервиса")
  for observation in observations:
    if observation.part_status != "assigned":
      findings.append(f"повреждение «{observation.damage_class}» не привязано к детали: "
                      f"{observation.unresolved_reason} "
                      f"(доля на детали {observation.containment}, IoU {observation.iou})")

  return JSONResponse({
    "status": status,
    "image": {
      "width": frame_size[0],
      "height": frame_size[1],
      "content_type": content_type,
      "sha256": hashlib.sha256(payload).hexdigest(),
    },
    "observations": [_as_dict(observation) for observation in observations],
    "calculator": None,
    "calculator_blockers": [
      _severity_gap,
      "площадь в кв. м не отдаётся: калибровки пиксель → м² по масштабной линейке нет",
      "справочника средней стоимости ЗЧ, материалов и нормо-часа (гл. 6, РСА) нет",
    ],
    "findings": findings,
    "timing_ms": elapsed_ms,
    "disclaimer": "Оценка ориентировочная и требует проверки экспертом; автоматическое "
                  "решение о выплате сервис не принимает.",
  })


def _to_bgr(payload: bytes, content_type: str):
  """Байты → BGR. WebP читается cv2; PNG/JPEG — тоже, расхождений по каналу нет."""
  import numpy as np

  return np.frombuffer(payload, dtype=np.uint8)


def _read_json(path: Path) -> dict:
  import json

  with path.open(encoding="utf-8") as handle:
    return json.load(handle)


def _json_number(value, digits: int | None = 4):
  """Граница ответа: скаляры numpy (np.float32, np.int64) не сериализуются в JSON.

  Числа наблюдения обязаны уходить из сервиса python-типами, иначе кадр с
  находкой даёт 500 вместо отчёта.
  """
  if value is None:
    return None
  if hasattr(value, "item"):
    value = value.item()
  if isinstance(value, bool) or isinstance(value, int):
    return value
  return round(float(value), digits)


def _as_dict(observation) -> dict:
  return {
    "damage_class": observation.damage_class,
    "damage_score": _json_number(observation.damage_score),
    "part": observation.part,
    "part_score": _json_number(observation.part_score),
    "part_status": observation.part_status,
    "unresolved_reason": observation.unresolved_reason,
    "containment": _json_number(observation.containment),
    "iou": _json_number(observation.iou),
    "overlap_px": _json_number(observation.overlap_px, 0),
    "area_frame_px": _json_number(observation.area_frame_px, 0),
    "area_sqm": observation.area_sqm,
    "frame_ratio": _json_number(observation.frame_ratio),
    "box": {"x": _json_number(observation.box[0], 2), "y": _json_number(observation.box[1], 2),
            "w": _json_number(observation.box[2], 2), "h": _json_number(observation.box[3], 2)},
  }
