# MODEL_CARD — CV-модели «Честного ущерба»

Сформировано: 2026-12-11T15:43:42.258128+00:00 кем: Zerumi

| Поле | Значение |
|---|---|
| GPU | NVIDIA GeForce RTX 5070 Ti |
| Архитектура | sm_120 |
| VRAM | 15.89 |
| torch | 2.15.0 |
| CUDA build | 13.2 |
| ultralytics | 8.4.230 |
| Python | 3.12.3 |

Проблемы окружения: нет
Предупреждения: нет

## Датасеты

### CarDD → YOLO с полигонами (damage-seg)
- annotations_written: `{"test/crack": 58, "test/dent": 206, "test/glass shatter": 54, "test/lamp broken": 45, "test/scratch": 272, "test/tire flat": 27, "train/crack": 455, "train/dent": 1256, "train/glass shatter": 323, "train/lamp broken": 356, "train/scratch": 1755, "train/tire flat": 150, "val/crack": 138, "val/dent": 344, "val/glass shatter": 98, "val/lamp broken": 93, "val/scratch": 533, "val/tire flat": 48}`
- bbox_in_pixels: `0`
- class_order: `["dent", "scratch", "crack", "glass shatter", "lamp broken", "tire flat"]`
- images_written: `{"test": 306, "train": 1947, "val": 563}`
- labels_out_of_dictionary: `{}`
- license: `"research-only — только исследование, в git не коммитить"`
- link_modes: `{"exists": 2816}`
- mask_clipped: `0`
- mask_decode_errors: `0`
- mask_decode_samples: `[]`
- mask_decoded: `6211`
- mask_degenerate: `0`
- mask_multi_contour: `0`
- mask_polygons: `6211`
- median_polygon_points: `25`
- mode: `"segmentation (полигоны)"`
- polygon_in_pixels: `0`
- polygon_sources: `{"mask (контур)": 6211}`
- samples_in_source: `2816`
- samples_total: `2816`
- segmentation_instances_available: `6211`
- skipped: `{}`
- source: `"harpreetsahota/CarDD (FiftyOne-экспорт)"`
- split_ratios: `{"test": 0.1, "train": 0.7, "val": 0.2}`
- split_rule: `"детерминированный по sha256 имени файла; официальные сплиты статьи в HF-экспорте отсутствуют"`
- хеш изображений: `aaaa487b9df8210f…`

### CarDD → YOLO боксы (старый формат, если есть)
- annotations_written: `{"test/crack": 58, "test/dent": 206, "test/glass shatter": 54, "test/lamp broken": 45, "test/scratch": 272, "test/tire flat": 27, "train/crack": 455, "train/dent": 1256, "train/glass shatter": 323, "train/lamp broken": 356, "train/scratch": 1755, "train/tire flat": 150, "val/crack": 138, "val/dent": 344, "val/glass shatter": 98, "val/lamp broken": 93, "val/scratch": 533, "val/tire flat": 48}`
- bbox_in_pixels: `0`
- class_order: `["dent", "scratch", "crack", "glass shatter", "lamp broken", "tire flat"]`
- images_written: `{"test": 306, "train": 1947, "val": 563}`
- labels_out_of_dictionary: `{}`
- license: `"research-only — только исследование, в git не коммитить"`
- link_modes: `{"exists": 2816}`
- mask_clipped: `0`
- mask_decode_errors: `0`
- mask_decode_samples: `[]`
- mask_decoded: `0`
- mask_degenerate: `0`
- mask_multi_contour: `0`
- mask_polygons: `0`
- median_polygon_points: `null`
- mode: `"detection (боксы)"`
- polygon_in_pixels: `0`
- polygon_sources: `{}`
- samples_in_source: `2816`
- samples_total: `2816`
- segmentation_instances_available: `6211`
- skipped: `{}`
- source: `"harpreetsahota/CarDD (FiftyOne-экспорт)"`
- split_ratios: `{"test": 0.1, "train": 0.7, "val": 0.2}`
- split_rule: `"детерминированный по sha256 имени файла; официальные сплиты статьи в HF-экспорте отсутствуют"`
- хеш изображений: `aaaa487b9df8210f…`

### severity crops
Нет `/home/zerumi/ai-insurance-screener/ai/data/severity/report.json` — датасет не собран (download.py + coco_to_yolo.py --seg, либо crops_from_yolo.py).

### carparts-seg (parts)
- `/home/zerumi/ai-insurance-screener/ai/data/carparts-seg/dataset.yaml`
- изображений по сплитам: `{"train": 3156, "val": 401, "test": 276}`
- хеш изображений: `5fe72bf2cf6f9560…`

