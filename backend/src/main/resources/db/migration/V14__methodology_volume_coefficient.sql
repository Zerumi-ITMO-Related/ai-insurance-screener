-- Приложение 9 к Положению ЦБ РФ № 755-П: значение коэффициента, учитывающего объём (степень)
-- механических повреждений транспортного средства (Коб), по интервалам соотношения стоимости
-- неповреждённых элементов (С₁).
--
-- Зачем и где вызывается: коэффициент входит в формулу **стоимости годных остатков** п. 5.6
-- (слой 752–763): «Стоимость годных остатков … определяются по формуле», где перечислены
-- Ц, коэффициент затрат на дефектовку, коэффициент срока эксплуатации, коэффициент объёма
-- повреждений, процентное соотношение стоимости неповреждённых элементов и их количество.
-- Прямая ссылка — п. 5.9 (слой 770–771): «Величина коэффициента определяется в соответствии
-- с приложением 9 к настоящему Положению». Других ссылок на приложение 9 в тексте нет
-- (grep «приложени* 9»). То есть таблица относится к ветке годных остатков (п. 5.x), а не к
-- расчёту расходов на ремонт п. 4.x: калькулятор расхождения выплаты с ремонтом её пока не вызывает.
--
-- Миграция сгенерирована из текстового слоя PDF программно (значения не перепечатывались):
-- шапка приложения 9 на 2384, заголовок таблицы на 2392–2394, колонки на 2413–2423
-- (строка «1 2 3» на 2423), строки значений на 2424–2428. Зона обрывается последней строкой
-- значений 2428: дальше идёт шапка таблицы приложения 10 (2429), а её маркер «Таблица 1»
-- (2410) физически лежит ПЕРЕД таблицей приложения 9 — на стр. 46 порядок чтения в слое
-- перепутан относительно рендера страницы (рендер page46.png показывает приложение 9 целиком
-- до заголовка приложения 10). Обрыв по «заголовку следующего приложения» или по «Таблица 1»
-- дал бы пустую таблицу.
--
-- Структура источника: 5 строк, нумерации строк нет (нумерованы колонки 1/2/3), ordinal
-- присвоен seed'ом по порядку строк сверху вниз. Качественная метка объёма набрана только на
-- первой строке каждой группы — «Незначительный» на строке 80-100, «Средний» на 40-60,
-- «Значительный» на 0-20; у строк 60-80 и 20-40 метка не напечатана. volume_label сохраняет
-- напечатанное (NULL там, где метки нет), volume_class — нормализованная категория,
-- распространённая на обе строки группы, чтобы калькулятор выбирал строку без чтения текста.
--
-- Интервалы, а не точки. Столбец Коб даёт диапазон (0,9-1 и т.д.), и п. 5.9 не задаёт правила
-- выбора значения внутри диапазона — это решение эксперта, в справочнике оно не зашито
-- (поэтому колонки парные, а не одна). Границы соседних интервалов С₁ перекрываются:
-- 80 встречается в строках 1 и 2, 60 — в 2 и 3, 40 и 20 аналогично; «включительно» в источнике
-- не написано. Seed сохраняет границы как напечатаны и не выбирает строку на границе — при
-- С₁ ровно на границе калькулятор обязан отдать null с finding, а не первое совпадение.
--
-- Символы формул в слое потеряны (известный дефект формульной зоны): «( )» на 2418–2419 и
-- «КОЭФФИЦИЕНТА  ,» на 2392. С рендера стр. 46 (.strata/attachments/page46.png) читается
-- «(С₁), %» для второй колонки и Коб для третьей — это имена колонок, а не значения.
--
-- Статус 'needs_verification': человек сверял рендер стр. 46 (таблица читается с него целиком),
-- но статус строки меняет только подтверждение против PDF, а не подтверждение агента.
-- До человеческой сверки значение Коб в расчёт не берётся — позиция отдаёт null с finding.

