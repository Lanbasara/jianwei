"""Deterministic local checks of the shipped calculator, using synthetic portfolios."""
from decimal import Decimal
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from build_jianwei import build


def asset(qty, mark, weights=None):
    return {"qty": qty, "sellable": qty, "mark": mark, "tick": "0.001", "lot": 100,
            "weights": weights or {}}


def order(key, qty, price, **kwargs):
    return {"asset": key, "qty": qty, "price": price, "fee": "5", **kwargs}


def portfolio(*orders):
    down = {"G": "-0.06", "M": "-0.12", "B": "-0.06", "E": "-0.10"}
    return {"cash": "20990", "assets": {
        "G": asset(3000, "4.500", {"G": 1}),
        "M": asset(12000, "1.800", {"M": 1}),
        "B": asset(10000, "4.200", {"M": "0.04", "E": "0.06"}),
        "E": asset(0, "1.500", {"E": 1}),
    }, "orders": orders, "scenarios": {"down": down, "reverse": {**down, "G": "0.05"}}}


class Rebalance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.base.cleanup)
        cls.bundle = Path(cls.base.name) / "installed plugin"
        build(cls.bundle)

    def run_tool(self, data, *, reject=False):
        raw = data if isinstance(data, str) else json.dumps(data)
        result = subprocess.run(
            [sys.executable, "-I", "-B", str(self.bundle / "scripts/rebalance.py")],
            input=raw, capture_output=True, text=True, timeout=10, shell=False,
            cwd=self.base.name, env={})
        if reject:
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, "")
            self.assertTrue(result.stderr.startswith("rebalance: "))
            self.assertNotIn("private-input", result.stderr)
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        return json.loads(result.stdout)

    def test_documented_example_and_attribution(self):
        guide = (self.bundle / "references/rebalance.md").read_text(encoding="utf-8")
        example = guide.split("<<'JSON'\n", 1)[1].split("\nJSON\n", 1)[0]
        result = self.run_tool(example)
        self.assertEqual(Decimal(result["projected"]["wealth"]), 3095)
        self.assertEqual(Decimal(result["projected"]["exposures"]["sector"]), 1400)
        self.assertEqual(Decimal(result["projected"]["available"]), 445)
        self.assertEqual(Decimal(result["current"]["wealth"]), 3097)
        self.assertEqual(Decimal(result["scenarios"]["down"]["difference"]), -42)
        self.assertEqual(Decimal(result["scenarios"]["reverse"]["difference"]), -42)
        period = result["period"]
        self.assertEqual(Decimal(period["contribution"]["X"]), 97)
        self.assertEqual(Decimal(period["contribution"]["Y"]), -100)
        self.assertEqual(Decimal(period["pnl"]), -3)
        self.assertEqual(Decimal(period["wealth"]), 3097)
        self.assertEqual(result["gaps"]["X"]["gap"], -100)
        self.assertEqual(result["gaps"]["X"]["remaining"], 0)

    def test_original_book_and_opposite_shock(self):
        result = self.run_tool(portfolio(order("G", -2000, "4.500", credit=True)))
        self.assertEqual(Decimal(result["before"]["wealth"]), 98090)
        self.assertEqual(Decimal(result["before"]["unmapped"]), 37800)
        self.assertEqual(Decimal(result["projected"]["exposures"]["M"]), 23280)
        self.assertEqual(Decimal(result["projected"]["exposures"]["E"]), 2520)
        self.assertEqual(Decimal(result["projected"]["available"]), 29985)
        self.assertEqual(Decimal(result["projected"]["wealth"]), 98085)
        down, reverse = result["scenarios"]["down"], result["scenarios"]["reverse"]
        self.assertEqual(Decimal(down["stay"]), -5922)
        self.assertEqual(Decimal(down["act"]), -5387)
        self.assertEqual(Decimal(reverse["stay"]), -4437)
        self.assertEqual(Decimal(reverse["act"]), -4892)
        self.assertEqual(Decimal(reverse["difference"]), -455)

    def test_spread_fees_lots_and_two_stresses(self):
        result = self.run_tool(portfolio(order("G", -2000, "4.500", credit=True),
                                         order("M", -2200, "1.799", credit=True)))
        self.assertEqual(Decimal(result["projected"]["available"]), Decimal("33937.8"))
        self.assertEqual(Decimal(result["projected"]["wealth"]), Decimal("98077.8"))
        self.assertEqual(Decimal(result["costs"]["orders"]["fees"]), 10)
        self.assertEqual(Decimal(result["costs"]["orders"]["spread"]), Decimal("2.2"))
        self.assertEqual(result["projected"]["qty"]["M"], 9800)
        self.assertEqual(Decimal(result["scenarios"]["down"]["act"]), -4919)
        self.assertEqual(Decimal(result["scenarios"]["reverse"]["act"]), -4424)

    def test_confirmed_fills_define_the_new_starting_point(self):
        result = self.run_tool({**portfolio(), "fills": [
            order("G", -2000, "4.500", credit=True, ref="f1"),
            order("E", 3500, "1.500", ref="f2")]})
        self.assertEqual(result["current"]["qty"], {"G": 1000, "M": 12000, "B": 10000, "E": 3500})
        self.assertEqual(result["current"]["sellable"]["E"], 0)
        self.assertEqual(Decimal(result["current"]["cash"]), 24730)
        self.assertEqual(Decimal(result["current"]["exposures"]["E"]), 7770)
        self.assertEqual(result["current"], result["projected"])
        self.assertEqual(Decimal(result["costs"]["fills"]["fees"]), 10)
        self.assertEqual(Decimal(result["costs"]["orders"]["fees"]), 0)

    def test_changed_recommendations_never_rewrite_account_or_history(self):
        data = {**portfolio(), "fills": [order("E", 400, "1.5", ref="f1")],
                "targets": {"E": {"qty": 1000, "open_buy": 200, "open_sell": 0}},
                "end_prices": {"G": "4.5", "M": "1.8", "B": "4.2", "E": "1.6"}}
        base = self.run_tool(data)
        self.assertEqual(base["gaps"]["E"]["remaining"], 400)
        self.assertEqual(Decimal(base["period"]["pnl"]), 35)
        for proposal in ([order("E", 400, "1.5")], [order("M", -1000, "1.8")]):
            result = self.run_tool({**data, "orders": proposal})
            self.assertNotEqual(result["projected"], base["projected"])
            for field in ("current", "gaps", "period"):
                self.assertEqual(result[field], base[field])
            self.assertEqual(result["scenarios"]["down"]["stay"], base["scenarios"]["down"]["stay"])
        changed = self.run_tool({**data, "targets": {"E": {"qty": 0, "open_buy": 200, "open_sell": 0}}})
        self.assertEqual(changed["current"], base["current"])
        self.assertEqual(changed["gaps"]["E"]["excess_buy"], 200)
        self.assertEqual(changed["gaps"]["E"]["remaining"], -400)
        self.assertEqual(self.run_tool(portfolio())["current"]["qty"]["E"], 0)

    def test_fills_need_distinct_receipts_and_cannot_be_replayed_as_orders(self):
        fill = order("E", 400, "1.5", ref="f1")
        for invalid in ([fill, fill], [order("E", 400, "1.5")], [{**fill, "ref": True}],
                        [dict(fill, ref="../private-input")], [dict(fill, status="pending")],
                        [dict(fill, thesis="private-input")], "private-input"):
            self.run_tool({**portfolio(), "fills": invalid}, reject=True)
        self.run_tool(portfolio(fill), reject=True)

    def test_verified_partial_execution_can_be_smaller_than_an_order_lot(self):
        data = {**portfolio(), "fills": [order("E", 37, "1.5", ref="f1")],
                "targets": {"E": {"qty": 100, "open_buy": 63, "open_sell": 0}}}
        result = self.run_tool(data)
        self.assertEqual(result["current"]["qty"]["E"], 37)
        self.assertEqual(Decimal(result["current"]["cash"]), Decimal("20929.5"))
        self.assertEqual(result["gaps"]["E"]["remaining"], 0)
        data["targets"]["E"]["open_buy"] = 0
        gap = self.run_tool(data)["gaps"]["E"]
        self.assertEqual(gap["remaining"], 63)
        self.assertFalse(gap["whole_lots"])
        self.run_tool({**data, "orders": [order("E", 63, "1.5")]}, reject=True)

    def test_unfilled_partial_and_complete_with_the_same_target(self):
        for filled, pending, gap, remaining in (
            (0, 0, 1000, 1000), (0, 1000, 1000, 0), (400, 200, 600, 400),
            (400, 600, 600, 0), (1000, 0, 0, 0),
        ):
            with self.subTest(filled=filled, pending=pending):
                ledger = {**portfolio(), "fills": [order("E", filled, "1.500", ref="f1")] if filled else []}
                result = self.run_tool({**ledger, "targets": {
                    "E": {"qty": 1000, "open_buy": pending, "open_sell": 0}}})
                self.assertEqual(result["current"]["qty"]["E"], filled)
                self.assertEqual(set(result["gaps"]), {"E"})
                self.assertEqual(result["gaps"]["E"]["gap"], gap)
                self.assertEqual(result["gaps"]["E"]["remaining"], remaining)
                self.assertEqual(result["current"], self.run_tool(ledger)["current"])

    def test_excess_and_opposite_pending_quantities_stay_visible(self):
        result = self.run_tool({**portfolio(), "targets": {
            "M": {"qty": 10000, "open_buy": 500, "open_sell": 2400},
            "G": {"qty": 1000, "open_buy": 0, "open_sell": 150},
        }})
        self.assertEqual(result["gaps"]["M"], {"gap": -2000, "remaining": 0,
                         "excess_buy": 500, "excess_sell": 400, "whole_lots": True})
        self.assertEqual(result["gaps"]["G"]["remaining"], -1850)
        self.assertFalse(result["gaps"]["G"]["whole_lots"])

    def test_availability_is_enforced_in_order_without_implicit_netting(self):
        sell, buy = order("G", -100, "4.500"), order("E", 200, "1.500")
        data = {**portfolio(sell, buy), "available": 0}
        self.run_tool(data, reject=True)
        locked = self.run_tool({**data, "orders": [sell]})["projected"]
        self.assertEqual(Decimal(locked["cash"]), 21435)
        self.assertEqual(Decimal(locked["available"]), 0)
        sell["credit"] = True
        self.run_tool({**data, "orders": [buy, sell]}, reject=True)
        self.assertEqual(Decimal(self.run_tool(data)["projected"]["available"]), 140)
        self.run_tool({**portfolio(buy), "available": 304}, reject=True)

    def test_reject_bad_quantities_prices_costs_and_reuse(self):
        for orders in (
            [order("M", 1, "1.8")], [order("M", 0, "1.8")], [order("M", True, "1.8")],
            [order("G", -3000, "4.5"), order("G", -100, "4.5")],
            [order("E", 100, "1.5"), order("E", -100, "1.5")],
            [order("M", 100, "1.8001")], [order("M", 100, "0")],
            [order("MO", 100, "10")], [order("G", 100, "4.5", credit=True)],
            [order("G", -100, "4.5", credit=1)], [order("M", 100, "1.8", fee="-1")],
        ):
            with self.subTest(orders=orders):
                self.run_tool(portfolio(*orders), reject=True)

    def test_reject_ambiguous_or_malformed_input_without_echo(self):
        for changes in (
            {"assets": {"X": asset(1, 5, {"a": "0.9", "b": "0.2"})}, "scenarios": {}},
            {"scenarios": {"missing": {"G": "0.05"}}},
            {"scenarios": {"invalid": {"G": "-1.1", "M": 0, "B": 0, "E": 0}}},
            {"available": 21000}, {"cash": -1}, {"cash": 1.2}, {"cash": "1e4000"},
            {"targets": {"E": {"qty": 1000, "open_buy": 0, "open_sell": 20}}},
            {"targets": {"G": {"qty": 0}}}, {"targets": {"unknown": {}}},
            {"cash": "0.000000001"}, {"cash": True}, {"end_prices": {}},
            {"private-input": "private-input"},
        ):
            with self.subTest(keys=list(changes)):
                self.run_tool({**portfolio(), **changes}, reject=True)
        for invalid in ('{"cash":0,"cash":1,"assets":{}}', "private-input", "[" * 3000,
                        " " * 262145, '{"cash":NaN}', "null"):
            self.run_tool(invalid, reject=True)
