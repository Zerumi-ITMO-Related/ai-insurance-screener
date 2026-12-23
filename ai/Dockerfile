# AI-сервис: ONNX Runtime + FastAPI. Ни torch, ни ultralytics — граф отдаётся
# ONNX Runtime, постобработка на numpy/OpenCV. Это и есть граница, отделяющая
# AGPL-код Ultralytics от инференса (AGENTS.md «выход ветки B в сервис — ONNX»).
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    # Корень пакета ai/ (от него читаются exports/), а не корень репозитория:
    # COPY кладёт пакет в /repo/ai.
    AI_PACKAGE_ROOT=/repo/ai \
    AI_ONNX_PROVIDERS=CPUExecutionProvider

WORKDIR /repo

# Зависимости отдельным слоем: перекладка кода не переустанавливает пакеты.
COPY ai/service/requirements.txt ai/service/requirements.txt
RUN pip install --no-cache-dir -r ai/service/requirements.txt

# Код пакета и выгруженные графы. Графы в git не коммитятся (ai/.gitignore),
# поэтому образ собирается на машине, где артефакты уже разложены.
COPY ai/ ai/

# Проверка на сборке, а не на первом запросе: отсутствие графа или расхождение
# контракта с сайдкаром должно быть видно сразу, а не в проде. Графы в git нет,
# поэтому сборка на машине без артефактов обязана падать, а не отдавать 503.
RUN python -c "import ai.service.app as a; h = a.health(); print(h); assert h['status'] == 'ok', 'AI-сервис собран без готовых моделей'"

EXPOSE 8000

CMD ["uvicorn", "ai.service.app:app", "--host", "0.0.0.0", "--port", "8000"]
