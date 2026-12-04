#!/usr/bin/env python3
"""登记 Codex 角色对话的交接。使用 Python 3.9 标准库。"""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import sys
import tempfile
import time


def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def encode(item):
    return json.dumps(item, ensure_ascii=False) + "\n"


@contextmanager
def locked(directory, timeout):
    fd = os.open(directory / ".state.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        deadline = time.monotonic() + timeout
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TimeoutError("交接登记簿正在使用")
                time.sleep(0.01)
        yield
    finally:
        os.close(fd)


def read_text(path, default):
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return default


def replace_text(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as output:
        temporary = Path(output.name)
        try:
            output.write(data)
            output.flush()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def inbox_rows(path):
    return [json.loads(line) for line in read_text(path, "").splitlines()]


def record_stop(directory, event):
    if event.get("hook_event_name") != "Stop":
        return
    session, turn = event.get("session_id"), event.get("turn_id")
    if not all(isinstance(value, str) and value for value in (session, turn)):
        return
    registry = directory / "threads.json"
    if session not in json.loads(read_text(registry, "{}")):
        return

    with locked(directory, 0.35):
        entry = json.loads(read_text(registry, "{}")).get(session)
        if entry is None:
            return
        inbox = directory / "inbox.jsonl"
        event_id = f"{session}:{turn}"
        if any(row["id"] == event_id for row in inbox_rows(inbox)):
            return
        message = event.get("last_assistant_message")
        row = dict(entry, id=event_id, turn_id=turn, completed_at=timestamp(),
                   summary=message[:1000] if isinstance(message, str) else "", status="new")
        fd = os.open(inbox, os.O_CREAT | os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as output:
            output.write(encode(row))


def manage(directory, args):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    registry = directory / "threads.json"
    inbox = directory / "inbox.jsonl"
    with locked(directory, 2):
        if args.action in ("register", "remove"):
            threads = json.loads(read_text(registry, "{}"))
            if args.action == "register":
                item = dict(session_id=args.session, role=args.role, work_package=args.work_package,
                            next_role=args.next_role)
                if args.next_thread:
                    item["next_thread"] = args.next_thread
                if args.session in threads and threads[args.session] != item:
                    raise ValueError("对话已有不同登记，请先移除")
                threads[args.session] = item
            else:
                threads.pop(args.session, None)
            replace_text(registry, encode(threads))
            return

        rows = inbox_rows(inbox)
        if args.action == "claim":
            selected = [row for row in rows if row["status"] == "new"]
            for row in selected:
                row.update(status="claimed", claimed_at=timestamp())
            if selected:
                replace_text(inbox, "".join(map(encode, rows)))
            print(encode(selected), end="")
            return
        if args.action == "claimed":
            print(encode([row for row in rows if row["status"] == "claimed"]), end="")
            return

        row = next((row for row in rows if row["id"] == args.event_id), None)
        if row is None or row["status"] == "new":
            raise ValueError("记录不存在或尚未领取")
        if args.next_thread and row.get("next_thread") not in (None, args.next_thread):
            raise ValueError("实际去向与登记的下一棒对话不同")
        if row["status"] == "done":
            if row["disposition"] != (args.next_thread or args.no_dispatch):
                raise ValueError("已完成记录的去向不同")
            return
        row.update(status="done", done_at=timestamp(), disposition=args.next_thread or args.no_dispatch)
        replace_text(inbox, "".join(map(encode, rows)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", type=Path,
                        default=Path.home() / ".codex/role-handoff")
    modes = parser.add_subparsers(dest="action", required=True)
    modes.add_parser("stop", help="接收 Stop hook 的 JSON")
    register = modes.add_parser("register", help="登记对话、角色、工作包和下一角色")
    for name in ("session", "role", "work_package", "next_role"):
        register.add_argument(name)
    register.add_argument("--next-thread", help="下一棒的实际对话 ID")
    modes.add_parser("remove", help="移除对话登记").add_argument("session")
    modes.add_parser("claim", help="领取尚未处理的轮次")
    modes.add_parser("claimed", help="查看已领取、尚未确认的轮次")
    done = modes.add_parser("done", help="确认派发或记下无需派发的理由")
    done.add_argument("event_id")
    disposition = done.add_mutually_exclusive_group(required=True)
    disposition.add_argument("--next-thread")
    disposition.add_argument("--no-dispatch")
    args = parser.parse_args()
    if args.action == "stop":
        try:
            record_stop(args.state_dir, json.load(sys.stdin))
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            pass
        return 0
    try:
        manage(args.state_dir, args)
        return 0
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"交接登记失败：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
