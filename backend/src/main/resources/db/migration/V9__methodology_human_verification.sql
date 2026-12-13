-- Итог человеческой сверки справочника 755-П (2026-12-13) и дострочка приложения 8.
--
-- Человек сверил приложения 3 и 4 с PDF (стр. 32–34): расхождений с seed нет, поэтому их строки
-- переходят в 'human_verified' и участвуют в расчёте.
--
-- Приложение 8 оказалось полнее, чем справочник держал: в таблице пять строк срока эксплуатации,
-- строки 4–5 («16-20 (включительно)» и «21 и более») лежат на стр. 46 и были пропущены парсером —
-- текстовый слой ставит их ПОСЛЕ заголовков приложений 9 и 10 той же страницы, а зона парсинга
-- обрывалась на маркере «Приложение 9». Значения продиктованы человеком по стр. 46 и побайтово
-- совпали со слоем (строки 2411–2412 файла .strata/attachments/edinaya-metodika.txt).
--
-- Этим же проходом исправляется V8: приложение 9 читается из текстового слоя (5 строк с
-- интервалами на стр. 46: Незначительный 80-100 → 0,9-1 … Значительный 0-20 → 0,5-0,6), и
-- приложение 10 читается (три таблицы на стр. 46–53). Их причины переведены в «seed не
-- перенесён» — как уже сделано для приложений 5, 6 и 7. Действительно отсутствует в источнике
-- только справочник средней стоимости ЗЧ, материалов и нормо-часа (гл. 6, ведёт РСА).

-- Строка «21 и более» не имеет верхней границы. CHECK (service_years_to >= service_years_from)
-- при NULL проходит, поэтому NULL читается как «без верхней границы», а не как незаданное значение.
ALTER TABLE methodology_service_life_coefficient
    ALTER COLUMN service_years_to DROP NOT NULL;

COMMENT ON COLUMN methodology_service_life_coefficient.service_years_to IS
    'Верхняя граница срока эксплуатации в годах; NULL — строка «N и более», верхней границы нет.';

INSERT INTO methodology_service_life_coefficient (
    edition_id,
    vehicle_class,
    vehicle_label,
    years_label,
    service_years_from,
    service_years_to,
    coefficient,
    source_ref,
    status,
    verification_note
)
SELECT
    methodology_edition.id,
    v.vehicle_class,
    v.vehicle_label,
    v.years_label,
    v.service_years_from,
    v.service_years_to,
    v.coefficient,
    'приложение 8',
    v.status,
    v.verification_note
FROM methodology_edition
CROSS JOIN (VALUES
    ('passenger_light_moto'::text,
     'Легковые транспортные средства, малотоннажные грузовые транспортные средства на базе легковых и мототехника'::text,
     '16-20 (включительно)'::text, 16::smallint, 20::smallint, 0.40::numeric, 'human_verified'::text,
     'строка 4 таблицы: продиктована человеком по стр. 46 PDF (0,40) и побайтово совпала с текстовым слоем; transcription исправлен на значения PDF'::text),

    ('truck_bus_special',
     'Грузовые транспортные средства, автобусы, специальная техника',
     '16-20 (включительно)', 16, 20, 0.35::numeric, 'human_verified',
     'строка 4 таблицы: продиктована человеком по стр. 46 PDF (0,35) и побайтово совпала с текстовым слоем'::text),

    ('passenger_light_moto',
     'Легковые транспортные средства, малотоннажные грузовые транспортные средства на базе легковых и мототехника',
     '21 и более', 21, NULL::smallint, 0.35::numeric, 'human_verified',
     'строка 5 таблицы: продиктована человеком по стр. 46 PDF (0,35) и побайтово совпала с текстовым слоем; верхней границы срока нет'::text),

    ('truck_bus_special',
     'Грузовые транспортные средства, автобусы, специальная техника',
     '21 и более', 21, NULL, 0.30::numeric, 'human_verified',
     'строка 5 таблицы: продиктована человеком по стр. 46 PDF (0,30) и побайтово совпала с текстовым слоем; верхней границы срока нет'::text)
) AS v(vehicle_class, vehicle_label, years_label, service_years_from, service_years_to, coefficient, status, verification_note)
WHERE methodology_edition.document_number = '755-П' AND methodology_edition.effective_to IS NULL;

-- Сверка человека против стр. 32–33 PDF: 90 строк трудозатрат по площади и 3 строки устранения
-- перекосов. Расхождений с seed нет, потолок таблицы — 0,30 кв. м (выше него норматива ремонта нет).
UPDATE methodology_norm_hour
   SET status = 'human_verified',
       verification_note = 'сверено человеком 2026-12-13 против стр. 32–33 PDF; значение seed совпало с текстовым слоем и рендером страницы'
 WHERE status <> 'human_verified';

UPDATE methodology_complexity_category
   SET status = 'human_verified',
       verification_note = 'сверено человеком 2026-12-13 против стр. 32–33 PDF; определения совпали дословно'
 WHERE status <> 'human_verified';

-- Сверка человека против стр. 33–34 PDF: 18 пар ΔТ/ΔL, включая перечни марок по группам.
UPDATE methodology_wear_coefficient
   SET status = 'human_verified',
       verification_note = 'сверено человеком 2026-12-13 против стр. 33–34 PDF; пары ΔТ/ΔL и состав групп марок совпали'
 WHERE status <> 'human_verified';

-- Строки 0–5 лет сверены по стр. 45 PDF (0,80 и 0,80): расхождение было в transcription заметков
-- (0,30 и 4,0), а не в seed. Заметки исправлены на значения PDF, расхождение закрыто.
UPDATE methodology_service_life_coefficient
   SET status = 'human_verified',
       verification_note = 'сверено человеком 2026-12-13 против стр. 45 PDF; расхождение transcription (0,30 / 4,0) закрыто исправлением заметок на значения PDF'
 WHERE status <> 'human_verified';

-- Пробелы покрытия: строка о ТС старше 15 лет была ложной — строки 4–5 приложения 8 есть на стр. 46.
DELETE FROM methodology_reference_gap
 WHERE section_key = 'app8_over_15_years';

UPDATE methodology_reference_gap
   SET reason = 'Таблица есть в текстовом слое PDF на стр. 46 (5 строк с интервалами: Незначительный 80-100 → 0,9-1; 60-80 → 0,8-0,9; Средний 40-60 → 0,7-0,8; 20-40 → 0,6-0,7; Значительный 0-20 → 0,5-0,6), seed не перенесён: интервалы требуют парных колонок и сверки человеком. Исправляет утверждение V8, что строк со значениями нет.'
 WHERE section_key = 'app9_damage_volume_coefficient';

UPDATE methodology_reference_gap
   SET reason = 'Три таблицы на стр. 46–53 читаются из текстового слоя PDF (проценты стоимости неповреждённых составных частей по типовым кузовам), seed не перенесён: нужен перенос трёх таблиц с построчной сверкой, пока годный остаток не считается.'
 WHERE section_key = 'app10_undamaged_elements_percent';
