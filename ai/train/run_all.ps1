# run_all.ps1 — одно действие на Windows-хосте с NVIDIA RTX 5070 Ti.
#
# Проверяет Windows-часть, доводит WSL до нужного вида и запускает алгоритм
# (R0 → CarDD-полигоны → smoke → R2 damage-сегментация → eval/ONNX/MODEL_CARD →
# сбор артефактов) внутри Ubuntu-24.04:
#
#   powershell -ExecutionPolicy Bypass -File ai\train\run_all.ps1
#
# Это прогон damage-детектора с масками: калькулятору нужна площадь повреждения,
# а прежний прогон (damage-боксы + part-детектор) закрыт, его модели получены.
#
# Флаги:
#   -Setup             ставит то, чего нет: дистрибутив Ubuntu-24.04, пакеты внутри WSL
#   -Distro <имя>      дистрибутив WSL (по умолчанию Ubuntu-24.04)
#   -WslRepo <путь>    куда клонировать репозиторий внутри WSL (по умолчанию ~/ai-insurance-screener)
#   -Url <адрес>       адрес для клона, если git на Windows недоступен
#   -Stages <список>   какие этапы выполнить (r0,data,r1,r2,r5)
#   -Imgsz <N>         imgsz для полного прогона — например 768 после smoke
#   -Epochs <N>        число эпох для полного прогона
#   -Fresh             удалить выходы прежнего прогона в ai/runs перед стартом
#                      (ai/weights и ai/exports — обученные модели — не трогает)
#   -NoPack            не собирать артефакты в tar в конце
#
# Что скрипт НЕ делает: не ставит драйвер NVIDIA (это установка на Windows с
# возможной перезагрузкой — только руками) и не переписывает существующий .wslconfig.

param(
  [string]$Distro = "Ubuntu-24.04",
  [string]$WslRepo = "~/ai-insurance-screener",
  [string]$Url = "",
  [string]$Stages = "r0,data,r1,r2,r5",
  [int]$Imgsz = 0,
  [int]$Epochs = 0,
  [switch]$Setup,
  [switch]$Fresh,
  [switch]$NoPack
)

$ErrorActionPreference = "Stop"
$TrainDir = $PSScriptRoot
$RepoRoot = Split-Path -Parent $TrainDir

function Invoke-WslCommand([string]$Command) {
  wsl -d $Distro -- bash -lc $Command
  if ($LASTEXITCODE -ne 0) {
    throw "WSL завершился с кодом ${LASTEXITCODE}: $Command"
  }
}

function Get-WslText {
  # wsl.exe печатает UTF-16 — без смены кодировки вывода строки читаются как мусор.
  $previous = [Console]::OutputEncoding
  [Console]::OutputEncoding = [System.Text.Encoding]::Unicode
  try {
    return (& wsl.exe -l -v | Out-String)
  } finally {
    [Console]::OutputEncoding = $previous
  }
}

function Get-WslBash([string]$Command) {
  return (wsl -d $Distro -- bash -lc $Command)
}

Write-Host "== 1. GPU и драйвер (Windows) =="
$gpuLine = (nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader 2>$null)
if ($LASTEXITCODE -ne 0 -or -not $gpuLine) {
  throw "nvidia-smi не ответил: драйвер NVIDIA не установлен. Поставь ветку 570+ (CUDA 12.8+) и повтори."
}
Write-Host "  $gpuLine"
if ($gpuLine -notmatch "RTX 5070 Ti") {
  Write-Host "  ! GPU не RTX 5070 Ti — пакет рассчитан на 16 GiB VRAM: начни со smoke и снижай imgsz/batch"
}
$cudaVersion = $null
foreach ($line in (nvidia-smi)) {
  # Драйверы 610+ пишут "CUDA UMD Version: X.Y", старые — "CUDA Version: X.Y"
  if ($line -match "CUDA(?:\s+UMD)?\s+Version:\s*(\d+\.\d+)") {
    $cudaVersion = [double]$Matches[1]
    break
  }
}
if (-not $cudaVersion) {
  throw "nvidia-smi не показал CUDA Version — непонятно, какая версия поддерживается"
}
if ($cudaVersion -lt 12.8) {
  throw "CUDA Version $cudaVersion < 12.8: Blackwell (sm_120) так не работает, обнови драйвер NVIDIA"
}
Write-Host "  CUDA Version $cudaVersion — подходит для sm_120"

Write-Host "== 2. WSL и дистрибутив =="
$distroList = Get-WslText "-l -v"
if (-not ($distroList -match [regex]::Escape($Distro))) {
  if (-not $Setup) {
    throw "Дистрибутив $Distro не установлен. Или: wsl --install -d $Distro, или запусти этот скрипт с -Setup"
  }
  Write-Host "  ставлю $Distro (если WSL раньше не включался — потребуется перезагрузка Windows)"
  wsl --install -d $Distro --no-launch
  if ($LASTEXITCODE -ne 0) { throw "wsl --install завершился с кодом $LASTEXITCODE" }
  Write-Host "  Ubuntu поставлен. Перезагрузи Windows и запусти этот скрипт снова."
  exit 0
}
$distroLine = ($distroList -split "`n" | Where-Object { $_ -match [regex]::Escape($Distro) } | Select-Object -First 1)
if ($distroLine -match "\s1\s*$") {
  throw "$Distro под WSL1. Обучение требует WSL2: wsl --set-version $Distro 2"
}
Write-Host "  $Distro под WSL2"

