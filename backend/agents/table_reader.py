"""Finds the real table inside a CSV or a spreadsheet sheet.

Till, bank and accounting exports add title lines above the header and total
lines below the last sale. Every line left out is recorded with its reason so
the report can show it; nothing is dropped silently.
"""

import csv
import re
from collections import Counter
from dataclasses import dataclass, field
from io import StringIO

import pandas as pd

from agents.column_names import is_code_name

_DELIMITERS = (",", ";", "\t", "|")
_MAX_TITLE_LINES = 20
_MAX_QUOTED_LINES = 20
_TOTAL_LABEL = re.compile(r"(?:(?:grand|sub|net|overall)[\s-]*)?totals?\s*[:.]?|कुल|जम्मा", re.IGNORECASE)


@dataclass
class Table:
    header: list[str]
    rows: list[list]
    line_numbers: list[int]
    left_out: list[dict] = field(default_factory=list)


def _text(cell) -> str:
    return "" if cell is None or (not isinstance(cell, str) and pd.isna(cell)) else str(cell).strip()


def _filled(row: list) -> int:
    return sum(bool(_text(cell)) for cell in row)


def _plain_number(cell) -> float | None:
    try:
        return float(_text(cell).replace(",", ""))
    except ValueError:
        return None


def _adds_up(row: list, rows_above: list[list]) -> bool:
    """True if a number in the row is the sum of the numbers above it."""
    for position, cell in enumerate(row):
        value = _plain_number(cell)
        if value is None:
            continue
        above = [_plain_number(other[position]) for other in rows_above if position < len(other)]
        numbers = [n for n in above if n is not None]
        if len(numbers) > 1 and abs(sum(numbers) - value) < 0.01:
            return True
    return False


def find_table(lines: list[tuple[int, list]]) -> Table:
    """Split (line number, cells) pairs into a header, its records, and lines left out."""
    lines = [(number, row) for number, row in lines if _filled(row)]
    if not lines:
        return Table([], [], [])

    typical = Counter(_filled(row) for _, row in lines).most_common(1)[0][0]
    needed = max(0.75 * typical, min(typical, 2))
    start = next((i for i, (_, row) in enumerate(lines[:_MAX_TITLE_LINES]) if _filled(row) >= needed), 0)

    def left_out(number: int, row: list, reason: str) -> dict:
        return {"line": number, "reason": reason, "text": ",".join(_text(cell) for cell in row)[:200]}

    table = Table([_text(cell) for cell in lines[start][1]], [], [])
    table.left_out = [left_out(number, row, "title line") for number, row in lines[:start]]
    header_names = [name for name in table.header if name]

    for position, (number, row) in enumerate(lines[start + 1:], start + 1):
        cells = [_text(cell) for cell in row]
        if [cell for cell in cells if cell] == header_names:
            table.left_out.append(left_out(number, row, "repeated header"))
            continue
        first = next(cell for cell in cells if cell)
        if _TOTAL_LABEL.fullmatch(first):
            is_last = position == len(lines) - 1
            if _filled(row) < typical or (is_last and _adds_up(row, table.rows)):
                table.left_out.append(left_out(number, row, "total line"))
                continue
        table.rows.append(row)
        table.line_numbers.append(number)
    return table


def _decode(path: str) -> str:
    with open(path, "rb") as handle:
        content = handle.read()
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        return content.decode("utf-16")
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    return content.decode("latin-1")


def _records(text: str) -> list[tuple[int, str]]:
    """Split text into (line number, record), keeping line breaks inside quotes."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    records = []
    index = 0
    while index < len(lines):
        end = index + 1
        if lines[index].count('"') % 2:
            for stop in range(index + 2, min(index + _MAX_QUOTED_LINES, len(lines)) + 1):
                if "\n".join(lines[index:stop]).count('"') % 2 == 0:
                    end = stop
                    break
        records.append((index + 1, "\n".join(lines[index:end])))
        index = end
    return [(number, record) for number, record in records if record.strip()]


def _split(record: str, delimiter: str) -> list[str]:
    return next(csv.reader(StringIO(record, newline=""), delimiter=delimiter))


def _choose_delimiter(records: list[tuple[int, str]]) -> tuple[str, int]:
    """The delimiter that splits the most lines into the same number (2+) of cells."""
    best = (",", 1)
    best_score = (0, 0)
    for delimiter in _DELIMITERS:
        widths = Counter(len(_split(record, delimiter)) for _, record in records[:500])
        widths.pop(1, None)
        if not widths:
            continue
        width, count = max(widths.items(), key=lambda item: (item[1], item[0]))
        if (count, width) > best_score:
            best, best_score = (delimiter, width), (count, width)
    return best


def _split_all(records: list[tuple[int, str]]) -> list[tuple[int, list[str]]]:
    delimiter, width = _choose_delimiter(records)
    lines = []
    for number, record in records:
        cells = _split(record, delimiter)
        if len(cells) != width:
            alternatives = (_split(record, other) for other in _DELIMITERS if other != delimiter)
            cells = next((other for other in alternatives if len(other) == width), cells)
        lines.append((number, cells))
    return lines


def _tidy_csv(path: str) -> tuple[StringIO, Table]:
    """The table in a CSV file, rewritten as a plain comma-separated buffer."""
    table = find_table(_split_all(_records(_decode(path))))
    width = len(table.header)
    while width > 1 and not table.header[width - 1] and not any(
        _text(row[width - 1]) for row in table.rows if len(row) >= width
    ):
        width -= 1

    buffer = StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(table.header[:width])
    for number, row in zip(table.line_numbers, table.rows):
        if _filled(row[width:]):
            raise ValueError(
                f"Line {number} has {len(row)} values but the header has {width}. "
                "An amount with a comma may need quotes around it."
            )
        writer.writerow((row + [""] * width)[:width])
    buffer.seek(0)
    return buffer, table


def read_csv_table(path: str) -> pd.DataFrame:
    """Read a CSV into a DataFrame; lines left out are listed in ``df.attrs``."""
    buffer, table = _tidy_csv(path)
    if not table.header:
        return pd.DataFrame()
    keep_text = {
        name: str for position, name in enumerate(table.header)
        if is_code_name(name) and table.header.count(name) == 1
        and any(re.fullmatch(r"0\d+", _text(row[position])) for row in table.rows if position < len(row))
    }
    df = pd.read_csv(buffer, low_memory=False, dtype=keep_text)
    df.attrs["left_out_rows"] = table.left_out
    return df


def read_csv_as_text(path: str) -> pd.DataFrame:
    """The same rows as ``read_csv_table`` with every cell exactly as typed."""
    buffer, table = _tidy_csv(path)
    return pd.read_csv(buffer, dtype=str, keep_default_na=False) if table.header else pd.DataFrame()


def read_sheet(workbook: pd.ExcelFile, sheet_name: str | int) -> pd.DataFrame:
    """Read one worksheet, skipping title and total rows."""
    raw = pd.read_excel(workbook, sheet_name=sheet_name, header=None, dtype=object)
    numbered = list(enumerate(raw.values.tolist(), 1))
    table = find_table(numbered)
    blank = [number for number, row in numbered if not _filled(row)]
    skip = sorted(number - 1 for number in [*blank, *(item["line"] for item in table.left_out)])
    df = pd.read_excel(workbook, sheet_name=sheet_name, skiprows=skip or None)
    df.attrs["left_out_rows"] = [{**item, "sheet": str(sheet_name)} for item in table.left_out]
    return df
