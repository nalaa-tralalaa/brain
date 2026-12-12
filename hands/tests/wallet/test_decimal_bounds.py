"""Extreme Decimal exponents must refuse cleanly instead of overflowing or underflowing to zero."""

from __future__ import annotations

import unittest
from unittest import mock

import wallet.support  # noqa: F401 - puts hands/lib on sys.path
from teeny_hands import hand
from teeny_hands.wallet import caps as wallet_caps
from teeny_hands.wallet import pay, senses


class DecimalBoundsTest(unittest.TestCase):
    def test_dollars_to_micro_refuses_extreme_exponents(self):
        for huge in ("1e999999999", "1e999999", "-1e999999999"):
            with self.assertRaises(wallet_caps.CapsError, msg=huge):
                wallet_caps.dollars_to_micro(huge, "WALLET_MAX_PER_TX_USD")
        for tiny in ("1e-999999999", "1e-1000000", "-1e-999999999", "10000000000000000000000.0000001"):
            with self.assertRaises(wallet_caps.CapsError, msg=tiny):
                wallet_caps.dollars_to_micro(tiny, "WALLET_MAX_PER_TX_USD")

    def test_amount_raw_refuses_extreme_exponents(self):
        for bad in ("1e999999999", "1e999999", "1e-999999999", "1e-1000000"):
            for asset in ("USDC", "SOL", "ETH"):
                with self.assertRaises(hand.Refused, msg=f"{asset}:{bad}") as caught:
                    pay.amount_raw(bad, asset)
                self.assertEqual(caught.exception.detail["rule"], "amount")

    def test_dust_floors_refuses_extreme_exponents(self):
        for bad in ("1e999999999", "1e-999999999", "1e-1000000"):
            with mock.patch("teeny_hands.hand.setting", side_effect=lambda k, d=None, v=bad: v if k == "WALLET_DUST_USDC" else d):
                with self.assertRaises(hand.Refused, msg=bad) as caught:
                    senses.dust_floors()
                self.assertEqual(caught.exception.detail["rule"], "dust")
        with mock.patch("teeny_hands.hand.setting", side_effect=lambda k, d=None: "0" if k == "WALLET_DUST_USDC" else d):
            self.assertEqual(senses.dust_floors()["USDC"], 0)

    def test_valid_boundary_decimals_still_convert_exactly(self):
        self.assertEqual(wallet_caps.dollars_to_micro("0", "x"), 0)
        self.assertEqual(wallet_caps.dollars_to_micro("0.00000000", "x"), 0)
        self.assertEqual(wallet_caps.dollars_to_micro("12.50000000", "x"), 12_500_000)
        self.assertEqual(pay.amount_raw("0.000001", "USDC"), 1)
        self.assertEqual(pay.amount_raw("0.000000001", "SOL"), 1)
        self.assertEqual(pay.amount_raw("0.000000000000000001", "ETH"), 1)
