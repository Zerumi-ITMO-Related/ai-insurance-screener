# MODEL_CARD — CV-модели «Честного ущерба»

Сформировано: 2026-12-12T01:35:28.035823+00:00 кем: Zerumi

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

- `exports/damage-seg-onnx.json` — 0.0 MB, sha256 `f12c3c51835bc2a8…`
- `exports/damage-seg.onnx` — 89.9 MB, sha256 `f999dbcc97edd661…`
- `exports/parts-onnx.json` — 0.0 MB, sha256 `823e95e770997a67…`
- `exports/parts.onnx` — 90.0 MB, sha256 `2c495784a7d6ab43…`
- `weights/damage-seg.pt` — 45.2 MB, sha256 `83cfdd4fe3e96d86…`

### Прогон `damage`
| Поле | Значение |
|---|---|
| batch | 8 |
| data | /home/zerumi/ai-insurance-screener/ai/data/cardd-yolo/dataset.yaml |
| epoch_seconds | 35.73 |
| epochs | 100 |
| freeze | 0 |
| imgsz | 1024 |
| model | yolo11m.pt |
| peak_vram_gib | 9.45 |
| preset | damage |
| save_dir | /home/zerumi/ai-insurance-screener/ai/runs/damage |
| seed | 20261207 |
| smoke | False |
| wall_seconds | 3583.8 |
| workers | 6 |
| fitness | 0.5412 |
| metrics/mAP50(B) | 0.7094 |
| metrics/mAP50-95(B) | 0.5412 |
| metrics/precision(B) | 0.7863 |
| metrics/recall(B) | 0.6803 |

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
| fitness | 1.1018 |
| metrics/mAP50(B) | 0.7251 |
| metrics/mAP50(M) | 0.7182 |
| metrics/mAP50-95(B) | 0.5634 |
| metrics/mAP50-95(M) | 0.5384 |
| metrics/precision(B) | 0.7387 |
| metrics/precision(M) | 0.744 |
| metrics/recall(B) | 0.7204 |
| metrics/recall(M) | 0.7178 |

### Прогон `parts`
| Поле | Значение |
|---|---|
| batch | 8 |
| data | /home/zerumi/ai-insurance-screener/ai/data/carparts-seg/dataset.yaml |
| epoch_seconds | 75.55 |
| epochs | 100 |
| freeze | 0 |
| imgsz | 1024 |
| model | yolo11m-seg.pt |
| peak_vram_gib | 11.73 |
| preset | parts |
| save_dir | /home/zerumi/ai-insurance-screener/ai/runs/parts |
| seed | 20261207 |
| smoke | False |
| wall_seconds | 7576.7 |
| workers | 6 |
| fitness | 1.2973 |
| metrics/mAP50(B) | 0.7501 |
| metrics/mAP50(M) | 0.7563 |
| metrics/mAP50-95(B) | 0.6609 |
| metrics/mAP50-95(M) | 0.6364 |
| metrics/precision(B) | 0.7297 |
| metrics/precision(M) | 0.7313 |
| metrics/recall(B) | 0.7796 |
| metrics/recall(M) | 0.7946 |

## Метрики

### damage
- data: `"/home/zerumi/ai-insurance-screener/ai/data/cardd-yolo/dataset.yaml"`
- imgsz: `1024`
- mAP50: `0.7093`
- mAP50-95: `0.5417`
- note: `"метрики на чужом домене (CarDD/carparts-seg); eval на российских фото клиентов ещё не собран"`
- precision: `0.7872`
- recall: `0.6806`
- save_dir: `"/home/zerumi/ai-insurance-screener/runs/detect/val-2"`
- task: `"damage"`
- weights: `"ai/runs/damage/weights/best.pt"`

| Класс | AP@50 | AP |
|---|---|---|
| crack | 0.3985 | 0.1901 |
| dent | 0.5211 | 0.2814 |
| glass shatter | 0.9927 | 0.8681 |
| lamp broken | 0.887 | 0.722 |
| scratch | 0.52 | 0.3063 |
| tire flat | 0.9366 | 0.8824 |

