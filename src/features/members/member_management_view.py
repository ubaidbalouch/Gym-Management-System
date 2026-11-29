"""Members screen: searchable directory with membership status, and add/edit/details/delete actions."""

from tkinter import ttk
from typing import Callable, Optional

from src.common.theme import AppTheme
from src.common.utils import format_display_date
from src.common.widgets import (
    AppButton,
    AppCard,
    AppChipGroup,
    AppTable,
    AppTextField,
    TableColumn,
    ask_confirm,
    show_error,
    show_info,
    show_warning,
    status_row_tag,
)
from src.features.attendance.attendance_service import AttendanceService
from src.features.auth.auth_service import Session
from src.features.classes.class_service import ClassService
from src.features.trainers.trainer_service import TrainerService
from src.features.auth.permissions import Permission
from src.features.fees.fee_repository import FeeRepository
from src.features.memberships.membership_service import MemberStatus, MembershipService
from .member_details_dialog import MemberDetailsDialog
from .member_form_dialog import MemberFormDialog
from .member_model import Member
from .member_repository import MemberRepository

STATUS_FILTERS: tuple[tuple[str, str], ...] = (
    ("All", "All"),
    ("Active", "Active"),
    ("Expiring", "Expiring"),
    ("Expired", "Expired"),
    ("Frozen", "Frozen"),
    ("No Plan", "No Plan"),
)


