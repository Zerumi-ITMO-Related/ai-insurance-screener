# MODEL_CARD — CV-модели «Честного ущерба»

Сформировано: 2026-12-08T00:44:38.407693+00:00 кем: неизвестно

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

### CarDD → YOLO (damage)
- annotations_written: `{"test/crack": 58, "test/dent": 206, "test/glass shatter": 54, "test/lamp broken": 45, "test/scratch": 272, "test/tire flat": 27, "train/crack": 455, "train/dent": 1256, "train/glass shatter": 323, "train/lamp broken": 356, "train/scratch": 1755, "train/tire flat": 150, "val/crack": 138, "val/dent": 344, "val/glass shatter": 98, "val/lamp broken": 93, "val/scratch": 533, "val/tire flat": 48}`
- bbox_in_pixels: `0`
- class_order: `["dent", "scratch", "crack", "glass shatter", "lamp broken", "tire flat"]`
- images_written: `{"test": 306, "train": 1947, "val": 563}`
- labels_out_of_dictionary: `{}`
- license: `"research-only — только исследование, в git не коммитить"`
- link_modes: `{"exists": 2816}`
- samples_total: `2816`
- segmentation_instances_available: `6211`
- skipped: `{}`
- source: `"harpreetsahota/CarDD (FiftyOne-экспорт)"`
- split_ratios: `{"test": 0.1, "train": 0.7, "val": 0.2}`
- split_rule: `"детерминированный по sha256 имени файла; официальные сплиты статьи в HF-экспорте отсутствуют"`
- хеш изображений: `aaaa487b9df8210f…`

### severity crops
Нет `/home/zerumi/ai-insurance-screener/ai/data/severity/report.json` — кропы не сделаны (download.py --dataset severity, crops_from_yolo.py).

### carparts-seg (parts)
- `/home/zerumi/ai-insurance-screener/ai/data/carparts-seg/dataset.yaml`
- изображений по сплитам: `{"train": 3156, "val": 401, "test": 276}`
- хеш изображений: `5fe72bf2cf6f9560…`

Лицензии: CarDD — research-only; carparts-seg и Ultralytics — AGPL-3.0. Ни датасеты, ни веса в git не кладутся.

## Модели и артефакты

- `exports/damage-onnx.json` — 0.0 MB, sha256 `5e665b7a7ddeba75…`
- `exports/damage.onnx` — 80.7 MB, sha256 `4723c703030bf6e1…`
- `exports/parts-onnx.json` — 0.0 MB, sha256 `a5af129be7ea3949…`
- `exports/parts.onnx` — 90.0 MB, sha256 `2c495784a7d6ab43…`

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

### Прогон `damage-smoke`
| Поле | Значение |
|---|---|
| batch | 8 |
| data | /home/zerumi/ai-insurance-screener/ai/data/cardd-yolo/dataset.yaml |
| epoch_seconds | 24.87 |
| epochs | 1 |
| freeze | 0 |
| imgsz | 640 |
| model | yolo11m.pt |
| peak_vram_gib | 3.94 |
| preset | damage |
| save_dir | /home/zerumi/ai-insurance-screener/ai/runs/damage-smoke |
| seed | 20261207 |
| smoke | True |
| wall_seconds | 47.7 |
| workers | 6 |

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

### Прогон `parts-smoke`
| Поле | Значение |
|---|---|
| batch | 8 |
| data | /home/zerumi/ai-insurance-screener/ai/data/carparts-seg/dataset.yaml |
| epoch_seconds | 42.52 |
| epochs | 1 |
| freeze | 0 |
| imgsz | 640 |
| model | yolo11m-seg.pt |
| peak_vram_gib | 4.66 |
| preset | parts |
| save_dir | /home/zerumi/ai-insurance-screener/ai/runs/parts-smoke |
| seed | 20261207 |
| smoke | True |
| wall_seconds | 61.1 |
| workers | 6 |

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
- Severity обучена по provisional-карте классов → категории сложности приложения 3 Положения 755-П; окончательная метка появляется вместе со справочником методики.
- Площадь повреждения в м² считает не модель, а калибровочный модуль по вертикальной масштабной линейке (приложение 1). Без линейки — `null`.
- Итоговую сумму считает детерминированный калькулятор, не модель.
- Лицензии: CarDD research-only, carparts-seg/Ultralytics AGPL-3.0 — для закрытого продукта вопрос открытый.

