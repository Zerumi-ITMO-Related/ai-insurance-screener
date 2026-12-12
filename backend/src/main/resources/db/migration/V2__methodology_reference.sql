-- Справочник единой методики (Положение Банка России от 04.03.2021 № 755-П).
--
-- Нормативные значения попадают в git только как SQL-diff, который сверяет человек:
-- каждая строка несёт source_ref на пункт/приложение и status. Строка со статусом
-- 'needs_verification' или 'unavailable' в расчёте не участвует — калькулятор обязан
-- вернуть null и finding, а не число из непроверенной строки.
--
-- status:
--   human_verified    — значение совпало в трёх источниках: текстовый слой PDF,
--                       рендер страницы (PNG) и transcription в docs/ai-damage-research-notes.md;
--   needs_verification — хотя бы один источник расходится, расхождение описано в verification_note;
--   unavailable       — значения в справочнике нет (не извлечено или не покрывается редакцией).

CREATE TABLE methodology_edition (
    id SERIAL PRIMARY KEY,
    document_number VARCHAR(16) NOT NULL,
    edition_label VARCHAR(96) NOT NULL,
    adopted_on DATE NOT NULL,
    effective_from DATE NOT NULL,
    effective_to DATE,
    source_ref VARCHAR(160) NOT NULL,
    status VARCHAR(24) NOT NULL,
    verification_note TEXT,
    CONSTRAINT methodology_edition_status_check CHECK (status IN ('human_verified', 'needs_verification', 'unavailable')),
    CONSTRAINT methodology_edition_period_check CHECK (effective_to IS NULL OR effective_to >= effective_from)
);

-- Пункт 4.1: формула износа и её ограничения. Хранятся отдельной строкой, чтобы
-- арифметика калькулятора имела цитируемый источник, а не «значение в коде».
CREATE TABLE methodology_wear_rule (
    id SERIAL PRIMARY KEY,
    edition_id INTEGER NOT NULL REFERENCES methodology_edition (id),
    rule_key VARCHAR(32) NOT NULL UNIQUE,
    formula_text VARCHAR(128) NOT NULL,
    max_wear_percent NUMERIC(5, 2) NOT NULL,
    source_ref VARCHAR(64) NOT NULL,
    status VARCHAR(24) NOT NULL,
    verification_note TEXT,
    CONSTRAINT methodology_wear_rule_status_check CHECK (status IN ('human_verified', 'needs_verification', 'unavailable'))
);

-- Приложение 2: закрытый словарь видов повреждений (32 термина).
-- Вид повреждения в отчёте — термин из этой таблицы, а не класс датасета.
CREATE TABLE methodology_damage_type (
    id SERIAL PRIMARY KEY,
    edition_id INTEGER NOT NULL REFERENCES methodology_edition (id),
    ordinal SMALLINT NOT NULL,
    term VARCHAR(64) NOT NULL,
    characteristic TEXT NOT NULL,
    source_ref VARCHAR(64) NOT NULL,
    status VARCHAR(24) NOT NULL,
    verification_note TEXT,
    CONSTRAINT methodology_damage_type_status_check CHECK (status IN ('human_verified', 'needs_verification', 'unavailable')),
    CONSTRAINT methodology_damage_type_ordinal_unique UNIQUE (edition_id, ordinal),
    CONSTRAINT methodology_damage_type_term_unique UNIQUE (edition_id, term)
);

-- Приложение 3: категории сложности (примечания к таблице трудозатрат).
-- Тяжесть модели — категория 1/2/3 отсюда, а не light/moderate/severe.
CREATE TABLE methodology_complexity_category (
    id SERIAL PRIMARY KEY,
    edition_id INTEGER NOT NULL REFERENCES methodology_edition (id),
    complexity_category SMALLINT NOT NULL,
    definition TEXT NOT NULL,
    remark TEXT,
    source_ref VARCHAR(64) NOT NULL,
    status VARCHAR(24) NOT NULL,
    verification_note TEXT,
    CONSTRAINT methodology_complexity_category_status_check CHECK (status IN ('human_verified', 'needs_verification', 'unavailable')),
    CONSTRAINT methodology_complexity_category_number_check CHECK (complexity_category IN (1, 2, 3)),
    CONSTRAINT methodology_complexity_category_unique UNIQUE (edition_id, complexity_category)
);