Write-Host "== 3. .wslconfig (память WSL) =="
$wslConfig = Join-Path $env:USERPROFILE ".wslconfig"
if (-not (Test-Path $wslConfig)) {
  Copy-Item (Join-Path $TrainDir "wslconfig.example") $wslConfig
  Write-Host "  создал $wslconfig (memory=24GB, processors=8, swap=16GB) — без него WSL2 даёт ~50% RAM хоста"
  wsl --shutdown
  Start-Sleep -Seconds 3
} else {
  $configText = Get-Content $wslConfig -Raw
  if ($configText -notmatch "(?i)memory\s*=") {
    Write-Host "  ! В $wslconfig нет memory= — WSL2 ограничит память ~50% хоста (16 ГБ при 32 ГБ)"
  }
  Write-Host "  $wslconfig уже есть, не трогаю"
}

Write-Host "== 4. Пакеты внутри WSL =="
$missing = Get-WslBash "for t in git python3.12 curl; do command -v `$t >/dev/null || echo missing:`$t; done"
$missing = ($missing | Out-String).Trim()
if ($missing -match "missing:") {
  if (-not $Setup) {
    throw "Внутри $Distro не хватает: $missing. Запусти этот скрипт с -Setup"
  }
  Write-Host "  ставлю пакеты через apt (нужен sudo)"
  Invoke-WslCommand "sudo apt-get update -y && sudo apt-get install -y git python3.12 python3.12-venv python3-pip curl"
} else {
  Write-Host "  git / python3.12 / curl на месте"
}

Write-Host "== 5. GPU виден из WSL =="
$gpuInWsl = Get-WslBash "nvidia-smi -L 2>/dev/null | head -3"
if ($LASTEXITCODE -ne 0 -or -not $gpuInWsl) {
  throw "WSL не видит GPU (nvidia-smi -L пуст). Причина почти всегда в драйвере на Windows, а не внутри WSL"
}
Write-Host "  $(($gpuInWsl | Out-String).Trim())"

Write-Host "== 6. Репозиторий внутри WSL (ext4, не /mnt/c) =="
if (-not $Url) {
  $Url = (git -C $RepoRoot remote get-url origin 2>$null)
  if ($LASTEXITCODE -ne 0 -or -not $Url) {
    throw "Не удалось взять адрес репозитория из $RepoRoot — передай -Url <адрес>"
  }
}
$hasClone = Get-WslBash "test -d $WslRepo/.git && echo yes || echo no"
if ($hasClone -notmatch "yes") {
  Write-Host "  клонирую $Url в $WslRepo"
  Invoke-WslCommand "git clone $Url $WslRepo"
} else {
  # reset --hard вместо pull: история репозитория переписывалась (чистка весов), и
  # ff-only на переписанной истории падает. Игнорируемые файлы прогона (ai/runs,
  # ai/exports, ai/weights, ai/data) reset не трогает.
  Write-Host "  обновляю $WslRepo (git fetch + reset --hard origin/main)"
  Invoke-WslCommand "cd $WslRepo && git fetch origin && git reset --hard origin/main"
}

Write-Host "== 7. Алгоритм: R0 → CarDD-полигоны → smoke → R2 damage-seg → R5 =="
$shArgs = "--stages $Stages"
if ($Fresh) { $shArgs += " --fresh" }
if ($Imgsz -gt 0) { $shArgs += " --imgsz $Imgsz" }
if ($Epochs -gt 0) { $shArgs += " --epochs $Epochs" }
if (-not $NoPack) { $shArgs += " --pack" }
Invoke-WslCommand "cd $WslRepo && bash ai/train/run_all.sh $shArgs"

Write-Host ""
Write-Host "Готово. Артефакты остались в $WslRepo (ai/runs, ai/exports, ai/weights — всё в .gitignore)."
Write-Host "Возврат в эту сессию: архив из ~/ или C:\Users\Public\ai-artifacts-<дата>.tar (его кладёт --pack),"
Write-Host "либо `bash ai/train/collect_artifacts.sh --pack` руками. Отчёты числа не заменяют — забираем .onnx и .pt."
Write-Host ""
Write-Host "Severity (R4) в рутине не было: метки — категории сложности приложения 3, справочника нет."
Write-Host "Если на её запуск есть решение человека: download.py --dataset severity, crops_from_yolo.py,"
Write-Host "train_severity.py --confirm-provisional-map, eval.py --task severity, export_onnx.py --name severity."
