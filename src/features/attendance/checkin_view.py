"""Front-desk check-in: find a member fast, see if they may enter, check in/out, and today's list."""

from tkinter import ttk
from typing import Optional

from src.common.theme import AppTheme
from src.common.utils import format_display_date, format_pkr
from src.common.widgets import (
    AppButton,
    AppCard,
    AppTable,
    AppTextField,
    StatusChip,
    TableColumn,
    ask_text,
    show_warning,
)
from src.features.auth.auth_service import Session
from src.features.auth.permissions import Permission
from src.features.members.member_model import Member
from .attendance_service import AttendanceService, CheckInAssessment, CheckInBlocked


class CheckInView(ttk.Frame):
    def __init__(self, parent, attendance: AttendanceService, session: Session) -> None:
        super().__init__(parent, padding=AppTheme.spacing.xl)
        self.attendance = attendance
        self.session = session
        self.assessment: Optional[CheckInAssessment] = None
        self._matches: list[Member] = []
        self._build_ui()
        self.refresh()

    # ----- layout ----------------------------------------------------------------------

    def _build_ui(self) -> None:
        s = AppTheme.spacing
        self.columnconfigure(0, weight=1, uniform="checkin")
        self.columnconfigure(1, weight=1, uniform="checkin")
        self.rowconfigure(0, weight=1)

        # Left: find + member panel
        left = AppCard(self, title="Check In", subtitle="Type a member ID, phone, name or CNIC and press Enter")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, s.md))
        body = left.content

        search_row = ttk.Frame(body, style="Surface.TFrame")
        search_row.pack(fill="x", pady=(0, s.sm))
        AppButton(search_row, text="Find", variant="primary", pill=True, command=self.search).pack(
            side="right", padx=(s.sm, 0)
        )
        self.search_field = AppTextField(search_row, placeholder="e.g. 12 or 0300-1234567", width=20,
                                         on_submit=self.search)
        self.search_field.pack(side="left", fill="x", expand=True)

        self.matches_table = AppTable(
            body,
            columns=(
                TableColumn("id", "ID", width=50, anchor="center", stretch=False),
                TableColumn("name", "Name", width=160),
                TableColumn("phone", "Phone", width=120),
            ),
            height=3,
            on_select=lambda v: self.select_member_id(int(v[0])),
        )
        self.matches_table.pack(fill="x", pady=(0, s.md))

        # Buttons pinned to the bottom so they never get pushed out of view.
        self.feedback = ttk.Label(body, text="", style="Success.TLabel", wraplength=420)
        self.feedback.pack(side="bottom", anchor="w", pady=(s.sm, 0))
        buttons = ttk.Frame(body, style="Surface.TFrame")
        buttons.pack(side="bottom", fill="x")
        self.check_in_button = AppButton(buttons, text="Check In", variant="primary", pill=True,
                                         command=self.check_in)
        self.check_in_button.pack(side="left", padx=(0, s.sm))
        self.check_out_button = AppButton(buttons, text="Check Out", variant="outline", pill=True,
                                          command=self.check_out_selected_member)
        self.check_out_button.pack(side="left", padx=(0, s.sm))
        self.override_button: Optional[AppButton] = None
        if self.session.can(Permission.OVERRIDE_CHECK_IN):
            self.override_button = AppButton(buttons, text="Override", variant="danger", pill=True,
                                             command=self.override_check_in)
            self.override_button.pack(side="left")

        panel = ttk.Frame(body, style="Surface.TFrame")
        panel.pack(fill="both", expand=True)
        self.name_label = ttk.Label(panel, text="No member selected", style="PanelTitle.TLabel", wraplength=420)
        self.name_label.pack(anchor="w")
        status_row = ttk.Frame(panel, style="Surface.TFrame")
        status_row.pack(fill="x", pady=(s.xs, s.sm))
        self.status_chip = StatusChip(status_row, "No Plan")
        self.status_chip.pack(side="left", padx=(0, s.sm))
        self.plan_label = ttk.Label(status_row, text="", style="Surface.TLabel", wraplength=300)
        self.plan_label.pack(side="left")
        self.balance_label = ttk.Label(panel, text="", style="SurfaceMuted.TLabel")
        self.balance_label.pack(anchor="w")
        self.block_label = ttk.Label(panel, text="", style="Danger.TLabel", wraplength=420)
        self.block_label.pack(anchor="w", pady=(s.sm, 0))
        self.warning_label = ttk.Label(panel, text="", style="Warning.TLabel", wraplength=420, justify="left")
        self.warning_label.pack(anchor="w", pady=(s.xs, 0))

        # Right: today's list
        right = AppCard(self, title="Today")
        right.grid(row=0, column=1, sticky="nsew")
        top = ttk.Frame(right.content, style="Surface.TFrame")
        top.pack(fill="x", pady=(0, s.sm))
        AppButton(top, text="Refresh", variant="outline", pill=True, command=self.refresh).pack(side="right")
        self.count_label = ttk.Label(top, text="", style="Surface.TLabel", wraplength=300)
        self.count_label.pack(side="left")

        today_actions = ttk.Frame(right.content, style="Surface.TFrame")
        today_actions.pack(side="bottom", fill="x", pady=(s.sm, 0))
        AppButton(today_actions, text="Check Out Selected", variant="outline", pill=True,
                  command=self.check_out_selected_visit).pack(side="left")

        self.today_table = AppTable(
            right.content,
            columns=(
                TableColumn("id", "#", width=40, anchor="center", stretch=False),
                TableColumn("in", "In", width=50, anchor="center", stretch=False),
                TableColumn("out", "Out", width=58, anchor="center", stretch=False),
                TableColumn("member", "Member", width=110),
                TableColumn("member_id", "ID", width=40, anchor="center", stretch=False),
                TableColumn("duration", "Time", width=58, anchor="center", stretch=False),
                TableColumn("by", "By", width=60),
            ),
            height=12,
        )
        self.today_table.pack(fill="both", expand=True)
        self._show_assessment(None)

    # ----- data ------------------------------------------------------------------------

    def refresh(self) -> None:
        """Reload today's visits (and the selected member's state)."""
        visits = self.attendance.visits_on()
        rows = [
            (
                v.attendance_id,
                v.time_in,
                v.time_out or "in gym",
                v.member_name + (" ⚑" if v.override_reason else ""),
                v.member_id,
                v.duration_label,
                v.recorded_by_name,
            )
            for v in visits
        ]
        self.today_table.set_rows(
            rows, tag_fn=lambda r, i: "paid" if r[2] == "in gym" else ("even" if i % 2 == 0 else "odd")
        )
        inside = sum(1 for v in visits if v.is_open)
        unique = len({v.member_id for v in visits})
        self.count_label.configure(text=f"{len(visits)} check-in(s) · {unique} member(s) · {inside} in the gym now")
        if self.assessment:
            self._show_assessment(self.attendance.assess(self.assessment.member))

    def search(self) -> None:
        self.feedback.configure(text="", style="Success.TLabel")
        self._matches = self.attendance.find_members(self.search_field.get())
        self.matches_table.set_rows([(m.member_id, m.name, m.phone) for m in self._matches])
        if len(self._matches) == 1:
            self.select_member(self._matches[0])
        elif not self._matches:
            self._show_assessment(None)
            self._say("No member found. Check the ID or phone number.", error=True)
        else:
            self._show_assessment(None)
            self._say(f"{len(self._matches)} members match — pick one from the list.")

    def select_member_id(self, member_id: int) -> None:
        member = next((m for m in self._matches if m.member_id == member_id), None)
        if member:
            self.select_member(member)

    def select_member(self, member: Member) -> None:
        self._show_assessment(self.attendance.assess(member))

    def _show_assessment(self, a: Optional[CheckInAssessment]) -> None:
        self.assessment = a
        if a is None:
            self.name_label.configure(text="No member selected")
            self.status_chip.set_status("No Plan")
            for label in (self.plan_label, self.balance_label, self.block_label, self.warning_label):
                label.configure(text="")
            self._set_buttons(check_in=False, check_out=False, override=False)
            return
        st = a.status
        self.name_label.configure(text=f"{a.member.name}  #{a.member.member_id}")
        self.status_chip.set_status(st.status)
        if st.status in ("Active", "Expiring", "Frozen", "Upcoming"):
            plan = f"{st.plan_name} · until {format_display_date(st.end_date)} · {st.days_left} day(s) left"
        elif st.plan_name:
            plan = f"{st.plan_name} · ended {format_display_date(st.end_date)}"
        else:
            plan = "No membership plan"
        self.plan_label.configure(text=plan)
        visit = f"  ·  In the gym since {a.open_visit.time_in}" if a.open_visit else ""
        self.balance_label.configure(text=f"Balance due: {format_pkr(a.balance_due)}{visit}")
        self.block_label.configure(text=f"⛔ {a.block_reason}" if a.blocked else "")
        self.warning_label.configure(text="\n".join(f"⚠ {w}" for w in a.warnings))
        open_visit = a.open_visit is not None
        self._set_buttons(
            check_in=not a.blocked and not open_visit,
            check_out=open_visit,
            override=a.blocked and not open_visit,
        )

    def _set_buttons(self, check_in: bool, check_out: bool, override: bool) -> None:
        self.check_in_button.configure(state="normal" if check_in else "disabled")
        self.check_out_button.configure(state="normal" if check_out else "disabled")
        if self.override_button is not None:
            self.override_button.configure(state="normal" if override else "disabled")

    def _say(self, text: str, error: bool = False) -> None:
        self.feedback.configure(text=text, style="Danger.TLabel" if error else "Success.TLabel")

    def _done(self, message: str) -> None:
        """After an action: clear the desk for the next member."""
        self.search_field.clear()
        self.matches_table.clear()
        self._matches = []
        self._show_assessment(None)
        self.refresh()
        self._say(message)
        self.search_field.focus()

    # ----- actions -----------------------------------------------------------------------

    def check_in(self) -> None:
        self.session.require(Permission.CHECK_IN)
        if not self.assessment:
            return
        member = self.assessment.member
        try:
            visit = self.attendance.check_in(member, self.session.user)
        except CheckInBlocked as exc:
            self._say(str(exc), error=True)
            return
        except ValueError as exc:
            self._say(str(exc), error=True)
            return
        self._done(f"✓ {member.name} checked in at {visit.time_in}.")

    def override_check_in(self, reason: Optional[str] = None) -> None:
        """Admin: check in a blocked member, recording why."""
        self.session.require(Permission.OVERRIDE_CHECK_IN)
        if not self.assessment:
            return
        member = self.assessment.member
        if reason is None:
            reason = ask_text(self, "Override Check-In",
                              f"{self.assessment.block_reason}\nWhy are you letting them in?")
        if not reason:
            return
        try:
            visit = self.attendance.check_in(member, self.session.user, override_reason=reason)
        except ValueError as exc:
            self._say(str(exc), error=True)
            return
        self.session.audit("attendance.override", "member", member.member_id, reason)
        self._done(f"✓ {member.name} checked in at {visit.time_in} (override).")

    def check_out_selected_member(self) -> None:
        self.session.require(Permission.CHECK_IN)
        if not self.assessment or not self.assessment.open_visit:
            return
        visit = self.attendance.check_out(self.assessment.open_visit.attendance_id)
        self._done(f"✓ {visit.member_name} checked out at {visit.time_out} ({visit.duration_label}).")

    def check_out_selected_visit(self) -> None:
        self.session.require(Permission.CHECK_IN)
        values = self.today_table.get_selected_values()
        if not values:
            show_warning("Selection Required", "Select a visit in today's list.", parent=self)
            return
        try:
            visit = self.attendance.check_out(int(values[0]))
        except ValueError as exc:
            self._say(str(exc), error=True)
            return
        self._done(f"✓ {visit.member_name} checked out at {visit.time_out} ({visit.duration_label}).")
