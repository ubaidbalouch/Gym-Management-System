"""UI tests: receipts after payment, void/refund, fee corrections, Reports screen, dashboard charts/reminders."""

from datetime import date, timedelta
import os
import shutil
import tempfile
import unittest
from unittest import mock

from src.features.auth.permissions import ROLE_RECEPTIONIST
from src.features.members.member_model import MemberProfile
from src.features.plans.plan_repository import validate_plan
from tests.test_app_navigation import AppTestCase


class Phase8UiTestCase(AppTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.out = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.out, True)
        self.app.receipts.folder = os.path.join(self.out, "receipts")
        plan = self.app.plan_repo.create(validate_plan("Monthly", "1", "months", "3000", "1000"))
        self.member_id, self.sub = self.app.memberships.create_member_with_plan(
            MemberProfile("Ali Raza", "0300-1234567"), plan, start=date.today() - timedelta(days=10))

    def record_payment_via_ui(self, amount: str = "1000") -> None:
        self.app.select_route("payments")
        view = self.app.view("payments")
        view.payment_fee_id_field.set(str(self.sub.fee_id))
        view.payment_amount_field.set(amount)
        with mock.patch("src.features.payments.payment_management_view.PaymentRecordedDialog") as dialog:
            view.record_payment()
        self.assertEqual(dialog.call_count, 1)
        self.payment = view.last_payment


class TestReceiptsAndCorrections(Phase8UiTestCase):
    def test_payment_gets_receipt_and_can_be_opened(self) -> None:
        self.record_payment_via_ui()
        self.assertTrue(self.payment.receipt_no.startswith("RCP-"))
        self.assertEqual(self.payment.recorded_by_name, "owner")

        self.app.select_route("history")
        history = self.app.view("history")
        tree = history.history_table.tree
        tree.selection_set(tree.get_children()[0])
        with mock.patch("src.features.payments.receipt_actions.open_file") as opener:
            path = history.receipt_for_selected()
        opener.assert_called_once_with(path, "open")
        self.assertTrue(os.path.exists(path))

    def test_void_and_refund_from_history(self) -> None:
        self.record_payment_via_ui("1000")
        self.app.select_route("history")
        history = self.app.view("history")
        tree = history.history_table.tree
        tree.selection_set(tree.get_children()[0])
        voided = history.void_selected(refund=True, reason="Member left")
        self.assertEqual(voided.status, "Refunded")
        row = tree.get_children()[0]
        self.assertEqual(tree.set(row, "status"), "Refunded")
        self.assertEqual(self.app.fee_repo.get_by_id(self.sub.fee_id).paid_amount, 0.0)
        self.assertEqual(self.auth.audit_repo.get_recent(limit=1)[0].action, "payment.refund")
        tree.selection_set(row)
        with mock.patch("src.features.payments.payment_history_view.show_error") as err:
            self.assertIsNone(history.void_selected(reason="again"))
        err.assert_called_once()

    def test_fee_amount_change_and_delete(self) -> None:
        self.app.select_route("fees")
        fees = self.app.view("fees")
        tree = fees.fees_table.tree
        admission = next(i for i in tree.get_children() if tree.set(i, "fee_id") == str(self.sub.admission_fee_id))
        tree.selection_set(admission)
        fees.change_amount_selected("750")
        self.assertEqual(self.app.fee_repo.get_by_id(self.sub.admission_fee_id).total_amount, 750.0)
        tree.selection_set(next(i for i in tree.get_children() if tree.set(i, "fee_id") == str(self.sub.admission_fee_id)))
        fees.delete_selected(confirm=False)
        self.assertIsNone(self.app.fee_repo.get_by_id(self.sub.admission_fee_id))
        self.assertEqual([e.action for e in self.auth.audit_repo.get_recent(limit=2)], ["fee.delete", "fee.update"])


class TestReportsAndDashboard(Phase8UiTestCase):
    def test_reports_screen_runs_and_exports(self) -> None:
        self.record_payment_via_ui("1000")
        self.app.select_route("reports")
        reports = self.app.view("reports")
        table = reports.run()
        self.assertEqual(table.key, "revenue_daily")
        self.assertIn("PKR 1,000.00", table.total)
        for key in ("revenue_method", "outstanding", "payments", "voids", "new_members", "expiring", "attendance"):
            reports.select_report(key)
            self.assertEqual(reports.current.key, key)
        reports.from_field.set("31-12-2026")
        reports.to_field.set("01-01-2026")
        self.assertIsNone(reports.run())
        self.assertIn("on or after", reports.error_label.cget("text"))
        reports.apply_preset("this_year")
        self.assertTrue(reports.export_excel(os.path.join(self.out, "r.xlsx"), quiet=True))
        self.assertTrue(reports.export_pdf(os.path.join(self.out, "r.pdf"), quiet=True))
        self.assertTrue(os.path.getsize(os.path.join(self.out, "r.pdf")) > 500)

    def test_dashboard_charts_and_reminders(self) -> None:
        self.app.select_route("dashboard")
        dash = self.app.view("dashboard")
        dash.show_section("revenue")
        dash.show_section("members")
        dash.show_section("attention")
        tree = dash.attention_table.tree
        row = next(i for i in tree.get_children() if tree.set(i, "member") == "Ali Raza")
        tree.selection_set(row)
        text = dash.copy_reminder()
        self.assertIn("Ali Raza", text)
        self.assertEqual(self.app.root.clipboard_get(), text)
        with mock.patch("src.features.dashboard.dashboard_view.webbrowser.open") as browser:
            url = dash.open_whatsapp()
        browser.assert_called_once_with(url)
        self.assertTrue(url.startswith("https://wa.me/923001234567?text="))


class TestReceptionistPhase8(Phase8UiTestCase):
    role = ROLE_RECEPTIONIST

    def test_receptionist_receipts_only(self) -> None:
        self.assertIsNone(self.app.view("reports"))
        self.record_payment_via_ui()
        self.app.select_route("history")
        history = self.app.view("history")
        self.assertIsNone(history.void_button)
        tree = history.history_table.tree
        tree.selection_set(tree.get_children()[0])
        with self.assertRaises(PermissionError):
            history.void_selected(reason="x")
        with self.assertRaises(PermissionError):
            self.app.view("fees").change_amount_selected("1")


if __name__ == "__main__":
    unittest.main()
