"""Check branch-impact guardrails across Claude Code and Codex role targets."""
import unittest

import install


CARD = "role-engineering-lead/references/task-card.md"
SECTION = "关联业务分支与影响面"


class BranchImpactGuardTest(unittest.TestCase):
    def setUp(self):
        claude, _ = install.claude_targets()
        self.clients = {
            "claude": {k: v["data"].decode() for k, v in claude.items()},
            "codex": {p.path: p.data.decode() for p in install.load_parts(None, None)
                      if p.key == "file"},
        }

    def test_roles_reference_branch_impact_section(self):
        for client, files in self.clients.items():
            root = ".claude/skills/" if client == "claude" else ".agents/skills/"
            card = files[root + CARD]
            self.assertEqual(card.count("## " + SECTION + "\n"), 1)
            for role in ("engineering-lead", "backend-engineer", "frontend-engineer", "code-reviewer"):
                with self.subTest(client=client, role=role):
                    skill = files[root + "role-" + role + "/SKILL.md"]
                    self.assertIn("「" + SECTION + "」", skill)
            self.assertIn("未进 diff 的全仓引用", files[root + "role-code-reviewer/SKILL.md"])
            self.assertIn("[IMPACT-MAP]", files[root + "role-backend-engineer/SKILL.md"])

    def test_card_covers_four_layer_branch_defenses(self):
        for client, files in self.clients.items():
            with self.subTest(client=client):
                card = next(text for path, text in files.items() if path.endswith("/" + CARD))
                rule = card.split("## " + SECTION + "\n", 1)[1].split("\n## ", 1)[0]
                for term in (
                    "无任务卡",
                    "LSP",
                    "代码图谱",
                    "[IMPACT-MAP]",
                    "异构入口",
                    "逆向与异常",
                    "只读与统计",
                    "存量兼容",
                    "权限与开关",
                    "assertNever",
                    "参数化测试",
                    "未出现在本次差异中的引用文件",
                ):
                    self.assertIn(term, rule)


if __name__ == "__main__":
    unittest.main()
