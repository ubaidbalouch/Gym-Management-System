"""Excel (.xlsx) export with openpyxl, with graceful handling when it is not installed."""

from typing import Iterable, Sequence

from src.common.database.db_connection import DatabaseConnection

MISSING_OPENPYXL = (
    "Excel export needs the 'openpyxl' package.\n"
    "Install it with: python -m pip install -r requirements.txt"
)


def export_rows_to_excel(
    filename: str,
    columns: Sequence[str],
    rows: Iterable[Sequence[object]],
    title: str = "",
    sheet_name: str = "Report",
) -> tuple[bool, str]:
    """Write a header row plus data rows to an .xlsx file. Returns (success, message)."""
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill
        from openpyxl.utils import get_column_letter
    except ImportError:
        return False, MISSING_OPENPYXL

    try:
        wb = Workbook()
        ws = wb.active
        ws.title = (sheet_name or "Report")[:31]
        start = 1
        if title:
            ws.cell(row=1, column=1, value=title).font = Font(bold=True, size=13)
            start = 3
        header_fill = PatternFill("solid", fgColor="27272A")
        for col, name in enumerate(columns, start=1):
            cell = ws.cell(row=start, column=col, value=name)
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = header_fill
        widths = [len(str(c)) for c in columns]
        for r, row in enumerate(rows, start=start + 1):
            for c, value in enumerate(row, start=1):
                ws.cell(row=r, column=c, value=value)
                widths[c - 1] = max(widths[c - 1], len(str(value if value is not None else "")))
        for idx, width in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(idx)].width = min(60, width + 2)
        ws.freeze_panes = ws.cell(row=start + 1, column=1)
        wb.save(filename)
        return True, f"Exported successfully to:\n{filename}"
    except Exception as exc:
        return False, f"Failed to export Excel:\n{exc}"


def export_query_to_excel(
    db: DatabaseConnection,
    query: str,
    filename: str,
    params: Sequence[object] = (),
    fill_na_columns: Iterable[str] = (),
) -> tuple[bool, str]:
    """Run a SQL query and write its rows to Excel (column names come from the query)."""
    fill = set(fill_na_columns)
    try:
        with db.session() as conn:
            cursor = conn.execute(query, tuple(params))
            columns = [d[0] for d in cursor.description]
            rows = [
                tuple("N/A" if (v is None and columns[i] in fill) else v for i, v in enumerate(row))
                for row in cursor.fetchall()
            ]
    except Exception as exc:
        return False, f"Failed to export Excel:\n{exc}"
    return export_rows_to_excel(filename, columns, rows)
