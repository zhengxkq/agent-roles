"""Check the instructions delivered to each role, including no-card work."""
import unittest

import install


CARD = "role-engineering-lead/references/task-card.md"
SECTION = "配置依赖与部署变更"


class DeploymentHandoffTest(unittest.TestCase):
    def setUp(self):
        claude, _ = install.claude_targets()
        self.clients = {
            "claude": {k: v["data"].decode() for k, v in claude.items()},
            "codex": {p.path: p.data.decode() for p in install.load_parts(None, None)
                      if p.key == "file"},
        }

    def test_roles_reference_the_same_section(self):
        for client, files in self.clients.items():
            root = ".claude/skills/" if client == "claude" else ".agents/skills/"
            card = files[root + CARD]
            self.assertEqual(card.count("## " + SECTION + "\n"), 1)
            for role in ("engineering-lead", "backend-engineer", "frontend-engineer",
                         "code-reviewer", "qa-engineer", "release-engineer"):
                with self.subTest(client=client, role=role):
                    skill = files[root + "role-" + role + "/SKILL.md"]
                    self.assertIn(CARD + "`「" + SECTION + "」", skill)
                    if role == "engineering-lead":
                        self.assertIn("无卡", skill.split("## ", 1)[0])
                    if role in ("engineering-lead", "frontend-engineer", "backend-engineer"):
                        self.assertIn("交付必报部署变更", skill)
                        self.assertNotIn("交付报告只写卡要求", skill)

    def test_no_card_and_unverified_environment_are_covered(self):
        for client, files in self.clients.items():
            with self.subTest(client=client):
                card = next(text for path, text in files.items() if path.endswith("/" + CARD))
                rule = card.split("## " + SECTION + "\n", 1)[1].split("\n## ", 1)[0]
                for term in ("没有任务卡", "构建时", "运行时", "本机模拟", "清单声明",
                             "实际注入", "真实业务验证", "不得报无变更", "不输出密钥"):
                    self.assertIn(term, rule)
                for status in ("有部署变更", "无额外部署变更", "待核实"):
                    self.assertIn("- **" + status + "**", rule)
