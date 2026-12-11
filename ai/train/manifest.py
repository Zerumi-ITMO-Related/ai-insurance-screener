"""MODEL_CARD: связка «веса + данные + метрики + окружение» в один отчёт.

Модель без карточки невоспроизводима: карточка фиксирует хеши весов и датасета,
метрики по классам, гиперпараметры прогона и лицензионные ограничения. Это то,
что возвращает тренировочный бокс вместе с best.pt.

Запуск: python ai/train/manifest.py   → ai/runs/MODEL_CARD.md
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import AI_DIR, EXPORTS_DIR, RUNS_DIR, TRAIN_DIR, WEIGHTS_DIR, die, ensure_dir, sha256_file, sha256_tree


def read_json(path: Path) -> dict | None:
  if not path.exists():
    return None
  try:
    with path.open("r", encoding="utf-8") as handle:
      return json.load(handle)
  except (json.JSONDecodeError, OSError) as error:
    print(f"! Не прочитал {path}: {error}")
    return None


def table(rows: list[tuple[str, str]]) -> str:
  lines = ["| Поле | Значение |", "|---|---|"]
  lines += [f"| {key} | {value} |" for key, value in rows]
  return "\n".join(lines)


def dataset_section() -> list[str]:
  sections = ["## Датасеты", ""]

  for title, report_path in (
    ("CarDD → YOLO с полигонами (damage-seg)", AI_DIR / "data" / "cardd-seg" / "report.json"),
    ("CarDD → YOLO боксы (старый формат, если есть)", AI_DIR / "data" / "cardd-yolo" / "report.json"),
    ("severity crops", AI_DIR / "data" / "severity" / "report.json"),
  ):
    payload = read_json(report_path)
    if payload is None and "severity" not in title and "боксы" in title:
      continue  # боксовый датасет — наследие, карточки о нём не нужно
    sections.append(f"### {title}")
    if payload is None:
      sections.append(f"Нет `{report_path}` — датасет не собран (download.py + coco_to_yolo.py --seg, либо crops_from_yolo.py).")
    else:
      for key, value in sorted(payload.items()):
        sections.append(f"- {key}: `{json.dumps(value, ensure_ascii=False)}`")
      images_dir = report_path.parent / "images"
      if images_dir.exists():
        sections.append(f"- хеш изображений: `{sha256_tree(images_dir)[:16]}…`")
    sections.append("")

  parts_yaml = AI_DIR / "data" / "carparts-seg" / "dataset.yaml"
  sections.append("### carparts-seg (parts)")
  if parts_yaml.exists():
    images_dir = parts_yaml.parent / "images"
    counts = {split: len(list((images_dir / split).glob("*"))) for split in ("train", "val", "test") if (images_dir / split).exists()}
    sections.append(f"- `{parts_yaml}`")
    sections.append(f"- изображений по сплитам: `{json.dumps(counts, ensure_ascii=False)}`")
    if images_dir.exists():
      sections.append(f"- хеш изображений: `{sha256_tree(images_dir)[:16]}…`")
  else:
    sections.append(f"Нет `{parts_yaml}` — датасет не скачан (download.py --dataset parts).")
  sections.append("")
  sections.append("Лицензии: CarDD — research-only; carparts-seg и Ultralytics — AGPL-3.0. Ни датасеты, ни веса в git не кладутся.")
  sections.append("")
  return sections


def models_section() -> list[str]:
  sections = ["## Модели и артефакты", ""]
  artifacts = [p for p in [*WEIGHTS_DIR.rglob("*"), *EXPORTS_DIR.rglob("*")] if p.is_file()]
  if not artifacts:
    sections.append("Артефактов нет: веса в `ai/weights/`, ONNX в `ai/exports/` появятся после прогонов.")
  for artifact in sorted(artifacts):
    sections.append(f"- `{artifact.relative_to(AI_DIR)}` — {artifact.stat().st_size / 1e6:.1f} MB, sha256 `{sha256_file(artifact)[:16]}…`")
  sections.append("")

  for summary_path in sorted(RUNS_DIR.glob("*/train_summary.json")):
    summary = read_json(summary_path) or {}
    sections.append(f"### Прогон `{summary_path.parent.name}`")
    rows = [(key, str(value)) for key, value in sorted(summary.items()) if key != "metrics"]
    # Метрики из train_summary.json обязательны в карточке: у сегментационной
    # модели они лежат отдельными ключами `metrics/mAP50(M)`, и без них карточка
    # показывает только боксы — то есть недооценивает модель, чья площадь даёт
    # нормо-часы.
    rows += [(key, str(value)) for key, value in sorted((summary.get("metrics") or {}).items())]
    sections.append(table(rows))
    sections.append("")
  return sections


def metrics_section() -> list[str]:
  sections = ["## Метрики", ""]
  found = False
  for path in sorted(RUNS_DIR.glob("*-metrics.json")):
    payload = read_json(path) or {}
    found = True
    sections.append(f"### {payload.get('task', path.stem)}")
    for key, value in sorted(payload.items()):
      if key in {"per_class", "history", "classification_report", "confusion_matrix", "confusion_labels"}:
        continue
      sections.append(f"- {key}: `{json.dumps(value, ensure_ascii=False)}`")
    per_class = payload.get("per_class") or []
    if per_class:
      sections.append("")
      sections.append("| Класс | AP@50 | AP |")
      sections.append("|---|---|---|")
      for item in per_class:
        sections.append(f"| {item.get('class')} | {item.get('ap50')} | {item.get('ap')} |")
    per_class_mask = payload.get("per_class_mask") or []
    if per_class_mask:
      sections.append("")
      sections.append("Маски (AP@50 / AP) — по ним судят о площади, то есть о нормо-часах:")
      sections.append("")
      sections.append("| Класс | AP@50 | AP |")
      sections.append("|---|---|---|")
      for item in per_class_mask:
        sections.append(f"| {item.get('class')} | {item.get('ap50')} | {item.get('ap')} |")
    report = payload.get("classification_report")
    if report:
      sections.append("")
      sections.append("```")
      sections.append(str(report))
      sections.append("```")
    sections.append("")
  if not found:
    sections.append("Метрик нет: запусти eval.py после обучения.")
    sections.append("")
  return sections


def main() -> int:
  if not RUNS_DIR.exists():
    die(f"Нет {RUNS_DIR} — сначала verify_env.py и прогоны")
  env = read_json(RUNS_DIR / "env.json") or {}
  info = env.get("info", {})
  git_user = ""
  try:
    import subprocess

    git_user = subprocess.run(["git", "config", "user.name"], capture_output=True, text=True, cwd=TRAIN_DIR).stdout.strip()
  except Exception:  # noqa: BLE001
    pass

  lines = [
    "# MODEL_CARD — CV-модели «Честного ущерба»",
    "",
    f"Сформировано: {datetime.now(timezone.utc).isoformat()} кем: {git_user or 'неизвестно'}",
    "",
    table(
      [
        ("GPU", str(info.get("gpu", "нет данных"))),
        ("Архитектура", str(info.get("sm", "нет данных"))),
        ("VRAM", str(info.get("vram_gb", "нет данных"))),
        ("torch", str(info.get("torch", "нет данных"))),
        ("CUDA build", str(info.get("torch_cuda_build", "нет данных"))),
        ("ultralytics", str(info.get("ultralytics", "нет данных"))),
        ("Python", str(info.get("python", "нет данных"))),
      ]
    ),
    "",
    "Проблемы окружения: " + (", ".join(env.get("problems", [])) or "нет"),
    "Предупреждения: " + (", ".join(env.get("warnings", [])) or "нет"),
    "",
  ]
  lines += dataset_section() + models_section() + metrics_section()
  severity_ran = (RUNS_DIR / "severity-metrics.json").exists() or (WEIGHTS_DIR / "severity.pt").exists()
  caveats = [
    "- Метрики получены на чужом домене (CarDD/carparts-seg). На российские фото клиентов они ниже: eval-набор из реальных обращений ещё не собран, продакшен-метрики не заявляем.",
  ]
  if severity_ran:
    caveats.append(
      "- Severity обучена по provisional-карте (configs/severity.yaml) → категории сложности приложения 3 Положения 755-П. "
      "Справочника методики нет, поэтому метка временная и требует подтверждения человеком."
    )
  else:
    caveats.append(
      "- Severity не обучалась: справочника приложения 3 нет, R4 не запускалась (opt-in `--confirm-provisional-map`). "
      "Артефактов severity в этом прогоне нет — это не пропуск, а ожидаемый результат."
    )
  caveats += [
    "- Площадь повреждения в м² считает не модель, а калибровочный модуль по вертикальной масштабной линейке (приложение 1). Без линейки — `null`.",
    "- Итоговую сумму считает детерминированный калькулятор, не модель.",
    "- Лицензии: CarDD research-only, carparts-seg/Ultralytics AGPL-3.0 — для закрытого продукта вопрос открытый.",
    "",
  ]
  lines += ["## Что эти модели не обещают", ""] + caveats

  out = ensure_dir(RUNS_DIR) / "MODEL_CARD.md"
  out.write_text("\n".join(lines) + "\n", encoding="utf-8")
  print(f"Записано: {out}")
  return 0


if __name__ == "__main__":
  sys.exit(main())
