"""Run the delivered snapshot tool with synthetic accounts and private roots."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from build_jianwei import build


@unittest.skipUnless(os.name == "posix", "directory descriptor and locking support required")
class Holdings(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.bundle = Path(cls.temp.name).resolve() / "plugin"
        build(cls.bundle)
        example = (cls.bundle / "references/portfolio-snapshot.md").read_text(encoding="utf-8")
        cls.batch = json.loads(re.search(r"\x60{3}json\n(.*?)\n\x60{3}", example, re.S)[1])

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        self.task = Path(tempfile.mkdtemp(dir=self.bundle.parent))
        self.storage = self.task / "holdings"

    def invoke(self, *args, data=None, reject=False):
        command = [sys.executable, "-I", "-B", str(self.bundle / "scripts/holdings.py"), *args]
        stdin = data if isinstance(data, str) else json.dumps(data)
        try:
            result = subprocess.run(command, cwd=self.task, input=stdin, capture_output=True, text=True,
                                    env={"PATH": os.defpath, "HOME": str(self.task)},
                                    shell=False, check=True, timeout=10)
        except subprocess.CalledProcessError as failure:
            if not reject:
                self.fail(failure.stderr)
            self.assertEqual(failure.stdout, "")
            self.assertNotIn("private-marker", failure.stderr)
            self.assertNotIn("Traceback", failure.stderr)
            self.assertNotIn("120.35", failure.stderr)
            return failure.stderr
        self.assertFalse(reject)
        self.assertEqual(result.stderr, "")
        self.assertNotIn("private-marker", result.stdout)
        if args[0] != "read":
            self.assertNotIn("120.35", result.stdout)
        return json.loads(result.stdout)

    def save(self, day, base, *rows, reject=False):
        return self.invoke("update", data={"date": day, "base": base, "rows": rows}, reject=reject)

    def contents(self, result):
        return (self.task / result["file"]).read_text(encoding="utf-8")

    def test_read_returns_only_main_rows_located_in_the_version_read(self):
        saved = self.invoke("update", data=self.batch)
        fixed = self.save("2026-04-10", saved["base"],
                          ["甲", "基金X-A", "数量", "37.00", "份", "10:08", "复核"])
        before = self.contents(fixed)
        self.assertIn("120.35", before)
        result = self.invoke("read")
        self.assertEqual(result["schema"], "jianwei.holdings.v1")
        self.assertEqual((result["file"], result["base"]), (fixed["file"], fixed["base"]))
        self.assertEqual(result["date"], "2026-04-10")
        self.assertIsNone(result["through"])
        self.assertEqual(result["coverage"], {"scope": "listed_only", "unlisted": "unknown",
                                              "identity": "text_only"})
        self.assertEqual(len(result["rows"]), 4)
        self.assertNotIn("120.35", json.dumps(result))
        self.assertIn({"account": "甲", "item": "基金X-A", "field": "数量", "value": "37.00",
                       "unit": "份", "as_of": "2026-04-10 10:08", "source": "复核",
                       "line": 10, "carried": False, "position": "held"}, result["rows"])
        for row in result["rows"]:
            cells = [row[k] for k in ("account", "item", "field", "value", "unit", "as_of", "source")]
            self.assertEqual(before.splitlines()[row["line"] - 1], "| " + " | ".join(cells) + " |")
        self.assertEqual(self.contents(fixed), before)
        self.assertEqual(self.invoke("latest"), {"file": fixed["file"], "base": fixed["base"]})

    def test_read_distinguishes_carried_quantity_zero_and_dated_evidence(self):
        saved = self.invoke("update", data=self.batch)
        partial = self.save("2026-04-12", saved["base"],
                            ["乙", "人民币", "冻结", "80", "元", "", "明细"])
        result = self.invoke("read")
        self.assertEqual(result["date"], "2026-04-12")
        self.assertEqual([(r["field"], r["value"], r["as_of"], r["position"]) for r in result["rows"]
                          if r["carried"] and r["field"] == "数量"],
                         [("数量", "120.35", "2026-04-10 10:06", "held")])
        self.assertEqual([(r["field"], r["as_of"], r["position"]) for r in result["rows"]
                          if not r["carried"]], [("冻结", "2026-04-12", None)])
        self.save("2026-04-14", partial["base"], ["甲", "基金X-A", "数量", "0.00", "份", "", "清仓确认"])
        latest = self.invoke("read")
        self.assertEqual([(r["field"], r["position"]) for r in latest["rows"] if r["account"] == "甲"],
                         [("数量", "zero")])
        past = self.invoke("read", "2026-04-13")
        self.assertEqual((past["through"], past["date"], past["base"]),
                         ("2026-04-13", "2026-04-12", partial["base"]))
        self.assertEqual([(r["position"], r["as_of"]) for r in past["rows"] if r["position"]],
                         [("held_as_of", "2026-04-10 10:06")])
        self.assertEqual(self.invoke("read", "2026-04-10")["base"], saved["base"])
        self.assertFalse((self.storage / "2026-04-13").exists())

    def test_read_never_hides_a_missing_newer_file_behind_an_old_balance(self):
        self.assertIn("not_found", self.invoke("read", reject=True))
        self.assertFalse(self.storage.exists())
        saved = self.invoke("update", data=self.batch)
        self.assertIn("not_found", self.invoke("read", "2026-04-09", reject=True))
        newer = self.storage / "2026-04-12"
        newer.mkdir()
        self.assertIn("missing_file", self.invoke("read", reject=True))
        self.assertEqual(list(newer.iterdir()), [])
        self.assertEqual(self.invoke("read", "2026-04-11")["base"], saved["base"])
        self.assertEqual(self.invoke("latest")["base"], saved["base"])

    def test_read_requires_the_same_format_as_update_without_disclosing_bad_content(self):
        saved = self.invoke("update", data=self.batch)
        newer = self.save("2026-04-12", saved["base"], ["乙", "人民币", "现金", "450", "元", "", "复核"])
        path = self.task / newer["file"]
        body = path.read_bytes()
        for edited in (body + b"private-marker", body + b"\xff", body.replace(b"120.35", b"1e9"),
                       body.replace("份".encode(), "份|".encode()), body.replace(b"10:06", b"25:30")):
            path.write_bytes(edited)
            self.assertIn("invalid_snapshot", self.invoke("read", reject=True))
            self.assertEqual(path.read_bytes(), edited)
        self.assertEqual(self.invoke("read", "2026-04-10")["base"], saved["base"])

    def test_read_preserves_ambiguous_labels_without_inventing_balances_or_executions(self):
        # An order for 100 with 37 filled and 63 outstanding is external evidence.
        # Only confirmed absolute balances and their original labels reach the snapshot.
        rows = [
            ["甲", "同名", "数量", "37", "股", "11:21", "持仓"],
            ["甲", "同名", "可卖", "0", "股", "11:21", "持仓"],
            ["乙", "同名", "数量", "45", "份", "", "份额"],
            ["甲", "123 同名（港）", "数量", "50", "股", "", "持仓"],
            ["甲", "123 同名（沪）", "市值", "81", "元", "", "持仓"],
            ["乙", "同名-A", "市值", "15.20", "元", "", "明细"],
            ["乙", "同名-C", "市值", "10", "元", "", "明细"],
            ["乙", "基金合计", "市值", "25.20", "元", "", "汇总"],
            ["乙", "账户汇总", "总额", "125.20", "元", "", "汇总"],
            ["乙", "人民币", "现金", "100", "元", "", "余额"],
            ["乙", "人民币", "冻结", "20", "元", "", "余额"],
            ["乙", "人民币", "可用", "80", "元", "", "余额"],
            ["乙", "赎回款", "在途", "10", "元", "", "确认单"],
        ]
        self.save("2026-04-10", "none", *rows)
        result = self.invoke("read")
        self.assertEqual(set(result), {"schema", "file", "base", "date", "through", "coverage", "rows"})
        self.assertCountEqual([(r["account"], r["item"], r["field"], r["value"], r["unit"], r["source"])
                               for r in result["rows"]], [(*row[:5], row[6]) for row in rows])
        self.assertCountEqual([(r["account"], r["item"]) for r in result["rows"] if r["position"]],
                              [("甲", "同名"), ("乙", "同名"), ("甲", "123 同名（港）")])

    def test_no_fallback_to_research_legacy_or_sibling_storage(self):
        for name in ("2026-04-09/portfolio.md", "archive/2026-04-10/portfolio.md",
                     "2026-04-10/decision.md", "other/holdings/2026-04-11/portfolio.md"):
            path = self.task / name
            path.parent.mkdir(parents=True)
            path.write_text("private-marker", encoding="utf-8")
        self.assertEqual(self.invoke("latest"), {"file": None, "base": "none"})
        self.assertFalse(self.storage.exists())
        result = self.invoke("update", data=self.batch)
        self.assertEqual(result["file"], "holdings/2026-04-10/portfolio.md")
        self.assertNotIn("private-marker", self.contents(result))
        self.assertEqual((self.task / result["file"]).stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.storage.stat().st_mode & 0o777, 0o700)
        self.assertEqual([p for p in self.storage.rglob("*") if p.is_file()], [self.task / result["file"]])
        self.assertEqual(self.invoke("latest", "2026-04-09")["base"], "none")

    def test_overlap_partial_update_correction_and_settlement(self):
        rows = self.batch["rows"]
        a = self.save("2026-04-10", "none", *rows, rows[0])
        first = self.contents(a)
        self.assertEqual(first.count("120.35"), 1)
        self.assertFalse(self.save("2026-04-10", a["base"], *rows)["changed"])
        b = self.save("2026-04-12", a["base"], ["甲", "基金X-A", "市值", "194", "元", "11:00", "截图"])
        self.assertEqual(self.invoke("latest", "2026-04-11")["file"], a["file"])
        self.assertEqual(self.invoke("latest")["file"], b["file"])
        self.assertIn("120.35 | 份 | 2026-04-10 10:06", self.contents(b))
        self.assertIn("在途 | 50 | 元 | 2026-04-10", self.contents(b))
        self.assertNotIn("186.70", self.contents(b))
        c = self.save("2026-04-12", b["base"],
                      ["甲", "基金X-A", "市值", "196", "元", "11:00", "更正"],
                      ["乙", "基金Y赎回", "在途", "0", "元", "13:22", "到账"],
                      ["乙", "人民币", "可用", "350", "元", "13:22", "余额"])
        current, replaced = self.contents(c).split("## 当日")
        self.assertIn("194", replaced)
        self.assertNotIn("194", current)
        self.assertIn("196", current)
        self.assertIn("可用 | 350", current)
        self.assertIn("在途 | 0", current)
        self.assertEqual(first, self.contents(a))
        d = self.save("2026-04-13", c["base"], ["甲", "基金X-A", "数量", "0", "份", "", "清仓回报"])
        self.assertNotIn("市值", self.contents(d))
        self.assertNotIn("当日已更正", self.contents(d))
        self.assertIn("可用 | 350 | 元 | 2026-04-12", self.contents(d))

    def test_reject_stale_version_conflicting_captures_and_backfill(self):
        result = self.invoke("update", data=self.batch)
        row = self.batch["rows"][0]
        before = self.contents(result)
        for day, base, rows in (
            ("2026-04-11", "none", [row]),
            ("2026-04-09", result["base"], [row]),
            ("2026-04-10", result["base"], [[*row[:5], "10:00", "旧截图"]]),
            ("2026-04-10", result["base"], [row, [*row[:3], "123", *row[4:]]]),
            ("2026-04-10", result["base"], [[*row[:4], "股", *row[5:]]]),
            ("2026-04-10", result["base"], [[*row[:3], "0", *row[4:]], self.batch["rows"][1]]),
        ):
            self.save(day, base, *rows, reject=True)
        self.assertEqual(before, self.contents(result))
        (self.task / result["file"]).write_text(before + "private-marker", encoding="utf-8")
        self.save("2026-04-11", self.invoke("latest")["base"], row, reject=True)
        self.assertEqual(self.contents(result), before + "private-marker")

    def test_reject_unsafe_rows_unknown_fields_and_dates_before_writing(self):
        for data in ('{"date":1,"date":2}', "x" * 524289, self.batch | {"order": "private-marker"},
                     self.batch | {"rows": []}, self.batch | {"date": "../private-marker"},
                     self.batch | {"date": "2026-02-30"}):
            self.invoke("update", data=data, reject=True)
        for index, value in enumerate(["private-marker\n", "../private-marker", "建议",
                                       "1e2", "元|", "26:30", "[链接](private-marker)"]):
            row = self.batch["rows"][0].copy()
            row[index] = value
            self.save("2026-04-10", "none", row, reject=True)
        self.invoke("latest", "../../private-marker", reject=True)
        for args in (("../../private-marker",), ("2026-02-30",), ("2026-04-10", "private-marker")):
            self.invoke("read", *args, reject=True)
        self.assertFalse(self.storage.exists())

    def test_cannot_escape_via_linked_root_date_or_file(self):
        outside = self.task / "outside"
        outside.mkdir()
        for path in (self.storage, self.storage / "2026-04-10", self.storage / "2026-04-10/portfolio.md"):
            path.parent.mkdir(exist_ok=True)
            path.symlink_to(outside)
            self.invoke("latest", reject=True)
            self.invoke("update", data=self.batch, reject=True)
            path.unlink()
            self.assertEqual(list(outside.iterdir()), [])
        file = outside / "private-marker"
        file.write_text("private-marker", encoding="utf-8")
        (self.storage / "2026-04-10/portfolio.md").hardlink_to(file)
        self.invoke("latest", reject=True)
        self.invoke("update", data=self.batch, reject=True)
        self.assertEqual(file.read_text(encoding="utf-8"), "private-marker")

    def test_read_rejects_linked_valid_snapshots_and_non_regular_or_unbounded_input(self):
        saved = self.invoke("update", data=self.batch)
        original = self.task / saved["file"]
        outside = self.task / "other"
        self.storage.rename(outside)
        for path in (self.storage, original.parent, original):
            path.parent.mkdir(exist_ok=True)
            path.symlink_to(outside / path.relative_to(self.storage))
            self.invoke("read", reject=True)
            path.unlink()
        original.hardlink_to(outside / original.relative_to(self.storage))
        self.invoke("read", reject=True)
        original.unlink()
        os.mkfifo(original)
        self.invoke("read", reject=True)
        original.unlink()
        for body in (b"", b"x" * 524289):
            original.write_bytes(body)
            self.invoke("read", reject=True)

    def test_busy_writer_does_not_overwrite_or_leave_a_lock_file(self):
        import fcntl

        saved = self.invoke("update", data=self.batch)
        before = self.contents(saved)
        fd = os.open(self.storage, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            self.save("2026-04-11", saved["base"], *self.batch["rows"], reject=True)
        finally:
            os.close(fd)
        self.assertEqual(self.contents(saved), before)
        self.assertEqual(list(self.storage.iterdir()), [self.storage / "2026-04-10"])
        self.save("2026-04-11", saved["base"], *self.batch["rows"])


if __name__ == "__main__":
    unittest.main()
