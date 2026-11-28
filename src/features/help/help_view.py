"""Help & quick guide: day-to-day workflows and keyboard shortcuts."""

import tkinter as tk
from tkinter import ttk

from src.common.theme import AppTheme
from src.common.widgets import AppCard

SHORTCUTS: tuple[tuple[str, str], ...] = (
    ("Ctrl+K", "Check-in desk"),
    ("Ctrl+F", "Find a member"),
    ("Ctrl+N", "New member"),
    ("F5", "Refresh this screen"),
)

_HELP_CARDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "Front desk (Check-in)",
        (
            "Type a member ID, phone or name and press Enter, then Check In.",
            "Red = blocked (no running plan); an Admin can Override with a reason.",
            "Amber = warning (fees overdue or plan ending soon) — still allowed.",
            "Members already inside get Check Out; Today's list shows who is in.",
        ),
    ),
    (
        "Members & plans",
        (
            "+ New Member saves the profile and can start the first plan.",
            "Discounts: type an amount (500) or a percentage (10%).",
            "Member details: Add / Renew Plan, Freeze / Unfreeze, Cancel (Admin).",
            "Renewals start the day after the current plan ends.",
        ),
    ),
    (
        "Fees, payments & receipts",
        (
            "Starting a plan adds its fee automatically; other fees via Payments.",
            "Record Payment → Open or Print the receipt (also reprintable later).",
            "Admin: Void or Refund a payment in Payment History (reason required).",
            "Admin: Change Amount / Delete Unpaid Fee in Member Fees.",
        ),
    ),
    (
        "Classes & trainers",
        (
            "Classes: click a class in the timetable, then Enroll by ID or phone.",
            "Only members with a current plan can join; capacity is enforced.",
            "Personal training: Member details → Training & Classes → Assign.",
            "Admin: Trainers screen for salaries; Classes for the timetable.",
        ),
    ),
    (
        "Follow-up & reports",
        (
            "Dashboard → Needs Attention lists overdue, expiring and lapsed members.",
            "Copy Reminder or Send on WhatsApp writes the message for you.",
            "Attendance shows members who have not visited in 14+ days.",
            "Admin: Reports by date range, exported to Excel or PDF.",
        ),
    ),
    (
        "Admin & safety",
        (
            "Users: add staff as Admin or Receptionist; Activity Log shows who did what.",
            "Settings: gym name for receipts, currency, payment methods, fee types, rules.",
            "A backup is made automatically every day; Back Up Now / Restore in Settings.",
            "Data lives in gym.db next to the app; backups in the backups folder.",
        ),
    ),
)


class HelpView(ttk.Frame):
    """Workflow cards (two columns, scrollable) and the keyboard shortcuts."""

    COLUMNS = 2

    def __init__(self, parent) -> None:
        super().__init__(parent, padding=AppTheme.spacing.xl)
        self._build_ui()

    def _build_ui(self) -> None:
        s, c = AppTheme.spacing, AppTheme.colors
        keys = "     ".join(f"{k}  {v}" for k, v in SHORTCUTS)
        ttk.Label(self, text=f"Keyboard shortcuts:     {keys}", style="Muted.TLabel", wraplength=760).pack(
            anchor="w", pady=(0, s.md))

        # Scrollable area so the guide never gets cut off on small windows.
        viewport = tk.Canvas(self, bg=c.background, bd=0, highlightthickness=0)
        scrollbar = ttk.Scrollbar(self, orient="vertical", command=viewport.yview)
        viewport.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        viewport.pack(side="left", fill="both", expand=True)
        grid = ttk.Frame(viewport)
        window = viewport.create_window(0, 0, anchor="nw", window=grid)
        grid.bind("<Configure>", lambda _e: viewport.configure(scrollregion=viewport.bbox("all")))
        viewport.bind("<Configure>", lambda e: self._fit(viewport, window, e.width))
        self.bind("<Enter>", lambda _e: self.bind_all(
            "<MouseWheel>", lambda e: viewport.yview_scroll(-1 if e.delta > 0 else 1, "units")))
        self.bind("<Leave>", lambda _e: self.unbind_all("<MouseWheel>"))

        self._labels: list[ttk.Label] = []
        for idx, (title, lines) in enumerate(_HELP_CARDS):
            row, col = divmod(idx, self.COLUMNS)
            card = AppCard(grid, title=title)
            card.grid(row=row, column=col, sticky="nsew", padx=(0, s.md if col < self.COLUMNS - 1 else 0),
                      pady=(0, s.md))
            for line in lines:
                label = ttk.Label(card.content, text=f"•  {line}", style="Surface.TLabel", justify="left")
                label.pack(anchor="w", pady=2)
                self._labels.append(label)
        for col in range(self.COLUMNS):
            grid.columnconfigure(col, weight=1, uniform="help")
        self.cards = [w for w in grid.winfo_children() if isinstance(w, AppCard)]

    def _fit(self, viewport: tk.Canvas, window: int, width: int) -> None:
        """Make cards fill the width and wrap their text to it."""
        viewport.itemconfigure(window, width=width)
        wrap = max(200, width // self.COLUMNS - 70)
        for label in self._labels:
            label.configure(wraplength=wrap)
        for card in self.cards:
            card.refit()