-- Приложение 3: укрупнённые показатели трудозатрат (нормо-часы).
--   kind = 'body_repair'  — строки 1..30, нормо-час по площади (area_sqm) и категории;
--   kind = 'twist_repair' — строка 31, устранение перекосов проёмов и кузова:
--                            площади нет, есть описание работ (description).
CREATE TABLE methodology_norm_hour (
    id SERIAL PRIMARY KEY,
    edition_id INTEGER NOT NULL REFERENCES methodology_edition (id),
    kind VARCHAR(24) NOT NULL,
    ordinal SMALLINT NOT NULL,
    area_sqm NUMERIC(4, 2),
    complexity_category SMALLINT NOT NULL,
    norm_hours NUMERIC(4, 1) NOT NULL,
    description TEXT,
    source_ref VARCHAR(64) NOT NULL,
    status VARCHAR(24) NOT NULL,
    verification_note TEXT,
    CONSTRAINT methodology_norm_hour_kind_check CHECK (kind IN ('body_repair', 'twist_repair')),
    CONSTRAINT methodology_norm_hour_category_check CHECK (complexity_category IN (1, 2, 3)),
    CONSTRAINT methodology_norm_hour_status_check CHECK (status IN ('human_verified', 'needs_verification', 'unavailable')),
    CONSTRAINT methodology_norm_hour_body_area_check CHECK (kind <> 'body_repair' OR area_sqm IS NOT NULL),
    CONSTRAINT methodology_norm_hour_twist_description_check CHECK (kind <> 'twist_repair' OR description IS NOT NULL)
);

-- Для body_repair площадь обязана быть уникальной в паре с категорией;
-- для twist_repair (площадь NULL) — уникальность категории.
CREATE UNIQUE INDEX methodology_norm_hour_body_area_idx
    ON methodology_norm_hour (edition_id, area_sqm, complexity_category)
    WHERE kind = 'body_repair';

CREATE UNIQUE INDEX methodology_norm_hour_twist_idx
    ON methodology_norm_hour (edition_id, complexity_category)
    WHERE kind = 'twist_repair';

-- Приложение 4: коэффициенты ΔТ и ΔL по категории и марке ТС.
-- vehicle_label / brand_label — точные формулировки колонок PDF «Категория (вид) транспортного
-- средства» и «Марка транспортного средства». group_key — стабильный код группы для сопоставления
-- с маркой из дела; бренд→group_key решается таблицей в коде (детерминированно), а не моделью.
CREATE TABLE methodology_wear_coefficient (
    id SERIAL PRIMARY KEY,
    edition_id INTEGER NOT NULL REFERENCES methodology_edition (id),
    ordinal SMALLINT NOT NULL,
    vehicle_category VARCHAR(32) NOT NULL,
    vehicle_label TEXT NOT NULL,
    group_key VARCHAR(32) NOT NULL,
    brand_label TEXT NOT NULL,
    delta_t NUMERIC(6, 4) NOT NULL,
    delta_l NUMERIC(6, 4) NOT NULL,
    source_ref VARCHAR(64) NOT NULL,
    status VARCHAR(24) NOT NULL,
    verification_note TEXT,
    CONSTRAINT methodology_wear_coefficient_status_check CHECK (status IN ('human_verified', 'needs_verification', 'unavailable')),
    CONSTRAINT methodology_wear_coefficient_category_check
        CHECK (vehicle_category IN ('passenger', 'truck', 'bus', 'trolleybus_tram', 'trailer_truck',
                                    'trailer_passenger', 'motorcycle', 'moped', 'special', 'bicycle')),
    CONSTRAINT methodology_wear_coefficient_unique UNIQUE (edition_id, vehicle_category, group_key)
);

-- Приложение 8: коэффициент Кс срока эксплуатации и спроса на неповреждённые части.
-- vehicle_label — точная формулировка колонки PDF; years_label — текст строки «Срок эксплуатации».
CREATE TABLE methodology_service_life_coefficient (
    id SERIAL PRIMARY KEY,
    edition_id INTEGER NOT NULL REFERENCES methodology_edition (id),
    vehicle_class VARCHAR(32) NOT NULL,
    vehicle_label TEXT NOT NULL,
    years_label VARCHAR(32) NOT NULL,
    service_years_from SMALLINT NOT NULL,
    service_years_to SMALLINT NOT NULL,
    coefficient NUMERIC(4, 2) NOT NULL,
    source_ref VARCHAR(64) NOT NULL,
    status VARCHAR(24) NOT NULL,
    verification_note TEXT,
    CONSTRAINT methodology_service_life_class_check CHECK (vehicle_class IN ('passenger_light_moto', 'truck_bus_special')),
    CONSTRAINT methodology_service_life_status_check CHECK (status IN ('human_verified', 'needs_verification', 'unavailable')),
    CONSTRAINT methodology_service_life_years_check CHECK (service_years_to >= service_years_from),
    CONSTRAINT methodology_service_life_unique UNIQUE (edition_id, vehicle_class, service_years_from)
);
