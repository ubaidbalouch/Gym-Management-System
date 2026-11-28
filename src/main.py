"""Main application shell: login loop, role-aware sidebar, top bar, and stacked feature views."""

import logging
import os
import tkinter as tk
from tkinter import ttk
from typing import Callable, Literal, Optional

from src.common.database import DatabaseConnection, initialize_schema
from src.common.theme import AppTheme, enable_high_dpi_awareness
from src.common.utils.logger import setup_logging
from src.common.widgets import (
    AppButton,
    AppChip,
    AppSidebar,
    SidebarNavItem,
    ask_confirm,
    show_error,
    show_info,
)
from src.features.attendance.attendance_report_view import AttendanceReportView
from src.features.attendance.attendance_service import AttendanceService
from src.features.attendance.checkin_view import CheckInView
from src.features.auth.activity_log_view import ActivityLogView
from src.features.classes.class_service import ClassService
from src.features.classes.classes_view import ClassesView
from src.features.trainers.trainer_service import TrainerService
from src.features.trainers.trainers_view import TrainersView
from src.features.auth.auth_service import AuthService, Session
from src.features.auth.login_window import LoginWindow
from src.features.auth.password_dialog import PasswordDialog
from src.features.auth.users_view import UsersView
from src.features.dashboard.dashboard_repository import DashboardRepository
from src.features.dashboard.dashboard_view import DashboardView
from src.features.fees.fee_repository import FeeRepository
from src.features.fees.member_fees_view import MemberFeesView
from src.features.help.help_view import HelpView
from src.features.members.member_management_view import MemberManagementView
from src.features.members.member_repository import MemberRepository
from src.features.memberships.membership_service import MembershipService
from src.features.payments.payment_history_view import PaymentHistoryView
from src.features.payments.payment_management_view import PaymentManagementView
from src.features.payments.payment_repository import PaymentRepository
from src.features.plans.plan_repository import PlanRepository
from src.features.payments.receipt_service import ReceiptService
from src.features.plans.plans_view import PlansView
from src.features.reports.report_service import ReportService
from src.features.reports.reports_view import ReportsView
from src.features.search.search_repository import SearchRepository
from src.features.search.search_view import SearchView
from src.features.settings.backup_service import BackupService
from src.features.settings.settings_service import SettingsService, apply_runtime_settings
from src.features.settings.settings_view import SettingsView

logger = logging.getLogger(__name__)

NAV_ITEMS: tuple[SidebarNavItem, ...] = (
    SidebarNavItem("dashboard", "Dashboard", "▣", "Overview", "Financial metrics and status overview"),
    SidebarNavItem("checkin", "Check-in", "✓", "Operations", "Front desk: check members in and out"),
    SidebarNavItem("members", "Members", "◎", "Operations", "Register, edit, and inspect gym members"),
    SidebarNavItem("fees", "Member Fees", "▤", "Operations", "Assigned fees and status filter ledger"),
    SidebarNavItem("classes", "Classes", "◫", "Operations", "Weekly timetable, rosters and enrollment"),
    SidebarNavItem("payments", "Payments", "◈", "Operations", "Assign fees and record payments"),
    SidebarNavItem("history", "Payment History", "◷", "Operations", "Every payment transaction received"),
    SidebarNavItem("search", "Search", "⌕", "Insights", "Find members and export statements"),
    SidebarNavItem("reports", "Reports", "▤", "Insights", "Revenue, balances, members and attendance by date range"),
    SidebarNavItem("attendance", "Attendance", "▥", "Insights", "Daily and monthly visits, inactive members"),
    SidebarNavItem("trainers", "Trainers", "♙", "Admin", "Trainers, their clients and salary payouts"),
    SidebarNavItem("plans", "Plans", "▦", "Admin", "Membership plans, lengths and prices"),
    SidebarNavItem("users", "Users", "☺", "Admin", "Staff accounts, roles and passwords"),
    SidebarNavItem("settings", "Settings", "✦", "Admin", "Gym details, payment methods, fee types, backups"),
    SidebarNavItem("activity", "Activity Log", "≡", "Admin", "Who did what, and when"),
    SidebarNavItem("help", "Help & Guide", "?", "Help", "Quick reference and workflow guide"),
)

ExitReason = Literal["quit", "logout"]