### damage-seg
- conf: `0.001`
- confusion_conf: `0.25`
- data: `"/home/zerumi/ai-insurance-screener/ai/data/cardd-seg/dataset.yaml"`
- eval_run_dir: `"/home/zerumi/ai-insurance-screener/ai/runs/damage-seg-eval-3"`
- imgsz: `1024`
- mAP50: `0.7257`
- mAP50-95: `0.5643`
- mask: `{"mAP50": 0.7172, "mAP50-95": 0.5378, "precision": 0.7423, "recall": 0.7162}`
- note: `"метрики на чужом домене (CarDD/carparts-seg); eval на российских фото клиентов ещё не собран"`
- per_class_mask: `[{"ap": 0.094, "ap50": 0.3282, "class": "crack"}, {"ap": 0.2928, "ap50": 0.5713, "class": "dent"}, {"ap": 0.8709, "ap50": 0.9901, "class": "glass shatter"}, {"ap": 0.733, "ap50": 0.8876, "class": "lamp broken"}, {"ap": 0.2769, "ap50": 0.5375, "class": "scratch"}, {"ap": 0.9592, "ap50": 0.9885, "class": "tire flat"}]`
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

Маски (AP@50 / AP) — по ним судят о площади, то есть о нормо-часах:

| Класс | AP@50 | AP |
|---|---|---|
| crack | 0.3282 | 0.094 |
| dent | 0.5713 | 0.2928 |
| glass shatter | 0.9901 | 0.8709 |
| lamp broken | 0.8876 | 0.733 |
| scratch | 0.5375 | 0.2769 |
| tire flat | 0.9885 | 0.9592 |

### parts
- data: `"/home/zerumi/ai-insurance-screener/ai/data/carparts-seg/dataset.yaml"`
- imgsz: `1024`
- mAP50: `0.7501`
- mAP50-95: `0.6608`
- note: `"метрики на чужом домене (CarDD/carparts-seg); eval на российских фото клиентов ещё не собран"`
- precision: `0.729`
- recall: `0.7804`
- save_dir: `"/home/zerumi/ai-insurance-screener/runs/segment/val"`
- task: `"parts"`
- weights: `"ai/runs/parts/weights/best.pt"`

| Класс | AP@50 | AP |
|---|---|---|
| back_bumper | 0.9497 | 0.8519 |
| back_door | 0.9443 | 0.8884 |
| back_glass | 0.9643 | 0.8892 |
| back_left_door | 0.9222 | 0.8719 |
| back_left_light | 0.6177 | 0.4583 |
| back_light | 0.8778 | 0.7074 |
| back_right_door | 0.7464 | 0.6842 |
| back_right_light | 0.4765 | 0.3955 |
| front_bumper | 0.969 | 0.9166 |
| front_door | 0.9409 | 0.8873 |
| front_glass | 0.9725 | 0.9437 |
| front_left_door | 0.574 | 0.5693 |
| front_left_light | 0.7252 | 0.5627 |
| front_light | 0.9039 | 0.7486 |
| front_right_door | 0.5342 | 0.5221 |
| front_right_light | 0.7903 | 0.6917 |
| hood | 0.967 | 0.9101 |
| left_mirror | 0.6985 | 0.4777 |
| object | 0.0 | 0.0 |
| right_mirror | 0.6519 | 0.4419 |
| tailgate | 0.736 | 0.6262 |
| trunk | 0.8691 | 0.8485 |
| wheel | 0.422 | 0.3062 |

## Что эти модели не обещают

- Метрики получены на чужом домене (CarDD/carparts-seg). На российские фото клиентов они ниже: eval-набор из реальных обращений ещё не собран, продакшен-метрики не заявляем.
- Severity не обучалась: справочника приложения 3 нет, R4 не запускалась (opt-in `--confirm-provisional-map`). Артефактов severity в этом прогоне нет — это не пропуск, а ожидаемый результат.
- Площадь повреждения в м² считает не модель, а калибровочный модуль по вертикальной масштабной линейке (приложение 1). Без линейки — `null`.
- Итоговую сумму считает детерминированный калькулятор, не модель.
- Лицензии: CarDD research-only, carparts-seg/Ultralytics AGPL-3.0 — для закрытого продукта вопрос открытый.

