"""Read spreadsheets the way people really send them.

A parts list from a customer or a CAD tool often has a title and a date above
the column titles, empty lines, and a "total" line at the end. InvenTree's
importer wants the column titles on the first line. This module reads a CSV,
TSV or Excel file as plain rows, and writes a tidy CSV once the line with the
column titles is known.

Reading CSV and TSV needs only the standard library. Excel files need
``openpyxl``, which InvenTree ships.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable

from .files import FileProblem

# A file with more than this is not a parts list a person will check by eye.
MAX_ROWS = 5000
MAX_COLUMNS = 60

Rows = list[list[str]]


def _cell(value: object) -> str:
    if value is None:
        return ''
    if isinstance(value, float) and value.is_integer():
        # Excel stores 3 as 3.0.
        return str(int(value))
    return ' '.join(str(value).split())


def _decode(data: bytes) -> str:
    # UTF-8 first, then the Windows code page Excel uses for CSV export.
    for encoding in ('utf-8-sig', 'cp1252'):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise FileProblem('The file is not plain text. Save it as CSV (UTF-8) and try again.')


def _trim(rows: Iterable[Iterable[object]]) -> Rows:
    """Rows as text, without empty columns at the right and empty lines at the end."""
    cleaned: Rows = []
    for index, row in enumerate(rows):
        if index >= MAX_ROWS:
            raise FileProblem(f'The file has more than {MAX_ROWS} lines.')
        cells = [_cell(value) for value in list(row)[:MAX_COLUMNS]]
        while cells and not cells[-1]:
            cells.pop()
        cleaned.append(cells)
    while cleaned and not cleaned[-1]:
        cleaned.pop()
    width = max((len(row) for row in cleaned), default=0)
    return [row + [''] * (width - len(row)) for row in cleaned]


def read_rows(data: bytes, ext: str) -> Rows:
    """Every line of the first sheet, as text. All rows have the same length."""
    if ext == 'xlsx':
        from openpyxl import load_workbook

        try:
            book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
            sheet = book.worksheets[0]
            rows = _trim(sheet.iter_rows(values_only=True))
            book.close()
        except FileProblem:
            raise
        except Exception as exc:
            raise FileProblem('This Excel file could not be opened.') from exc
    else:
        text = _decode(data)
        delimiter = '\t' if ext == 'tsv' else ','
        try:
            rows = _trim(csv.reader(io.StringIO(text, newline=''), delimiter=delimiter))
        except csv.Error as exc:
            raise FileProblem('This file could not be read as a table.') from exc
    if not rows:
        raise FileProblem('The file has no lines.')
    return rows


def titles(rows: Rows, header_row: int) -> list[str]:
    """The column titles on one line, the way InvenTree's importer names them.

    An empty title becomes "Column N". A title used twice gets a number, so
    every column can be told apart.
    """
    named: list[str] = []
    for index, title in enumerate(rows[header_row]):
        name = title.strip() or f'Column {index + 1}'
        base, count = name, 2
        while name in named:
            name = f'{base} ({count})'
            count += 1
        named.append(name)
    return named


def data_rows(rows: Rows, header_row: int, needed: Iterable[int] = ()) -> Rows:
    """The lines below the titles that hold data.

    Empty lines are dropped. So are lines with nothing in one of the ``needed``
    columns: a "Total: 14" line under a parts list has no part in it.
    """
    wanted = list(needed)
    kept: Rows = []
    for row in rows[header_row + 1 :]:
        if not any(row):
            continue
        if any(not row[index] for index in wanted):
            continue
        kept.append(row)
    return kept


def samples(rows: Rows, header_row: int, column: int, limit: int = 3) -> list[str]:
    """The first few different values of one column, to show what is in it."""
    found: list[str] = []
    for row in rows[header_row + 1 :]:
        value = row[column]
        if value and value not in found:
            found.append(value)
        if len(found) >= limit:
            break
    return found


def to_csv(header: list[str], rows: Rows) -> bytes:
    """A tidy CSV: the titles on the first line, then the data."""
    out = io.StringIO(newline='')
    writer = csv.writer(out, lineterminator='\n')
    writer.writerow(header)
    writer.writerows(rows)
    return out.getvalue().encode('utf-8')


def preview(rows: Rows, lines: int = 25, columns: int = 30, width: int = 60) -> Rows:
    """The top of the file, clipped, to show to the model."""
    return [[cell[:width] for cell in row[:columns]] for row in rows[:lines]]
