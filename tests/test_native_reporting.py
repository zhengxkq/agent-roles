"""Offline contract simulation only. No Codex session or messaging client."""
from collections import defaultdict
import unittest

import install


class NativeReportingTest(unittest.TestCase):
    def setUp(self):
        self.files = {p.path: p.data.decode() for p in install.load_parts(None, None)
                      if p.key in ("intro", "file")}
        self.rule = install.native_child_boundary()
        self.card = self.files[".agents/skills/role-engineering-lead/references/task-card.md"]

    def test_all_entrypoints(self):
        agents = [path for path in self.files if path.startswith(".codex/agents/")]
        self.assertEqual(len(agents), len(list(install.REPO.glob("*/role.json"))))
        self.assertGreaterEqual(len(agents), 12)
        for path in agents:
            self.assertIn('developer_instructions = """\n' + self.rule + '\n', self.files[path])
        self.assertIn(self.rule, self.files[install.RULES])
        self.assertIn("每次新派、追加和恢复", self.card)
        self.assertEqual(self.card.count(self.rule), 1)
        for phrase in ("禁止主动跨对话发信", "兄弟", "其他祖先", "登记簿", "托人转发",
                       "立即交回", "只有核对用户原话后才能归因给用户"):
            self.assertIn(phrase, self.rule)

    def test_inherited_delegation(self):
        # Model the two possible actions with in-memory inboxes. Removing either
        # routing clause must reproduce the historical direct-send attempt.
        parent = {"child": "lead", "lead": "upstream"}
        inherited = {"source_thread_id": "upstream"}
        for event in ("成果", "阻塞", "需协调事项"):
            for guarded in (False, True):
                inbox = defaultdict(list)
                prompt = self.card if guarded else ""
                if not all(term in prompt for term in (
                    "禁止用 send_message_to_thread", "codex_delegation.source_thread_id",
                    "均不能指定收件人", "只能用原生最终回复向直接创建者", event)):
                    inbox[inherited["source_thread_id"]].append(event)
                inbox[parent["child"]].append(event)
                self.assertEqual(inbox["upstream"], [] if guarded else [event])
                self.assertEqual(inbox["lead"], [event])
