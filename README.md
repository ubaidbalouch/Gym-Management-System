# Gym Management System (GymOS)

A desktop **Gym Management Software** built with **Python**, **Tkinter**, and **SQLite**, organized with a **feature-first architecture** and a centralized **shadcn/ui Zinc Dark** design system (`PKR` currency).

---

## Features

- **Login & Roles**: Staff sign in with a username and password. On first run the app asks you to create the administrator account. Two roles:
  - **Admin** — everything, including the Dashboard, deleting members, *Clear All Data*, Excel exports, **Users** and **Activity Log**.
  - **Receptionist** — Members (add/edit), Member Fees, Payments, Payment History, Search and Help. No deleting, exporting, or staff management.
- **Users** (Admin): add staff, change roles, deactivate/reactivate accounts and reset passwords. The last active Admin cannot be demoted or deactivated, and you cannot deactivate yourself.
- **Activity Log** (Admin): who did what and when — sign-ins (including failed ones), member changes, fee assignments, payments, exports and account changes.
- **Security**: passwords are stored as salted PBKDF2-SHA256 hashes; 5 wrong passwords lock that username for 60 seconds. Anyone can change their own password from the top bar.
- **Dashboard**: Real-time KPI cards (total members, pending/partial fee count, total billed, collected, and outstanding PKR balances), status summary pills, payment breakdown table, and Excel report export.
- **Member Management**: Register, update, inspect, and delete members with cascading cleanup of assigned fees and payment records, plus a detailed member profile & fee breakdown dialog.
- **Member Fees**: View all assigned fees with segmented status pill filters (`All`, `Paid`, `Partial`, `Pending`) and Excel export.
- **Payments (PKR)**: Assign fee categories (`Monthly Fee`, `Admission Fee`, `Personal Training`, `Supplement Fee`) and record partial or full payments via `Cash`, `Card`, `Bank Transfer`, `Jazz Cash`, or `Easy Paisa` with automatic status transitions (`Pending` → `Partial` → `Paid`). Payments larger than the remaining balance are rejected.
- **Payment History**: Every individual payment transaction (date, member, fee, amount, method), newest first, with a payment-method filter and running total.
- **Search & Reports**: Search members by Member ID, name, or phone, inspect comprehensive fee summaries, and export individual member reports to `.xlsx`.
- **Help & Guide**: Built-in 2×2 quick-reference card guide.

---

## Project Structure

```text
Gym-Management-System/
├── app.py                              # Thin executable entry point
├── Gym Management System.spec          # PyInstaller build specification
├── requirements.txt                    # Optional Excel export dependencies (pandas, openpyxl)
├── gym.db                              # Local SQLite database (created on first run, not in git)
├── logs/app.log                        # Rotating application log (created on first run, not in git)
├── logo.ico                            # Application icon
├── tests/                              # Automated unit & integration tests (unittest)
│   ├── test_repositories.py
│   ├── test_auth.py
│   ├── test_auth_ui.py
│   ├── test_migrations.py
│   ├── test_services_and_utils.py
│   ├── test_theme_and_widgets.py
│   └── test_app_navigation.py
└── src/
    ├── main.py                         # GymManagementApp sidebar shell & route coordinator
    ├── common/                         # Shared foundation used across all features
    │   ├── theme/
    │   │   └── app_theme.py            # AppColors, AppTypography, AppSpacing, AppRadius, AppTheme
    │   ├── widgets/                    # Reusable rounded Canvas/ttk UI components
    │   │   ├── app_button.py           # AppButton (primary, outline, secondary, danger, ghost + pill)
    │   │   ├── app_card.py             # AppCard & StatCard
    │   │   ├── app_chip.py             # AppChip, StatusChip & AppChipGroup
    │   │   ├── app_date_picker.py      # AppDateField & AppDatePickerDialog
    │   │   ├── app_dialogs.py          # AppModalDialog & message/file helpers
    │   │   ├── app_dropdown.py         # AppDropdown with rounded dark popover sheet
    │   │   ├── app_sidebar.py          # AppSidebar left navigation rail
    │   │   ├── app_table.py            # AppTable & status_row_tag
    │   │   ├── app_text_field.py       # AppTextField with focus ring & inline validation
    │   │   └── canvas_primitives.py    # Exact-arc rounded rectangle & pill primitives
    │   ├── database/
    │   │   ├── db_connection.py        # DatabaseConnection (context manager, FK pragma, PyInstaller path)
    │   │   └── migrations.py           # Versioned migrations (PRAGMA user_version) & fee_types seeding
    │   └── utils/
    │       ├── currency.py             # format_pkr(), parse_positive_amount()
    │       ├── dates.py                # parse_ddmmyyyy_to_iso(), format_display_date()
    │       ├── excel_exporter.py       # Safe pandas/openpyxl Excel export helper
    │       └── logger.py               # setup_logging() → logs/app.log
    └── features/                       # Feature-first vertical slices
        ├── auth/                       # permissions.py, passwords.py, auth_service.py (login, Session, account rules),
        │                               # user_repository.py (users + audit log), login_window.py, users_view.py,
        │                               # activity_log_view.py, password_dialog.py
        ├── dashboard/                  # dashboard_repository.py, dashboard_view.py
        ├── members/                    # member_model.py, member_repository.py, member_management_view.py, member_details_dialog.py
        ├── fees/                       # fee_model.py, fee_repository.py, fee_service.py (status rules), member_fees_view.py
        ├── payments/                   # payment_model.py, payment_repository.py, payment_management_view.py, payment_history_view.py
        ├── search/                     # search_repository.py, search_view.py
        └── help/                       # help_view.py
```

---

## Getting Started

### Prerequisites
- **Python 3.12+** (standard library `tkinter` and `sqlite3` included)
- Optional for Excel (`.xlsx`) exports:
  ```powershell
  python -m pip install -r requirements.txt
  ```

### Run the Application
```powershell
python app.py
```

### Run Automated Tests
```powershell
python -m compileall -q app.py src tests
python -m unittest discover -s tests -v
```

### Database & Migrations
- The database file `gym.db` lives next to `app.py` (or next to the `.exe` when built) and is created automatically on first run. It is **not** committed to git.
- The schema version is stored in `PRAGMA user_version`. To change the schema, append a new function to `MIGRATIONS` in `src/common/database/migrations.py`; never edit an existing step.
- Before upgrading an existing database, a backup is written as `gym.db.backup-v<old version>`.
- Tables use real foreign keys: deleting a member automatically removes their fees and payments.

### Logs
Errors (including unexpected errors inside button actions) are written to `logs/app.log`.

### Build Windows Executable (Optional)
```powershell
pyinstaller "Gym Management System.spec"
```
