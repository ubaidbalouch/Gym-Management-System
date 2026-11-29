"""Attendance reports: daily and monthly visit counts, and members who stopped coming."""

from datetime import date
import tkinter as tk
from tkinter import ttk

from src.common.theme import AppTheme
from src.common.widgets import AppButton, AppCard, AppChipGroup, AppTable, StatCard, TableColumn
from src.common.utils import format_display_date
from .attendance_service import INACTIVE_AFTER_DAYS, AttendanceService

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


class AttendanceReportView(ttk.Frame):
    DAILY_DAYS = 30
    MONTHS = 12

    def __init__(self, parent, attendance: AttendanceService) -> None:
        super().__init__(parent, padding=AppTheme.spacing.xl)
        self.attendance = attendance
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        s = AppTheme.spacing
        kpis = ttk.Frame(self)
        kpis.pack(fill="x", pady=(0, s.md))
        cards = (
            ("today_card", "Today", "Check-ins today"),
            ("week_card", "Last 7 Days", "Check-ins"),
            ("month_card", "This Month", "Check-ins"),
            ("inactive_card", "Inactive", f"No visit in {INACTIVE_AFTER_DAYS}+ days"),
        )
        for col, (attr, title, caption) in enumerate(cards):
            card = StatCard(kpis, title, "0", caption=caption, badge_text="Visits" if col < 3 else "Away")
            card.grid(row=0, column=col, sticky="nsew", padx=(0, s.md if col < 3 else 0))
            kpis.columnconfigure(col, weight=1, uniform="att_kpi")
            setattr(self, attr, card)

        card = AppCard(self, title="Attendance Report")
        card.pack(fill="both", expand=True)
        bar = ttk.Frame(card.content, style="Surface.TFrame")
        bar.pack(fill="x", pady=(0, s.md))
        self.switch = AppChipGroup(
            bar,
            options=(("daily", f"Daily (last {self.DAILY_DAYS} days)"), ("monthly", "Monthly"),
                     ("inactive", "Inactive Members")),
            initial_key="daily",
            on_change=lambda _k: self.show(_k),
            surface=True,
        )
        self.switch.pack(side="left")
        AppButton(bar, text="Refresh", variant="outline", pill=True, command=self.refresh).pack(side="right")

        stack = ttk.Frame(card.content, style="Surface.TFrame")
        stack.pack(fill="both", expand=True)
        stack.rowconfigure(0, weight=1)
        stack.columnconfigure(0, weight=1)
        counts = (
            TableColumn("period", "Period", width=180),
            TableColumn("visits", "Check-ins", width=120, anchor="center"),
            TableColumn("members", "Members", width=110, anchor="center"),
            TableColumn("bar", "", width=300),
        )
        self.daily_table = AppTable(stack, columns=counts, height=12)
        self.monthly_table = AppTable(stack, columns=counts, height=12)
        self.inactive_table = AppTable(
            stack,
            columns=(
                TableColumn("id", "ID", width=55, anchor="center", stretch=False),
                TableColumn("name", "Member", width=180),
                TableColumn("phone", "Phone", width=130),
                TableColumn("plan", "Plan", width=120),
                TableColumn("last", "Last Visit", width=110, anchor="center"),
                TableColumn("days", "Days Away", width=100, anchor="center"),
            ),
            height=12,
        )
        self._tables = {"daily": self.daily_table, "monthly": self.monthly_table, "inactive": self.inactive_table}
        for table in self._tables.values():
            table.grid(row=0, column=0, sticky="nsew")
        self.show("daily")

    def show(self, key: str) -> None:
        # AppTable is a Canvas, where tkraise() raises canvas items; use the widget-level raise.
        tk.Misc.tkraise(self._tables[key])
        if self.switch.get_selected() != key:
            self.switch.select(key, notify=False)

    @staticmethod
    def _bar(value: int, peak: int) -> str:
        return "█" * round(20 * value / peak) if peak and value else ""

    def refresh(self) -> None:
        daily = self.attendance.daily_counts(self.DAILY_DAYS)
        monthly = self.attendance.monthly_counts(self.MONTHS)
        inactive = self.attendance.inactive_members()

        self.today_card.set_value(daily[0].visits)
        self.week_card.set_value(sum(d.visits for d in daily[:7]))
        self.month_card.set_value(monthly[0].visits)
        self.inactive_card.set_value(len(inactive))

        peak = max((d.visits for d in daily), default=0)
        self.daily_table.set_rows([
            (
                f"{_WEEKDAYS[date.fromisoformat(d.day).weekday()]} {format_display_date(d.day)}",
                d.visits,
                d.unique_members,
                self._bar(d.visits, peak),
            )
            for d in daily
        ])
        peak = max((m.visits for m in monthly), default=0)
        self.monthly_table.set_rows([
            (f"{_MONTHS[int(m.day[5:7]) - 1]} {m.day[:4]}", m.visits, m.unique_members, self._bar(m.visits, peak))
            for m in monthly
        ])
        rows = [
            (
                m.member_id,
                m.name,
                m.phone,
                m.plan_name,
                format_display_date(m.last_visit) if m.last_visit else "Never",
                m.days_since if m.days_since is not None else "—",
            )
            for m in inactive
        ]
        if not rows:
            rows = [("", "Everyone with a running plan visited recently", "", "", "", "")]
        self.inactive_table.set_rows(rows, tag_fn=lambda r, i: "partial" if r[0] != "" else "even")
