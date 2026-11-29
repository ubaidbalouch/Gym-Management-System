"""Modal dialog base class with dark title bar and standard message/file wrappers."""

import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Callable, Optional

from src.common.theme import AppTheme, apply_dark_titlebar
from .app_button import AppButton
from .app_text_field import AppTextField


class AppModalDialog(tk.Toplevel):
    """Themed dark modal dialog centered over its parent window."""

    def __init__(
        self,
        parent: tk.Misc,
        title: str,
        width: Optional[int] = None,
        height: Optional[int] = None,
        resizable: bool = True,
    ) -> None:
        super().__init__(parent)
        self.title(title)
        self.configure(bg=AppTheme.colors.background)
        self.resizable(resizable, resizable)
        self.transient(parent.winfo_toplevel())
        apply_dark_titlebar(self)

        if width and height:
            self.geometry(f"{width}x{height}")

        self.body = ttk.Frame(self, padding=AppTheme.spacing.lg)
        self.body.pack(fill="both", expand=True)

    def show_modal(self) -> None:
        """Center relative to parent and grab modal focus."""
        self.update_idletasks()
        apply_dark_titlebar(self)
        parent = self.master.winfo_toplevel()
        px = parent.winfo_rootx() + max(0, (parent.winfo_width() - self.winfo_width()) // 2)
        py = parent.winfo_rooty() + max(0, (parent.winfo_height() - self.winfo_height()) // 2)
        self.geometry(f"+{px}+{py}")
        self.grab_set()
        self.focus_set()


def show_info(title: str, message: str, parent: Optional[tk.Misc] = None) -> None:
    messagebox.showinfo(title, message, parent=parent)


def show_warning(title: str, message: str, parent: Optional[tk.Misc] = None) -> None:
    messagebox.showwarning(title, message, parent=parent)


def show_error(title: str, message: str, parent: Optional[tk.Misc] = None) -> None:
    messagebox.showerror(title, message, parent=parent)


def ask_confirm(
    title: str,
    message: str,
    icon: str = "question",
    parent: Optional[tk.Misc] = None,
) -> bool:
    return bool(messagebox.askyesno(title, message, icon=icon, parent=parent))


def ask_save_excel(initial_filename: str = "", parent: Optional[tk.Misc] = None) -> str:
    return filedialog.asksaveasfilename(
        parent=parent,
        defaultextension=".xlsx",
        filetypes=[("Excel files", "*.xlsx"), ("All files", "*.*")],
        initialfile=initial_filename,
    )


def ask_save_pdf(initial_filename: str = "", parent: Optional[tk.Misc] = None) -> str:
    return filedialog.asksaveasfilename(
        parent=parent,
        defaultextension=".pdf",
        filetypes=[("PDF files", "*.pdf"), ("All files", "*.*")],
        initialfile=initial_filename,
    )


def run_excel_export(
    export_fn: Callable[[str], tuple[bool, str]],
    initial_filename: str = "",
    parent: Optional[tk.Misc] = None,
    on_success: Optional[Callable[[str], None]] = None,
) -> None:
    """Ask for an .xlsx destination, run ``export_fn(filename)`` and report the result.

    ``on_success(filename)`` runs after a successful export (e.g. to write the audit log).
    """
    filename = ask_save_excel(initial_filename=initial_filename, parent=parent)
    if not filename:
        return
    ok, msg = export_fn(filename)
    if ok:
        if on_success:
            on_success(filename)
        show_info("Export Complete", msg, parent=parent)
    else:
        show_error("Export Failed", msg, parent=parent)


class TextPromptDialog(AppModalDialog):
    """Ask for one line of text (e.g. a reason). ``value`` is None if cancelled."""

    def __init__(self, parent: tk.Misc, title: str, prompt: str, required: bool = True) -> None:
        super().__init__(parent, title=title, resizable=False)
        self.value: Optional[str] = None
        self._required = required
        s = AppTheme.spacing
        ttk.Label(self.body, text=prompt, style="Muted.TLabel", wraplength=420).pack(anchor="w", pady=(0, s.sm))
        self.field = AppTextField(self.body, width=36, surface=False, on_submit=self.submit)
        self.field.pack(fill="x", pady=(0, s.md))
        actions = ttk.Frame(self.body)
        actions.pack(fill="x")
        AppButton(actions, text="OK", variant="primary", command=self.submit).pack(side="right")
        AppButton(actions, text="Cancel", variant="secondary", command=self.destroy).pack(
            side="right", padx=(0, s.sm)
        )
        self.show_modal()
        self.field.focus()

    def submit(self) -> None:
        text = self.field.get().strip()
        if self._required and not text:
            self.field.set_error("Please enter a reason.")
            return
        self.value = text
        self.destroy()


def ask_text(parent: tk.Misc, title: str, prompt: str, required: bool = True) -> Optional[str]:
    """Show a TextPromptDialog and wait for it; returns the text or None if cancelled."""
    dialog = TextPromptDialog(parent, title, prompt, required)
    parent.wait_window(dialog)
    return dialog.value
