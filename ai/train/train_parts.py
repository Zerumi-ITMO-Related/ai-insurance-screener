"""R3: part detector — YOLO11-m-seg на carparts-seg (23 класса деталей кузова).

Запуск:
  python ai/train/train_parts.py --smoke
  python ai/train/train_parts.py
  python ai/train/train_parts.py --resume

Сегментация нужна для этапа [3] конвейера: связка damage×part по IoU
(IoU > 0.5 → деталь присваивается; пересечение с двумя деталями → по большей
площади перекрытия; при равенстве и при отсутствии пересечения → part: unresolved).
Лицензия carparts-seg/Ultralytics — AGPL-3.0: веса в git не кладём.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from yolo_run import run  # noqa: E402

if __name__ == "__main__":
  sys.exit(run("parts", sys.argv[1:]))
