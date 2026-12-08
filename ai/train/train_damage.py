"""R2: damage detector — YOLO11-m-seg на CarDD (6 классов: dent, scratch, crack, glass shatter, lamp broken, tire flat).

Модель сегментационная, не детекционная: калькулятору нужна площадь повреждения
в м², а бокс царапины площади не даёт. Датасет собирается с полигонами
(`coco_to_yolo.py --seg`); боксовый датасет тренер отвергает явно.

Порядок на боксе:
  python ai/train/train_damage.py --smoke          # R1: 1 эпоха, замер VRAM и сек/эпоха
  python ai/train/train_damage.py                  # R2: полный прогон → ai/runs/damage-seg/
  python ai/train/train_damage.py --resume         # продолжить после обрыва

Важно: метрики статей (AP ≈ 57; scratch 24–33; crack 10–16) получены на чужом
домене и на российские фото клиентов не переносятся. Приемка — «метрики
измерены по каждому классу», а не фиксированное число.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from yolo_run import run  # noqa: E402

if __name__ == "__main__":
  sys.exit(run("damage", sys.argv[1:]))
