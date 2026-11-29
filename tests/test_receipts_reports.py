"""Tests for receipt numbers, voids/refunds, fee corrections, discounts, reports and exports."""

from datetime import date, datetime
import os
import shutil
import tempfile
import unittest

from src.common.database import DatabaseConnection, initialize_schema
from src.common.utils import parse_discount
from src.common.utils.excel_exporter import export_rows_to_excel
from src.common.utils.pdf_export import build_table_pdf, pdf_text
from src.features.attendance.attendance_service import AttendanceService
from src.features.fees.fee_repository import FeeRepository
from src.features.members.member_model import MemberProfile
from src.features.memberships.membership_service import MembershipService
from src.features.payments.payment_repository import PaymentRepository
from src.features.payments.receipt_service import ReceiptService
from src.features.plans.plan_repository import PlanRepository, validate_plan
from src.features.reports.report_service import REPORTS, DateRange, ReportService, preset_range


class ReportsTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.mkdtemp()
        self.db = DatabaseConnection(os.path.join(self.tmpdir, "gym.db"))
        initialize_schema(self.db)
        self.today = date(2026, 3, 15)
        self.plans = PlanRepository(self.db)
        self.memberships = MembershipService(self.db, self.plans, clock=lambda: self.today)
        self.fees = FeeRepository(self.db)
        self.payments = PaymentRepository(self.db)
        self.reports = ReportService(self.db, clock=lambda: self.today)
        self.monthly = self.plans.create(validate_plan("Monthly", "1", "months", "3000", "1000"))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def member_with_plan(self, name: str, phone: str, start: date):
        mid, res = self.memberships.create_member_with_plan(MemberProfile(name, phone), self.monthly, start=start)
        return mid, res


class TestPaymentsAndReceipts(ReportsTestCase):
    def test_receipt_numbers_and_void_recalculates_fee(self) -> None:
        mid, res = self.member_with_plan("Ali", "0300-1111111", self.today)
        p1, status = self.payments.record(res.fee_id, 1000, "Cash", payment_date="2026-03-15", recorded_by="desk")
        p2, status = self.payments.record(res.fee_id, 2000, "Card", payment_date="2026-03-16")
        self.assertEqual((p1.receipt_no, p2.receipt_no, status), ("RCP-2026-000001", "RCP-2026-000002", "Paid"))
        self.assertEqual(p1.recorded_by_name, "desk")

        with self.assertRaisesRegex(ValueError, "reason"):
            self.payments.void(p2.payment_id, "  ")
        voided = self.payments.void(p2.payment_id, "Card declined", by="owner")
        self.assertEqual((voided.status, voided.void_reason, voided.voided_by_name), ("Voided", "Card declined", "owner"))
        fee = self.fees.get_by_id(res.fee_id)
        self.assertEqual((fee.paid_amount, fee.payment_status, fee.last_payment_date), (1000.0, "Partial", "2026-03-15"))
        with self.assertRaisesRegex(ValueError, "already voided"):
            self.payments.void(p2.payment_id, "again")

        refunded = self.payments.void(p1.payment_id, "Left the gym", refund=True)
        self.assertEqual(refunded.status, "Refunded")
        fee = self.fees.get_by_id(res.fee_id)
        self.assertEqual((fee.paid_amount, fee.payment_status, fee.last_payment_date), (0.0, "Pending", ""))
        self.assertEqual([p.status for p in self.payments.get_payments(status_filter="Valid")], [])
        # The freed balance can be paid again.
        self.payments.record(res.fee_id, 3000, "Cash")

    def test_receipt_pdf_written(self) -> None:
        _, res = self.member_with_plan("Ali", "0300-1111111", self.today)
        payment, _ = self.payments.record(res.fee_id, 1500, "Jazz Cash")
        folder = os.path.join(self.tmpdir, "receipts")
        path = ReceiptService(self.payments, folder=folder).create(payment.payment_id)
        self.assertTrue(path.endswith("RCP-2026-000001.pdf"))
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(5), b"%PDF-")

    def test_fee_corrections(self) -> None:
        mid, res = self.member_with_plan("Ali", "0300-1111111", self.today)
        self.payments.record(res.fee_id, 1000, "Cash")
        with self.assertRaisesRegex(ValueError, "less than what is already paid"):
            self.fees.update_total(res.fee_id, 900)
        fee = self.fees.update_total(res.fee_id, 1000)
        self.assertEqual(fee.payment_status, "Paid")
        with self.assertRaisesRegex(ValueError, "payment records"):
            self.fees.delete_unpaid(res.fee_id)
        self.fees.delete_unpaid(res.admission_fee_id)
        self.assertIsNone(self.fees.get_by_id(res.admission_fee_id))

    def test_percentage_discount(self) -> None:
        self.assertEqual(parse_discount("10%", 8000), 800.0)
        self.assertEqual(parse_discount("1,250", 8000), 1250.0)
        for bad in ("110%", "x%", "-5"):
            with self.assertRaises(ValueError):
                parse_discount(bad, 8000)


