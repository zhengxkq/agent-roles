from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "role-handoff" / "handoff.py"


class InstallerTest(unittest.TestCase):
    def test_handoff_install_appends_only_one_hook_and_keeps_old_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            codex = home / ".codex"
            codex.mkdir()
            hooks = codex / "hooks.json"
            old = (b'{\n  "hooks": {\n    "Stop": [\n      {"hooks":[{"type":"command",'
                   b'"command":"it2 handle-agent-hook"}]}\n    ]\n  }\n}\n')
            hooks.write_bytes(old)
            command = [sys.executable, str(SCRIPT.parents[1] / "install.py"),
                       "--home", directory, "--handoff"]
            subprocess.run(command, check=True, capture_output=True)
            installed = hooks.read_bytes()
            stop = json.loads(installed)["hooks"]["Stop"]
            self.assertEqual(stop[:1], json.loads(old)["hooks"]["Stop"])
            self.assertEqual(len(stop), 2)
            added = (",\n      " + json.dumps(stop[-1], ensure_ascii=False)).encode()
            self.assertEqual(installed.replace(added, b"", 1), old)
            subprocess.run(command + ["--check"], check=True, capture_output=True)
            self.assertEqual(hooks.read_bytes(), installed)


class HandoffTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.state = Path(directory.name) / "state"

    def run_cli(self, *args, payload=None, code=0):
        p = subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "--state-dir", str(self.state), *args],
            input=json.dumps(payload) if payload is not None else None,
            capture_output=True, text=True,
        )
        self.assertEqual(p.returncode, code, p.stderr)
        return p.stdout if code == 0 else p.stderr

    def stop(self, index=1, session="sample", message="完成"):
        return self.run_cli("stop", payload={
            "hook_event_name": "Stop", "session_id": session, "turn_id": f"turn-{index}",
            "last_assistant_message": message,
        })

    def register(self):
        self.run_cli("register", "sample", "backend-engineer", "WP-01", "qa-engineer")

    def test_parallel_routes_keep_the_assigned_recipient(self):
        for source, target in (("a", "qa-one"), ("b", "qa-two")):
            self.run_cli("register", source, "backend-engineer", source, "qa-engineer",
                         "--next-thread", target)
            self.stop(session=source)
        rows = json.loads(self.run_cli("claim"))
        self.assertEqual([row["next_thread"] for row in rows], ["qa-one", "qa-two"])
        wrong = subprocess.run([sys.executable, str(SCRIPT), "--state-dir", str(self.state),
                                "done", rows[0]["id"], "--next-thread", "qa-two"],
                               capture_output=True)
        self.assertEqual(wrong.returncode, 2)
        for row in rows:
            self.run_cli("done", row["id"], "--next-thread", row["next_thread"])

    def test_unregistered_does_not_write(self):
        self.assertEqual(self.stop(), "")
        self.assertFalse(self.state.exists())
        self.register()
        self.assertEqual(self.stop(session="someone-else"), "")
        self.assertFalse((self.state / "inbox.jsonl").exists())

    def write_send(self, call, target, prompt, *, receipt_target=None, failed=False,
                   at="2026-12-05T09:20:00Z"):
        path = self.state.parent / "sender.jsonl"
        with path.open("a") as f:
            if f.tell() == 0:
                print(json.dumps({"type": "session_meta", "payload": {"id": "chief"}}), file=f)
            item = dict(id=call, type="McpToolCall", server="codex_app", tool="send_message_to_thread",
                        arguments=dict(threadId=target, prompt=prompt), status="completed",
                        result=dict(isError=failed, content=[
                            dict(type="text", text=json.dumps(dict(threadId=receipt_target or target)))]))
            event = dict(type="item_completed", thread_id="chief", item=item)
            print(json.dumps(dict(type="event_msg", timestamp=at, payload=event)), file=f)

    def audit(self, expected_code=0, as_of="2026-12-05T17:30:00+08:00"):
        p = subprocess.run([sys.executable, str(SCRIPT), "--state-dir", str(self.state),
                            "audit-send", str(self.state.parent / "sender.jsonl"), "--to", "ops",
                            "--task", "派造账号", "--quote", "请造一个账号", "--as-of", as_of],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, expected_code, p.stderr)
        return json.loads(p.stdout)

    def test_verify_actual_send_to_each_recipient(self):
        self.write_send("qa", "qa", "请造一个账号")
        self.write_send("notice", "ops", "复测对话已建")
        self.write_send("bad", "ops", "请造一个账号", failed=True)
        self.write_send("wrong", "ops", "请造一个账号", receipt_target="qa")
        self.write_send("yesterday", "ops", "请造一个账号", at="2026-12-04T09:00:00Z")
        self.write_send("later", "ops", "请造一个账号", at="2026-12-05T09:34:00Z")
        self.assertEqual(self.audit(1)["receipts"], [])
        later = self.audit(as_of="2026-12-05T17:35:00+08:00")
        self.assertEqual([r["call_id"] for r in later["receipts"]], ["later"])
        checks = (self.state / "action-checks.jsonl").read_text()
        self.assertEqual([json.loads(l)["status"] for l in checks.splitlines()], ["unverified", "matched"])
        self.assertNotIn("请造一个账号", checks)
        self.assertFalse((self.state / "inbox.jsonl").exists())

    def test_duplicate_call_is_one_send_and_partial_tail_is_ignored(self):
        for _ in range(2):
            self.write_send("one", "ops", "请造一个账号")
        with (self.state.parent / "sender.jsonl").open("a") as f:
            f.write('{"type":"item_completed","tool":"send_message_to_thread"')
        matches = self.audit()["receipts"]
        self.assertEqual([(r["call_id"], r["line"]) for r in matches], [("one", 2)])

    def test_registered_records_one_truncated_message(self):
        self.register()
        self.assertEqual(self.stop(message="完" * 1100), "")
        inbox = self.state / "inbox.jsonl"
        self.assertEqual(len(inbox.read_text().splitlines()), 1)
        row = json.loads(inbox.read_text())
        self.assertEqual(row["status"], "new")
        self.assertEqual(row["summary"], "完" * 1000)
        self.assertEqual((row["session_id"], row["role"], row["work_package"]),
                         ("sample", "backend-engineer", "WP-01"))

    def test_full_text_receipt_is_bound_to_one_event(self):
        self.register()
        text = "文" * 1000 + "\r\n要交给下一棒的完整内容🤖"
        self.stop(message=text)
        self.stop(index=2, message=text)
        self.stop(index=3, message="文" * 1000)
        rows = json.loads(self.run_cli("claim"))
        self.assertEqual([r["truncated"] for r in rows], [True, True, False])
        first, second, short = [r["id"] for r in rows]
        path = self.state / rows[0]["full_text_ref"]
        self.assertEqual(path.read_bytes(), text.encode())
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertIn("read-full", self.run_cli("done", first, "--no-dispatch", "已核", code=2))
        first_read = json.loads(self.run_cli("read-full", first))
        self.assertEqual(first_read["full_text"], text)
        self.run_cli("done", first, "--read-receipt", first_read["read_receipt"], "--next-thread", "qa")
        self.run_cli("read-full", second)
        self.run_cli("done", second, "--read-receipt", first_read["read_receipt"], "--no-dispatch", "已核", code=2)
        self.run_cli("done", short, "--no-dispatch", "已核")

    def test_damaged_full_text_does_not_unlock_done(self):
        self.register()
        self.stop(message="完" * 1001)
        row, = json.loads(self.run_cli("claim"))
        (self.state / row["full_text_ref"]).write_text("损坏")
        self.assertIn("校验失败", self.run_cli("read-full", row["id"], code=2))
        self.run_cli("done", row["id"], "--next-thread", "qa", code=2)
        self.assertNotIn("full_read_at", json.loads(self.run_cli("claimed"))[0])

    def test_old_preview_recovered_only_from_matching_session_turn_and_summary(self):
        self.register()
        text = "同" * 1000 + "第二项完整要点"
        legacy = dict(id="sample:t", session_id="sample", turn_id="t", summary=text[:1000], status="new")
        (self.state / "inbox.jsonl").write_text(json.dumps(legacy) + "\n")
        row, = json.loads(self.run_cli("claim"))
        self.assertIsNone(row["truncated"])
        self.run_cli("done", row["id"], "--no-dispatch", "收", code=2)
        self.run_cli("read-full", row["id"], code=2)
        source = self.state.parent / "rollout.jsonl"
        def transcript(session, turn, body):
            records = [dict(type="session_meta", payload=dict(id=session)),
                       dict(type="event_msg", payload=dict(type="task_complete", turn_id=turn,
                                                           last_agent_message=body))]
            source.write_text("".join(json.dumps(r) + "\n" for r in records))
        args = ("read-full", row["id"], "--transcript", str(source))
        for session, turn, body in [("other", "t", text), ("sample", "other", text), ("sample", "t", "错")]:
            transcript(session, turn, body)
            self.run_cli(*args, code=2)
        transcript("sample", "t", text)
        result = json.loads(self.run_cli(*args))
        self.assertEqual(result["full_text"], text)
        self.run_cli("done", row["id"], "--read-receipt", result["read_receipt"], "--no-dispatch", "已核")

    def test_duplicate_stop_is_never_claimed_twice(self):
        self.register()
        self.stop()
        self.stop()
        claimed = json.loads(self.run_cli("claim"))
        self.assertEqual(len(claimed), 1)
        self.assertEqual(claimed[0]["next_role"], "qa-engineer")
        self.assertEqual(claimed[0]["status"], "claimed")
        self.assertEqual(json.loads(self.run_cli("claim")), [])
        self.run_cli("done", claimed[0]["id"], "--next-thread", "next")
        self.stop()
        self.assertEqual(json.loads(self.run_cli("claim")), [])
        records = (self.state / "inbox.jsonl").read_text().splitlines()
        self.assertEqual(len(records), 1)
        self.assertEqual(json.loads(records[0])["status"], "done")

    def test_concurrent_hooks_keep_all_rows_valid_and_unique(self):
        self.register()
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(self.stop, list(range(24)) + list(range(24))))
        self.assertEqual(set(results), {""})
        rows = [json.loads(row) for row in (self.state / "inbox.jsonl").read_text().splitlines()]
        self.assertEqual(len(rows), 24)
        self.assertEqual(len({row["id"] for row in rows}), 24)