class GymManagementApp:
    """Main window for one logged-in session. ``run()`` returns why the window closed."""

    APP_VERSION = "v3.0.0"

    def __init__(self, auth: AuthService, session: Session) -> None:
        self.auth = auth
        self.session = session
        self.db: DatabaseConnection = auth.db
        self.exit_reason: ExitReason = "quit"

        self.root = tk.Tk()
        self.root.title(f"GymOS — {session.user.display_name} ({session.user.role})")
        self.root.geometry("1280x820")
        self.root.minsize(1060, 660)

        self.root.report_callback_exception = self._report_callback_exception
        self._apply_window_icon()
        AppTheme.apply(self.root)

        self.member_repo = MemberRepository(self.db)
        self.fee_repo = FeeRepository(self.db)
        self.payment_repo = PaymentRepository(self.db)
        self.dashboard_repo = DashboardRepository(self.db, fee_repo=self.fee_repo)
        self.search_repo = SearchRepository(
            self.db, member_repo=self.member_repo, fee_repo=self.fee_repo
        )
        self.plan_repo = PlanRepository(self.db)
        self.settings = SettingsService(self.db)
        apply_runtime_settings(self.settings)
        self.backups = BackupService(self.db)
        self.memberships = MembershipService(self.db, self.plan_repo, expiring_days=self.settings.expiring_days)
        self.memberships.expire_due()
        self.attendance = AttendanceService(self.db, self.memberships,
                                            checkin_policy=self.settings.checkin_policy)
        self.receipts = ReceiptService(self.payment_repo)
        self.reports = ReportService(self.db)
        self.trainers = TrainerService(self.db)
        self.classes = ClassService(self.db, self.memberships)

        self.nav_items = tuple(item for item in NAV_ITEMS if session.can_open(item.key))
        self._route_meta = {item.key: item for item in self.nav_items}
        self._views: dict[str, ttk.Frame] = {}
        self._refresh_handlers: dict[str, Callable[[], None]] = {}
        self._active_route: Optional[str] = None

        self._setup_ui()
        self._center_window()

    def _apply_window_icon(self) -> None:
        icon_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "logo.ico"))
        if os.path.exists(icon_path):
            try:
                self.root.iconbitmap(icon_path)
            except tk.TclError:
                pass

    @property
    def home_route(self) -> str:
        return self.nav_items[0].key

    def _setup_ui(self) -> None:
        c = AppTheme.colors
        s = AppTheme.spacing

        shell = tk.Frame(self.root, bg=c.background)
        shell.pack(fill="both", expand=True)

        self.sidebar = AppSidebar(
            shell,
            items=self.nav_items,
            initial_key=self.home_route,
            on_select=self.select_route,
            version=self.APP_VERSION,
        )
        self.sidebar.pack(side="left", fill="y")
        tk.Frame(shell, bg=c.sidebar_border, width=1).pack(side="left", fill="y")

        workspace = tk.Frame(shell, bg=c.background)
        workspace.pack(side="left", fill="both", expand=True)

        topbar = tk.Frame(workspace, bg=c.background, height=s.topbar_height)
        topbar.pack(fill="x")
        topbar.pack_propagate(False)
        topbar_inner = tk.Frame(topbar, bg=c.background, padx=s.xl)
        topbar_inner.pack(fill="both", expand=True)

        title_stack = tk.Frame(topbar_inner, bg=c.background)
        title_stack.pack(side="left", anchor="center")
        self.topbar_title_var = tk.StringVar(value="")
        self.topbar_subtitle_var = tk.StringVar(value="")
        ttk.Label(title_stack, textvariable=self.topbar_title_var, style="TopbarTitle.TLabel").pack(
            anchor="w"
        )
        ttk.Label(title_stack, textvariable=self.topbar_subtitle_var, style="Muted.TLabel").pack(
            anchor="w"
        )

        AppButton(topbar_inner, text="Log Out", variant="outline", pill=True, command=self.logout).pack(
            side="right", anchor="center"
        )
        AppButton(
            topbar_inner, text="Change Password", variant="ghost", pill=True, command=self.change_password
        ).pack(side="right", anchor="center", padx=(0, s.sm))
        user = self.session.user
        AppChip(topbar_inner, text=f"{user.display_name} · {user.role}", variant="neutral").pack(
            side="right", anchor="center", padx=(0, s.sm)
        )

        tk.Frame(workspace, bg=c.border, height=1).pack(fill="x")

        self.content_area = tk.Frame(workspace, bg=c.background)
        self.content_area.pack(fill="both", expand=True)
        self.content_area.rowconfigure(0, weight=1)
        self.content_area.columnconfigure(0, weight=1)

        self._create_views()
        self.select_route(self.home_route)
        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)
        self._bind_shortcuts()

    def _create_views(self) -> None:
        """Build only the views this role may open."""
        area, session = self.content_area, self.session
        factories: dict[str, Callable[[], tuple[ttk.Frame, Optional[Callable[[], None]]]]] = {
            "dashboard": lambda: self._with_refresh(
                DashboardView(area, self.dashboard_repo, session, self.memberships, self.reports),
                "refresh_stats",
            ),
            "members": lambda: self._with_refresh(
                MemberManagementView(
                    area,
                    member_repo=self.member_repo,
                    fee_repo=self.fee_repo,
                    session=session,
                    memberships=self.memberships,
                    on_data_changed=self.refresh_all,
                    attendance=self.attendance,
                    trainers=self.trainers,
                    classes=self.classes,
                ),
                "refresh_members_list",
            ),
            "checkin": lambda: self._with_refresh(CheckInView(area, self.attendance, session), "refresh"),
            "attendance": lambda: self._with_refresh(AttendanceReportView(area, self.attendance), "refresh"),
            "fees": lambda: self._with_refresh(
                MemberFeesView(area, self.fee_repo, session), "refresh_fees_list"
            ),
            "payments": lambda: self._with_refresh(
                PaymentManagementView(
                    area,
                    member_repo=self.member_repo,
                    fee_repo=self.fee_repo,
                    payment_repo=self.payment_repo,
                    session=session,
                    on_data_changed=self.refresh_all,
                    receipts=self.receipts,
                ),
                "populate_dropdowns",
            ),
            "history": lambda: self._with_refresh(
                PaymentHistoryView(area, self.payment_repo, session, self.receipts, self.refresh_all),
                "refresh_history",
            ),
            "search": lambda: self._with_refresh(
                SearchView(area, self.search_repo, self.fee_repo, session), "search_members"
            ),
            "reports": lambda: self._with_refresh(ReportsView(area, self.reports, session), "run"),
            "classes": lambda: self._with_refresh(
                ClassesView(area, self.classes, self.trainers, self.attendance, session), "refresh"
            ),
            "trainers": lambda: self._with_refresh(TrainersView(area, self.trainers, session), "refresh"),
            "plans": lambda: self._with_refresh(PlansView(area, self.plan_repo, session), "refresh_plans"),
            "users": lambda: self._with_refresh(UsersView(area, self.auth, session), "refresh_users"),
            "activity": lambda: self._with_refresh(
                ActivityLogView(area, self.auth.audit_repo), "refresh_log"
            ),
            "settings": lambda: self._with_refresh(
                SettingsView(area, self.settings, self.backups, session, on_restored=self._after_restore), "refresh"
            ),
            "help": lambda: (HelpView(area), None),
        }
        for item in self.nav_items:
            view, refresh = factories[item.key]()
            self._views[item.key] = view
            if refresh:
                self._refresh_handlers[item.key] = refresh
            view.grid(row=0, column=0, sticky="nsew")

    @staticmethod
    def _with_refresh(view: ttk.Frame, method: str) -> tuple[ttk.Frame, Callable[[], None]]:
        return view, getattr(view, method)

    def view(self, key: str) -> Optional[ttk.Frame]:
        """Return the view for a route, or None if this role cannot open it."""
        return self._views.get(key)

    def select_route(self, key: str) -> None:
        """Switch the active view, update the top bar header, and refresh data."""
        view = self._views.get(key)
        meta = self._route_meta.get(key)
        if not view or not meta:
            return

        if self.sidebar.get_selected() != key:
            self.sidebar.select(key, notify=False)

        self.topbar_title_var.set(meta.label)
        self.topbar_subtitle_var.set(meta.subtitle)
        view.tkraise()
        self._active_route = key

        # Views are refreshed when shown, so hidden views never hold stale data.
        handler = self._refresh_handlers.get(key)
        if handler:
            handler()

    def refresh_all(self) -> None:
        """Reload the visible view after a data change; hidden views reload when shown."""
        handler = self._refresh_handlers.get(self._active_route or "")
        if handler:
            handler()

    # ----- account actions -----------------------------------------------------

    def change_password(self) -> None:
        dialog = PasswordDialog(
            self.root,
            title="Change Password",
            require_current=True,
            on_submit=lambda cur, new, confirm: self.auth.change_own_password(
                self.session, cur, new, confirm
            ),
        )
        self.root.wait_window(dialog)
        if dialog.succeeded:
            show_info("Password Changed", "Your password was updated.", parent=self.root)

    def logout(self) -> None:
        if ask_confirm("Log Out", "Log out and return to the sign-in screen?", parent=self.root):
            self._close("logout")

    def on_closing(self) -> None:
        """Confirm before closing the application."""
        if ask_confirm("Quit", "Are you sure you want to quit the application?", parent=self.root):
            self._close("quit")

    # ----- keyboard shortcuts ---------------------------------------------------------------------

    def _bind_shortcuts(self) -> None:
        for sequence, action in (
            ("<Control-k>", self.shortcut_check_in),
            ("<Control-K>", self.shortcut_check_in),
            ("<Control-f>", self.shortcut_find),
            ("<Control-F>", self.shortcut_find),
            ("<Control-n>", self.shortcut_new_member),
            ("<Control-N>", self.shortcut_new_member),
            ("<F5>", lambda: self.refresh_all()),
        ):
            self.root.bind(sequence, lambda _e, a=action: (a(), "break")[1])

    def shortcut_check_in(self) -> None:
        if "checkin" in self._views:
            self.select_route("checkin")
            self.view("checkin").search_field.focus()

    def shortcut_find(self) -> None:
        if "members" in self._views:
            self.select_route("members")
            self.view("members").search_field.focus()
        elif "search" in self._views:
            self.select_route("search")

    def shortcut_new_member(self) -> None:
        if "members" in self._views:
            self.select_route("members")
            self.view("members").open_new_member_form()

    def _after_restore(self) -> None:
        """Data was replaced: sign out so everything reloads from the restored database."""
        apply_runtime_settings(self.settings)
        self.exit_reason = "logout"
        self.root.destroy()

    def _close(self, reason: ExitReason) -> None:
        self.exit_reason = reason
        self.auth.logout(self.session)
        self.root.destroy()

    # ----- plumbing --------------------------------------------------------------

    def _report_callback_exception(self, exc_type, exc_value, exc_tb) -> None:
        """Log and surface errors raised inside Tk callbacks (button clicks, etc.)."""
        if isinstance(exc_value, PermissionError):
            show_error("Not Allowed", str(exc_value), parent=self.root)
            return
        logger.error("Unhandled UI error", exc_info=(exc_type, exc_value, exc_tb))
        show_error(
            "Unexpected Error",
            f"Something went wrong:\n{exc_value}\n\nDetails were written to the log file.",
            parent=self.root,
        )

    def _center_window(self) -> None:
        self.root.update_idletasks()
        width = self.root.winfo_width()
        height = self.root.winfo_height()
        x = max(0, (self.root.winfo_screenwidth() // 2) - (width // 2))
        y = max(0, (self.root.winfo_screenheight() // 2) - (height // 2))
        self.root.geometry(f"{width}x{height}+{x}+{y}")

    def run(self) -> ExitReason:
        """Start the Tkinter event loop; return 'logout' or 'quit' when the window closes."""
        try:
            self.root.mainloop()
        except Exception as exc:
            logger.exception("Application error")
            show_error("Application Error", f"An unexpected error occurred:\n{exc}")
            return "quit"
        return self.exit_reason


def main() -> None:
    """Application entrypoint: sign in, run the app, and return to sign-in after logout."""
    log_path = setup_logging()
    logger.info("Starting GymOS %s", GymManagementApp.APP_VERSION)
    enable_high_dpi_awareness()
    try:
        db = DatabaseConnection()
        initialize_schema(db)
        settings = SettingsService(db)
        apply_runtime_settings(settings)
        try:
            BackupService(db).auto_backup(keep=settings.auto_backup_keep())
        except Exception:  # a failed backup must never stop the gym from opening
            logger.exception("Automatic backup failed")
        auth = AuthService(db)
        while True:
            session = LoginWindow(auth).run()
            if session is None:
                break
            if GymManagementApp(auth, session).run() != "logout":
                break
    except Exception as exc:
        logger.exception("Startup failed (log: %s)", log_path)
        show_error("Startup Error", f"Failed to start application:\n{exc}")
