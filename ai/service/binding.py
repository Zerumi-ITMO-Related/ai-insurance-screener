"""Связка damage × part по маскам — этап [3] CV-конвейера.

Две независимые модели дают «тип повреждения» и «деталь»; пересечение их масок
даёт привязку без разметки пар и без VLM (решение зафиксировано в AGENTS.md).

Правила связки — из AGENTS.md, и реализованы ровно так:
* `IoU > 0,5` → деталь присваивается;
* пересечение с двумя деталями → по большей площади перекрытия, при равенстве
  площадей — `unresolved` с явной причиной;
* нет пересечения или IoU не выше порога → `unresolved`; калькулятор по такой
  позиции обязан вернуть `null` с finding, а не первую деталь подряд.

Чего здесь нет: категория сложности (1/2/3 по приложению 3) не определяется —
severity-классификатора в репозитории нет, а без него нормо-час не выбирается.
Площадь отдаётся в пикселях маски кадра: калибровки пиксель → м² по масштабной
линейке (приложение 1) нет, поэтому `area_sqm` всегда `None`, и ни один нормо-час
из пикселей не выводится.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from ai.infer.postprocess import Detection, mask_iou

IOU_THRESHOLD = 0.5
PART_STATUS_ASSIGNED = "assigned"
PART_STATUS_UNRESOLVED = "unresolved"
REASON_NO_PARTS = "no_part_detections"
REASON_NO_INTERSECTION = "no_intersection"
REASON_BELOW_THRESHOLD = "iou_below_threshold"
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
    iou: float
    overlap_px: int
    area_frame_px: int
    area_sqm: None
    """`None` всегда: калибровки пиксель → м² нет, а без неё площадь в м² выдумана."""
    frame_ratio: float
    box: tuple[float, float, float, float]


@dataclass(frozen=True)
class Candidate:
    part_name: str
    part_score: float
    overlap_px: int
    iou: float


def bind_damages_to_parts(
    damages: Sequence[Detection],
    parts: Sequence[Detection],
    frame_size: tuple[int, int],
    damage_classes: Sequence[str],
    part_classes: Sequence[str],
    *,
    iou_threshold: float = IOU_THRESHOLD,
) -> list[Observation]:
    """Связывает обнаружения повреждений с обнаружениями деталей по маскам.

    `frame_size` — (ширина, высота) исходного кадра: доля кадра считается по нему,
    а не по letterbox-полю, иначе площадь занижается на размер заполнения.
    """
    frame_w, frame_h = frame_size
    frame_area = max(1, frame_w * frame_h)

    observations: list[Observation] = []
    for damage in damages:
        damage_class = damage_classes[damage.class_index]

        if damage.area_frame_px == 0:
            observations.append(_unresolved(damage, damage_class, REASON_EMPTY_MASK, 0.0, 0, frame_area))
            continue
        if not parts:
            observations.append(_unresolved(damage, damage_class, REASON_NO_PARTS, 0.0, 0, frame_area))
            continue

        candidates = _candidates(damage, parts, part_classes, iou_threshold)
        if not candidates:
            best_iou, best_overlap = _best_raw(damage, parts)
            reason = REASON_NO_INTERSECTION if best_overlap == 0 else REASON_BELOW_THRESHOLD
            observations.append(_unresolved(damage, damage_class, reason, best_iou, best_overlap, frame_area))
            continue

        overlaps = sorted((candidate.overlap_px for candidate in candidates), reverse=True)
        if len(candidates) > 1 and overlaps[0] == overlaps[1]:
            # Равные площади перекрытия — деталь не выбирается (правило AGENTS).
            observations.append(
                _unresolved(damage, damage_class, REASON_EQUAL_OVERLAP,
                            max(candidate.iou for candidate in candidates), overlaps[0], frame_area)
            )
            continue

        winner = max(candidates, key=lambda candidate: candidate.overlap_px)
        observations.append(
            _observation(damage, damage_class, winner.part_name, winner.part_score,
                         PART_STATUS_ASSIGNED, None, winner.iou, winner.overlap_px, frame_area)
        )
    return observations


def _candidates(
    damage: Detection, parts: Sequence[Detection], part_classes: Sequence[str], iou_threshold: float
) -> list[Candidate]:
    """Пересечения строго выше порога (правило «IoU > 0,5», не «>=»)."""
    found: list[Candidate] = []
    for part in parts:
        iou = mask_iou(damage.mask, part.mask)
        if iou <= iou_threshold:
            continue
        overlap = int(((damage.mask == 1) & (part.mask == 1)).sum())
        found.append(Candidate(part_classes[part.class_index], float(part.score), overlap, iou))
    return found


def _best_raw(damage: Detection, parts: Sequence[Detection]) -> tuple[float, int]:
    """Максимальное пересечение без порога — аудит «насколько близко было»."""
    best_iou, best_overlap = 0.0, 0
    for part in parts:
        iou = mask_iou(damage.mask, part.mask)
        if iou > best_iou:
            best_iou = iou
            best_overlap = int(((damage.mask == 1) & (part.mask == 1)).sum())
    return best_iou, best_overlap


def _unresolved(
    damage: Detection, damage_class: str, reason: str, iou: float, overlap_px: int, frame_area: int
) -> Observation:
    return _observation(damage, damage_class, None, None, PART_STATUS_UNRESOLVED, reason,
                        iou, overlap_px, frame_area)


def _observation(
    damage: Detection,
    damage_class: str,
    part: str | None,
    part_score: float | None,
    part_status: str,
    unresolved_reason: str | None,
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
        iou=round(float(iou), 4),
        overlap_px=int(overlap_px),
        area_frame_px=int(damage.area_frame_px),
        area_sqm=None,
        frame_ratio=round(damage.area_frame_px / frame_area, 6),
        box=damage.box,
    )
