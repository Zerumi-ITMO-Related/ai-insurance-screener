-- Приложение 8 к Положению ЦБ РФ № 755-П: коэффициент Кс, учитывающий срок эксплуатации
-- транспортного средства на момент повреждения и спрос на его неповреждённые части.
--
-- Таблица в PDF — три строки срока эксплуатации и две колонки категорий ТС; формулировки колонок
-- сохранены дословно в vehicle_label, текст строки срока — в years_label.
-- Текстовый слой PDF читает строки чисел так: 1) 0-5 (включительно) 0,80 0,80;
-- 2) 6-10 (включительно) 0,65 0,60; 3) 11-15 (включительно) 0,55 0,50.
--
-- Расхождения с transcription в docs/ai-damage-research-notes.md вынесены человеку:
--   * легковые 0-5 лет: заметки дают 0,30, PDF — 0,80;
--   * грузовые 0-5 лет: заметки дают 4,0 и называют это опечаткой издания, PDF — 0,80;
--   * грузовые 6-10 и 11-15 лет: в transcription значений второй колонки нет (колонки объединены).
--
-- Верхняя граница таблицы — 15 лет: для ТС старше 15 лет строки в приложении 8 нет, и калькулятор
-- обязан вернуть null с finding, а не экстраполировать 0,55.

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
     '0-5 (включительно)'::text, 0::smallint, 5::smallint, 0.80::numeric, 'needs_verification'::text,
     'текстовый слой PDF и чтение страницы-изображения дают 0,80; transcription в заметках — 0,30, расхождение вынесено человеку'),

    ('passenger_light_moto',
     'Легковые транспортные средства, малотоннажные грузовые транспортные средства на базе легковых и мототехника',
     '6-10 (включительно)', 6, 10, 0.65::numeric, 'human_verified',
     'текстовый слой PDF, чтение страницы-изображения и transcription совпали: 0,65'),

    ('passenger_light_moto',
     'Легковые транспортные средства, малотоннажные грузовые транспортные средства на базе легковых и мототехника',
     '11-15 (включительно)', 11, 15, 0.55::numeric, 'human_verified',
     'текстовый слой PDF, чтение страницы-изображения и transcription совпали: 0,55'),

    ('truck_bus_special',
     'Грузовые транспортные средства, автобусы, специальная техника',
     '0-5 (включительно)', 0, 5, 0.80::numeric, 'needs_verification',
     'текстовый слой PDF и чтение страницы-изображения дают 0,80; transcription — 4,0 (в заметках помечено как опечатка издания), расхождение вынесено человеку'),

    ('truck_bus_special',
     'Грузовые транспортные средства, автобусы, специальная техника',
     '6-10 (включительно)', 6, 10, 0.60::numeric, 'needs_verification',
     'текстовый слой PDF подтверждает 0,60; в transcription значений второй колонки нет — сверка человеком по рендеру страницы'),

    ('truck_bus_special',
     'Грузовые транспортные средства, автобусы, специальная техника',
     '11-15 (включительно)', 11, 15, 0.50::numeric, 'needs_verification',
     'текстовый слой PDF подтверждает 0,50; в transcription значений второй колонки нет — сверка человеком по рендеру страницы')
) AS v(vehicle_class, vehicle_label, years_label, service_years_from, service_years_to, coefficient, status, verification_note)
WHERE methodology_edition.document_number = '755-П' AND methodology_edition.effective_to IS NULL;
