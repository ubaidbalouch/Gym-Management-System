"""Classes screen: weekly timetable, class roster and enrollment; Admin manages the timetable."""

import tkinter as tk
from tkinter import ttk
from typing import Callable, Optional

from src.common.theme import AppTheme
from src.common.widgets import (
    AppButton,
    AppCard,
    AppDropdown,
    AppModalDialog,
    AppTable,
    AppTextField,
    TableColumn,
    ask_confirm,
    show_error,
    show_warning,
    status_row_tag,
)
from src.features.attendance.attendance_service import AttendanceService
from src.features.auth.auth_service import Session
from src.features.auth.permissions import Permission
from src.features.trainers.trainer_service import TrainerService
from .class_service import WEEKDAYS, ClassService, GymClass, validate_class

NO_TRAINER = "No trainer"


class ClassFormDialog(AppModalDialog):
    """Add or edit a class."""

    def __init__(self, parent: tk.Misc, classes: ClassService, trainers: TrainerService, session: Session,
                 gym_class: Optional[GymClass] = None, on_saved: Optional[Callable[[int], None]] = None) -> None:
        super().__init__(parent, title=f"Edit Class — {gym_class.name}" if gym_class else "New Class", resizable=False)
        self.minsize(560, 0)
        self.classes, self.session, self.gym_class, self.on_saved = classes, session, gym_class, on_saved
        s = AppTheme.spacing
        self._trainers = {t.option_label: t.trainer_id for t in trainers.get_all(active_only=True)}
        form = ttk.Frame(self.body)
        form.pack(fill="x")
        self.name_field = AppTextField(form, label="Class Name *", placeholder="e.g. Morning Yoga", width=12, surface=False)
        self.trainer_dropdown = AppDropdown(form, label="Trainer", options=(NO_TRAINER,) + tuple(self._trainers),
                                            initial_value=NO_TRAINER, width=12, surface=False)
        self.day_dropdown = AppDropdown(form, label="Day *", options=WEEKDAYS, initial_value=WEEKDAYS[0],
                                        width=8, surface=False)
        self.capacity_field = AppTextField(form, label="Capacity *", placeholder="e.g. 15", width=6, surface=False)
        self.start_field = AppTextField(form, label="Starts (24h) *", placeholder="e.g. 07:00", width=6, surface=False)
        self.end_field = AppTextField(form, label="Ends (24h) *", placeholder="e.g. 08:00", width=6, surface=False)
        layout = ((self.name_field, 0, 0), (self.trainer_dropdown, 0, 1), (self.day_dropdown, 1, 0),
                  (self.capacity_field, 1, 1), (self.start_field, 2, 0), (self.end_field, 2, 1))
        for widget, r, c in layout:
            widget.grid(row=r, column=c, sticky="ew", padx=(0, s.md if c == 0 else 0), pady=(0, s.sm))
        form.columnconfigure(0, weight=1, uniform="class_form")
        form.columnconfigure(1, weight=1, uniform="class_form")
        self.error_var = tk.StringVar(value="")
        ttk.Label(self.body, textvariable=self.error_var, style="PageError.TLabel", wraplength=520).pack(
            anchor="w", pady=(s.xs, s.sm))
        actions = ttk.Frame(self.body)
        actions.pack(fill="x")
        AppButton(actions, text="Save Class", variant="primary", command=self.save).pack(side="right")
        AppButton(actions, text="Cancel", variant="secondary", command=self.destroy).pack(side="right", padx=(0, s.sm))
        if gym_class:
            self.name_field.set(gym_class.name)
            label = next((k for k, v in self._trainers.items() if v == gym_class.trainer_id), NO_TRAINER)
            self.trainer_dropdown.set(label)
            self.day_dropdown.set(gym_class.day_name)
            self.capacity_field.set(gym_class.capacity)
            self.start_field.set(gym_class.start_time)
            self.end_field.set(gym_class.end_time)
        self.show_modal()
        self.name_field.focus()

    def save(self) -> Optional[int]:
        self.session.require(Permission.MANAGE_CLASSES)
        try:
            data = validate_class(self.name_field.get(), self._trainers.get(self.trainer_dropdown.get()),
                                  self.day_dropdown.get(), self.start_field.get(), self.end_field.get(),
                                  self.capacity_field.get())
            if self.gym_class:
                self.classes.update(self.gym_class.class_id, data)
                class_id = self.gym_class.class_id
                self.session.audit("class.update", "class", class_id, f"{data.name} {WEEKDAYS[data.weekday]} {data.start_time}")
            else:
                class_id = self.classes.create(data)
                self.session.audit("class.create", "class", class_id, f"{data.name} {WEEKDAYS[data.weekday]} {data.start_time}")
        except ValueError as exc:
            self.error_var.set(str(exc))
            return None
        if self.on_saved:
            self.on_saved(class_id)
        self.destroy()
        return class_id


