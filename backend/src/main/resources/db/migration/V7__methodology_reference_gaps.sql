-- Покрытие справочника: разделы методики, которые справочник НЕ содержит.
--
-- Нужна, чтобы отчёт мог объяснить `null` позицией со ссылкой на раздел, а не молча
-- подставлять среднее число (продуктовое правило: «никогда не выдаёт выдуманное число»).
-- Здесь только строки со статусом 'unavailable' — значение для расчёта по ним не берётся.
-- Строки, которые справочник держит (приложения 2, 3, 4, 8 и п. 4.1), в этой таблице не дублируются:
-- их статус читается из их собственных таблиц.

CREATE TABLE methodology_reference_gap (
    id SERIAL PRIMARY KEY,
    edition_id INTEGER NOT NULL REFERENCES methodology_edition (id),
    section_key VARCHAR(48) NOT NULL,
    section_label TEXT NOT NULL,
    reason TEXT NOT NULL,
    source_ref VARCHAR(64) NOT NULL,
    status VARCHAR(24) NOT NULL,
    CONSTRAINT methodology_reference_gap_status_check CHECK (status IN ('needs_verification', 'unavailable')),
    CONSTRAINT methodology_reference_gap_unique UNIQUE (edition_id, section_key)
);

INSERT INTO methodology_reference_gap (
    edition_id,
    section_key,
    section_label,
    reason,
    source_ref,
    status
)
SELECT
    methodology_edition.id,
    v.section_key,
    v.section_label,
    v.reason,
    v.source_ref,
    'unavailable'
FROM methodology_edition
CROSS JOIN (VALUES
    ('app5_individual_wear',
     'Дополнительный индивидуальный износ (нарушение технологии прежнего ремонта, неустранённые повреждения ЛКП)',
     'Таблица не извлечена: значения не сверены, а факторы, уменьшающие износ, требуют оценки по снимкам.',
     'приложение 5'),

    ('app6_zero_wear_nomenclature',
     'Номенклатура нулевого износа (детали, при неисправности которых запрещается движение ТС, элементы подушек и ремней)',
     'Список не перенесён в справочник строками: пока нет привязки деталей дела к позициям номенклатуры.',
     'приложение 6'),

    ('app7_average_annual_mileage',
     'Среднегодовые пробеги',
     'Значения не извлечены; без них нельзя подставить пробег, если пользователь его не указал.',
     'приложение 7'),

    ('app8_over_15_years',
     'Коэффициент Кс для транспортных средств старше 15 лет',
     'В приложении 8 таблица заканчивается строкой «11-15 (включительно)»: для более старых ТС строки нет, экстраполяция не допускается.',
     'приложение 8'),

    ('app9_damage_volume_coefficient',
     'Коэффициент объёма (степени) механических повреждений',
     'Таблица читается только со страницы-изображения, значения не сверены — в notes помечено «не сняты корректно».',
     'приложение 9'),

    ('app10_undamaged_elements_percent',
     'Процентное соотношение стоимости неповреждённых элементов к стоимости ТС',
     'Нужно для годных остатков; таблица требует построчной сверки, в справочнике её нет.',
     'приложение 10'),

    ('rsca_average_prices',
     'Справочники средней стоимости запасных частей, материалов и нормо-часа',
     'Ведёт РСА (гл. 6); в репозитории цен нет, поэтому калькулятор отдаёт нормо-часы и проценты, но не рубли.',
     'гл. 6')
) AS v(section_key, section_label, reason, source_ref)
WHERE methodology_edition.document_number = '755-П' AND methodology_edition.effective_to IS NULL;
