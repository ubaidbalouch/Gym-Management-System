"""Themed DD-MM-YYYY date field and month-calendar picker dialog."""

from datetime import date
import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

from src.common.theme import AppTheme
from src.common.utils.dates import parse_ddmmyyyy_to_iso
from .app_button import AppButton
from .app_dialogs import AppModalDialog
from .app_text_field import AppTextField


class AppDatePickerDialog(AppModalDialog):
    """Month calendar: click a day to pick it (DD-MM-YYYY). Arrows change month; Today jumps to today."""

    _WEEKDAYS = ("Mo", "Tu", "We", "Th", "Fr", "Sa", "Su")
    _MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September",
               "October", "November", "December")

    def __init__(
        self,
        parent: tk.Misc,
        initial_date_text: str = "",
        on_select: Optional[Callable[[str], None]] = None,
    ) -> None:
        super().__init__(parent, title="Select Date", resizable=False)
        self._on_select = on_select
        iso = parse_ddmmyyyy_to_iso(initial_date_text)
        self.selected: Optional[date] = date.fromisoformat(iso) if iso else None
        shown = self.selected or date.today()
        self.year, self.month = shown.year, shown.month
        c, s = AppTheme.colors, AppTheme.spacing

        header = ttk.Frame(self.body)
        header.pack(fill="x", pady=(0, s.sm))
        AppButton(header, text="‹", variant="outline", width=2, command=lambda: self.shift(-1)).pack(side="left")
        AppButton(header, text="›", variant="outline", width=2, command=lambda: self.shift(1)).pack(side="right")
        self.title_label = ttk.Label(header, text="", style="PageSection.TLabel", anchor="center")
        self.title_label.pack(side="left", fill="x", expand=True)

        self.grid_frame = tk.Frame(self.body, bg=c.background)
        self.grid_frame.pack()
        for col, name in enumerate(self._WEEKDAYS):
            tk.Label(self.grid_frame, text=name, width=4, bg=c.background, fg=c.text_muted,
                     font=AppTheme.typography.caption).grid(row=0, column=col, pady=(0, 2))
        self._cells: list[tk.Label] = []
        for i in range(42):
            cell = tk.Label(self.grid_frame, text="", width=4, height=1, bg=c.background, fg=c.text_primary,
                            font=AppTheme.typography.body, cursor="hand2")
            cell.grid(row=1 + i // 7, column=i % 7, padx=1, pady=1, ipady=4)
            self._cells.append(cell)

        actions = ttk.Frame(self.body)
        actions.pack(fill="x", pady=(s.md, 0))
        AppButton(actions, text="Cancel", variant="secondary", command=self.destroy).pack(side="right")
        AppButton(actions, text="Today", variant="outline", command=lambda: self.pick(date.today())).pack(
            side="right", padx=(0, s.xs))
        self.bind("<Escape>", lambda _e: self.destroy())
        self._draw()
        self.show_modal()

    def shift(self, months: int) -> None:
        index = self.year * 12 + (self.month - 1) + months
        self.year, self.month = divmod(index, 12)
        self.month += 1
        self._draw()

    def _draw(self) -> None:
        c = AppTheme.colors
        self.title_label.configure(text=f"{self._MONTHS[self.month - 1]} {self.year}")
        first = date(self.year, self.month, 1)
        next_month = date(self.year + (self.month == 12), self.month % 12 + 1, 1)
        days = (next_month - first).days
        offset = first.weekday()
        today = date.today()
        for i, cell in enumerate(self._cells):
            day = i - offset + 1
            cell.unbind("<Button-1>")
            if 1 <= day <= days:
                d = date(self.year, self.month, day)
                is_selected = d == self.selected
                cell.configure(
                    text=str(day),
                    bg=c.primary if is_selected else (c.surface_active if d == today else c.surface),
                    fg=c.primary_foreground if is_selected else c.text_primary,
                    cursor="hand2",
                )
                cell.bind("<Button-1>", lambda _e, d=d: self.pick(d))
            else:
                cell.configure(text="", bg=c.background, cursor="")

    def pick(self, picked: date) -> None:
        if self._on_select:
            self._on_select(picked.strftime("%d-%m-%Y"))
        self.destroy()


class AppDateField(AppTextField):
    """Labeled DD-MM-YYYY input field with an integrated date picker button."""

    def __init__(
        self,
        parent,
        label: str = "Date (DD-MM-YYYY)",
        width: int = 18,
        surface: bool = True,
    ) -> None:
        super().__init__(
            parent,
            label=label,
            width=width,
            placeholder="DD-MM-YYYY",
            surface=surface,
            action_text="📅",
            on_action=self._open_picker,
        )

    def _open_picker(self) -> None:
        AppDatePickerDialog(self, initial_date_text=self.get(), on_select=self.set)

    def get_iso(self) -> Optional[str]:
        """Parse current value to YYYY-MM-DD, returning None if blank or invalid."""
        return parse_ddmmyyyy_to_iso(self.get())

    def is_valid_or_empty(self) -> bool:
        """Return True if field is blank or contains a valid DD-MM-YYYY date."""
        raw = self.get().strip()
        if not raw:
            return True
        return parse_ddmmyyyy_to_iso(raw) is not None
