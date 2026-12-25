"""AI-сервис «Честный ущерб»: FastAPI поверх выгруженных ONNX-моделей.

Ответ-service по правилам проекта:
* модели читаются из реестра `ai/exports/*.json`, контракт берётся из сайдкара, а не
  подразумевается (`postprocess.check_sidecar`);
* сервис никогда не выдаёт выдуманное число: нормо-часы и рубли здесь не считаются —
  площади в м² нет, справочника РСА нет, severity-классификатор опционален (его графа
  может не быть, и тогда категория не отдаётся, а не подставляется). Поле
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
import json
import math
import os
import threading
import time
from dataclasses import replace
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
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

# severity — третья модель конвейера: кроп повреждения → категория сложности 1/2/3 по
# приложению 3. Она опциональна: графа может не быть (на 2026-12-24 нет), и это не
# деградация реестра, а известный пробел — без категории калькулятор не берёт
# нормо-час. Сервис говорит об этом текстом, а не подставляет категорию «на глаз».
SEVERITY_MANIFEST = os.environ.get("AI_SEVERITY_MANIFEST", "exports/severity-onnx.json")
SEVERITY_CLASSES = ("cat1", "cat2", "cat3")
# Формулировки — дословно из seed'а `methodology_complexity_category` (приложение 3):
# severity — категория сложности методики, а не light/moderate/severe.
SEVERITY_DEFINITIONS = {
  "cat1": "несложные деформации на простых (несложно профилированных) поверхностях",
  "cat2": "сложные деформации с образованием складок, вытяжкой металла либо несложные "
          "деформации на профилированных поверхностях",
  "cat3": "сложные деформации с изломом ребер жесткости (при нецелесообразности замены, "
          "применении реставрации или вставки)",
}
# Кроп берётся с запасом по краям коробки по тому же правилу, что и обучающая выборка
# (`ai/train/data/crops_from_yolo.py`): без запаса модель видит кадр, на котором её
# не обучали.
SEVERITY_PAD_RATIO = 0.10
SEVERITY_MIN_SIDE_PX = 24
SEVERITY_IMAGENET_MEAN = (0.485, 0.456, 0.406)
SEVERITY_IMAGENET_STD = (0.229, 0.224, 0.225)
# Ниже этой уверенности категория не отдаётся числом: нормо-час по ней брать нельзя,
# но эксперту видно, что модель предлагала — находка вместо молчания.
SEVERITY_MIN_CONFIDENCE = float(os.environ.get("AI_SEVERITY_CONF", "0.40"))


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


class SeverityModel:
  """Кроп повреждения → категория сложности 1/2/3 (приложение 3).

  Контракт проверяется по форме классификатора, а не детектора: вход 4-мерный с
  3 каналами, выход `[batch, 3]` логитов. Детекционный граф сюда не подходит — он
  даёт 5 или 1184 выходов, и молча принять его значит выдать число из ничего.
  Порядок столбцов выхода и есть категория, поэтому список классов сверяется
  с сайдекаром целиком, а не по длине.
  """

  def __init__(self, manifest_rel: str) -> None:
    self.role = "severity"
    self.manifest_path = PACKAGE_ROOT / manifest_rel
    self.session = None
    self.input_name: str | None = None
    self.input_dtype = None
    self.imgsz: int | None = None
    self.classes: list[str] = []
    self.problems: list[str] = []
    self.error: str | None = None
    self.graph_path: str | None = None
    self.load_seconds: float | None = None
    self.map_status: str | None = None

  @property
  def ready(self) -> bool:
    return self.session is not None and not self.problems and not self.error

  def load(self) -> None:
    if not self.manifest_path.exists():
      self.error = f"сайдекар не найден: {self.manifest_path}"
      return
    manifest = _read_json(self.manifest_path)
    if manifest.get("task") != "classification":
      self.problems.append(
        f"task={manifest.get('task')!r}, а severity — классификатор: граф детектора сюда не годится"
      )
    classes = list(manifest.get("classes") or [])
    if tuple(classes) != SEVERITY_CLASSES:
      self.problems.append(
        f"классы {classes} ≠ {list(SEVERITY_CLASSES)}: порядок столбцов выхода и есть категория"
      )
    # Граф из smoke-чекпоинта — проверка кодового пути, а не модель: реестр не
    # обязан поднимать сеть, которая не обучалась, иначе одна эпоха на синтетике
    # выдала бы категорию сложности и калькулятор взял бы нормо-час по ней.
    if manifest.get("smoke"):
      self.problems.append("граф собран из smoke-чекпоинта (одна эпоха): это проверка пути, не модель")
    if manifest.get("usable") is False:
      self.problems.append("сайдекар помечен usable=false: экспорт не прошёл контроль форм")
    self.map_status = manifest.get("map_status")
    onnx_path = PACKAGE_ROOT / _graph_path(manifest)
    if not onnx_path.exists():
      self.error = f"граф не найден: {onnx_path}"
      return
    declared_sha = manifest.get("onnx_sha256")
    if declared_sha:
      digest = hashlib.sha256(onnx_path.read_bytes()).hexdigest()
      if digest != declared_sha:
        self.error = (
          f"sha256 графа расходится с сайтыкаром: {digest[:16]}… ≠ {declared_sha[:16]}… — "
          "сайдекар описывает другой файл"
        )
        return
    try:
      import onnxruntime as ort
    except ImportError:
      self.error = "onnxruntime не установлен"
      return
    started = time.perf_counter()
    try:
      self.session = ort.InferenceSession(str(onnx_path), providers=CV_PROVIDERS)
    except Exception as exc:  # ORT бросает свой тип: статус обязан быть читаемым, а не 500
      self.error = f"граф не открывается: {type(exc).__name__}: {exc}"
      return
    self.load_seconds = round(time.perf_counter() - started, 2)
    self.graph_path = str(onnx_path)
    self.classes = classes
    self.imgsz = manifest.get("imgsz")
    inputs = self.session.get_inputs()
    outputs = self.session.get_outputs()
    if len(inputs) != 1 or len(outputs) != 1:
      self.problems.append(f"у классификатора один вход и один выход, а граф даёт {len(inputs)} и {len(outputs)}")
      return
    input_shape = list(inputs[0].shape)
    if len(input_shape) != 4:
      self.problems.append(f"вход графа {input_shape}, а классификатора — [batch, 3, H, W]")
    elif isinstance(input_shape[1], int) and input_shape[1] != 3:
      self.problems.append(f"каналов входа {input_shape[1]}, а должно быть 3")
    output_shape = list(outputs[0].shape)
    if len(output_shape) != 2 or (isinstance(output_shape[1], int) and output_shape[1] != len(SEVERITY_CLASSES)):
      self.problems.append(
        f"выход графа {output_shape}, а классификатора — [batch, {len(SEVERITY_CLASSES)}] логитов категорий"
      )
    self.input_name = inputs[0].name
    import numpy

    self.input_dtype = numpy.float16 if "float16" in inputs[0].type else numpy.float32
    if self.problems:
      self.error = "; ".join(self.problems)
      self.session = None

  def predict(self, image, box: tuple[float, float, float, float]) -> tuple[dict | None, str | None]:
    """Категория по кропу повреждения, либо причина, почему категории нет."""
    if self.session is None:
      return None, "граф не загружен"
    x0, y0, width, height = box
    pad_x, pad_y = width * SEVERITY_PAD_RATIO, height * SEVERITY_PAD_RATIO
    left, top = max(0, int(x0 - pad_x)), max(0, int(y0 - pad_y))
    right = min(image.shape[1], int(x0 + width + pad_x))
    bottom = min(image.shape[0], int(y0 + height + pad_y))
    if right - left < SEVERITY_MIN_SIDE_PX or bottom - top < SEVERITY_MIN_SIDE_PX:
      return None, f"кроп {right - left}×{bottom - top} px меньше {SEVERITY_MIN_SIDE_PX} px"
    try:
      import numpy
      from PIL import Image

      rgb = numpy.asarray(image[top:bottom, left:right])[:, :, ::-1]
      frame = Image.fromarray(rgb).resize((self.imgsz, self.imgsz))
      mean = numpy.array(SEVERITY_IMAGENET_MEAN, dtype=numpy.float32)
      std = numpy.array(SEVERITY_IMAGENET_STD, dtype=numpy.float32)
      tensor = ((numpy.asarray(frame).astype(numpy.float32) / 255.0 - mean) / std)
      tensor = tensor.transpose(2, 0, 1)[numpy.newaxis, ...].astype(self.input_dtype)
      logits = self.session.run(None, {self.input_name: tensor})[0]
    except Exception as exc:  # noqa: BLE001 — отказ инференса не должен рвать разбор кадра
      return None, f"инференс не выполнен: {type(exc).__name__}: {exc}"
    shift = float(logits.max())
    weights = numpy.exp(numpy.asarray(logits, dtype=numpy.float32) - shift)
    probabilities = weights / weights.sum()
    index = int(probabilities.argmax())
    category = SEVERITY_CLASSES[index]
    confidence = round(float(probabilities[index]), 4)
    if confidence < SEVERITY_MIN_CONFIDENCE:
      return None, f"уверенность {confidence} ниже порога {SEVERITY_MIN_CONFIDENCE}"
    return {
      # «category» — число 1/2/3, а не имя класса: калькулятор ищет строку
      # methodology_complexity_category по номеру категории. Имя класса и
      # формулировка источника идут рядом для аудита позиции.
      "category": index + 1,
      "class": category,
      "definition": SEVERITY_DEFINITIONS[category],
      "confidence": confidence,
      "probabilities": [round(float(value), 4) for value in probabilities],
    }, None

  def status(self) -> dict:
    return {
      "role": self.role,
      "ready": self.ready,
      "error": self.error,
      "contract_problems": self.problems,
      "classes": self.classes,
      "imgsz": self.imgsz,
      # Карта «класс датасета → категория сложности» provisional до человеческой
      # сверки: статус категории обязан быть виден в аудите позиции, а не только
      # в заметках.
      "map_status": self.map_status,
      "min_confidence": SEVERITY_MIN_CONFIDENCE,
    }


class Pipeline:
  """Реестр моделей. Грузится один раз лениво и держит инференс в одном потоке."""

  def __init__(self) -> None:
    self.models = {role: Model(role, manifest) for role, manifest in MANIFESTS.items()}
    self.severity = SeverityModel(SEVERITY_MANIFEST)
    self._lock = threading.Lock()
    self._loaded = False

  def ensure_loaded(self) -> None:
    if self._loaded:
      return
    with self._lock:
      if not self._loaded:
        for model in self.models.values():
          model.load()
        # severity грузится рядом и не блокирует конвейер: его отсутствие — пробел
        # методики в отчёте, а не отказ сервиса.
        self.severity.load()
        self._loaded = True

  def severity_gap(self) -> str | None:
    """Текст пробела, пока категории сложности нет; `None`, когда граф поднят."""
    if self.severity.ready:
      return None
    return (
      "severity-классификатора (категория сложности 1/2/3 по приложению 3) нет: "
      f"{self.severity.error or '; '.join(self.severity.problems)}"
    )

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
      observations = bind_damages_to_parts(
        damages, parts, frame_size,
        self.models["damage_seg"].classes, self.models["parts_seg"].classes,
      )
      from dataclasses import replace

      for index, observation in enumerate(observations):
        if not self.severity.ready:
          observations[index] = replace(
            observation,
            severity_reason=self.severity.error or "; ".join(self.severity.problems),
          )
          continue
        verdict, reason = self.severity.predict(image, observation.box)
        if verdict is None:
          observations[index] = replace(observation, severity_reason=reason)
          continue
        observations[index] = replace(
          observation,
          severity=verdict["category"],
          severity_confidence=verdict["confidence"],
          severity_definition=verdict["definition"],
        )
    return observations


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
    # severity в `status` не входит: без неё конвейер работает и честно говорит пробел.
    "severity_ready": pipeline.severity.ready,
    "models": [*[model.status() for model in pipeline.models.values()], pipeline.severity.status()],
    "providers": CV_PROVIDERS,
    "gaps": [x for x in [
      pipeline.severity_gap(),
      "калибровки пиксель → м² по масштабной линейке (приложение 1) нет — площадь в м² не отдаётся",
      "справочника средней стоимости ЗЧ, материалов и нормо-часа (гл. 6, РСА) нет — рублей нет",
    ] if x is not None],
  }


# Калибровка пиксель → м² по отметке масштабной линейки (приложение 1 к п. 46).
# Потолки совпадают с backend (`ScreeningMultipartParser`): сервис не должен принимать
# то, что бэкенд уже отвергает, и молча считать по нему площадь.
MIN_RULER_CM = 1.0
MAX_RULER_CM = 200.0
MAX_RULER_PX = 20_000
# Ниже 20 px «см на пиксель» берётся по нескольким пикселям: площадь маски становится
# функцией одного неверного клика, а не измерения.
MIN_RULER_PX = 20.0
_RULER_FIELDS = ("lengthCm", "fromX", "fromY", "toX", "toY", "imageWidthPx", "imageHeightPx")


def _ruler_cm_per_px(ruler_json: str | None, frame_size: tuple[int, int]):
  """см на пиксель кадра по полю `ruler`; `(None, причина)` — когда применить нельзя.

  Концы отмечены в пикселях исходного снимка, и `area_frame_px` измерен в том же
  исходном кадре (`image.width`/`image.height` ответа), поэтому пересчёта в
  letterbox-поле нет: калибровка либо относится к этому кадру, либо снимается.
  Расхождение размеров — другой снимок или поворот по EXIF, которого cv2 не применяет;
  «привести» коэффициентами значит выдумать площадь.
  """
  if ruler_json is None or not ruler_json.strip():
    return None, None
  try:
    value = json.loads(ruler_json)
  except ValueError:
    return None, "поле ruler не является JSON"
  if not isinstance(value, dict):
    return None, "поле ruler — не объект"
  missing = [name for name in _RULER_FIELDS if value.get(name) is None]
  if missing:
    return None, f"в ruler нет полей: {', '.join(missing)}"
  try:
    length_cm = float(value["lengthCm"])
    from_x = float(value["fromX"])
    from_y = float(value["fromY"])
    to_x = float(value["toX"])
    to_y = float(value["toY"])
    width_px = int(value["imageWidthPx"])
    height_px = int(value["imageHeightPx"])
  except (TypeError, ValueError):
    return None, "значения ruler не читаются как числа"
  if not (MIN_RULER_CM <= length_cm <= MAX_RULER_CM):
    return None, f"длина линейки {length_cm} см вне диапазона {MIN_RULER_CM}…{MAX_RULER_CM} см"
  if width_px <= 0 or height_px > MAX_RULER_PX or height_px <= 0 or width_px > MAX_RULER_PX:
    return None, f"размеры снимка в ruler вне диапазона: {width_px}×{height_px} px"
  if width_px != frame_size[0] or height_px != frame_size[1]:
    return None, (
      f"размеры снимка в ruler {width_px}×{height_px} px не совпадают с кадром "
      f"{frame_size[0]}×{frame_size[1]} px: отметка относится к другому снимку"
    )
  for name, coordinate, edge in (
    ("fromX", from_x, width_px), ("toX", to_x, width_px),
    ("fromY", from_y, height_px), ("toY", to_y, height_px),
  ):
    if not (0 <= coordinate <= edge):
      return None, f"{name}={coordinate} вне кадра {width_px}×{height_px} px"
  span_px = math.hypot(to_x - from_x, to_y - from_y)
  if span_px < MIN_RULER_PX:
    return None, (
      f"отмечено только {span_px:.0f} px линейки — меньше {MIN_RULER_PX:.0f} px, "
      "по такому отрезку см на пиксель не вычисляется"
    )
  return length_cm / span_px, None


def _area_sqm(cm_per_px: float | None, area_frame_px):
  """Площадь маски в кв. м; `None` без калибровки — пиксель без известного размера."""
  if cm_per_px is None or area_frame_px is None or area_frame_px <= 0:
    return None
  return round(area_frame_px * cm_per_px * cm_per_px / 10000.0, 4)


@app.post("/analyze")
async def analyze(
  file: UploadFile = File(...),
  ruler: str | None = Form(None),
) -> JSONResponse:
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
  cm_per_px, ruler_problem = _ruler_cm_per_px(ruler, frame_size)

  reason = pipeline.unavailable_reason()
  if reason is not None:
    raise HTTPException(status_code=503,
                        detail={"code": "ai_unavailable", "message": reason})

  started = time.perf_counter()
  observations = pipeline.run(image, frame_size)
  elapsed_ms = round((time.perf_counter() - started) * 1000, 1)

  # Калибровка применяется здесь, а не в связке: связка знает только пиксели маски,
  # а «см на пиксель» — свойство этого кадра и этого запроса. Без калибровки
  # `area_sqm` остаётся `None` — пиксель без известного размера не превращается в метры.
  if cm_per_px is not None:
    observations = [
      replace(observation, area_sqm=_area_sqm(cm_per_px, observation.area_frame_px))
      for observation in observations
    ]

  status = "ok" if observations else "no_damage"
  findings: list[str] = []
  if not observations:
    findings.append("детектор повреждений не нашёл ни одного объекта выше порога "
                    f"{CV_CONF} — это факт об изображении, а не отказ сервиса")
  if ruler_problem is not None:
    findings.append(f"линейка на снимке отмечена, но калибровка не применена: {ruler_problem}")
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
    "calculator_blockers": [x for x in [
      pipeline.severity_gap(),
      None if cm_per_px is not None else
        "площадь в кв. м не отдаётся: калибровки пиксель → м² по масштабной линейке нет",
      "справочника средней стоимости ЗЧ, материалов и нормо-часа (гл. 6, РСА) нет",
    ] if x is not None],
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
    # Категория сложности по приложению 3; `null` — классификатора нет, кроп мал
    # или уверенность ниже порога. Нормо-час по `null` не берётся.
    "severity": observation.severity,
    "severity_confidence": _json_number(observation.severity_confidence),
    "severity_definition": observation.severity_definition,
    "severity_reason": observation.severity_reason,
    "box": {"x": _json_number(observation.box[0], 2), "y": _json_number(observation.box[1], 2),
            "w": _json_number(observation.box[2], 2), "h": _json_number(observation.box[3], 2)},
  }
