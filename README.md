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
- **Dashboard**: KPI cards (active members, expiring within 7 days, overdue amount, collected, total members, open fees, billed, outstanding) and a **Needs Attention** list of overdue fees, plans ending soon, and plans that ended in the last 30 days. Excel report export (Admin).
- **Members**: searchable directory (name, phone, CNIC or ID) with status filters (Active, Expiring, Expired, Frozen, No Plan), plan, expiry date and days left. The **New Member** form captures the full profile — phone, gender, date of birth, CNIC, email, address, emergency contact, notes — with validation and duplicate-phone detection (`0300-1234567` and `+92 300 1234567` are the same number), and can start the first plan in the same step.
- **Member details**: profile, membership status, membership history and fees with due dates. Actions: **Add / Renew Plan**, **Freeze / Unfreeze**, **Cancel** (Admin), **Edit Profile**.
- **Plans** (Admin): plan catalogue with length in days or calendar months, price, admission fee and description. Plans can be deactivated but never deleted, so old memberships keep their history.
- **Membership rules**:
  - A plan runs from its start date to the day before the same date one period later (31 Jan + 1 month ends 27 Feb; month ends are clamped).
  - Starting a plan creates a *Membership Fee* due on the start date; the first plan also adds the plan's *Admission Fee*. Discounts reduce the plan fee.
  - **Renew** starts the day after the current plan ends (or today if it already expired).
  - **Freeze** pauses the running plan; **Unfreeze** extends it — and any queued renewal — by the days frozen.
  - **Cancel** removes the plan's fee if nothing was paid; paid fees are kept.
  - Plans past their end date are marked *Expired* automatically when the app opens and when lists refresh.
