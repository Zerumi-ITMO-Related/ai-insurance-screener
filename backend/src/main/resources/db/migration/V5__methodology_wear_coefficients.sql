-- Приложение 4 к Положению ЦБ РФ № 755-П: коэффициенты ΔТ и ΔL.
-- Формула п. 4.1: Н_из = 100 × (1 − e^(−(ΔТ·Т + ΔL·Пр))), где Т — срок эксплуатации (лет),
-- Пр — пробег (тыс. км).
--
-- Значения взяты из текстового слоя PDF (`.strata/attachments/edinaya-metodika.txt`), табличная
-- зона приложения 4. В PDF таблица стоит в двух колонках — «Категория (вид) транспортного средства»
-- и «Марка транспортного средства»; формулировки сохранены дословно в vehicle_label и brand_label,
-- порядок строк (п/п 1..11) — в ordinal. Легковая строка 1 в PDF разбита на восемь перечней марок,
-- поэтому у восьми строк ordinal = 1 и разные group_key.
--
-- Статусы по правилу сверки (нужно совпадение трёх источников):
--   * строка ВАЗ/ГАЗ/ЗАЗ/ТагАЗ/УАЗ/ИЖ/АЗЛК совпала со всеми тремя источниками → human_verified;
--   * остальные строки текстовый слой подтверждает, но transcription в заметках описывает приложение 4
--     по структуре Положения 441-П (малотоннажные иномарки по объёму двигателя, «иные отечественные»
--     0,047/0,0020) — таких строк в 755-П нет, значит третьего источника нет и значение ждёт
--     сверки человеком по рендеру страницы → needs_verification.

INSERT INTO methodology_wear_coefficient (
    edition_id,
    ordinal,
    vehicle_category,
    vehicle_label,
    group_key,
    brand_label,
    delta_t,
    delta_l,
    source_ref,
    status,
    verification_note
)
SELECT
    methodology_edition.id,
    v.ordinal,
    v.vehicle_category,
    v.vehicle_label,
    v.group_key,
    v.brand_label,
    v.delta_t,
    v.delta_l,
    'приложение 4',
    v.status,
    v.verification_note
