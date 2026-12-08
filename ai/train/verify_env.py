"""R0: проверка окружения на тренировочном боксе перед любым прогоном.

Отвечает на три вопроса до того, как запущено что-то дорогое:
  1) CUDA вообще есть и сборка torch собрана под эту архитектуру (Blackwell sm_120)?
  2) Сколько памяти реально доступно (VRAM, RAM, диск) — чтобы выбрать imgsz/batch;
  3) проходит ли forward YOLO11-m и сколько он весит/длится.

Запуск: python ai/train/verify_env.py   (выход 0 = можно обучать, 1 = чинить окружение)
Результат: ai/runs/env.json — единственный источник этих цифр, ничего в отчёт
не переносится (отчёт-файла в пакете больше нет, см. README).
"""

from __future__ import annotations

import platform
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import AI_DIR, RUNS_DIR, cpu_count, free_gb, total_ram_gb  # noqa: E402

REQUIRED = ["torch", "torchvision", "ultralytics"]
OPTIONAL = ["huggingface_hub", "yaml", "PIL", "sklearn", "onnxruntime"]

problems: list[str] = []
warnings: list[str] = []
info: dict[str, object] = {}


def check(label: str, ok: bool, detail: str) -> None:
  print(f"{'✓' if ok else '✗'} {label}: {detail}")
  if not ok:
    problems.append(f"{label}: {detail}")


def warn(text: str) -> None:
  print(f"! {text}")
  warnings.append(text)


def check_python() -> None:
  version = sys.version_info
  info["python"] = platform.python_version()
  info["platform"] = platform.platform()
  check("Python", version >= (3, 12), platform.python_version())
  if version < (3, 12):
    warn("Проект рассчитан на Python 3.12 venv")


def check_imports() -> None:
  from importlib import metadata, import_module

  for name in REQUIRED + OPTIONAL:
    try:
      module = import_module(name)
      try:
        version = metadata.version(name if name != "yaml" else "pyyaml")
      except metadata.PackageNotFoundError:
        version = getattr(module, "__version__", "?")
      info[name] = version
      if name in REQUIRED:
        check(name, True, version)
      else:
        print(f"· {name} (опционально): {version}")
    except ImportError as error:
      if name in REQUIRED:
        check(name, False, f"{error}. pip install -r ai/train/requirements.txt --extra-index-url https://download.pytorch.org/whl/cu128")
      else:
        print(f"· {name} (опционально): не установлен")


def check_cuda() -> None:
  try:
    import torch
  except ImportError:
    warn("torch не установлен — CUDA не проверена")
    return

  info["torch_cuda_build"] = torch.version.cuda or "нет"
  print(f"· torch {torch.__version__}, собран с CUDA {torch.version.cuda or 'нет'}")

  if not torch.cuda.is_available():
    check("CUDA доступна", False, "torch.cuda.is_available() == False: драйвер CUDA на Windows или сборка torch без CUDA")
    return
  check("CUDA доступна", True, f"{torch.cuda.device_count()} устройств")

  props = torch.cuda.get_device_properties(0)
  capability = torch.cuda.get_device_capability(0)
  sm = f"sm_{capability[0]}{capability[1]}"
  arch_list = torch.cuda.get_arch_list()
  info["gpu"] = props.name
  info["sm"] = sm
  info["arch_list"] = arch_list
  info["vram_gb"] = round(props.total_memory / 1024**3, 2)
  free_bytes, total_bytes = torch.cuda.mem_get_info()
  info["vram_free_gb"] = round(free_bytes / 1024**3, 2)

  print(f"· GPU: {props.name}, {info['vram_gb']} GiB VRAM, свободно {info['vram_free_gb']} GiB, {sm}")
  check(f"Сборка torch поддерживает {sm}", sm in arch_list, f"arch_list={arch_list}")
  if sm == "sm_120" and sm not in arch_list:
    warn("Blackwell: нужна сборка cu128 с sm_120 — иначе kernels не компилируются")
  check("Достаточно VRAM для YOLO11-m @ imgsz=1024 batch=8", info["vram_gb"] >= 12, f"{info['vram_gb']} GiB")
  if info["vram_free_gb"] < info["vram_gb"] * 0.6:
    warn("Значительная часть VRAM уже занята другим процессом (например инференсом) — освободи перед прогоном")


def check_memory_and_disk() -> None:
  data_free = free_gb(AI_DIR)
  info["disk_free_gb"] = round(data_free, 1)
  info["ram_gb"] = round(total_ram_gb(), 1)
  info["cpus"] = cpu_count()
  print(f"· Диск под ai/data: свободно {data_free:.1f} GiB; RAM внутри среды {info['ram_gb']} GiB; ядер {info['cpus']}")
  check("Диск ≥ 60 GiB (датасеты + прогоны)", data_free >= 60, f"{data_free:.1f} GiB")
  if info["ram_gb"] <= 17:
    warn(
      "RAM внутри среды ≤ 17 GiB: на боксе с 32 GiB это лимит WSL2, а не нехватка памяти — "
      "пропиши .wslconfig (memory=24GB, processors=<ядер>, swap=16GB) и `wsl --shutdown`"
    )


def smoke_forward() -> None:
  try:
    import numpy
    import torch
    from ultralytics import YOLO
  except ImportError:
    warn("Пропущен smoke-forward: нет torch/ultralytics")
    return
  if not torch.cuda.is_available():
    warn("Пропущен smoke-forward: нет CUDA")
    return

  print("· Smoke-forward YOLO11-m на случайном кадре 1024×1024…")
  frame = numpy.random.randint(0, 255, (1024, 1024, 3), dtype=numpy.uint8)
  try:
    model = YOLO("yolo11m.pt")
    torch.cuda.reset_peak_memory_stats()
    start = time.perf_counter()
    predictions = model.predict(source=frame, imgsz=1024, batch=1, verbose=False)
    elapsed = time.perf_counter() - start
    peak = torch.cuda.max_memory_allocated() / 1024**3
  except Exception as error:  # noqa: BLE001 — вывод должен остаться читаемым
    check("Smoke-forward", False, f"{type(error).__name__}: {error}")
    return
  info["smoke_seconds"] = round(elapsed, 2)
  info["smoke_peak_gib"] = round(peak, 2)
  info["smoke_detections"] = len(predictions[0].boxes) if predictions else 0
  check("Smoke-forward", True, f"{elapsed:.2f} с, пик {peak:.2f} GiB, детекций {info['smoke_detections']}")
  if elapsed > 2.0:
    warn("Forward дольше 2 с — проверь, не падает ли вычисление на CPU")


def main() -> int:
  print("=== R0: окружение тренировочного бокса ===")
  check_python()
  check_imports()
  check_cuda()
  check_memory_and_disk()
  smoke_forward()

  report = {"problems": problems, "warnings": warnings, "info": info}
  out = RUNS_DIR / "env.json"
  try:
    from common import dump_json

    dump_json(out, report)
  except Exception as error:  # noqa: BLE001
    warn(f"Не записал {out}: {error}")

  if problems:
    print("\nЧинить перед обучением:")
    for item in problems:
      print(f"  ✗ {item}")
    return 1
  print("\nМожно обучать: R1 (smoke) → R2 (damage) → R3 (parts) → R4 (severity, если датасет есть) → R5 (eval + ONNX)")
  return 0


if __name__ == "__main__":
  sys.exit(main())
