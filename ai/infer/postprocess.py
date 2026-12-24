"""Постобработка YOLO ONNX вне графа: бокс и маска в координатах кадра.

Модуль — граница между AGPL-кодом Ultralytics и инференсом: здесь нет импортов
ultralytics, только numpy и OpenCV. Он читает выходы графа как есть и собирает
маску сам как «коэффициенты × прототипы».

Контракт измерен на ai/exports/damage-seg.onnx и зафиксирован в сайдкаре
ai/exports/damage-seg-onnx.json:

  output0 [1, 4 + n_classes + 32, n_anchors]
    колонки 0:4 — центр x, y плюс ширина и высота в пикселях letterbox-входа,
      НЕ левый-верхний угол (сдвиг на полразмера, если принять их за угол);
    колонки 4:4+n_classes — scores уже пропущены через sigmoid (min ровно 0.000,
      ни одного значения вне [0,1] во всех трёх экспортированных моделях),
      порог применяется к ним, повторный sigmoid сдвигает пороги незаметно;
    последние 32 колонки — коэффициенты маски, они могут быть отрицательными
      (−3.2…+2.0): это не логиты классов.
  output1 [1, 32, mask_h, mask_w] — прототипы маски, stride = imgsz / mask_w
      (imgsz 1024, mask_ratio 4 → сетка 256×256).

Два правила, которые держатся здесь нарочно:

1. NMS обязан быть здесь: в графе его нет (`nms_in_graph: false`), иначе один
   объект даёт десятки перекрывающихся боксов.
2. Площадь повреждения берётся из маски, поднятой до разрешения кадра
   (`area_frame_px` — единственное число, которое идёт в калькулятор). На сетке
   прототипов площадь ~1/15 площади кадра, и тонкие маски (crack) там систематически
   гуще: по разметке CarDD crack ×1.30, остальные классы ×1.00–1.05.

Проверено на кадрах CarDD против эталонной постобработки Ultralytics (rect=False,
conf 0.25, IoU 0.7): координаты сходятся до долей пикселя, IoU маски 0.965…0.990,
площадь предсказанной маски 0.970…0.990 от площади эталона. Эталонный `predict`
по умолчанию делает прямоугольный letterbox и на тестовом кадре добавлял два ложных
dent с масками 112 913 и 83 795 px — отсюда жёсткий квадратный letterbox здесь:
граф статический 1024×1024, раскладка координат должна совпадать с обучением.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import cv2
import numpy as np

MASK_COEFF_COUNT = 32
PAD_VALUE = 114
DEFAULT_CONF = 0.25
DEFAULT_IOU = 0.7
DEFAULT_MASK_THRESHOLD = 0.5
DEFAULT_MAX_DET = 300


class ContractError(RuntimeError):
  """Граф не соответствует ожидаемому контракту. Текст ошибки печатает фактические
  формы выходов: «формат не поддержан» без того, что код увидел, уже стоил один
  цикл с конвертером разметки."""


@dataclass(frozen=True)
class GraphContract:
  """То, что сервис обязан взять из сайдкара, а не подразумевать."""

  input_name: str
  imgsz: int
  channels: int
  n_classes: int
  protos: tuple[int, int, int] | None

  @property
  def segmentation(self) -> bool:
    return self.protos is not None

  @property
  def mask_stride(self) -> float:
    if self.protos is None:
      raise ContractError("Масок в графе нет, stride неприменим")
    return float(self.imgsz) / float(self.protos[2])


@dataclass(frozen=True)
class FrameGeometry:
  """Обратный ход из letterbox-входа в пиксели кадра."""

  src_w: int
  src_h: int
  scale: float
  pad_x: int
  pad_y: int
  new_w: int
  new_h: int

  def to_frame(self, x: float, y: float) -> tuple[float, float]:
    return (x - self.pad_x) / self.scale, (y - self.pad_y) / self.scale


@dataclass
class Detection:
  class_index: int
  score: float
  box: tuple[float, float, float, float]
  """(x, y, w, h) в пикселях исходного кадра, x/y — левый-верхний угол, уже без letterbox."""
  mask: np.ndarray
  """uint8 0/1 размером с исходный кадр; пустой массив, если модель детекционная."""
  area_frame_px: int
  """Площадь маски в пикселях кадра — то, что считает калькулятор."""
  area_grid_px: int
  """Площадь на сетке прототипов — только диагностика смещения, не вход в расчёт."""


def open_session(path, *, providers: Sequence[str] | None = None):
  """Сессия ONNX Runtime. Импорты ORT здесь, а не на уровне модуля: постобработку
  можно тестировать на готовых массивах без установленной среды инференса."""
  import onnxruntime as ort  # локальный импорт — см. докстринг модуля

  available = ort.get_available_providers()
  chosen = [p for p in (providers or available) if p in available]
  return ort.InferenceSession(str(path), providers=chosen or ["CPUExecutionProvider"])


def read_contract(session) -> GraphContract:
  """Контракт из самого графа. Любое расхождение — ContractError с фактическими формами."""
  inputs = session.get_inputs()
  outputs = session.get_outputs()
  if len(inputs) != 1:
    raise ContractError(f"Ожидался 1 вход, увидели {len(inputs)}: {[i.shape for i in inputs]}")
  shape = inputs[0].shape
  if not isinstance(shape[1], int) or not isinstance(shape[2], int) or not isinstance(shape[3], int):
    raise ContractError(
      "Вход обязан быть статическим [1, 3, imgsz, imgsz] — динамический вход ломает "
      f"раскладку координат: {shape}"
    )
  forms = [tuple(o.shape) for o in outputs]
  channels = outputs[0].shape[1]
  if not isinstance(channels, int):
    raise ContractError(f"Число каналов output0 не фиксировано: {forms[0]}")

  protos = None
  if len(outputs) >= 2:
    proto_shape = outputs[1].shape
    if len(proto_shape) != 4:
      raise ContractError(f"Прототипы маски должны быть [1, 32, h, w], увидели {proto_shape}")
    protos = (int(proto_shape[1]), int(proto_shape[2]), int(proto_shape[3]))
    if protos[0] != MASK_COEFF_COUNT:
      raise ContractError(f"Ожидали {MASK_COEFF_COUNT} прототипов маски, увидели {protos[0]}: {forms}")
    if protos[2] == 0 or protos[1] == 0:
      raise ContractError(f"Пустая сетка прототипов: {protos}")
  elif channels >= 4 + MASK_COEFF_COUNT:
    raise ContractError(
      f"В output0 {channels} каналов, то есть есть 32 коэффициента маски, но второго "
      f"выхода с прототипами нет: {forms}"
    )

  n_classes = channels - 4 - (MASK_COEFF_COUNT if protos else 0)
  if n_classes <= 0:
    raise ContractError(f"Каналов меньше, чем 4 координаты {'+ 32 коэффициента'}: {forms}")
  return GraphContract(inputs[0].name, int(shape[2]), int(channels), n_classes, protos)


def check_sidecar(session, sidecar: dict, *, onnx_sha256: str | None = None) -> list[str]:
  """Сверка сайдкара с графом. Возвращает список расхождений (пусто = контракт совпал).

  Сайдекар — единственный источник контракта для сервиса (правило «инференс читает
  сайдекар, а не подразумевает»), поэтому молча расходиться с ним нельзя.
  """
  contract = read_contract(session)
  problems: list[str] = []
  expected = sidecar.get("imgsz")
  if expected is not None and int(expected) != contract.imgsz:
    problems.append(f"imgsz: сайдекар {expected}, граф {contract.imgsz}")
  if sidecar.get("dynamic") is True:
    problems.append("сайдекар говорит dynamic=true, граф читается как статический")
  if onnx_sha256 is not None and sidecar.get("onnx_sha256") and onnx_sha256 != sidecar["onnx_sha256"]:
    problems.append(f"sha256 файла {onnx_sha256} ≠ сайдекар {sidecar['onnx_sha256']}")
  nms_in_graph = sidecar.get("nms_in_graph")
  if nms_in_graph is True:
    problems.append("сайдекар сообщает nms_in_graph=true — постобработка здесь добавит второй NMS")
  if "sigmoid_in_graph" in sidecar:
    observed = probe_scores(session, contract)
    if sidecar["sigmoid_in_graph"] and not observed["in_unit_interval"]:
      problems.append(
        "сайдекар обещает sigmoid внутри графа, а scores выходят за [0,1]: "
        f"min {observed['min']:.4f} max {observed['max']:.4f} — пороги сдвинутся"
      )
    if not sidecar["sigmoid_in_graph"] and observed["in_unit_interval"]:
      problems.append(
        "сайдекар говорит sigmoid вне графа, а все scores уже в [0,1]: "
        f"max {observed['max']:.4f} — повторный sigmoid недопустим"
      )
  return problems


def probe_scores(session, contract: GraphContract, *, blob: np.ndarray | None = None) -> dict:
  """Измеряет scores на одном кадре: есть ли sigmoid внутри графа фактически."""
  if blob is None:
    blob = np.full((1, 3, contract.imgsz, contract.imgsz), PAD_VALUE / 255.0, dtype=np.float32)
  outputs = session.run(None, {contract.input_name: blob})
  scores = np.asarray(outputs[0])[0][4 : 4 + contract.n_classes]
  return {
    "min": float(scores.min()),
    "max": float(scores.max()),
    "in_unit_interval": bool(scores.min() >= 0.0 and scores.max() <= 1.0),
  }


def letterbox(image: np.ndarray, imgsz: int) -> tuple[np.ndarray, FrameGeometry]:
  """BGR uint8 → (blob RGB CHW float32 0..1, обратная раскладка).

  Жёсткий квадратный letterbox, как на тренировке и в экспорте: масштаб по меньшей
  стороне, центрирование на поле цвета PAD_VALUE. auto=True здесь недопустим —
  он даёт прямоугольный вход и расходится со статическим графом.
  """
  if image.ndim != 3 or image.shape[2] != 3:
    raise ContractError(f"Ожидался кадр BGR формы (H, W, 3), увидели {image.shape}")
  src_h, src_w = int(image.shape[0]), int(image.shape[1])
  if src_w == 0 or src_h == 0:
    raise ContractError(f"Пустой кадр: {image.shape}")
  scale = min(imgsz / src_h, imgsz / src_w)
  new_w, new_h = int(round(src_w * scale)), int(round(src_h * scale))
  pad_x, pad_y = (imgsz - new_w) // 2, (imgsz - new_h) // 2
  resized = cv2.resize(image, (new_w, new_h), interpolation=cv2.INTER_AREA)
  canvas = np.full((imgsz, imgsz, 3), PAD_VALUE, dtype=np.uint8)
  canvas[pad_y : pad_y + new_h, pad_x : pad_x + new_w] = resized
  blob = canvas[:, :, ::-1].transpose(2, 0, 1)[np.newaxis].astype(np.float32) / 255.0
  return blob, FrameGeometry(src_w, src_h, scale, pad_x, pad_y, new_w, new_h)


def _sigmoid(values: np.ndarray) -> np.ndarray:
  return 1.0 / (1.0 + np.exp(-np.clip(values, -40.0, 40.0)))


def _nms_classwise(boxes: np.ndarray, scores: np.ndarray, classes: np.ndarray, iou: float) -> np.ndarray:
  """NMS внутри класса (валидация Ultralytics делает так же): боксы разных деталей
  или разных видов повреждения не подавляют друг друга."""
  keep: list[int] = []
  for cls in np.unique(classes):
    order = np.flatnonzero(classes == cls)
    order = order[np.argsort(-scores[order])]
    while len(order):
      head = int(order[0])
      keep.append(head)
      if len(order) == 1:
        break
      rest = order[1:]
      inter_x = np.maximum(0.0, np.minimum(boxes[head, 2], boxes[rest, 2]) - np.maximum(boxes[head, 0], boxes[rest, 0]))
      inter_y = np.maximum(0.0, np.minimum(boxes[head, 3], boxes[rest, 3]) - np.maximum(boxes[head, 1], boxes[rest, 1]))
      inter = inter_x * inter_y
      area_head = (boxes[head, 2] - boxes[head, 0]) * (boxes[head, 3] - boxes[head, 1])
      area_rest = (boxes[rest, 2] - boxes[rest, 0]) * (boxes[rest, 3] - boxes[rest, 1])
      order = rest[inter / (area_head + area_rest - inter + 1e-9) <= iou]
  return np.array(sorted(keep), dtype=int)


def _mask_for_box(
  grid: np.ndarray,
  box: np.ndarray,
  geometry: FrameGeometry,
  imgsz: int,
  stride: float,
  threshold: float,
) -> tuple[np.ndarray, int, int]:
  """Маска одного обнаружения в пикселях кадра.

  Сетка прототипов кроруется по боксу, поднятому в координатах входа, затем
  интерполируется сначала до размера бокса во входе, потом до кадра. Промежуточный
  шаг нужен из-за letterbox: прямо из кропа в кадр пришлось бы interpolировать
  область с полями-заполнением, и геометрия съехала бы на padding/scale.
  """
  mask_h, mask_w = grid.shape
  x1, y1, x2, y2 = box
  gx1, gy1 = max(0, int(np.floor(x1 / stride))), max(0, int(np.floor(y1 / stride)))
  gx2, gy2 = min(mask_w, int(np.ceil(x2 / stride))), min(mask_h, int(np.ceil(y2 / stride)))
  if gx2 <= gx1 or gy2 <= gy1:
    return np.zeros((geometry.src_h, geometry.src_w), dtype=np.uint8), 0, 0

  crop = grid[gy1:gy2, gx1:gx2]
  area_grid = int((crop > threshold).sum())
  ix, iy = max(0, int(round(x1))), max(0, int(round(y1)))
  tw = min(imgsz - ix, max(1, int(round(x2 - x1))))
  th = min(imgsz - iy, max(1, int(round(y2 - y1))))
  canvas = np.full((imgsz, imgsz), 0.0, dtype=np.float32)
  canvas[iy : iy + th, ix : ix + tw] = cv2.resize(crop, (tw, th), interpolation=cv2.INTER_LINEAR)

  framed = canvas[geometry.pad_y : geometry.pad_y + geometry.new_h, geometry.pad_x : geometry.pad_x + geometry.new_w]
  mask = (cv2.resize(framed, (geometry.src_w, geometry.src_h), interpolation=cv2.INTER_LINEAR) > threshold).astype(np.uint8)
  return mask, int(mask.sum()), area_grid


def detect(
  session,
  image: np.ndarray,
  *,
  contract: GraphContract | None = None,
  conf: float = DEFAULT_CONF,
  iou: float = DEFAULT_IOU,
  mask_threshold: float = DEFAULT_MASK_THRESHOLD,
  max_det: int = DEFAULT_MAX_DET,
) -> list[Detection]:
  """Кадр BGR → обнаружения в координатах кадра (маска — если граф сегментационный).

  Порог `conf` применяется к scores как к уже sigmoid-значениям (см. докстринг).
  Порядок шагов совпадает с проверенным: letterbox → порог → центр-xywh→xyxy →
  clip во входе → NMS по классам → маска → обратная раскладка в кадр.
  """
  contract = contract or read_contract(session)
  blob, geometry = letterbox(image, contract.imgsz)
  outputs = session.run(None, {contract.input_name: blob})
  head = np.asarray(outputs[0])[0].T
  if head.shape[1] != contract.channels:
    raise ContractError(f"output0 дал форму {head.shape}, контракт ждёт {contract.channels} каналов")

  scores_block = head[:, 4 : 4 + contract.n_classes]
  classes = scores_block.argmax(axis=1)
  scores = scores_block.max(axis=1)
  selected = np.flatnonzero(scores >= conf)
  if selected.size == 0:
    return []

  xywh = head[selected, 0:4]
  boxes = np.column_stack(
    [
      xywh[:, 0] - xywh[:, 2] / 2.0,
      xywh[:, 1] - xywh[:, 3] / 2.0,
      xywh[:, 0] + xywh[:, 2] / 2.0,
      xywh[:, 1] + xywh[:, 3] / 2.0,
    ]
  )
  boxes = np.clip(boxes, 0.0, float(contract.imgsz))
  kept = _nms_classwise(boxes, scores[selected], classes[selected], iou)
  if kept.size > max_det:
    kept = kept[np.argsort(-scores[selected[kept]])[:max_det]]

  grid = None
  if contract.segmentation:
    n_protos, mask_h, mask_w = contract.protos
    protos = np.asarray(outputs[1])[0].reshape(n_protos, mask_h * mask_w)
    coeffs = head[selected[kept], 4 + contract.n_classes :]
    grid = _sigmoid(coeffs @ protos).reshape(-1, mask_h, mask_w)

  detections: list[Detection] = []
  for n, pos in enumerate(kept):
    x1, y1, x2, y2 = boxes[pos]
    fx1, fy1 = geometry.to_frame(x1, y1)
    fx2, fy2 = geometry.to_frame(x2, y2)
    # Координаты из letterbox-хода — np.float32: в JSON они не сериализуются, и
    # ответ /analyze падал с 500 ровно на кадрах, где детектор что-то нашёл.
    box = (round(float(fx1), 2), round(float(fy1), 2),
           round(float(fx2 - fx1), 2), round(float(fy2 - fy1), 2))
    if grid is None:
      detections.append(Detection(int(classes[selected[pos]]), float(scores[selected[pos]]), box,
                                  np.zeros((geometry.src_h, geometry.src_w), dtype=np.uint8), 0, 0))
      continue
    mask, area_frame, area_grid = _mask_for_box(
      grid[n], boxes[pos], geometry, contract.imgsz, contract.mask_stride, mask_threshold
    )
    detections.append(Detection(int(classes[selected[pos]]), float(scores[selected[pos]]), box, mask, area_frame, area_grid))
  return detections


def mask_overlap(a: np.ndarray, b: np.ndarray) -> tuple[int, float]:
  """Пересечение двух бинарных масок: (пересекающихся пикселей, IoU).

  Одним проходом: `mask_iou` иначе считает пересечение дважды (для IoU и для
  аудита площади перекрытия) на масках размером с кадр.
  """
  if a.shape != b.shape:
    raise ContractError(f"Маски разных размеров: {a.shape} и {b.shape}")
  one = a == 1
  two = b == 1
  inter = int((one & two).sum())
  union = int((one | two).sum())
  return inter, (inter / union if union else 0.0)


def mask_iou(a: np.ndarray, b: np.ndarray) -> float:
  """IoU двух бинарных масок одного размера — метрика связки damage×part и сверки с разметкой."""
  return mask_overlap(a, b)[1]


def box_iou(a: Sequence[float], b: Sequence[float]) -> float:
  """IoU двух боксов (x, y, w, h)."""
  ax1, ay1 = a[0], a[1]
  bx1, by1 = b[0], b[1]
  inter_x = max(0.0, min(ax1 + a[2], bx1 + b[2]) - max(ax1, bx1))
  inter_y = max(0.0, min(ay1 + a[3], by1 + b[3]) - max(ay1, by1))
  inter = inter_x * inter_y
  union = a[2] * a[3] + b[2] * b[3] - inter
  return inter / union if union > 0 else 0.0
