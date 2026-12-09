import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "install.py"
SKILL = ".claude/skills/role-product-manager/SKILL.md"
REFERENCE = ".claude/skills/role-product-manager/references/checklist.md"


class ClaudeInstallTest(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        root = Path(workspace.name)
        self.home = root / "home"
        self.repo = root / "repo"
        (self.home / ".claude").mkdir(parents=True)
        self.user_rules = "# 个人偏好\n\n- 用中文\n"
        (self.home / ".claude/CLAUDE.md").write_text(self.user_rules)
        role = self.repo / "product-manager"
        (role / "references").mkdir(parents=True)
        shutil.copy(SCRIPT, self.repo / "install.py")
        (self.repo / "CLAUDE.fragment.md").write_text("## 专业角色\n\n先加载技能。\n")
        self.meta = {"id": "product-manager", "chinese_name": "产品经理", "aliases": ["产品", "XiaoMan"],
                     "version": "3.0.0", "references": ["checklist.md"], "display_name": "小满"}
        (role / "role.json").write_text(json.dumps(self.meta, ensure_ascii=False))
        (role / "SKILL.md").write_text(
            '---\nname: role-product-manager\ndescription: PM\nmetadata:\n  version: "3.0.0"\n---\n正文\n')
        (role / "agent.toml").write_text("# role-version: 3.0.0\n")
        (role / "references/checklist.md").write_text("# 清单\n")

    def install(self, *args, expected=0):
        result = subprocess.run(
            [sys.executable, str(self.repo / "install.py"), "--target", "claude", "--home", str(self.home), *args],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def test_installs_skills_and_managed_block_without_touching_codex(self):
        self.install("--check", expected=1)
        self.assertFalse((self.home / SKILL).exists())
        self.install()
        self.assertEqual((self.home / SKILL).read_bytes(), (self.repo / "product-manager/SKILL.md").read_bytes())
        self.assertTrue((self.home / REFERENCE).is_file())
        rules = (self.home / ".claude/CLAUDE.md").read_text()
        self.assertTrue(rules.startswith(self.user_rules))
        self.assertIn("- **小满**（产品经理、产品）：`role-product-manager`", rules)
        self.assertNotIn("XiaoMan", rules)
        self.assertFalse((self.home / ".agents").exists())
        self.assertFalse((self.home / ".codex").exists())
        self.install("--check")
        self.install()
        self.assertEqual((self.home / ".claude/CLAUDE.md").read_text(), rules)

    def test_keeps_user_edits_outside_block_and_stops_on_managed_drift(self):
        self.install()
        rules = self.home / ".claude/CLAUDE.md"
        rules.write_text(rules.read_text() + "\n- 新加的个人偏好\n")
        self.install("--check")
        skill = self.home / SKILL
        skill.write_text(skill.read_text() + "手改\n")
        output = self.install(expected=2)
        self.assertIn(SKILL, output)
        self.install("--force")
        self.assertNotIn("手改", skill.read_text())
        self.assertIn("新加的个人偏好", rules.read_text())
        backups = list((self.home / ".claude/agent-roles-backups").glob(f"claude-*/{SKILL}"))
        self.assertTrue(any("手改" in path.read_text() for path in backups))

    def test_removes_reference_dropped_from_role(self):
        self.install()
        self.meta["references"] = []
        (self.repo / "product-manager/role.json").write_text(json.dumps(self.meta, ensure_ascii=False))
        (self.repo / "product-manager/references/checklist.md").unlink()
        self.assertIn("移除", self.install("--check", expected=1))
        self.install()
        self.assertFalse((self.home / REFERENCE).exists())
        self.assertFalse((self.home / REFERENCE).parent.exists())
        self.install("--check")

    def test_refuses_untracked_existing_target(self):
        (self.home / SKILL).parent.mkdir(parents=True)
        (self.home / SKILL).write_text("别人的技能\n")
        self.install(expected=2)
        self.assertEqual((self.home / SKILL).read_text(), "别人的技能\n")

    def test_rejects_role_scoped_options(self):
        self.install("--role", "product-manager", expected=2)


if __name__ == "__main__":
    unittest.main()