Лицензии: CarDD — research-only; carparts-seg и Ultralytics — AGPL-3.0. Ни датасеты, ни веса в git не кладутся.

## Модели и артефакты

- `exports/damage-onnx.json` — 0.0 MB, sha256 `5e665b7a7ddeba75…`
- `exports/damage-seg-onnx.json` — 0.0 MB, sha256 `838010fd75e4a100…`
- `exports/damage-seg.onnx` — 89.9 MB, sha256 `2775c94e872815c3…`
- `exports/damage.onnx` — 80.7 MB, sha256 `4723c703030bf6e1…`
- `exports/parts-onnx.json` — 0.0 MB, sha256 `a5af129be7ea3949…`
- `exports/parts.onnx` — 90.0 MB, sha256 `2c495784a7d6ab43…`
- `weights/damage-seg.pt` — 45.2 MB, sha256 `83cfdd4fe3e96d86…`

### Прогон `damage-seg`
| Поле | Значение |
|---|---|
| batch | 8 |
| data | /home/zerumi/ai-insurance-screener/ai/data/cardd-seg/dataset.yaml |
| epoch_seconds | 48.3 |
| epochs | 100 |
| freeze | 0 |
| imgsz | 1024 |
| model | yolo11m-seg.pt |
| peak_vram_gib | 11.35 |
| preset | damage |
| save_dir | /home/zerumi/ai-insurance-screener/ai/runs/damage-seg |
| seed | 20261207 |
| smoke | False |
| wall_seconds | 4994.1 |
| workers | 6 |

### Прогон `damage-seg-smoke`
| Поле | Значение |
|---|---|
| batch | 8 |
| data | /home/zerumi/ai-insurance-screener/ai/data/cardd-seg/dataset.yaml |
| epoch_seconds | 28.3 |
| epochs | 1 |
| freeze | 0 |
| imgsz | 640 |
| model | yolo11m-seg.pt |
| peak_vram_gib | 4.6 |
| preset | damage |
| save_dir | /home/zerumi/ai-insurance-screener/ai/runs/damage-seg-smoke |
| seed | 20261207 |
| smoke | True |
| wall_seconds | 47.8 |
| workers | 6 |

### Прогон `damage-seg-smoke-2`
| Поле | Значение |
|---|---|
| batch | 8 |
| data | /home/zerumi/ai-insurance-screener/ai/data/cardd-seg/dataset.yaml |
| epoch_seconds | 27.69 |
| epochs | 1 |
| freeze | 0 |
| imgsz | 640 |
| model | yolo11m-seg.pt |
| peak_vram_gib | 4.6 |
| preset | damage |
| save_dir | /home/zerumi/ai-insurance-screener/ai/runs/damage-seg-smoke-2 |
| seed | 20261207 |
| smoke | True |
| wall_seconds | 44.9 |
| workers | 6 |

## Метрики

### damage-seg
- data: `"/home/zerumi/ai-insurance-screener/ai/data/cardd-seg/dataset.yaml"`
- imgsz: `1024`
- mAP50: `0.7257`
- mAP50-95: `0.5643`
- mask: `null`
- note: `"метрики на чужом домене (CarDD/carparts-seg); eval на российских фото клиентов ещё не собран"`
- per_class_mask: `null`
- plots: `"/home/zerumi/ai-insurance-screener/ai/runs/damage-seg-eval"`
- precision: `0.7377`
- recall: `0.7206`
- task: `"damage-seg"`
- weights: `"ai/runs/damage-seg/weights/best.pt"`

| Класс | AP@50 | AP |
|---|---|---|
| crack | 0.3705 | 0.1835 |
| dent | 0.5746 | 0.3279 |
| glass shatter | 0.9901 | 0.8547 |
| lamp broken | 0.8799 | 0.7323 |
| scratch | 0.5508 | 0.3324 |
| tire flat | 0.9885 | 0.9549 |

## Что эти модели не обещают

- Метрики получены на чужом домене (CarDD/carparts-seg). На российские фото клиентов они ниже: eval-набор из реальных обращений ещё не собран, продакшен-метрики не заявляем.
- Severity не обучалась: справочника приложения 3 нет, R4 не запускалась (opt-in `--confirm-provisional-map`). Артефактов severity в этом прогоне нет — это не пропуск, а ожидаемый результат.
- Площадь повреждения в м² считает не модель, а калибровочный модуль по вертикальной масштабной линейке (приложение 1). Без линейки — `null`.
- Итоговую сумму считает детерминированный калькулятор, не модель.
- Лицензии: CarDD research-only, carparts-seg/Ultralytics AGPL-3.0 — для закрытого продукта вопрос открытый.

