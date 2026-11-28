"""Roles, permissions and which app routes each permission unlocks."""

ROLE_ADMIN = "Admin"
ROLE_RECEPTIONIST = "Receptionist"
ROLES: tuple[str, ...] = (ROLE_ADMIN, ROLE_RECEPTIONIST)


class Permission:
    """Permission names. Plain strings so they are easy to log and compare."""

    VIEW_DASHBOARD = "view_dashboard"
    MANAGE_MEMBERS = "manage_members"
    DELETE_MEMBERS = "delete_members"
    CLEAR_ALL_DATA = "clear_all_data"
    VIEW_FEES = "view_fees"
    MANAGE_PAYMENTS = "manage_payments"
    VIEW_PAYMENT_HISTORY = "view_payment_history"
    SEARCH_MEMBERS = "search_members"
    EXPORT_REPORTS = "export_reports"
    MANAGE_USERS = "manage_users"
    VIEW_AUDIT_LOG = "view_audit_log"
    VIEW_HELP = "view_help"
    MANAGE_MEMBERSHIPS = "manage_memberships"  # add/renew/freeze plans for a member
    CANCEL_MEMBERSHIPS = "cancel_memberships"
    MANAGE_PLANS = "manage_plans"  # create/edit the plan catalogue
    CHECK_IN = "check_in"
    OVERRIDE_CHECK_IN = "override_check_in"  # let in a member without a running plan
    VIEW_ATTENDANCE = "view_attendance"
    VOID_PAYMENTS = "void_payments"  # void or refund a payment
    EDIT_FEES = "edit_fees"  # change a fee's amount or delete an unpaid fee
    VIEW_REPORTS = "view_reports"  # financial reports screen
    MANAGE_TRAINERS = "manage_trainers"  # add/edit trainers, record salary payouts
    ASSIGN_TRAINERS = "assign_trainers"  # sell / end personal training for a member
    MANAGE_CLASSES = "manage_classes"  # create/edit the class timetable
    ENROLL_CLASSES = "enroll_classes"  # view the timetable and enroll members
    MANAGE_SETTINGS = "manage_settings"  # gym details, payment methods, fee types, backup/restore


_RECEPTIONIST_PERMISSIONS = frozenset(
    {
        Permission.MANAGE_MEMBERS,
        Permission.VIEW_FEES,
        Permission.MANAGE_PAYMENTS,
        Permission.VIEW_PAYMENT_HISTORY,
        Permission.SEARCH_MEMBERS,
        Permission.VIEW_HELP,
        Permission.MANAGE_MEMBERSHIPS,
        Permission.CHECK_IN,
        Permission.VIEW_ATTENDANCE,
        Permission.ASSIGN_TRAINERS,
        Permission.ENROLL_CLASSES,
    }
)

_ALL_PERMISSIONS = frozenset(
    value for name, value in vars(Permission).items() if not name.startswith("_")
)

ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    ROLE_ADMIN: _ALL_PERMISSIONS,
    ROLE_RECEPTIONIST: _RECEPTIONIST_PERMISSIONS,
}

# Permission required to open each sidebar route.
ROUTE_PERMISSIONS: dict[str, str] = {
    "dashboard": Permission.VIEW_DASHBOARD,
    "checkin": Permission.CHECK_IN,
    "attendance": Permission.VIEW_ATTENDANCE,
    "reports": Permission.VIEW_REPORTS,
    "classes": Permission.ENROLL_CLASSES,
    "trainers": Permission.MANAGE_TRAINERS,
    "settings": Permission.MANAGE_SETTINGS,
    "members": Permission.MANAGE_MEMBERS,
    "fees": Permission.VIEW_FEES,
    "payments": Permission.MANAGE_PAYMENTS,
    "history": Permission.VIEW_PAYMENT_HISTORY,
    "search": Permission.SEARCH_MEMBERS,
    "plans": Permission.MANAGE_PLANS,
    "users": Permission.MANAGE_USERS,
    "activity": Permission.VIEW_AUDIT_LOG,
    "help": Permission.VIEW_HELP,
}


def has_permission(role: str, permission: str) -> bool:
    """Return True if the role grants the permission (unknown roles grant nothing)."""
    return permission in ROLE_PERMISSIONS.get(role, frozenset())


def can_open_route(role: str, route_key: str) -> bool:
    """Return True if the role may open the given sidebar route."""
    permission = ROUTE_PERMISSIONS.get(route_key)
    return permission is not None and has_permission(role, permission)
