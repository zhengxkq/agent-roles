import json
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "engineering-lead" / "scripts" / "card_check.py"


def card_text(run):
    return "> 执行人：后端工程师\n\n# demo\n\n```role-run\n" + json.dumps(run, ensure_ascii=False) + "\n```\n"


class CardCheckTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.repo = self.root / "repo"
        self.repo.mkdir()
        self.git("init", "-q")
        self.git("config", "user.email", "test@example.com")
        self.git("config", "user.name", "test")
        (self.repo / "src").mkdir()
        (self.repo / "src/app.py").write_text("VALUE = 1\n")
        (self.repo / "README.md").write_text("说明\n")
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        self.base = self.git("rev-parse", "HEAD")
        self.run_block = {
            "package": "demo", "role": "backend-engineer", "base": self.base, "owns": ["src/**"],
            "verify": ["python3 -c 'import src.app'"], "entry": [], "params": [
                {"name": "VALUE", "reader": "src/app.py", "default": "1", "inject": "无，常量"}],
            "docs": [{"path": "README.md", "version": self.base}],
        }
        self.card = self.root / "card.md"
        self.card.write_text(card_text(self.run_block))

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), *args], check=True,
                              capture_output=True, text=True).stdout.strip()

    def check(self, *args, expected=0):
        result = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def commit(self, path, text):
        (self.repo / path).write_text(text)
        self.git("add", ".")
        self.git("commit", "-qm", f"change {path}")
        return self.git("rev-parse", "HEAD")

    def test_validate_requires_every_field_and_item_detail(self):
        self.check("validate", str(self.card))
        broken = dict(self.run_block)
        broken.pop("entry")
        broken["params"] = [{"name": "VALUE"}]
        self.card.write_text(card_text(broken))
        output = self.check("validate", str(self.card), expected=1)
        self.assertIn("缺少 entry", output)
        self.assertIn("params 第 1 项缺 reader、default、inject", output)
        self.card.write_text("没有代码块\n")
        self.check("validate", str(self.card), expected=2)

    def test_verify_passes_owned_change_and_runs_commands(self):
        head = self.commit("src/app.py", "VALUE = 2\n")
        output = self.check("verify", str(self.card), "--repo", str(self.repo), "--commit", head)
        self.assertIn("候选检查通过", output)

    def test_verify_flags_outside_change_dirty_tree_and_failed_command(self):
        self.commit("README.md", "改了别人的文件\n")
        (self.repo / "src/app.py").write_text("raise SystemExit(3)\n")
        output = self.check("verify", str(self.card), "--repo", str(self.repo), expected=1)
        self.assertIn("改动超出 owns：README.md", output)
        self.assertIn("工作区不干净", output)
        self.git("commit", "-qam", "break")
        output = self.check("verify", str(self.card), "--repo", str(self.repo), expected=1)
        self.assertIn("验证失败", output)

    def test_verify_rejects_candidate_not_based_on_base(self):
        self.run_block["base"] = self.commit("src/app.py", "VALUE = 2\n")
        self.card.write_text(card_text(self.run_block))
        self.git("reset", "-q", "--hard", self.base)
        output = self.check("verify", str(self.card), "--repo", str(self.repo), expected=1)
        self.assertIn("不在基线", output)

    def test_export_writes_independent_copy(self):
        head = self.commit("src/app.py", "VALUE = 2\n")
        target = self.root / "copy"
        self.check("export", "--repo", str(self.repo), "--commit", head, "--to", str(target))
        self.assertEqual((target / "src/app.py").read_text(), "VALUE = 2\n")
        self.assertEqual((target / ".card-export-commit").read_text().strip(), head)
        self.check("export", "--repo", str(self.repo), "--commit", head, "--to", str(target), expected=2)

    def test_usage_counts_each_message_once(self):
        workspace = self.root / "work.tree"
        workspace.mkdir()
        projects = self.root / "projects"
        folder = projects / re.sub(r"[^A-Za-z0-9]", "-", str(workspace.resolve()))
        folder.mkdir(parents=True)
        usage = {"input_tokens": 10, "cache_creation_input_tokens": 5, "cache_read_input_tokens": 100,
                 "output_tokens": 7}
        lines = [{"type": "assistant", "message": {"id": "m1", "usage": usage}},
                 {"type": "assistant", "message": {"id": "m1", "usage": usage}},
                 {"type": "assistant", "message": {"id": "m2", "usage": usage}},
                 {"type": "user", "message": {"content": "hi"}}]
        (folder / "s.jsonl").write_text("\n".join(json.dumps(line) for line in lines) + "\n")
        output = self.check("usage", "--cwd", str(workspace), "--projects", str(projects))
        self.assertIn("模型调用 2 次", output)
        self.assertIn("输入 230（其中缓存读取 200），输出 14", output)


if __name__ == "__main__":
    unittest.main()
