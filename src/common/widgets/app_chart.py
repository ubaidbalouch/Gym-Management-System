"""Themed bar/line chart (matplotlib embedded in Tk). Falls back to a message if matplotlib is missing."""

import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional, Sequence

from src.common.theme import AppTheme

try:  # Optional dependency: the rest of the app works without charts.
    import matplotlib

    matplotlib.use("TkAgg")
    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
    from matplotlib.figure import Figure
    from matplotlib.ticker import FuncFormatter

    MATPLOTLIB_AVAILABLE = True
except ImportError:  # pragma: no cover - depends on the environment
    MATPLOTLIB_AVAILABLE = False


class AppChart(ttk.Frame):
    """A single-series bar or line chart styled to the dark theme."""

    def __init__(self, parent, kind: str = "bar", height_px: int = 260) -> None:
        super().__init__(parent, style="Surface.TFrame")
        self.kind = kind
        self.canvas = None
        self.figure = None
        if not MATPLOTLIB_AVAILABLE:
            ttk.Label(
                self,
                text="Charts need the 'matplotlib' package.\nInstall it with: python -m pip install -r requirements.txt",
                style="SurfaceMuted.TLabel",
                justify="center",
            ).pack(expand=True, pady=AppTheme.spacing.xl)
            return
        dpi = 100
        self.figure = Figure(figsize=(6, height_px / dpi), dpi=dpi)
        self.figure.patch.set_facecolor(AppTheme.colors.surface)
        self.axes = self.figure.add_subplot(111)
        self.canvas = FigureCanvasTkAgg(self.figure, master=self)
        widget = self.canvas.get_tk_widget()
        widget.configure(bg=AppTheme.colors.surface, highlightthickness=0)
        widget.pack(fill="both", expand=True)

    def set_data(
        self,
        labels: Sequence[str],
        values: Sequence[float],
        value_format: Optional[Callable[[float], str]] = None,
        title: str = "",
    ) -> None:
        if self.figure is None:
            return
        c = AppTheme.colors
        ax = self.axes
        ax.clear()
        ax.set_facecolor(c.surface)
        x = list(range(len(labels)))
        if self.kind == "line":
            ax.plot(x, values, color=c.success, linewidth=2.2, marker="o", markersize=4)
            ax.fill_between(x, values, color=c.success, alpha=0.12)
        else:
            bars = ax.bar(x, values, color=c.text_primary, width=0.6)
            peak = max(values) if values else 0
            for bar, value in zip(bars, values):
                if value and value == peak:
                    bar.set_color(c.success)
        ax.set_xticks(x)
        ax.set_xticklabels(labels, fontsize=8, color=c.text_muted)
        ax.tick_params(axis="y", labelsize=8, colors=c.text_muted, length=0)
        ax.tick_params(axis="x", length=0)
        if value_format:
            ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _p: value_format(v)))
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
        ax.spines["bottom"].set_color(c.border)
        ax.grid(axis="y", color=c.border, linewidth=0.6, alpha=0.6)
        ax.set_axisbelow(True)
        ax.set_ylim(bottom=0, top=max(1.0, max(values, default=0) * 1.15))
        if title:
            ax.set_title(title, fontsize=9, color=c.text_muted, loc="left")
        # Fixed margins: tight_layout fails (with a warning) while the widget is still tiny.
        self.figure.subplots_adjust(left=0.07, right=0.98, top=0.9 if title else 0.95, bottom=0.12)
        # Draw now rather than draw_idle(): a scheduled redraw can fire after the window closes.
        self.canvas.draw()

    def destroy(self) -> None:
        if self.figure is not None:
            self.figure.clear()
        super().destroy()
