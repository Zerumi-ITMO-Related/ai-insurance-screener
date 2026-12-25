"""Сверка seed'а справочника методики с текстовым слоем PDF (stdlib, без зависимостей).

Запуск: python3 backend/tools/methodology_seed_check.py

Зачем: seed справочника обязан собираться из источника и проверяться против него
кодовым прогоном, а не «на глаз» — иначе одна и та же деталь при двух запросах
получает разные числа. Текст справочника в LLM и OCR не подаётся (AGENTS.md).

Покрытие: приложение 10 к п. 5.6 (`V16__methodology_intact_parts_share.sql`).
Слой чередует блоки, поэтому проверка идёт по порядку имён, а не по зоне
«до заголовка следующего приложения»:
  * шапка таблицы разорвана границей 46/47 — первые половинки подписей граф на
    стр. 46, их продолжения («указанных в графах 3, 4, 5», «кузовом, имеющим
    2 двери»…) — уже после маркера «Страница 47», и только за ними строка
    номеров 2…5 и первые значения; обрывать зону на маркере нельзя;
  * строки блока «Кузовные детали…» на стр. 47, итог блока — на строке 1;
  * имя строки 33 разорвано границей страницы: «Двигатель в сборе с навесным»
    на стр. 47, «оборудованием» и значения на стр. 48, между частями имени —
    шапки граф 2 и 3 того же подразделения.
"""
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
LAYER = REPO / '.strata' / 'attachments' / 'edinaya-metodika.txt'
MIGRATION = REPO / 'backend' / 'src' / 'main' / 'resources' / 'db' / 'migration' \
    / 'V16__methodology_intact_parts_share.sql'

FOOTER_MARKS = ('О единой методике определения размера расходов',
                'Положение Банка России от 04 марта 2021 г. № 755-П',
                'Документ сохранен с портала docs.cntd.ru')
PAGES = (46, 47, 48)

# Имя строки 33 в слое разорвано, поэтому его поиск — хвост имени на стр. 48.
NEEDLE_OVERRIDES = {'33': 'оборудованием'}

# Суммы строк верхнего уровня по графам (проценты): блок кузова — итог на строке 1
# («50 45 41,4 45,8»), остальные узлы — итог на строке самого узла («Топливная
# система 2,5»). Дочерние доли лежат ВНУТРИ родительской, поэтому суммируются
# только строки без parent_row_key.
BLOCK_SHARES = {
    'body': {2: 50.0, 3: 45.0, 4: 41.4, 5: 45.8},
    'engine': {2: 10.7, 3: 12.7},
    'fuel': {2: 2.5},
    'transmission': {2: 4.5},
    'suspension': {2: 10.0, 3: 10.0},
    'steering': {2: 3.0},
    'brakes': {2: 3.5},
    'electrical': {2: 13.6},
}
# Свёртка корней всех узлов, кроме блока кузова, по всем графам каждого узла
# (у двигателя и подвески их две). Такого итога источник не печатает — ни в слое,
# ни на рендере стр. 48: это инвариант seed'а, сторож от потерянной или лишней
# строки узла.
NODES_TOTAL = 70.5


def norm(text: str) -> str:
    return re.sub(r'\s+', ' ', text).strip().lower()


def page_streams(lines):
    """Слои страниц: блок «Страница N» описывает контент ДО него, значения строки
    лежат между маркером своей страницы и маркером следующей."""
    streams, page, buf = {}, None, []
    for line in lines:
        mark = re.search(r'^Страница (\d+)\s*$', line.strip())
        if mark:
            if page is not None:
                streams[page] = norm(' '.join(buf))
            page, buf = int(mark.group(1)), []
            continue
        if any(f in line for f in FOOTER_MARKS):
            continue
        buf.append(line)
    if page is not None:
        streams[page] = norm(' '.join(buf))
    return streams


def parse_field(field: str):
    if field == 'NULL::text':
        return None
    if field.endswith("'::text"):
        return field[1:-len("'::text")]
    if field.endswith('::numeric'):
        return float(field[:-len('::numeric')])
    if field.endswith('::smallint'):
        return int(field[:-len('::smallint')])
    raise ValueError(f'неизвестное поле seed: {field[:40]}')


def seed_rows(sql: str):
    """Строки VALUES миграции: 11 полей в порядке SELECT-списка."""
    rows = []
    for line in sql.splitlines():
        if not re.match(r"^\s+\('", line):
            continue
        fields = re.findall(r"'(?:[^']|'')*'::text|NULL::text|\d+(?:\.\d+)?::numeric|\d+::smallint", line)
        if len(fields) != 11:
            raise ValueError(f'строка VALUES с {len(fields)} полями: {line[:80]}')
        row_key, block_key, _block_label, part_name, parent, graph_no, graph_key, _graph_label, \
            share, page, _note = [parse_field(f) for f in fields]
        rows.append({'row_key': row_key, 'block_key': block_key, 'part_name': part_name,
                     'parent_row_key': parent, 'graph_no': graph_no, 'graph_key': graph_key,
                     'share_percent': share, 'pdf_page': page})
    return rows


