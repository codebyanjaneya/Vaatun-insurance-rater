"""Small helpers for reading the original grid files (read-only, cached values)."""
from __future__ import annotations

import warnings
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter as col  # noqa: F401  (re-exported)

from ..schemas import Citation


class SourceError(ValueError):
    """The source file no longer has the structure this parser was verified against."""


class Sheet:
    def __init__(self, ws):
        self.title = ws.title
        self.grid = [list(r) for r in ws.iter_rows(values_only=True)]

    def __call__(self, row: int, column: int):
        try:
            return self.grid[row - 1][column - 1]
        except IndexError:
            return None

    @property
    def max_row(self) -> int:
        return len(self.grid)

    def expect(self, row: int, column: int, text: str):
        got = self(row, column)
        if str(got).strip() != text:
            raise SourceError(f"{self.title}!{col(column)}{row}: expected {text!r}, found {got!r}")


def open_sheets(path: Path, names: list[str]) -> dict[str, Sheet]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        wb = load_workbook(path, read_only=True, data_only=True)
        try:
            return {n: Sheet(wb[n]) for n in names}
        finally:
            wb.close()


def label_cite(source: str, text: str) -> Citation:
    """Citation for a period label that exists only in the file/folder name."""
    return Citation(source=source, kind="pdf" if source.endswith(".pdf") else "xlsx", field="file name",
                    quote=text)


def xcite(source: str, sheet: str, cells: str | None, quote=None) -> Citation:
    return Citation(source=source, kind="xlsx", sheet=sheet, cells=cells, quote=None if quote is None else str(quote))
