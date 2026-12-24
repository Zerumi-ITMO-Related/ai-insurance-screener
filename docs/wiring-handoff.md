# Состояние работ на паузе: связка backend ↔ AI-сервис ↔ frontend

Записано 2026-12-23. Это точка возврата: всё, что было на диске, лежит в git,
а список ниже описывает состояние по фактическому прогону компиляции, а не по памяти.

## Где лежит состояние

- Baseline: `e378209` (= `origin/main`). Он не менялся: в нём нет ни `ai/service/`,
  ни слоя чтения справочника методики.
- Ветка `wiring` — консолидированное поколение связки (backend + `ai/service/` + этот файл),
  собрана из `e378209`.
- Ветка `wip-main-snapshot` — побайтовый слепок рабочего дерева `main` на момент паузы
  (включая Docker-файлы, `backend/build.gradle.kts`, `frontend/src/services/api.ts`).
  Снимался plumbing-индексом: рабочее дерево и HEAD не тронуты.
- Worktree `wiring`: `/private/var/folders/p9/np5ft9xj5j3fbx97nqd_w_000000gn/T/opencode/screener-wiring`.
  Каталог временный и может быть удалён — ветка переживает его. Возобновление:
  `git worktree add <путь> wiring`.

## Что сделано

**AI-сервис (`ai/service/`, новое, не компилировалось и не запускалось)**
- `app.py` (308 строк) — FastAPI поверх выгруженных ONNX-графов: `/health` (готовность по
  факту, ленивая загрузка реестра моделей, печать расхождений контракта) и `POST /analyze`
  (один кадр → связанные наблюдения). Инференс сериализован в один поток — на M1 один
  процесс за раз. Нормо-часы и рубли эндпоинт не возвращает никогда.
- `binding.py` (172 строки) — этап [3]: связка damage × part по IoU масок ровно по правилам
  из AGENTS.md (`IoU > 0,5` → деталь; две детали → по большей площади перекрытия, равенство
  → `unresolved`; нет пересечения → `unresolved`). `area_sqm` всегда `None`: калибровки
  пиксель → м² по масштабной линейке (приложение 1) нет, поэтому из пикселей ни один
  нормо-час не выводится. Категории сложности 1/2/3 здесь нет — severity-классификатора
  в репозитории нет.
- ONNX-графы в репозиторий не входят (артефакты на боксе); сервис ожидает графы и
  сайтекары-манифесты по контракту `ai/train/onnx_contract.py`.

**Backend (правки к `e378209`)**
- `screening/AiAnalysisService.kt` — интерфейс контракта связки (выбранный поколения эталон).
- `screening/AiWireModels.kt` (новое) — wire-DTO ответа AI-сервиса.
- `screening/HttpAiAnalysisService.kt` (новое) — HTTP-клиент до CV-микросервиса.
- `screening/CvAssessmentBuilder.kt` (новое) — наблюдения CV → `ScreeningReport.aiAssessment`.
- `screening/ScreeningModels.kt` — `UploadedAttachment` получил `equals`/`hashCode` по полям
  (вместо идентичности: сравнение копий списка перестало зависеть от references).
- `model/ApiModels.kt` — контракт отчёта расширен под методику: `damageType`,
  `complexityCategory`, `damageClass` в позиции; `wearPercent`, `partsToReplace`, `notes`
  в оценке; nullable остаётся `null`, выдуманного числа в DTO нет.
- `config/AppConfig.kt` — `aiServiceUrl`, `aiTimeoutSeconds`.
- `di/BackendModule.kt` — wiring к HTTP-клиенту (на момент паулизации ссылается на символы,
  которых ещё нет, см. ниже).
- `backend/build.gradle.kts` — добавлен `ktor-client-cio-jvm`.
- `frontend/src/services/api.ts` — `analyzeCase` различает недоступность сервиса (fallback
  локального расчёта) и ошибку валидатора 4xx (фолбак не подменяет отвергнутый запрос),
  текст ошибки берётся из `{"error": {"code", "message"}}`.

## Что не сделано

Компиляция backend красная: `./gradlew compileKotlin compileTestKotlin --offline` →
120 ошибок (`compile-worktree-2.log`). По файлам:

