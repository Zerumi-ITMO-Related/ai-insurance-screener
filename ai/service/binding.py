"""Связка damage × part по маскам — этап [3] CV-конвейера.

Две независимые модели дают «тип повреждения» и «деталь»; пересечение их масок
даёт привязку без разметки пар и без VLM (решение зафиксировано в AGENTS.md).

Правила связки (смысл — из AGENTS.md, метрика изменена по измерению на живом
кадре, см. `CONTAINMENT_THRESHOLD`):
* доля маски повреждения, лежащая на детали (`containment`), строго больше 0,5
  → деталь присваивается;
* повреждение пересекает две детали с одинаковой долей покрытия → `unresolved`
  с явной причиной; при разных долях выбирается большая, а площадь перекрытия —
  только tie-break;
* пересечения нет или доля не выше порога → `unresolved`; калькулятор по такой
  позиции обязан вернуть `null` с finding, а не первую деталь подряд.

IoU остаётся в наблюдении: он нужен для сверки связки с разметкой, но выбирать
деталь по нему нельзя — деталь всегда больше лежащего на ней повреждения.

Чего здесь нет: категория сложности (1/2/3 по приложению 3) не определяется —
severity-классификатора в репозитории нет, а без него нормо-час не выбирается.
Площадь отдаётся в пикселях маски кадра, а `area_sqm` здесь всегда `None`: связка
знает только пиксели. Кв. м появляются в `/analyze`, когда кадр пришёл с отметкой
масштабной линейки (приложение 1 к п. 46), — без калибровки пиксель не метр.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from ai.infer.postprocess import Detection, mask_overlap

CONTAINMENT_THRESHOLD = 0.5
"""Порог доли маски повреждения, лежащей на детали.

Связка damage × part обязана отвечать на вопрос «повреждение НА какой детали»,
а IoU на него не отвечает: маска детали — вся деталь, маска повреждения — её
кусок. Измерено на живом кадре через `/analyze`: «scratch» 551 px на front_bumper
дал containment 1,0 при IoU 0,0153 (маска детали ≈36 000 px следует из IoU), «dent»
3308 px на front_bumper — containment 1,0 при IoU 0,0406. Порог по IoU привязывал
такое повреждение только если оно сопоставимо с деталью, то есть почти никогда;
порог по доле привязывает ровно там, где повреждение лежит.
"""
PART_STATUS_ASSIGNED = "assigned"
PART_STATUS_UNRESOLVED = "unresolved"
REASON_NO_PARTS = "no_part_detections"
REASON_NO_INTERSECTION = "no_intersection"
REASON_BELOW_THRESHOLD = "containment_below_threshold"
REASON_EQUAL_OVERLAP = "equal_overlap_area"
REASON_EMPTY_MASK = "empty_damage_mask"


@dataclass(frozen=True)
class Observation:
    """Один факт CV: повреждение, его геометрия и деталь, к которой оно привязано."""

    damage_class: str
    damage_score: float
    part: str | None
    part_score: float | None
    part_status: str
    unresolved_reason: str | None
    containment: float
    """Доля маски повреждения, покрытая маской выбранной (или лучшей) детали."""
    iou: float
    overlap_px: int
    area_frame_px: int
    area_sqm: float | None
    """`None`, пока кадр не пришёл с калибровкой по линейке: пиксель без известного
    размера не превращается в метры. Значение присваивает `/analyze` (`replace`),
    связка его не вычисляет."""
    frame_ratio: float
    box: tuple[float, float, float, float]
    severity: int | None = None
    """Категория сложности 1/2/3 по приложению 3. Заполняет сервис, если граф
    severity есть; `None` — классификатора нет, и нормо-час по позиции не считается."""
    severity_confidence: float | None = None
    """Уверенность модели в категории, 0…1. Ниже порога — находка, а не молчание."""
    severity_definition: str | None = None
    """Формулировка категории дословно из seed'а `methodology_complexity_category`."""
    severity_reason: str | None = None
    """Почему категории нет: причина, а не догадка читателя."""


@dataclass(frozen=True)
class Candidate:
    part_name: str
    part_score: float
    overlap_px: int
    containment: float
    iou: float


