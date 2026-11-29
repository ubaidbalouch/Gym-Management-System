"""Tests for fee business rules and shared utilities."""

import unittest

from src.common.utils import format_display_date
from src.features.fees.fee_model import MemberFee
from src.features.fees.fee_service import (
    compute_payment_status,
    remaining_balance,
    summarize_fees,
)


def _fee(total: float, paid: float) -> MemberFee:
    return MemberFee(
        fee_id=1,
        member_id=1,
        member_name="X",
        fee_type_id=1,
        fee_name="Monthly Fee",
        total_amount=total,
        paid_amount=paid,
        payment_status="",
        last_payment_method="N/A",
        created_date="",
        last_payment_date="",
        notes="",
    )


class TestFeeService(unittest.TestCase):
    def test_compute_payment_status(self) -> None:
        self.assertEqual(compute_payment_status(1000, 0), "Pending")
        self.assertEqual(compute_payment_status(1000, 400), "Partial")
        self.assertEqual(compute_payment_status(1000, 1000), "Paid")
        self.assertEqual(compute_payment_status(0.3, 0.1 + 0.2), "Paid")  # float rounding

    def test_remaining_balance_never_negative(self) -> None:
        self.assertEqual(remaining_balance(1000, 400), 600)
        self.assertEqual(remaining_balance(1000, 1200), 0)

    def test_summarize_fees(self) -> None:
        self.assertEqual(summarize_fees([]).status, "No Fees")
        summary = summarize_fees([_fee(1000, 1000), _fee(2000, 500)])
        self.assertEqual((summary.total, summary.paid, summary.pending), (3000, 1500, 1500))
        self.assertEqual(summary.status, "Partial")


class TestAmounts(unittest.TestCase):
    def test_amounts_accept_thousands_commas(self) -> None:
        from src.common.utils import parse_positive_amount

        self.assertEqual(parse_positive_amount("40,000"), 40000.0)
        with self.assertRaises(ValueError):
            parse_positive_amount("0")


class TestDates(unittest.TestCase):
    def test_format_display_date(self) -> None:
        self.assertEqual(format_display_date("2026-11-28"), "28-11-2026")
        self.assertEqual(format_display_date("2026-11-28 10:15:00"), "28-11-2026")
        self.assertEqual(format_display_date(""), "")
        self.assertEqual(format_display_date("not a date"), "not a date")


if __name__ == "__main__":
    unittest.main()
