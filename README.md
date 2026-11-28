# GymOS — Gym Management System

A desktop app for running a gym's front desk and back office: members and membership plans, daily check-in, fees and payments with PDF receipts, classes and personal training, reports, and staff accounts.

Built with **Python 3.12**, **Tkinter** and **SQLite**. Runs offline on one Windows PC; all data stays in a local `gym.db` file with automatic daily backups.

---

## What it does

### Front desk
- **Check-in** (Ctrl+K): type a member ID, phone (any format), name or CNIC and press Enter. The panel shows the plan, days left and balance.
  - No running plan → **blocked** (an Admin can **Override** with a reason). Settings can change this to "warn only".
  - Overdue fees or a plan ending soon → **warning**, check-in still allowed.
  - Members already inside get **Check Out**; *Today* lists everyone who came in.
- **Members** (Ctrl+F to search, Ctrl+N for a new member): search, filter by status (Active, Expiring, Expired, Frozen, No Plan), see plan, expiry and days left. Columns sort by clicking their header.
- **New member form**: full profile (phone, gender, date of birth, CNIC, email, address, emergency contact, notes) with validation and duplicate-phone detection, plus an optional first plan with discount (`500` or `10%`).
- **Member details**: profile; **Membership** (Add / Renew, Freeze / Unfreeze, Cancel); **Fees & Payments**; **Visits**; **Training & Classes** (assign / end personal training, classes joined).

### Memberships & money
- **Plans** (Admin): length in days or calendar months, price, admission fee. Renewals start the day after the current plan ends; freezing extends the plan (and queued renewals) by the days frozen; plans expire automatically.
- **Fees**: starting a plan or personal training creates its fee, due on the start date. Other fees are assigned on **Payments**. Unpaid fees past their due date are **Overdue**.
- **Payments & receipts**: every payment gets a receipt number (`RCP-2026-000014`) and a PDF receipt you can open or print, now or later. Payments larger than the balance are rejected.
- **Corrections** (Admin): **Void** or **Refund** a payment (with a reason, record kept, receipt watermarked); **Change Amount** or **Delete Unpaid Fee**.

### Classes & trainers
- **Classes**: weekly timetable with places taken; click a class for its roster and **Enroll** members (current plan required, capacity enforced). Admin manages the timetable; trainers can't be double-booked.
- **Trainers** (Admin): specialization, salary, current clients and classes; **Record Salary Payment**.
- **Personal training**: assign a trainer for 1–12 months at a monthly fee from Member details.

### Follow-up & insight
- **Dashboard** (Admin): active / expiring / overdue / collected KPIs, revenue and member-growth charts, and **Needs Attention** with **Copy Reminder** / **Send on WhatsApp**.
- **Attendance**: daily and monthly visits, and members with a running plan who haven't come in for 14+ days.
- **Reports** (Admin): revenue by day, month, method and fee type/plan; all payments; voids & refunds; outstanding balances; new members; memberships ending; attendance; trainer payouts; revenue vs payouts; PT clients — any date range, exported to **Excel** or **PDF**.

### Administration
- **Users & roles**: *Admin* (everything) and *Receptionist* (desk work only: no deleting, exports, reports, refunds, settings or staff management). Passwords are salted PBKDF2 hashes; 5 wrong attempts lock the username for 60 seconds.
- **Activity Log**: who did what and when (sign-ins, member and fee changes, payments, voids, overrides, exports, settings, backups).
- **Settings**: gym name/address/phone and receipt footer, currency code, payment methods, fee types, "expiring soon" days, check-in rule, number of automatic backups to keep.
- **Backup & restore**: a backup is made automatically once a day when the app opens (last 7 kept). **Back Up Now**, **Save a Copy As…** (e.g. to a USB drive) and **Restore** — the current data is saved first, and older backups are upgraded automatically.

### Keyboard shortcuts
| Keys | Action |
|---|---|
| Ctrl+K | Check-in desk |
| Ctrl+F | Find a member |
| Ctrl+N | New member |
| F5 | Refresh the current screen |

---

## Getting started

**Requirements:** Python 3.12+ (includes Tkinter and SQLite). Optional packages enable Excel export (`openpyxl`), PDF receipts/reports (`reportlab`) and charts (`matplotlib`); without them the app still runs and the related buttons explain what to install.

```powershell
python -m pip install -r requirements.txt   # optional features
python app.py
```

On first run the app asks you to **create the administrator account**. Then:
1. **Settings** → enter your gym's name, phone and address (printed on receipts).
2. **Plans** → add your membership plans.
3. **Users** → add receptionist accounts.

### Where data is kept
Next to `app.py` (or next to the `.exe` when built):

| Path | Contents |
|---|---|
| `gym.db` | All data (SQLite) |
| `backups/` | Automatic and manual backups |
| `receipts/` | Generated PDF receipts |
| `logs/app.log` | Error log |

None of these are committed to git.

---

## For developers

### Tests
```powershell
python -m unittest discover -s tests -v
```
About 130 unit and UI tests (UI tests create real Tk windows, hidden). GitHub Actions runs them on every push (`.github/workflows/tests.yml`).

### Build a Windows executable
```powershell
python -m pip install pyinstaller -r requirements.txt
pyinstaller "Gym Management System.spec"
```
The exe creates its database, backups and receipts next to itself on first run.

### Project layout
```text
app.py                      entry point
src/main.py                 app shell: sign-in loop, role-aware sidebar, routes, shortcuts
src/common/
  database/                 connection manager, versioned migrations (PRAGMA user_version)
  theme/                    dark theme tokens and ttk styles
  widgets/                  buttons, cards, chips, fields, dropdown, calendar, sortable table, charts, dialogs
  utils/                    money and date helpers, Excel/PDF export, logging
  gym_profile.py            gym details used on receipts/PDFs
src/features/<feature>/     one folder per feature, each with *_service.py / *_repository.py (rules + SQL)
                            and *_view.py / *_dialog.py (Tkinter screens)
  auth  members  memberships  plans  fees  payments  attendance  classes  trainers
  reports  dashboard  search  settings  help
tests/                      unittest suites (service tests + UI tests per feature)
```

### Conventions
- **Schema changes:** add a new function to `MIGRATIONS` in `src/common/database/migrations.py`; never edit an existing step. An existing database is backed up (`gym.db.backup-v<N>`) before it is upgraded.
- **Business rules** live in services/repositories and are unit-tested; views stay thin.
- **Permissions:** add to `Permission` and the role map in `src/features/auth/permissions.py`; views hide controls *and* call `session.require(...)` before acting.
- **Audit:** user actions call `session.audit(action, entity, id, details)`; add a friendly label in `activity_log_view.py`.
- **Dates** are stored as ISO (`YYYY-MM-DD`) and shown as `DD-MM-YYYY`; money is formatted with `format_pkr()` (uses the configured currency code).