- **Check-in** (front desk; the Receptionist's home screen): type a member ID, phone (any format), name or CNIC and press Enter. The panel shows plan, days left and balance due.
  - Members without a running plan (no plan, expired, frozen, cancelled, not started) are **blocked**; an Admin can **Override** with a reason, which is stored on the visit and in the Activity Log.
  - Overdue fees and plans ending within 7 days are **warnings** only.
  - A member already in the gym today gets **Check Out** instead of a second check-in. Today's list shows who is in the gym now.
- **Attendance** report: check-ins today / last 7 days / this month, a daily table (last 30 days), monthly table (last 12 months), and **Inactive Members** — people with a running plan who have not visited in 14+ days (or never).
- **Member details → Visits**: each member's visit history with times, duration and who recorded it.
- **Trainers** (Admin): trainer records with specialization and monthly salary, active personal-training clients and classes per trainer, and **Record Salary Payment** (with "paid this month"). Deactivating a trainer removes them from their classes.
- **Personal training** (Member details → Training & Classes): assign a trainer for 1–12 months at a monthly fee — a *Personal Training* fee for the whole period is added, due on the start date. **End** early; an unpaid PT fee is removed.
- **Classes**: weekly timetable (Mon–Sun) showing time, name and places taken. Click a class to see its roster, **Enroll** a member by ID/phone/name (only members with a current plan; capacity enforced; no duplicates) or remove them. Admin adds/edits/deactivates classes; a trainer can't be booked into two overlapping classes on the same day.
- **Member Fees**: all fees with due dates and filters (`All`, `Paid`, `Partial`, `Pending`, `Overdue`). A fee is **Overdue** when it is not fully paid and its due date has passed. Excel export (Admin).
- **Payments (PKR)**: Assign fee categories (`Monthly Fee`, `Admission Fee`, `Personal Training`, `Supplement Fee`) and record partial or full payments via `Cash`, `Card`, `Bank Transfer`, `Jazz Cash`, or `Easy Paisa` with automatic status transitions (`Pending` → `Partial` → `Paid`). Payments larger than the remaining balance are rejected.
- **Receipts**: every payment gets a receipt number (`RCP-2026-000014`). After recording a payment you can **Open** or **Print** the PDF receipt (saved in `receipts/`); receipts can be reprinted from Payment History. Voided/refunded payments print with a watermark.
- **Payment History**: every payment with receipt number, member, fee, amount, method, status and who took it; filter by method and status (Valid / Voided / Refunded). Admin can **Void** (entered by mistake) or **Refund** (money returned) a payment with a reason — the amount goes back onto the member's balance and the record is kept.
- **Fee corrections** (Admin, Member Fees): **Change Amount** (never below what was paid) and **Delete Unpaid Fee** (only fees without any payment records).
- **Discounts**: enter an amount (`500`) or a percentage (`10%`) when starting or renewing a plan.
- **Reports** (Admin): pick a report and a date range (or This Month / Last Month / Last 30 Days / This Year) — revenue by day, month, payment method and fee type/plan; all payments; voids & refunds; outstanding balances; new members; memberships ending; attendance by day; trainer payouts; revenue vs payouts by month; current PT clients. Every report exports to **Excel** and **PDF**.
- **Dashboard charts & reminders**: revenue by month and member growth (last 12 months), and **Copy Reminder** / **Send on WhatsApp** for anyone in the Needs Attention list.
- **Search & Reports**: Search members by Member ID, name, or phone, inspect comprehensive fee summaries, and export individual member reports to `.xlsx`.
- **Help & Guide**: Built-in 2×2 quick-reference card guide.

---

## Project Structure

```text
Gym-Management-System/
├── app.py                              # Thin executable entry point
├── Gym Management System.spec          # PyInstaller build specification
├── requirements.txt                    # Optional: openpyxl (Excel), reportlab (PDF), matplotlib (charts)
├── gym.db                              # Local SQLite database (created on first run, not in git)
├── logs/app.log                        # Rotating application log (created on first run, not in git)
├── logo.ico                            # Application icon
├── tests/                              # Automated unit & integration tests (unittest)
│   ├── test_repositories.py
│   ├── test_auth.py
│   ├── test_auth_ui.py
│   ├── test_memberships.py
│   ├── test_membership_ui.py
│   ├── test_attendance.py
│   ├── test_attendance_ui.py
│   ├── test_receipts_reports.py
│   ├── test_receipts_reports_ui.py
│   ├── test_trainers_classes.py
│   ├── test_trainers_classes_ui.py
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
    │       ├── excel_exporter.py       # openpyxl Excel export (rows or SQL query)
    │       ├── pdf_export.py           # reportlab receipts and table reports
    │       └── logger.py               # setup_logging() → logs/app.log
    └── features/                       # Feature-first vertical slices
        ├── auth/                       # permissions.py, passwords.py, auth_service.py (login, Session, account rules),
        │                               # user_repository.py (users + audit log), login_window.py, users_view.py,
        │                               # activity_log_view.py, password_dialog.py
        ├── dashboard/                  # dashboard_repository.py, dashboard_view.py
        ├── members/                    # member_model.py, member_validation.py, member_repository.py, member_management_view.py,
        │                               # member_form_dialog.py, member_details_dialog.py
        ├── attendance/                 # attendance_service.py (check-in rules, visits, reports), checkin_view.py,
        │                               # attendance_report_view.py
        ├── trainers/                   # trainer_service.py (trainers, PT, payouts), trainers_view.py, assign_dialog.py
        ├── classes/                    # class_service.py (timetable, clashes, enrollment), classes_view.py
        ├── reports/                    # report_service.py (date-range reports, chart data), reports_view.py, reminders.py
        ├── plans/                      # plan_repository.py (Plan, validation, repository), plans_view.py
        ├── memberships/                # membership_service.py (subscribe/renew/freeze/cancel/expiry/status), subscribe_dialog.py
        ├── fees/                       # fee_model.py, fee_repository.py, fee_service.py (status rules), member_fees_view.py
        ├── payments/                   # payment_model.py, payment_repository.py, payment_management_view.py, payment_history_view.py
        ├── search/                     # search_repository.py, search_view.py
        └── help/                       # help_view.py
```

---

## Getting Started

### Prerequisites
- **Python 3.12+** (standard library `tkinter` and `sqlite3` included)
- Optional packages (Excel export, PDF receipts/reports, dashboard charts):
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
