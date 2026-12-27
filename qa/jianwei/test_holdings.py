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
            return
        self.assertFalse(reject)
        self.assertEqual(result.stderr, "")
        self.assertNotIn("private-marker", result.stdout)
        self.assertNotIn("120.35", result.stdout)
        return json.loads(result.stdout)

    def save(self, day, base, *rows, reject=False):
        return self.invoke("update", data={"date": day, "base": base, "rows": rows}, reject=reject)

    def contents(self, result):
        return (self.task / result["file"]).read_text(encoding="utf-8")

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
