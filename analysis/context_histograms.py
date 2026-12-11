"""Plot transcript word counts and elapsed durations across saved context runs."""
import argparse
from collections import Counter
import csv
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw, ImageFont

from chunking.chunking import tokens
from radiotalk.common import parse_time

MINUTE_NS = 60_000_000_000
REQUIRED_FIELDS = {'id', 'content', 'segment_start_time', 'segment_end_time'}


def context_rows(path):
    with path.open(encoding='utf-8-sig', newline='') as stream:
        if path.suffix == '.csv':
            csv.field_size_limit(32 * 1024 * 1024)
            reader = csv.DictReader(stream)
            if not REQUIRED_FIELDS.issubset(reader.fieldnames or ()):
                raise ValueError(f'{path} needs full context text, ID and timestamps')
            yield from reader
        else:
            for line in stream:
                yield json.loads(line)['record']['source']


def collect(paths, db):
    """Keep distinct context metrics and a text fingerprint in temporary SQLite."""
    db.execute('CREATE TABLE contexts (id TEXT PRIMARY KEY, words INTEGER, duration INTEGER, text_hash TEXT)')
    rows = 0
    for path in paths:
        for number, row in enumerate(context_rows(path), 1):
            try:
                context_id, content = row['id'], row['content']
                if not context_id or not isinstance(content, str):
                    raise ValueError('Missing context ID or transcript')
                duration = parse_time(row['segment_end_time']) - parse_time(row['segment_start_time'])
                if duration < 0:
                    raise ValueError('Context ends before it starts')
                metrics = len(tokens(content)), duration, sha256(content.encode('utf-8')).hexdigest()
                cursor = db.execute('INSERT OR IGNORE INTO contexts VALUES (?, ?, ?, ?)', (context_id, *metrics))
                if not cursor.rowcount:
                    previous = db.execute(
                        'SELECT words, duration, text_hash FROM contexts WHERE id = ?', (context_id,)
                    ).fetchone()
                    if previous != metrics:
                        raise ValueError(f'Conflicting copies of context {context_id}')
                rows += 1
            except (KeyError, TypeError, ValueError) as error:
                raise ValueError(f'{path}, record {number}: {error}') from error
    return rows


def histogram(db, column, minimum_width):
    # The column is one of the two fixed metric names supplied below.
    maximum = db.execute(f'SELECT MAX({column}) FROM contexts').fetchone()[0]
    width = max(minimum_width, (maximum // (24 * minimum_width) + 1) * minimum_width)
    counts = Counter(dict(db.execute(f'SELECT {column} / ?, COUNT(*) FROM contexts GROUP BY 1', (width,))))
    return width, [counts[i] for i in range(maximum // width + 1)]


def plot(path, bins, width, scale, title, xlabel, total):
    image = Image.new('RGB', (1600, 960), 'white')
    draw = ImageDraw.Draw(image)
    label = ImageFont.load_default(size=25)
    title_font = ImageFont.load_default(size=39)
    left, top, right, bottom = 175, 150, 1520, 785
    draw.text((left, 38), title, font=title_font, fill='#192635')
    draw.text((left, 98), f'{total:,} unique contexts', font=label, fill='#405264')
    peak = max(bins)
    tick_step = max(1, (peak + 4) // 5)
    y_max = tick_step * 5

    for level in range(0, y_max + 1, tick_step):
        y = bottom - (bottom - top) * level / y_max
        draw.line((left, y, right, y), fill='#d7e0e8', width=2)
        draw.text((left - 12, y), f'{level:,}', font=label, fill='#192635', anchor='rm')

    dx = (right - left) / len(bins)
    for index, count in enumerate(bins):
        if count:
            height = (bottom - top) * count / y_max
            draw.rectangle((left + index * dx, bottom - height,
                            left + (index + 1) * dx - 2, bottom), fill='#276b91')
    draw.line((left, top, left, bottom, right, bottom), fill='#192635', width=2)
    for edge in sorted({round(i * len(bins) / 5) for i in range(6)}):
        x = left + edge * dx
        draw.line((x, bottom, x, bottom + 7), fill='#192635', width=2)
        tick = f'{edge * width / scale:.2f}'.rstrip('0').rstrip('.')
        draw.text((x, bottom + 14), tick, font=label, fill='#192635', anchor='mt')
    draw.text(((left + right) / 2, 885), xlabel, font=label, fill='#192635', anchor='mm')
    axis = Image.new('RGBA', (240, 40))
    ImageDraw.Draw(axis).text((120, 20), 'Number of contexts', font=label, fill='#192635', anchor='mm')
    rotated = axis.rotate(90, expand=True)
    image.paste(rotated, (32, (top + bottom - rotated.height) // 2), rotated)
    image.save(path, dpi=(300, 300))


def generate(roots, output):
    paths = sorted({path.resolve() for root in roots for pattern in ('contexts.csv', 'contexts.jsonl')
                    for path in root.rglob(pattern)})
    if not paths:
        raise ValueError('No contexts.csv or contexts.jsonl files found in the selected run folders')
    with TemporaryDirectory(prefix='context-histograms-') as scratch:
        db = sqlite3.connect(Path(scratch) / 'contexts.sqlite')
        try:
            rows = collect(paths, db)
            total = db.execute('SELECT COUNT(*) FROM contexts').fetchone()[0]
            if not total:
                raise ValueError('The selected exports contain zero contexts')
            output.mkdir(parents=True, exist_ok=True)
            for column, width, scale, name, title, xlabel in (
                ('words', 25, 1, 'words_per_context.png', 'Words per context', 'Transcript words'),
                ('duration', MINUTE_NS // 6, MINUTE_NS, 'minutes_per_context.png',
                 'Minutes per context', 'Elapsed minutes'),
            ):
                width, counts = histogram(db, column, width)
                plot(output / name, counts, width, scale, title, xlabel, total)
        finally:
            db.close()
    return len(paths), rows, total


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('runs', nargs='*', type=Path, help='Run directories to scan recursively')
    parser.add_argument('--output-dir', type=Path, default=Path(__file__).parent / 'figures')
    args = parser.parse_args()
    roots = args.runs or [Path('analysis-output')]
    for root in roots:
        if not root.is_dir():
            parser.error(f'Run directory does not exist: {root}')
    try:
        files, rows, unique = generate(roots, args.output_dir)
    except (OSError, ValueError, KeyError) as error:
        parser.exit(2, f'Context histograms failed: {error}\n')
    print(f'{files:,} files, {rows:,} input rows, {unique:,} unique contexts. Saved figures to {args.output_dir}')


if __name__ == '__main__':
    main()
