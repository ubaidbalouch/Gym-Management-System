"""Reports screen (Admin): pick a report and date range, view the table, export to Excel or PDF."""

from datetime import date
import re
from tkinter import ttk
from typing import Optional

from src.common.gym_profile import current_profile
from src.common.theme import AppTheme
from src.common.utils import format_display_date
from src.common.utils.excel_exporter import export_rows_to_excel
from src.common.utils.pdf_export import MISSING_REPORTLAB, build_table_pdf
from src.common.widgets import (
    AppButton,
    AppCard,
    AppChipGroup,
    AppDateField,
    AppDropdown,
    AppTable,
    TableColumn,
    ask_save_excel,
    ask_save_pdf,
    show_error,
    show_info,
)
from src.features.auth.auth_service import Session
from src.features.auth.permissions import Permission
from .report_service import REPORTS, DateRange, ReportService, ReportTable, preset_range

PRESETS = (("this_month", "This Month"), ("last_month", "Last Month"), ("last_30", "Last 30 Days"),
           ("this_year", "This Year"))
_WIDE = {"Member", "Fee Type / Plan", "Reason", "Fee", "Received By", "Plan"}


class ReportsView(ttk.Frame):
    def __init__(self, parent, reports: ReportService, session: Session) -> None:
        super().__init__(parent, padding=AppTheme.spacing.xl)
        self.reports = reports
        self.session = session
        self.current: Optional[ReportTable] = None
        self._labels = {d.label: d for d in REPORTS}
        self.table: Optional[AppTable] = None
        self._build_ui()
        self.apply_preset("this_month")

    def _build_ui(self) -> None:
        s = AppTheme.spacing
        card = AppCard(self, title="Reports", subtitle="Revenue counts valid payments only; voids and refunds are listed separately")
        card.pack(fill="both", expand=True)
        body = card.content

        row = ttk.Frame(body, style="Surface.TFrame")
        row.pack(fill="x", pady=(0, s.sm))
        self.report_dropdown = AppDropdown(row, label="Report", options=tuple(self._labels),
                                           initial_value=REPORTS[0].label, width=20,
                                           on_select=lambda _v: self.run())
        self.report_dropdown.grid(row=0, column=0, sticky="ew", padx=(0, s.md))
        self.from_field = AppDateField(row, label="From", width=10)
        self.from_field.grid(row=0, column=1, sticky="ew", padx=(0, s.md))
        self.to_field = AppDateField(row, label="To", width=10)
        self.to_field.grid(row=0, column=2, sticky="ew", padx=(0, s.md))
        AppButton(row, text="Run", variant="primary", pill=True, command=self.run).grid(row=0, column=3, sticky="sw")
        row.columnconfigure(0, weight=2)
        row.columnconfigure(1, weight=1)
        row.columnconfigure(2, weight=1)

        self.presets = AppChipGroup(body, options=PRESETS, initial_key="this_month",
                                    on_change=self.apply_preset, surface=True)
        self.presets.pack(anchor="w", pady=(0, s.sm))

        self.summary = ttk.Label(body, text="", style="Surface.TLabel")
        self.summary.pack(anchor="w", pady=(0, s.sm))

        actions = ttk.Frame(body, style="Surface.TFrame")
        actions.pack(side="bottom", fill="x", pady=(s.sm, 0))
        if self.session.can(Permission.EXPORT_REPORTS):
            AppButton(actions, text="Export PDF", variant="outline", pill=True, command=self.export_pdf).pack(
                side="right"
            )
            AppButton(actions, text="Export Excel", variant="primary", pill=True, command=self.export_excel).pack(
                side="right", padx=(0, s.sm)
            )
        self.error_label = ttk.Label(actions, text="", style="Error.TLabel")
        self.error_label.pack(side="left")

        self.table_holder = ttk.Frame(body, style="Surface.TFrame")
        self.table_holder.pack(fill="both", expand=True)

    # ----- running ----------------------------------------------------------------------

    def apply_preset(self, key: str) -> None:
        rng = preset_range(key, self.reports.clock())
        if self.presets.get_selected() != key:
            self.presets.select(key, notify=False)
        self.from_field.set(rng.start.strftime("%d-%m-%Y"))
        self.to_field.set(rng.end.strftime("%d-%m-%Y"))
        self.run()

    def _range(self) -> DateRange:
        start, end = self.from_field.get_iso(), self.to_field.get_iso()
        if not start or not end:
            raise ValueError("Enter both dates as DD-MM-YYYY.")
        return DateRange(date.fromisoformat(start), date.fromisoformat(end))

    def select_report(self, key: str) -> None:
        label = next(d.label for d in REPORTS if d.key == key)
        self.report_dropdown.set(label)
        self.run()

    def run(self) -> Optional[ReportTable]:
        self.error_label.configure(text="")
        definition = self._labels.get(self.report_dropdown.get(), REPORTS[0])
        try:
            rng = self._range()
            table = self.reports.build(definition.key, rng)
        except ValueError as exc:
            self.error_label.configure(text=str(exc))
            return None
        self.current = table
        self.summary.configure(text=table.total + ("" if definition.uses_range else "  (date range not used)"))
        self._render(table)
        return table

    def _render(self, table: ReportTable) -> None:
        if self.table is not None:
            self.table.destroy()
        columns = tuple(
            TableColumn(
                f"c{i}", name,
                width=170 if name in _WIDE else (130 if name in ("Receipt", "Phone", "Date", "Month") else 95),
                anchor="e" if i in table.numeric_columns else "w",
            )
            for i, name in enumerate(table.columns)
        )
        self.table = AppTable(self.table_holder, columns=columns, height=12, horizontal_scroll=True)
        self.table.pack(fill="both", expand=True)
        rows = table.rows or [("No data for this period",) + ("",) * (len(table.columns) - 1)]
        tag = {"Voided": "pending", "Refunded": "pending", "No": "partial"}
        self.table.set_rows(
            rows, tag_fn=lambda r, i: next((tag[v] for v in r if v in tag), "even" if i % 2 == 0 else "odd")
        )

    # ----- export ------------------------------------------------------------------------

    def _filename(self, ext: str) -> str:
        assert self.current is not None
        slug = re.sub(r"[^a-z0-9]+", "_", self.current.title.lower()).strip("_")
        return f"{slug}_{self.from_field.get_iso() or ''}_{self.to_field.get_iso() or ''}.{ext}"

    def export_excel(self, filename: Optional[str] = None, quiet: bool = False) -> bool:
        self.session.require(Permission.EXPORT_REPORTS)
        if not self.current:
            return False
        filename = filename or ask_save_excel(self._filename("xlsx"), parent=self)
        if not filename:
            return False
        ok, msg = export_rows_to_excel(filename, self.current.columns, self.current.rows,
                                       title=f"{self.current.title} — {self.current.total}",
                                       sheet_name=self.current.title)
        if not ok:
            show_error("Export", msg, parent=self)
        elif not quiet:
            show_info("Export", msg, parent=self)
        if ok:
            self.session.audit("report.export", details=f"{self.current.title} (Excel): {filename}")
        return ok

    def export_pdf(self, filename: Optional[str] = None, quiet: bool = False) -> bool:
        self.session.require(Permission.EXPORT_REPORTS)
        if not self.current:
            return False
        filename = filename or ask_save_pdf(self._filename("pdf"), parent=self)
        if not filename:
            return False
        profile = current_profile()
        try:
            build_table_pdf(
                filename, f"{profile.name} — {self.current.title}", self.current.total,
                self.current.columns, self.current.rows,
                footer_note=f"Generated {format_display_date(date.today().isoformat())} by {self.session.user.username}",
            )
        except ImportError:
            show_error("Export", MISSING_REPORTLAB, parent=self)
            return False
        except OSError as exc:
            show_error("Export", f"Could not save the PDF:\n{exc}", parent=self)
            return False
        self.session.audit("report.export", details=f"{self.current.title} (PDF): {filename}")
        if not quiet:
            show_info("Export", f"Exported successfully to:\n{filename}", parent=self)
        return True