| Файл | Ошибок | Причина |
|---|---|---|
| `screening/ScreeningService.kt` | 42 | переписан под контракт репозитория HEAD и ссылается на `database.ScreeningRecord`, `MissingDocument`, `AIDamageFindingStatus`, `DocumentKind`, `Instant`-поля, которых в текущих DTO нет |
| `screening/CvReportBuilder.kt` | 38 | построено на старой wire-модели (`CVAssessment`, `CvBox`, `CvObservation`, `CV_PART_ASSIGNED`, `photoErrors`, `photosAnalyzed/Total`, параметр `impact`) — этих символов в `AiWireModels` нет; по ответственности дублирует `CvAssessmentBuilder` |
| `screening/HttpAiAnalysisService.kt` | 28 | сверка с `AiWireModels` не доведена |
| `di/BackendModule.kt` | 11 | ждёт `CaseNumberGenerator`, `UUIDCaseNumberGenerator`, `NotConfiguredAiAnalysisService`; `aiServiceUrl` nullable, имя поля таймаута расходится с `AppConfig` |
| `screening/ScreeningModels.kt` | 1 | остаток после правки |

Тесты не запускались, `npm run build` не прогонялся, AI-сервис не поднимался.

Потерянное, восстанавливать нечем: слой чтения справочника методики
(`MethodologyRepository`, Postgres-реализация, DTO строк) ни разу не был закоммичен и
пропал из рабочего дерева — нет коммита, dangling blob, stash, worktree или снимка
Time Machine. Он пишется заново. Файлы `database/DatabaseModule.kt` и
`database/ScreeningRecord.kt` тоже отсутствуют и в HEAD не были: их нельзя «восстановить»,
репозиторий кейсов — `screening/ScreeningRepository` с `ScreeningCaseRecord` из HEAD.

Справочник методики при этом цел и закоммичен: миграции `V2…V14`
(`backend/src/main/resources/db/migration/`), 158 `human_verified` / 293 `needs_verification`
/ 2 `unavailable`.

## Порядок продолжения

1. Убрать старое поколение: решить по `CvReportBuilder.kt` — переписать на
   `AiObservationWire`/`AiAnalyzeResponseWire` или удалить в пользу `CvAssessmentBuilder`
   (одна ответственность, два файла — лишнее).
2. Добить недостающие символы: `CaseNumberGenerator` + `UUIDCaseNumberGenerator`,
   `NotConfiguredAiAnalysisService`; привести `AppConfig` и `BackendModule` к одним именам
   (`aiTimeoutSeconds`) и к `aiServiceUrl: String?` (не настроен → placeholder-отчёт).
3. Свести `HttpAiAnalysisService.kt` с `AiWireModels.kt`.
4. Свести `ScreeningService.kt` с контрактом репозитория HEAD (`ScreeningCaseRecord`),
   закрыть `MissingDocument` и статусы находок; `Instant` → тот тип, который держит DTO.
5. Написать слой справочника заново: `MethodologyRepository` + Postgres-реализация +
   DTO строк, редакция по дате ДТП, строки `!= human_verified` не участвуют в расчёте.
6. Детерминированный калькулятор поверх справочника (приложение 3 ≤ 0,30 м² → ремонт,
   > 0,30 → путь «замена» с finding, рубли — только при наличии цен РСА/каталога).
   До этого отчёт остаётся placeholder: правило «ни выдуманного числа».
7. Frontend: `ReportView` под новые поля оценки + синхрон `types.ts`; проверка `npm run build`.
8. Ворота: свежая база `DROP DATABASE … ; CREATE DATABASE …` и прогон `V1…V14`,
   `./gradlew test`, `npm run build`.

## Что надо подтвердить при возобновлении

- Поколение связки выбрано по `AiAnalysisService.kt` / `HttpAiAnalysisService.kt` /
  `CvAssessmentBuilder.kt` (зафиксировано 2026-12-23). Альтернатива — вернуть
  wire-модель `CvReportBuilder` — не выбрана.
- `wip-main-snapshot` — страховка, не рабочая ветка: в ней старое поколение
  `ScreeningService.kt` (208 строк), `CvAssessmentBuilder.kt` (235), `HttpAiAnalysisService.kt` (133),
  `ScreeningModels.kt` (27). Слияние по этим четырём файлам в пользу `wiring`.
- Ничего не публикуется наружу: аутентификации и rate limiting в каркасе нет.
