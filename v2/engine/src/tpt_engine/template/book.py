"""Buku sel di memori (Tahap 16a, SPEC §4.13): satu bentuk masukan untuk inti pembentuk kasus `read_book`.

Template .xlsx (openpyxl) dan isian wizard (JSON baris per sheet) sama-sama diubah ke `Book` lalu dibaca inti yang
sama, sehingga hasilnya identik untuk data yang sama. Hanya nilai sel (tanpa gaya/validasi); antarmuka meniru bagian
kecil openpyxl yang dipakai pembaca: `sheetnames`, `book[nama]`, `sheet[1]` (sel baris kepala), `sheet["B1"]`,
`sheet.cell(r, c[, nilai])`, `sheet.iter_rows(min_row, max_col, values_only)`, `max_row`, `max_column`, `title`.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

_UNSET = object()


def col_letter(n: int) -> str:
    """Nomor kolom (1 = A) → huruf kolom Excel."""
    s = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _col_number(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n


class CellRef:
    """Sel sebuah `Sheet` (baca/tulis `value`, `column` = nomor kolom)."""

    __slots__ = ("_sheet", "column", "row")

    def __init__(self, sheet: Sheet, row: int, column: int):
        self._sheet, self.row, self.column = sheet, row, column

    @property
    def value(self) -> Any:
        return self._sheet.get(self.row, self.column)

    @value.setter
    def value(self, v: Any) -> None:
        self._sheet.set(self.row, self.column, v)


class Sheet:
    def __init__(self, title: str, rows: list[list[Any]] | None = None):
        self.title = title
        self._rows: list[list[Any]] = [list(r) for r in rows or []]

    @property
    def max_row(self) -> int:
        return len(self._rows)

    @property
    def max_column(self) -> int:
        return max((len(r) for r in self._rows), default=0)

    def get(self, row: int, column: int) -> Any:
        if row - 1 < len(self._rows) and column - 1 < len(self._rows[row - 1]):
            return self._rows[row - 1][column - 1]
        return None

    def set(self, row: int, column: int, value: Any) -> None:
        while len(self._rows) < row:
            self._rows.append([])
        r = self._rows[row - 1]
        while len(r) < column:
            r.append(None)
        r[column - 1] = value

    def cell(self, row: int, column: int, value: Any = _UNSET) -> CellRef:
        if value is not _UNSET:
            self.set(row, column, value)
        return CellRef(self, row, column)

    def __getitem__(self, key: int | str) -> Any:
        if isinstance(key, int):
            return [CellRef(self, key, c) for c in range(1, self.max_column + 1)]
        m = re.fullmatch(r"([A-Z]+)(\d+)", key)
        if not m:
            raise KeyError(key)
        return CellRef(self, int(m.group(2)), _col_number(m.group(1)))

    def iter_rows(self, min_row: int = 1, max_col: int | None = None,
                  values_only: bool = True) -> Iterator[tuple[Any, ...]]:
        width = max_col or self.max_column
        for r in range(min_row, self.max_row + 1):
            row = self._rows[r - 1]
            yield tuple(row[c] if c < len(row) else None for c in range(width))

    def rows(self) -> list[list[Any]]:
        return [list(r) for r in self._rows]


class Book:
    def __init__(self, sheets: list[Sheet] | None = None):
        self._sheets: dict[str, Sheet] = {s.title: s for s in sheets or []}

    @property
    def sheetnames(self) -> list[str]:
        return list(self._sheets)

    def __getitem__(self, name: str) -> Sheet:
        return self._sheets[name]

    def __contains__(self, name: object) -> bool:
        return name in self._sheets

    def add(self, sheet: Sheet) -> Sheet:
        self._sheets[sheet.title] = sheet
        return sheet

    def remove(self, name: str) -> None:
        self._sheets.pop(name, None)

    @classmethod
    def from_openpyxl(cls, wb: Any) -> Book:
        """Salin nilai sel workbook openpyxl (`data_only`) ke buku di memori."""
        return cls([Sheet(ws.title, [list(r) for r in ws.iter_rows(values_only=True)]) for ws in wb.worksheets])