FROM methodology_edition
CROSS JOIN (VALUES
    (1, 'passenger', 'Легковые автомобили', 'vaz_gaz_zaz_tagaz_uaz_izh_azlk',
     'ВАЗ (Lada), ГАЗ, ЗАЗ, ТагАЗ, УАЗ, ИЖ, АЗЛК',
     0.0570::numeric, 0.0030::numeric, 'human_verified'::text,
     'текстовый слой PDF, чтение страницы-изображения и transcription в заметках совпали: ΔТ 0,057 / ΔL 0,0030'),

    (1, 'passenger', 'Легковые автомобили', 'asia_alt',
     'Brilliance, BYD, Chery, Changan, Derways, Daewoo, Doninvest (Донинвест), FAW, Geely, Great Wall, Hafei, Haima, Lifan, Luxgen, Xin Kai, Dacia, Iran Khodro',
     0.0570::numeric, 0.0029::numeric, 'needs_verification'::text,
     'текстовый слой PDF подтверждает значение; в transcription таких строк нет (там структура 441-П по объёму двигателя) — сверка человеком по рендеру страницы'),

    (1, 'passenger', 'Легковые автомобили', 'europe',
     'Alfa Romeo, Audi, Aston Martin, Bentley, BMW, Bugatti, Ferrari, Jaguar, Maserati, Porsche, Mercedes-Benz, Mini, Rover, Citroen, Fiat, Ford, Opel, Peugeot, Renault, Saab, SEAT, Skoda, Volkswagen, Volvo, Land Rover',
     0.0420::numeric, 0.0023::numeric, 'needs_verification'::text,
     'текстовый слой PDF подтверждает значение; в transcription таких строк нет — сверка человеком по рендеру страницы'),

    (1, 'passenger', 'Легковые автомобили', 'usa',
     'Acura, Buick, Cadillac, Chevrolet, Chrysler, Dodge, Hummer, Infiniti, Jeep, Lexus, Lincoln, Mercury, Pontiac',
     0.0450::numeric, 0.0024::numeric, 'needs_verification'::text,
     'текстовый слой PDF подтверждает значение; в transcription таких строк нет — сверка человеком по рендеру страницы'),

    (1, 'passenger', 'Легковые автомобили', 'hyundai_kia_chevrolet_niva',
     'Hyundai, Kia, Ssang Yong, Chevrolet Niva',
     0.0520::numeric, 0.0026::numeric, 'needs_verification'::text,
     'текстовый слой PDF подтверждает значение; в transcription таких строк нет — сверка человеком по рендеру страницы'),

    (1, 'passenger', 'Легковые автомобили', 'japan',
     'Daihatsu, Datsun, Honda, Isuzu, Mazda, Mitsubishi, Nissan, Subaru, Suzuki, Toyota',
     0.0440::numeric, 0.0025::numeric, 'needs_verification'::text,
     'текстовый слой PDF подтверждает значение; в transcription таких строк нет — сверка человеком по рендеру страницы'),

    (1, 'passenger', 'Легковые автомобили', 'other_passenger',
     'Прочие легковые автомобили',
     0.0550::numeric, 0.0028::numeric, 'needs_verification'::text,
     'текстовый слой PDF подтверждает значение; в transcription есть строка «иные отечественные» 0,047/0,0020 — в 755-П такой строки нет, расхождение вынесено человеку'),

    (1, 'passenger', 'Легковые автомобили', 'ussr_ru_cis',
     'Производства СССР, России и стран СНГ (за исключением иностранных изготовителей)',
     0.0770::numeric, 0.0023::numeric, 'needs_verification'::text,
     'текстовый слой PDF подтверждает значение; в transcription таких строк нет — сверка человеком по рендеру страницы'),

    (2, 'truck', 'Грузовые автомобили (бортовые автомобили, фургоны, самосвалы, тягачи)', 'truck_foreign_non_cis',
     'Иностранных изготовителей, кроме стран СНГ, независимо от марки',
     0.0720::numeric, 0.0017::numeric, 'needs_verification'::text,
     'текстовый слой PDF подтверждает значение; в transcription только отсылка «грузовые — отдельные строки приложения 4» без значений'),

    (3, 'truck', 'Грузовые автомобили (бортовые автомобили, фургоны, самосвалы, тягачи)', 'truck_any',
     'Независимо от марки',
     0.1130::numeric, 0.0008::numeric, 'needs_verification'::text,
     'текстовый слой PDF подтверждает значение; в transcription только отсылка без значений'),

    (4, 'bus', 'Автобусы', 'bus_any',
     'Независимо от марки',
     0.0980::numeric, 0.0008::numeric, 'needs_verification'::text,
     'текстовый слой PDF подтверждает значение; в transcription только отсылка без значений'),

    (5, 'trolleybus_tram', 'Троллейбусы и вагоны трамваев', 'trolleybus_tram_any',
     'Независимо от марки',
     0.0900::numeric, 0.0000::numeric, 'needs_verification'::text,
     'текстовый слой PDF: ΔТ 0,09 / ΔL 0; при нулевом ΔL член ΔL·Пр обнуляется'),

    (6, 'trailer_truck', 'Прицепы и полуприцепы для грузовых автомобилей', 'trailer_truck_any',
     'Независимо от марки',
     0.0600::numeric, 0.0000::numeric, 'needs_verification'::text,
     'текстовый слой PDF: ΔТ 0,06 / ΔL 0'),

    (7, 'trailer_passenger', 'Прицепы для легковых автомобилей и жилых автомобилей (типа автомобиль-дача)', 'trailer_passenger_any',
     'Независимо от марки',
     0.0700::numeric, 0.0000::numeric, 'needs_verification'::text,
     'текстовый слой PDF: ΔТ 0,07 / ΔL 0'),

    (8, 'motorcycle', 'Мотоциклы', 'motorcycle_any',
     'Независимо от марки',
     0.0900::numeric, 0.0000::numeric, 'needs_verification'::text,
     'текстовый слой PDF: ΔТ 0,09 / ΔL 0'),

    (9, 'moped', 'Скутеры, мопеды, мотороллеры', 'moped_any',
     'Независимо от марки',
     0.1500::numeric, 0.0000::numeric, 'needs_verification'::text,
     'текстовый слой PDF: ΔТ 0,15 / ΔL 0'),

    (10, 'special', 'Сельскохозяйственные тракторы, самоходная сельскохозяйственная, пожарная, коммунальная, погрузочная, строительная, дорожная, землеройная техника и иная техника на базе автомобилей и иных самоходных базах', 'special_any',
     'Независимо от марки',
     0.0400::numeric, 0.0000::numeric, 'needs_verification'::text,
     'текстовый слой PDF: ΔТ 0,04 / ΔL 0'),

    (11, 'bicycle', 'Велосипеды', 'bicycle_any',
     'Независимо от марки',
     0.0400::numeric, 0.0000::numeric, 'needs_verification'::text,
     'текстовый слой PDF: строка 11 приложения 4 — «Велосипеды» (в transcription строки нет); ΔТ 0,04 / ΔL 0')
) AS v(ordinal, vehicle_category, vehicle_label, group_key, brand_label, delta_t, delta_l, status, verification_note)
WHERE methodology_edition.document_number = '755-П' AND methodology_edition.effective_to IS NULL;