def main() -> int:
    if not LAYER.exists():
        print(f'нет текстового слоя: {LAYER}')
        return 1
    sql = MIGRATION.read_text(encoding='utf-8')
    rows = seed_rows(sql)

    streams = page_streams(LAYER.read_text(encoding='utf-8').splitlines())
    combined, bounds = '', []
    for page in PAGES:
        bounds.append((len(combined), len(combined) + len(streams[page]), page))
        combined += streams[page] + ' '

    def page_of(offset):
        for start, end, page in bounds:
            if start <= offset < end:
                return page
        return None

    by_row = []
    for row in rows:
        if by_row and by_row[-1]['row_key'] == row['row_key']:
            by_row[-1]['values'].append((row['graph_no'], row['share_percent']))
            by_row[-1]['pages'].add(row['pdf_page'])
        else:
            by_row.append({'row_key': row['row_key'], 'block_key': row['block_key'],
                           'part_name': row['part_name'], 'parent_row_key': row['parent_row_key'],
                           'values': [(row['graph_no'], row['share_percent'])],
                           'pages': {row['pdf_page']}})

    errors = []
    pointer = 0
    names = [norm(r['part_name']) for r in by_row]
    for row in by_row:
        needle = norm(NEEDLE_OVERRIDES.get(row['row_key'], row['part_name']))
        start = combined.find(needle, pointer)
        if start < 0:
            errors.append(f"строка {row['row_key']}: имя «{row['part_name']}» не найдено в слое 46–48 "
                          'по порядку следования строк')
            continue
        pointer = start + len(needle)
        later = [combined.find(n, pointer) for n in names if n != needle]
        later = [i for i in later if i >= 0]
        segment = combined[pointer:min(later) if later else pointer + 140]
        numbers = [(float(m.group(0).replace(',', '.')), m.start())
                   for m in re.finditer(r'\d+,\d+|\d+', segment)]
        expected = [v for _, v in sorted(row['values'])]
        got = [v for v, _ in numbers[:len(expected)]]
        if got != expected:
            errors.append(f"строка {row['row_key']}: ожидалось {expected}, в слое {got} "
                          f"(«{row['part_name'][:40]}»)")
        elif numbers and page_of(pointer + numbers[0][1]) != next(iter(row['pages'])):
            errors.append(f"строка {row['row_key']}: первое значение на стр. "
                          f"{page_of(pointer + numbers[0][1])}, в seed объявлена "
                          f"{sorted(row['pages'])}")

    keys = [(r['row_key'], r['graph_no']) for r in rows]
    if len(keys) != len(set(keys)):
        errors.append('seed: дубли (row_key, graph_no)')
    known = {r['row_key'] for r in rows}
    orphans = [r['row_key'] for r in rows if r['parent_row_key'] and r['parent_row_key'] not in known]
    if orphans:
        errors.append(f'seed: ссылки на отсутствующие подразделы: {orphans}')

    top = {}
    for r in rows:
        if r['parent_row_key'] is None:
            top.setdefault((r['block_key'], r['graph_no']), 0.0)
            top[(r['block_key'], r['graph_no'])] += r['share_percent']
    for block_key, graphs in BLOCK_SHARES.items():
        for graph_no, share in graphs.items():
            got = top.get((block_key, graph_no))
            if got is None or abs(got - share) > 1e-9:
                errors.append(f'блок {block_key} графа {graph_no}: сумма строк верхнего уровня '
                              f'{got}, в источнике напечатано {share}')
    total = sum(v for (block_key, _), v in top.items() if block_key != 'body')
    if abs(total - NODES_TOTAL) > 1e-9:
        errors.append(f'свёртка корней узлов (кроме кузова): seed {total}, ожидалось {NODES_TOTAL}')

    print(f'миграция: {MIGRATION.name}')
    print(f'строк VALUES: {len(rows)}, имён строк: {len(by_row)}, блоков: {len(BLOCK_SHARES)}')
    print(f'страницы: {sorted({r["pdf_page"] for r in rows})}')
    if errors:
        print('РАСХОЖДЕНИЯ:')
        for e in errors:
            print('  ' + e)
        return 1
    print('Сверка seed' + "'а с текстовым слоем: расхождений ноль.")
    return 0


if __name__ == '__main__':
    sys.exit(main())
