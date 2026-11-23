# AI Insurance Screener

Репозиторий для нескольких проектов сервиса предварительной сверки страховых выплат.

## Структура

- `frontend/` — клиентское приложение на React, TypeScript и Vite.
- `backend/` — JVM API на Ktor + Koin с PostgreSQL.
- `shared/` — место для общих контрактов и типов, если они понадобятся нескольким проектам.

Каждый проект хранит собственные зависимости и команды запуска. Общие правила форматирования и исключения Git находятся в корне репозитория.

## Запуск frontend

Требуется Node.js 20 или новее.

```bash
cd frontend
npm install
npm run dev
```

Для production-сборки из каталога `frontend/` выполните `npm run build`.
Инструкции по API и локальному режиму находятся в [frontend/README.md](frontend/README.md).

## Запуск backend

Требуется JDK 21 или новее и Docker Compose. Полный локальный запуск (API и PostgreSQL):

```bash
cd backend
cp .env.example .env
docker compose up --build
```

API доступен на `http://localhost:8080`; health check — `GET /health`. Контракты, лимиты загрузки и описание режима без AI приведены в [backend/README.md](backend/README.md).

## Настройка окружения

Проекты могут содержать собственные `.env.example`. Скопируйте нужный шаблон в `.env` в каталоге проекта и задайте локальные значения. Файлы `.env` не добавляются в Git.