class MemberManagementView(ttk.Frame):
    """Directory of members with membership status; add/edit happen in a dialog."""

    def __init__(
        self,
        parent,
        member_repo: MemberRepository,
        fee_repo: FeeRepository,
        session: Session,
        memberships: MembershipService,
        on_data_changed: Optional[Callable[[], None]] = None,
        attendance: Optional[AttendanceService] = None,
        trainers: Optional[TrainerService] = None,
        classes: Optional[ClassService] = None,
    ) -> None:
        super().__init__(parent, padding=AppTheme.spacing.xl)
        self.member_repo = member_repo
        self.fee_repo = fee_repo
        self.session = session
        self.memberships = memberships
        self.attendance = attendance
        self.trainers = trainers
        self.classes = classes
        self.on_data_changed = on_data_changed
        self._build_ui()
        self.refresh_members_list()

    def _build_ui(self) -> None:
        s = AppTheme.spacing
        card = AppCard(
            self,
            title="Members",
            subtitle="Search, filter by membership status, and double-click a member for details and plans",
        )
        card.pack(fill="both", expand=True)

        toolbar = ttk.Frame(card.content, style="Surface.TFrame")
        toolbar.pack(fill="x", pady=(0, s.sm))
        # Button packed first so it always keeps its space on narrow windows.
        AppButton(toolbar, text="+ New Member", variant="primary", pill=True,
                  command=self.open_new_member_form).pack(side="right", padx=(s.md, 0))
        self.search_field = AppTextField(toolbar, placeholder="Search name, phone, CNIC or ID…", width=30)
        self.search_field.pack(side="left", fill="x", expand=True)
        self.search_field.entry.bind("<KeyRelease>", lambda _e: self.refresh_members_list(), add="+")
        self.status_filter = AppChipGroup(
            card.content, options=STATUS_FILTERS, initial_key="All",
            on_change=lambda _k: self.refresh_members_list(), surface=True,
        )
        self.status_filter.pack(anchor="w", pady=(0, s.md))

        actions = ttk.Frame(card.content, style="Surface.TFrame")
        actions.pack(side="bottom", fill="x")
        AppButton(actions, text="View Details", variant="primary", pill=True,
                  command=self.open_selected_details).pack(side="left", padx=(0, s.sm))
        AppButton(actions, text="Edit Profile", variant="outline", pill=True,
                  command=self.edit_selected).pack(side="left", padx=(0, s.sm))
        self.delete_button: Optional[AppButton] = None
        if self.session.can(Permission.DELETE_MEMBERS):
            self.delete_button = AppButton(actions, text="Delete Selected", variant="danger", pill=True,
                                           command=self.delete_selected)
            self.delete_button.pack(side="left")
        if self.session.can(Permission.CLEAR_ALL_DATA):
            AppButton(actions, text="Clear All Data", variant="ghost", pill=True,
                      command=self.clear_all_data).pack(side="right")
        self.count_label = ttk.Label(actions, text="", style="SurfaceMuted.TLabel")
        self.count_label.pack(side="right", padx=(0, s.md))

        self.members_table = AppTable(
            card.content,
            columns=(
                TableColumn("id", "ID", width=55, anchor="center", stretch=False),
                TableColumn("name", "Name", width=180),
                TableColumn("phone", "Phone", width=130),
                TableColumn("plan", "Plan", width=120),
                TableColumn("status", "Status", width=90, anchor="center"),
                TableColumn("expires", "Expires", width=95, anchor="center"),
                TableColumn("days_left", "Days Left", width=80, anchor="center"),
                TableColumn("registered", "Registered", width=95, anchor="center"),
            ),
            height=14,
            on_double_click=lambda _v: self.open_selected_details(),
        )
        self.members_table.pack(fill="both", expand=True, pady=(0, s.md))

    # ----- data --------------------------------------------------------------------------

    @staticmethod
    def _matches(member: Member, term: str) -> bool:
        if not term:
            return True
        haystack = f"{member.member_id} {member.name} {member.phone} {member.cnic}".lower()
        digits = "".join(ch for ch in term if ch.isdigit())
        return term in haystack or (len(digits) >= 3 and digits in "".join(ch for ch in haystack if ch.isdigit()))

    def refresh_members_list(self) -> None:
        """Reload members with their membership status, applying search and status filter."""
        self.memberships.expire_due()
        statuses = self.memberships.member_statuses()
        term = self.search_field.get().strip().lower()
        wanted = self.status_filter.get_selected()
        rows = []
        members = self.member_repo.get_all()
        for m in members:
            st = statuses.get(m.member_id, MemberStatus("No Plan"))
            if wanted != "All" and st.status != wanted:
                continue
            if not self._matches(m, term):
                continue
            show_days = st.status in ("Active", "Expiring", "Frozen", "Upcoming")
            rows.append((
                m.member_id,
                m.name,
                m.phone,
                st.plan_name or "—",
                st.status,
                format_display_date(st.end_date) or "—",
                st.days_left if show_days and st.days_left is not None else "—",
                format_display_date(m.registration_date),
            ))
        self.members_table.set_rows(rows, tag_fn=lambda r, i: status_row_tag(str(r[4]), i))
        self.count_label.configure(text=f"Showing {len(rows)} of {len(members)}")

    def _notify_changed(self) -> None:
        # The app shell refreshes the visible view (this one); without a shell, refresh directly.
        if self.on_data_changed:
            self.on_data_changed()
        else:
            self.refresh_members_list()

    def _selected_member(self) -> Optional[Member]:
        selected = self.members_table.get_selected_values()
        if not selected:
            show_warning("Selection Required", "Please select a member first.", parent=self)
            return None
        member = self.member_repo.get_by_id(int(selected[0]))
        if not member:
            show_error("Not Found", f"Member ID {selected[0]} not found.", parent=self)
            self.refresh_members_list()
        return member

    # ----- actions -------------------------------------------------------------------------

    def open_new_member_form(self) -> MemberFormDialog:
        return MemberFormDialog(self, self.member_repo, self.memberships, self.session,
                                on_saved=lambda _id: self._notify_changed())

    def edit_selected(self) -> Optional[MemberFormDialog]:
        member = self._selected_member()
        if not member:
            return None
        return MemberFormDialog(self, self.member_repo, self.memberships, self.session, member=member,
                                on_saved=lambda _id: self._notify_changed())

    def open_selected_details(self) -> Optional[MemberDetailsDialog]:
        member = self._selected_member()
        if not member:
            return None
        return MemberDetailsDialog(self, member, self.fee_repo, self.session, self.member_repo,
                                   self.memberships, on_changed=self._notify_changed,
                                   attendance=self.attendance, trainers=self.trainers, classes=self.classes)

    def delete_selected(self) -> None:
        """Delete the selected member with all their memberships, fees and payments."""
        self.session.require(Permission.DELETE_MEMBERS)
        member = self._selected_member()
        if not member:
            return
        if not ask_confirm(
            "Confirm Delete",
            f"Delete {member.name} (#{member.member_id}) with all memberships, fees and payments?",
            icon="warning",
            parent=self,
        ):
            return
        if self.member_repo.delete(member.member_id):
            self.session.audit("member.delete", "member", member.member_id, member.name)
            self._notify_changed()
        else:
            show_error("Error", "Failed to delete member!", parent=self)

    def clear_all_data(self) -> None:
        """Permanently wipe all members, fees, and payments after double confirmation."""
        self.session.require(Permission.CLEAR_ALL_DATA)
        members = self.member_repo.get_all()
        if not members:
            show_info("Info", "No members to delete. Database is already empty.", parent=self)
            return
        count = len(members)
        if not ask_confirm(
            "Confirm Delete All",
            f"This will delete ALL {count} member(s) with their memberships, fees and payments.\n"
            "This action CANNOT be undone.\n\nContinue?",
            icon="warning",
            parent=self,
        ):
            return
        if not ask_confirm(
            "Final Confirmation",
            "LAST WARNING: Permanently delete all members, memberships, fees and payments?",
            icon="error",
            parent=self,
        ):
            return
        self.member_repo.delete_all()
        self.session.audit("member.clear_all", details=f"{count} member(s) removed")
        self._notify_changed()
        show_info("Success", f"All data cleared ({count} member(s) removed).", parent=self)