CREATE TABLE methodology_volume_coefficient (
    id SERIAL PRIMARY KEY,
    edition_id INTEGER NOT NULL REFERENCES methodology_edition (id),
    ordinal SMALLINT NOT NULL,
    volume_class VARCHAR(12) NOT NULL,
    volume_label VARCHAR(24),
    intact_share_from NUMERIC(5, 2) NOT NULL,
    intact_share_to NUMERIC(5, 2) NOT NULL,
    coefficient_min NUMERIC(4, 2) NOT NULL,
    coefficient_max NUMERIC(4, 2) NOT NULL,
    pdf_page SMALLINT NOT NULL,
    source_ref VARCHAR(64) NOT NULL,
    status VARCHAR(24) NOT NULL,
    verification_note TEXT,
    CONSTRAINT methodology_volume_class_check
        CHECK (volume_class IN ('minor', 'moderate', 'major')),
    CONSTRAINT methodology_volume_intact_share_check
        CHECK (intact_share_from >= 0 AND intact_share_to <= 100 AND intact_share_from <= intact_share_to),
    CONSTRAINT methodology_volume_coefficient_range_check
        CHECK (coefficient_min > 0 AND coefficient_max >= coefficient_min),
    CONSTRAINT methodology_volume_pdf_page_check CHECK (pdf_page BETWEEN 1 AND 53),
    CONSTRAINT methodology_volume_status_check
        CHECK (status IN ('human_verified', 'needs_verification', 'unavailable')),
    CONSTRAINT methodology_volume_unique UNIQUE (edition_id, ordinal)
);

COMMENT ON COLUMN methodology_volume_coefficient.ordinal IS
    'Порядок строки таблицы приложения 9 сверху вниз; нумерации строк в источнике нет (нумерованы колонки 1/2/3).';
COMMENT ON COLUMN methodology_volume_coefficient.volume_label IS
    'Качественная метка объёма повреждений дословно из источника. Напечатана только на первой строке группы, у строк 60-80 и 20-40 — NULL.';
COMMENT ON COLUMN methodology_volume_coefficient.volume_class IS
    'Нормализованная категория объёма (minor / moderate / major), распространённая на обе строки группы: value_label может быть NULL.';
COMMENT ON COLUMN methodology_volume_coefficient.intact_share_from IS
    'Нижняя граница интервала С₁ — соотношение стоимости неповреждённых элементов к стоимости ТС в неповреждённом виде, %. Границы соседних строк перекрываются, «включительно» в источнике нет.';
COMMENT ON COLUMN methodology_volume_coefficient.coefficient_min IS
    'Нижняя граница Коб. П. 5.9 не задаёт правила выбора значения внутри диапазона — это решение эксперта.';

INSERT INTO methodology_volume_coefficient (
    edition_id,
    ordinal,
    volume_class,
    volume_label,
    intact_share_from,
    intact_share_to,
    coefficient_min,
    coefficient_max,
    pdf_page,
    source_ref,
    status,
    verification_note
)
SELECT
    methodology_edition.id,
    v.ordinal,
    v.volume_class,
    v.volume_label,
    v.intact_share_from,
    v.intact_share_to,
    v.coefficient_min,
    v.coefficient_max,
    46::smallint,
    'приложение 9',
    'needs_verification',
    v.verification_note
FROM methodology_edition
CROSS JOIN (VALUES
    (1::smallint, 'minor'::text, 'Незначительный'::text,
     80::numeric, 100::numeric, 0.90::numeric, 1.00::numeric,
     'стр. 46 PDF, строка 2424 слоя; метка группы напечатана на этой строке; сверка с рендером страницы и transcription ещё не выполнена'::text),
    (2::smallint, 'minor'::text, NULL::text,
     60::numeric, 80::numeric, 0.80::numeric, 0.90::numeric,
     'стр. 46 PDF, строка 2425 слоя; метка объёма в источнике не напечатана, категория взята из группы строки 1; граница 80 перекрывается со строкой 1'::text),
    (3::smallint, 'moderate'::text, 'Средний'::text,
     40::numeric, 60::numeric, 0.70::numeric, 0.80::numeric,
     'стр. 46 PDF, строка 2426 слоя; метка группы напечатана на этой строке; граница 60 перекрывается со строкой 2'::text),
    (4::smallint, 'moderate'::text, NULL::text,
     20::numeric, 40::numeric, 0.60::numeric, 0.70::numeric,
     'стр. 46 PDF, строка 2427 слоя; метка объёма в источнике не напечатана, категория взята из группы строки 3; граница 40 перекрывается со строкой 3'::text),
    (5::smallint, 'major'::text, 'Значительный'::text,
     0::numeric, 20::numeric, 0.50::numeric, 0.60::numeric,
     'стр. 46 PDF, строка 2428 слоя; метка группы напечатана на этой строке; последняя строка таблицы, граница 20 перекрывается со строкой 4'::text)
) AS v (ordinal, volume_class, volume_label, intact_share_from, intact_share_to, coefficient_min, coefficient_max, verification_note);

-- Приложение 9 перенесено в справочник: строка пробела больше не утверждает, что значений нет.
DELETE FROM methodology_reference_gap
WHERE section_key = 'app9_damage_volume_coefficient';
