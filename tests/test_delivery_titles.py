import json
import unittest

import install


class DeliveryTitlesTest(unittest.TestCase):
    def test_global_scope_and_task_cards(self):
        codex = {p.path: p.data.decode() for p in install.load_parts(None, None)
                 if p.key in ("file", "intro")}
        claude, block = install.claude_targets()
        rule = next(line for line in codex[install.RULES].splitlines()
                    if line.startswith("所有项目、所有专业角色"))
        self.assertIn(rule, block.decode())
        for phrase in ("面向用户的回答和进度表", "操作手册", "测试验收报告", "MR 描述",
                       "不写昵称、代号", "内部角色路由", "必要的原文引用"):
            self.assertIn(phrase, rule)
        names = [json.loads(p.read_bytes())["display_name"]
                 for p in install.REPO.glob("*/role.json")]
        for files in (codex, {k: v["data"].decode() for k, v in claude.items()}):
            card = next(v for k, v in files.items() if k.endswith("/references/task-card.md"))
            self.assertIn("> 执行人：后端工程师\n", card)
            self.assertIn('"role": "backend-engineer"', card)
            self.assertIn('"signoff": ["database-engineer"]', card)
            for path, text in files.items():
                if "/references/" in path:
                    for name in names:
                        self.assertNotIn(name, text, path)
                if path.endswith("/SKILL.md"):
                    self.assertTrue(any("display_name: " + n in text for n in names), path)