class ClassesView(ttk.Frame):
    def __init__(self, parent, classes: ClassService, trainers: TrainerService, attendance: AttendanceService,
                 session: Session) -> None:
        super().__init__(parent, padding=AppTheme.spacing.xl)
        self.classes, self.trainers, self.attendance, self.session = classes, trainers, attendance, session
        self.selected: Optional[GymClass] = None
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        s = AppTheme.spacing
        week_card = AppCard(self, title="Weekly Timetable")
        self.week_card = week_card
        week_card.pack(fill="x", pady=(0, s.md))
        self.week_frame = ttk.Frame(week_card.content, style="Surface.TFrame")
        self.week_frame.pack(fill="x")
        for day in range(7):
            self.week_frame.columnconfigure(day, weight=1, uniform="week")

        roster_card = AppCard(self, title="Class Roster")
        roster_card.pack(fill="both", expand=True)
        self.class_title = ttk.Label(roster_card.content, text="Click a class in the timetable", style="Section.TLabel")
        self.class_title.pack(anchor="w")
        self.class_info = ttk.Label(roster_card.content, text="", style="SurfaceMuted.TLabel")
        self.class_info.pack(anchor="w", pady=(0, s.sm))

        actions = ttk.Frame(roster_card.content, style="Surface.TFrame")
        actions.pack(side="bottom", fill="x", pady=(s.sm, 0))
        self.enroll_field = AppTextField(actions, placeholder="Member ID, phone or name", width=18,
                                         on_submit=self.enroll_from_field)
        self.enroll_field.pack(side="left", padx=(0, s.sm))
        AppButton(actions, text="Enroll", variant="primary", pill=True, command=self.enroll_from_field).pack(
            side="left", padx=(0, s.sm))
        AppButton(actions, text="Remove Selected", variant="outline", pill=True, command=self.remove_selected).pack(
            side="left")
        if self.session.can(Permission.MANAGE_CLASSES):
            AppButton(actions, text="Deactivate", variant="danger", pill=True,
                      command=self.deactivate_selected_class).pack(side="right")
            AppButton(actions, text="Edit Class", variant="outline", pill=True, command=self.edit_class).pack(
                side="right", padx=(0, s.sm))
            AppButton(actions, text="+ New Class", variant="primary", pill=True, command=self.new_class).pack(
                side="right", padx=(0, s.sm))
        self.feedback = ttk.Label(roster_card.content, text="", style="Success.TLabel")
        self.feedback.pack(side="bottom", anchor="w")

        self.roster_table = AppTable(
            roster_card.content,
            columns=(
                TableColumn("id", "ID", width=55, anchor="center", stretch=False),
                TableColumn("name", "Member", width=200),
                TableColumn("phone", "Phone", width=140),
                TableColumn("status", "Membership", width=110, anchor="center"),
                TableColumn("since", "Enrolled", width=110, anchor="center"),
            ),
            height=5,
        )
        self.roster_table.pack(fill="both", expand=True)

    # ----- timetable -------------------------------------------------------------------------

    def refresh(self) -> None:
        c, s = AppTheme.colors, AppTheme.spacing
        for child in self.week_frame.winfo_children():
            child.destroy()
        week = self.classes.schedule()
        for day, items in week.items():
            col = tk.Frame(self.week_frame, bg=c.surface)
            col.grid(row=0, column=day, sticky="nsew", padx=2)
            tk.Label(col, text=WEEKDAYS[day][:3].upper(), bg=c.surface, fg=c.text_muted,
                     font=AppTheme.typography.sidebar_section).pack(anchor="w", pady=(0, s.xs))
            if not items:
                tk.Label(col, text="—", bg=c.surface, fg=c.text_muted, font=AppTheme.typography.caption).pack(anchor="w")
            for gc in items:
                selected = self.selected is not None and self.selected.class_id == gc.class_id
                tile = tk.Frame(col, bg=c.surface_active if selected else c.surface_elevated, cursor="hand2",
                                highlightthickness=1, highlightbackground=c.ring if selected else c.border)
                tile.pack(fill="x", pady=2)
                fg = c.danger_text if gc.is_full else c.text_primary
                lines = (
                    (f"{gc.start_time} · {gc.enrolled}/{gc.capacity}" + (" full" if gc.is_full else ""),
                     AppTheme.typography.caption, c.danger_text if gc.is_full else c.text_muted),
                    (gc.name, AppTheme.typography.body_bold, fg),
                )
                for text, font, colour in lines:
                    lbl = tk.Label(tile, text=text, bg=tile["bg"], fg=colour, font=font, anchor="w")
                    lbl.pack(fill="x", padx=6)
                    lbl.bind("<Button-1>", lambda _e, cid=gc.class_id: self.select_class(cid))
                tile.bind("<Button-1>", lambda _e, cid=gc.class_id: self.select_class(cid))
        self.week_card.refit()
        if self.selected:
            self.select_class(self.selected.class_id, redraw=False)

    def select_class(self, class_id: int, redraw: bool = True) -> None:
        gc = self.classes.get_by_id(class_id)
        if not gc or not gc.is_active:
            self.selected = None
            self.class_title.configure(text="Click a class in the timetable")
            self.class_info.configure(text="")
            self.roster_table.clear()
            return
        self.selected = gc
        trainer = gc.trainer_name or "no trainer"
        self.class_title.configure(text=f"{gc.name} — {gc.day_name} {gc.time_label}")
        self.class_info.configure(text=f"Trainer: {trainer} · {gc.enrolled} of {gc.capacity} places taken · "
                                       f"{gc.spots_left} left")
        rows = [(r.member_id, r.name, r.phone, r.membership_status, r.enrolled_at[:10]) for r in self.classes.roster(class_id)]
        self.roster_table.set_rows(rows, tag_fn=lambda r, i: status_row_tag(str(r[3]), i))
        if redraw:
            self.refresh()

    # ----- actions -------------------------------------------------------------------------

    def _say(self, text: str, error: bool = False) -> None:
        self.feedback.configure(text=text, style="Danger.TLabel" if error else "Success.TLabel")

    def enroll_from_field(self) -> None:
        self.session.require(Permission.ENROLL_CLASSES)
        if not self.selected:
            self._say("Select a class first.", error=True)
            return
        matches = self.attendance.find_members(self.enroll_field.get())
        if len(matches) != 1:
            self._say("No member found." if not matches else
                      f"{len(matches)} members match — type the member ID instead.", error=True)
            return
        member = matches[0]
        try:
            updated = self.classes.enroll(self.selected.class_id, member.member_id)
        except ValueError as exc:
            self._say(str(exc), error=True)
            return
        self.session.audit("class.enroll", "class", updated.class_id, f"{member.name} → {updated.name}")
        self.enroll_field.clear()
        self.select_class(updated.class_id)
        self._say(f"✓ {member.name} enrolled in {updated.name}.")

    def remove_selected(self) -> None:
        self.session.require(Permission.ENROLL_CLASSES)
        values = self.roster_table.get_selected_values()
        if not self.selected or not values:
            show_warning("Selection Required", "Select a member in the roster.", parent=self)
            return
        member_id, name = int(values[0]), values[1]
        if self.classes.unenroll(self.selected.class_id, member_id):
            self.session.audit("class.unenroll", "class", self.selected.class_id, f"{name} ← {self.selected.name}")
            self.select_class(self.selected.class_id)
            self._say(f"{name} removed from {self.selected.name}.")

    def new_class(self) -> ClassFormDialog:
        return ClassFormDialog(self, self.classes, self.trainers, self.session, on_saved=self.select_class)

    def edit_class(self) -> Optional[ClassFormDialog]:
        if not self.selected:
            show_warning("Selection Required", "Select a class first.", parent=self)
            return None
        return ClassFormDialog(self, self.classes, self.trainers, self.session, self.selected,
                               on_saved=self.select_class)

    def deactivate_selected_class(self, confirm: bool = True) -> None:
        self.session.require(Permission.MANAGE_CLASSES)
        if not self.selected:
            show_warning("Selection Required", "Select a class first.", parent=self)
            return
        gc = self.selected
        if confirm and not ask_confirm(
            "Deactivate Class", f"Remove {gc.name} ({gc.day_name} {gc.time_label}) from the timetable? "
            f"{gc.enrolled} enrolled member(s) will no longer see it.", parent=self,
        ):
            return
        try:
            self.classes.set_active(gc.class_id, False)
        except ValueError as exc:
            show_error("Cannot Deactivate", str(exc), parent=self)
            return
        self.session.audit("class.deactivate", "class", gc.class_id, gc.name)
        self.selected = None
        self.select_class(gc.class_id)
        self.refresh()