class TestReports(ReportsTestCase):
    def seed(self) -> None:
        a, ra = self.member_with_plan("Ahmed", "0300-1111111", date(2026, 2, 20))
        b, rb = self.member_with_plan("Bilal", "0300-2222222", date(2026, 3, 1))
        self.payments.record(ra.fee_id, 3000, "Cash", payment_date="2026-02-20")
        self.payments.record(rb.fee_id, 2000, "Card", payment_date="2026-03-02")
        bad, _ = self.payments.record(rb.fee_id, 500, "Cash", payment_date="2026-03-03")
        self.payments.void(bad.payment_id, "Typo", by="owner")
        with self.db.session() as conn:
            conn.execute("UPDATE payments SET voided_at = '2026-03-03T10:00:00' WHERE payment_id = ?", (bad.payment_id,))
        attendance = AttendanceService(self.db, self.memberships, clock=lambda: datetime(2026, 3, 10, 9, 0))
        attendance.check_in(self.memberships_member(b), None)

    def memberships_member(self, member_id):
        from src.features.members.member_repository import MemberRepository
        return MemberRepository(self.db).get_by_id(member_id)

    def test_every_report_builds(self) -> None:
        self.seed()
        rng = DateRange(date(2026, 2, 1), date(2026, 3, 31))
        for definition in REPORTS:
            table = self.reports.build(definition.key, rng)
            self.assertTrue(table.columns)
            for row in table.rows:
                self.assertEqual(len(row), len(table.columns), definition.key)

    def test_revenue_excludes_voids_and_groups(self) -> None:
        self.seed()
        march = preset_range("this_month", self.today)
        self.assertEqual((march.start, march.end), (date(2026, 3, 1), date(2026, 3, 15)))
        method = self.reports.build("revenue_method", march)
        self.assertEqual([r[0] for r in method.rows], ["Card"])
        self.assertIn("PKR 2,000.00", method.total)
        monthly = self.reports.build("revenue_monthly", DateRange(date(2026, 1, 1), date(2026, 3, 31)))
        self.assertEqual([(r[0], r[2]) for r in monthly.rows], [("Mar 2026", "PKR 2,000.00"), ("Feb 2026", "PKR 3,000.00")])
        by_type = self.reports.build("revenue_type", DateRange(date(2026, 1, 1), date(2026, 3, 31)))
        self.assertEqual(by_type.rows[0][0], "Plan: Monthly")
        voids = self.reports.build("voids", march)
        self.assertEqual(voids.rows[0][5], "Voided")

    def test_outstanding_expiring_new_members_attendance(self) -> None:
        self.seed()
        outstanding = {r[1]: r for r in self.reports.build("outstanding").rows}
        self.assertEqual(outstanding["Bilal"][4], "PKR 2,000.00")  # 1000 plan + 1000 admission
        self.assertEqual(outstanding["Ahmed"][4], "PKR 1,000.00")  # admission unpaid, overdue
        self.assertNotEqual(outstanding["Ahmed"][5], "—")
        expiring = self.reports.build("expiring", DateRange(date(2026, 3, 1), date(2026, 3, 31)))
        self.assertEqual([(r[1], r[4], r[6]) for r in expiring.rows],
                         [("Ahmed", "19-03-2026", "No"), ("Bilal", "31-03-2026", "No")])
        new = self.reports.build("new_members", DateRange(date(2026, 3, 15), date(2026, 3, 15)))
        self.assertEqual(len(new.rows), 2)  # both registered "today" in this clock
        att = self.reports.build("attendance", DateRange(date(2026, 3, 1), date(2026, 3, 31)))
        self.assertEqual(att.rows[0][1], 1)

    def test_chart_series(self) -> None:
        self.seed()
        revenue = self.reports.monthly_revenue(3)
        self.assertEqual([(p.month, p.value) for p in revenue], [("2026-01", 0.0), ("2026-02", 3000.0), ("2026-03", 2000.0)])
        growth = self.reports.member_growth(2)
        self.assertEqual([p.value for p in growth], [0.0, 2.0])

    def test_invalid_range(self) -> None:
        with self.assertRaises(ValueError):
            DateRange(date(2026, 3, 2), date(2026, 3, 1))


class TestExporters(unittest.TestCase):
    def test_excel_and_pdf_table_exports(self) -> None:
        tmp = tempfile.mkdtemp()
        try:
            ok, _ = export_rows_to_excel(os.path.join(tmp, "r.xlsx"), ("A", "B"), [(1, "x"), (2, None)], title="T")
            self.assertTrue(ok)
            from openpyxl import load_workbook
            ws = load_workbook(os.path.join(tmp, "r.xlsx")).active
            self.assertEqual((ws["A1"].value, ws["A3"].value, ws["B4"].value), ("T", "A", "x"))
            build_table_pdf(os.path.join(tmp, "r.pdf"), "Title → x", "Sub", ("A",), [("é — ok",)])
            with open(os.path.join(tmp, "r.pdf"), "rb") as fh:
                self.assertEqual(fh.read(5), b"%PDF-")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_pdf_text_is_latin1_safe(self) -> None:
        self.assertEqual(pdf_text("01-03 → 31-03 — ok"), "01-03 to 31-03 - ok")
        pdf_text("emoji 🙂").encode("latin-1")


if __name__ == "__main__":
    unittest.main()
