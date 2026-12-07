from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "engineering-lead" / "scripts" / "ruling_check.py"
HEADER = "| 编号 | 日期 | 裁定 | 文档 | 旧说法 | 负责人 | 截止关口 | 状态 | 文档版本 | 保留 |\n|---|---|---|---|---|---|---|---|---|---|\n"


class RulingCheckTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        self.git("init", "-q")
        self.git("config", "user.email", "test@example.com")
        self.git("config", "user.name", "test")
        self.old = self.commit("一期单副本，个位数机器人。\n其他说明。\n")
        self.new = self.commit("接收进程多副本，几十个机器人。\n业务处理进程仍单副本。\n")

    def tearDown(self):
        self.directory.cleanup()

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.root), *args], check=True,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, text):
        (self.root / "design.md").write_text(text, encoding="utf-8")
        self.git("add", "design.md")
        self.git("commit", "-qm", "doc")
        return self.git("rev-parse", "HEAD")

    def run_check(self, rows, *args):
        record = self.root / "rulings.md"
        record.write_text("# 裁定记录\n\n" + HEADER + "".join(rows), encoding="utf-8")
        result = subprocess.run([sys.executable, str(SCRIPT), str(record), "--root", str(self.root), *args],
                                capture_output=True, text=True)
        return result.returncode, result.stdout + result.stderr

    def row(self, state, version="", keep="", ruling="R-1", phrases="一期单副本；个位数；单副本"):
        return f"| {ruling} | 2026-12-06 | 接收进程多副本 | design.md §2 | {phrases} | 架构师 | 首包验收前 | {state} | {version} | {keep} |\n"

    def test_synced_document_with_explained_keep_passes(self):
        code, output = self.run_check([self.row("已同步", self.new, "2 业务处理进程不在本裁定范围")],
                                      "--require", "R-1", "--candidate", self.new)
        self.assertEqual(code, 0, output)
        self.assertIn("问题 0", output)

    def test_unhandled_old_phrase_is_reported_with_line(self):
        code, output = self.run_check([self.row("已同步", self.new)])
        self.assertEqual(code, 1)
        self.assertIn("第 2 行仍有旧说法「单副本」", output)

    def test_phrases_are_checked_at_recorded_version(self):
        code, output = self.run_check([self.row("已同步", self.old)])
        self.assertEqual(code, 1)
        self.assertIn("第 1 行仍有旧说法「一期单副本」", output)

    def test_keep_line_without_old_phrase_is_reported(self):
        code, output = self.run_check([self.row("已同步", self.new, "1 写错行号；2 业务处理进程")])
        self.assertEqual(code, 1)
        self.assertIn("保留栏写了第 1 行", output)

    def test_synced_without_version_is_reported(self):
        code, output = self.run_check([self.row("已同步")])
        self.assertEqual(code, 1)
        self.assertIn("缺文档或文档版本", output)

    def test_pending_ruling_blocks_only_packages_that_require_it(self):
        rows = [self.row("待同步")]
        code, output = self.run_check(rows)
        self.assertEqual(code, 0, output)
        self.assertIn("待同步：R-1", output)
        code, output = self.run_check(rows, "--require", "R-1")
        self.assertEqual(code, 1)
        self.assertIn("本包依赖的 R-1", output)

    def test_unknown_required_ruling_is_reported(self):
        code, output = self.run_check([self.row("不适用")], "--require", "R-9")
        self.assertEqual(code, 1)
        self.assertIn("R-9 不在裁定记录里", output)

    def test_document_version_must_be_in_candidate_history(self):
        self.git("checkout", "-qb", "side", self.old)
        side = self.commit("其他分支改写。\n")
        code, output = self.run_check([self.row("已同步", self.new, "2 业务处理进程")], "--candidate", side)
        self.assertEqual(code, 1)
        self.assertIn("不在候选", output)

    def test_format_errors_exit_2(self):
        code, output = self.run_check([self.row("进行中")])
        self.assertEqual(code, 2)
        self.assertIn("状态须为", output)
        code, output = self.run_check([self.row("已同步", self.new, "第二行 理由")])
        self.assertEqual(code, 2)

    def test_template_parses_as_valid_record(self):
        template = subprocess.run([sys.executable, str(SCRIPT), "--template"], check=True,
                                  capture_output=True, text=True).stdout
        record = self.root / "template.md"
        record.write_text(template, encoding="utf-8")
        result = subprocess.run([sys.executable, str(SCRIPT), str(record), "--root", str(self.root)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("待同步 1", result.stdout)


if __name__ == "__main__":
    unittest.main()