def bind_damages_to_parts(
    damages: Sequence[Detection],
    parts: Sequence[Detection],
    frame_size: tuple[int, int],
    damage_classes: Sequence[str],
    part_classes: Sequence[str],
    *,
    containment_threshold: float = CONTAINMENT_THRESHOLD,
) -> list[Observation]:
    """Связывает обнаружения повреждений с обнаружениями деталей по маскам.

    Выбор детали — по доле маски повреждения, покрытой маской детали
    (`containment`), а не по IoU: см. `CONTAINMENT_THRESHOLD`. IoU остаётся в
    наблюдении как диагностическая метрика и для сверки с разметкой.

    `frame_size` — (ширина, высота) исходного кадра: доля кадра считается по нему,
    а не по letterbox-полю, иначе площадь занижается на размер заполнения.
    """
    frame_w, frame_h = frame_size
    frame_area = max(1, frame_w * frame_h)

    observations: list[Observation] = []
    for damage in damages:
        damage_class = damage_classes[damage.class_index]

        if damage.area_frame_px == 0:
            observations.append(_unresolved(damage, damage_class, REASON_EMPTY_MASK, 0.0, 0.0, 0, frame_area))
            continue
        if not parts:
            observations.append(_unresolved(damage, damage_class, REASON_NO_PARTS, 0.0, 0.0, 0, frame_area))
            continue

        candidates = _candidates(damage, parts, part_classes, containment_threshold)
        if not candidates:
            best_overlap, best_iou, best_containment = _best_raw(damage, parts)
            reason = REASON_NO_INTERSECTION if best_overlap == 0 else REASON_BELOW_THRESHOLD
            observations.append(
                _unresolved(damage, damage_class, reason, best_containment, best_iou, best_overlap, frame_area)
            )
            continue

        ranked = sorted(candidates, key=lambda candidate: (candidate.containment, candidate.overlap_px),
                        reverse=True)
        if len(ranked) > 1 and ranked[0].containment == ranked[1].containment:
            # Равная доля покрытия двумя деталями — деталь не выбирается: под
            # повреждением лежат две детали одинаково, и угадывать нельзя.
            observations.append(
                _unresolved(damage, damage_class, REASON_EQUAL_OVERLAP, ranked[0].containment,
                            ranked[0].iou, ranked[0].overlap_px, frame_area)
            )
            continue

        winner = ranked[0]
        observations.append(
            _observation(damage, damage_class, winner.part_name, winner.part_score,
                         PART_STATUS_ASSIGNED, None, winner.containment, winner.iou,
                         winner.overlap_px, frame_area)
        )
    return observations


def _candidates(
    damage: Detection,
    parts: Sequence[Detection],
    part_classes: Sequence[str],
    containment_threshold: float,
) -> list[Candidate]:
    """Детали, на которых лежит строго больше порога маски повреждения (не «>=»)."""
    found: list[Candidate] = []
    for part in parts:
        overlap, iou = mask_overlap(damage.mask, part.mask)
        containment = overlap / float(damage.area_frame_px)
        if containment <= containment_threshold:
            continue
        found.append(Candidate(part_classes[part.class_index], float(part.score), overlap, containment, iou))
    return found


def _best_raw(damage: Detection, parts: Sequence[Detection]) -> tuple[int, float, float]:
    """Лучшее пересечение без порога — аудит «насколько близко было»: (px, IoU, доля)."""
    best = (0, 0.0, 0.0)
    for part in parts:
        overlap, iou = mask_overlap(damage.mask, part.mask)
        containment = overlap / float(max(1, damage.area_frame_px))
        if containment > best[2] or (containment == best[2] and overlap > best[0]):
            best = (overlap, iou, containment)
    return best


def _unresolved(
    damage: Detection,
    damage_class: str,
    reason: str,
    containment: float,
    iou: float,
    overlap_px: int,
    frame_area: int,
) -> Observation:
    return _observation(damage, damage_class, None, None, PART_STATUS_UNRESOLVED, reason,
                        containment, iou, overlap_px, frame_area)


def _observation(
    damage: Detection,
    damage_class: str,
    part: str | None,
    part_score: float | None,
    part_status: str,
    unresolved_reason: str | None,
    containment: float,
    iou: float,
    overlap_px: int,
    frame_area: int,
) -> Observation:
    return Observation(
        damage_class=damage_class,
        damage_score=round(float(damage.score), 4),
        part=part,
        part_score=None if part_score is None else round(part_score, 4),
        part_status=part_status,
        unresolved_reason=unresolved_reason,
        containment=round(float(containment), 4),
        iou=round(float(iou), 4),
        overlap_px=int(overlap_px),
        area_frame_px=int(damage.area_frame_px),
        area_sqm=None,
        frame_ratio=round(damage.area_frame_px / frame_area, 6),
        box=damage.box,
    )
