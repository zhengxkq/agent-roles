#!/usr/bin/env python3
"""登记 Codex 角色对话的交接。使用 Python 3.9 标准库。"""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import hashlib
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


SUMMARY_LIMIT = 1000


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def full_path(directory, event_id):
    # Session and turn identifiers are inputs, never filesystem components.
    return directory / "full" / (digest(event_id) + ".md")


def save_message(directory, row, message):
    row.update(summary=message[:SUMMARY_LIMIT], truncated=len(message) > SUMMARY_LIMIT,
               message_chars=len(message))
    if row["truncated"]:
        path = full_path(directory, row["id"])
        path.parent.mkdir(mode=0o700, exist_ok=True)
        replace_text(path, message)
        row.update(full_text_ref=str(path.relative_to(directory)), full_text_sha256=digest(message))


def truncation(row):
    if "truncated" in row:
        return row["truncated"]
    # Old previews at the limit may also be exactly 1000 characters long.
    return None if len(row["summary"]) == SUMMARY_LIMIT else False


def original_message(row, transcript):
    if transcript is None:
        raise ValueError("请用 read-full <记录ID> --transcript <发送方原始jsonl> 取回全文")
    message = None
    with transcript.open("rb") as stream:
        header = json.loads(stream.readline())
        if header.get("type") != "session_meta" or header["payload"].get("id") != row["session_id"]:
            raise ValueError("原会话 ID 与交接记录不符")
        for raw in stream:
            if b"task_complete" not in raw or not raw.endswith(b"\n"):
                continue
            event = json.loads(raw)
            item = event.get("payload", {})
            if (event.get("type") != "event_msg" or item.get("type") != "task_complete"
                    or item.get("turn_id") != row["turn_id"]):
                continue
            text = item.get("last_agent_message")
            if isinstance(text, str) and text[:SUMMARY_LIMIT] == row["summary"]:
                if message is not None and text != message:
                    raise ValueError("同一轮有多份匹配摘要的不同全文，请核实原始记录")
                message = text
    if message is None:
        raise ValueError("原会话中没有与轮次及摘要一致的全文")
    return message


def claimed_row(rows, event_id):
    row = next((r for r in rows if r["id"] == event_id), None)
    if row is None or row["status"] == "new":
        raise ValueError("记录不存在或尚未领取")
    return row


def read_receipt(row):
    return digest(row["id"] + ":" + row["full_text_sha256"])


def read_full(directory, args):
    inbox = directory / "inbox.jsonl"
    with locked(directory, 2):
        row = claimed_row(inbox_rows(inbox), args.event_id)
    if truncation(row) is False:
        message = row["summary"]
    elif args.transcript or not row.get("full_text_ref"):
        # A large old transcript must not hold up another role's Stop hook.
        message = original_message(row, args.transcript)
        if row.get("full_text_sha256") and digest(message) != row["full_text_sha256"]:
            raise ValueError("原会话全文与登记时的摘要校验值不符")
        with locked(directory, 2):
            rows = inbox_rows(inbox)
            row = claimed_row(rows, args.event_id)
            save_message(directory, row, message)
            replace_text(inbox, "".join(map(encode, rows)))
    else:
        path = full_path(directory, row["id"])
        try:
            message = path.read_bytes().decode("utf-8")
        except (OSError, UnicodeError) as exc:
            raise ValueError("全文文件不可读，可加 --transcript 从原会话恢复") from exc
        if digest(message) != row["full_text_sha256"]:
            raise ValueError("全文文件校验失败，可加 --transcript 从原会话恢复")
    result = dict(id=row["id"], full_text=message)
    if row.get("truncated"):
        result["read_receipt"] = read_receipt(row)
    print(encode(result), end="", flush=True)
    if row.get("truncated") and not row.get("full_read_at") and row["status"] != "done":
        with locked(directory, 2):
            rows = inbox_rows(inbox)
            current = claimed_row(rows, args.event_id)
            current["full_read_at"] = timestamp()
            replace_text(inbox, "".join(map(encode, rows)))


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
        row = dict(entry, id=event_id, turn_id=turn, completed_at=timestamp(), status="new")
        try:
            save_message(directory, row, message if isinstance(message, str) else "")
        except OSError:
            # Keep the queue entry even when only its separate archive write fails.
            row["full_text_ref"] = None
            row["full_text_sha256"] = digest(message)
        fd = os.open(inbox, os.O_CREAT | os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as output:
            output.write(encode(row))


def instant(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("时间须含时区，例如 2026-12-05T17:30:00+08:00")
    return parsed


def acknowledged_target(result, target):
    if not isinstance(result, dict) or result.get("isError") is not False:
        return False
    for block in result.get("content", []):
        if block.get("type") != "text":
            continue
        try:
            receipt = json.loads(block["text"])
        except (KeyError, TypeError, ValueError):
            continue
        if isinstance(receipt, dict) and receipt.get("threadId") == target:
            return True
    return False


def audit_send(directory, args):
    end = instant(args.as_of) if args.as_of else datetime.now().astimezone()
    start = instant(args.since) if args.since else end.replace(hour=0, minute=0, second=0, microsecond=0)
    if start > end or not all(v.strip() for v in (args.to, args.task, args.quote)):
        raise ValueError("请核对时间范围、接手对话、事项和指令原句")

    matches = {}
    with args.transcript.open("rb") as stream:
        header = json.loads(stream.readline())
        sender = header.get("payload", {}).get("id")
        if header.get("type") != "session_meta" or not sender:
            raise ValueError("需要发送方原始 Codex 会话记录")
        for line, raw in enumerate(stream, 2):
            # A live transcript may still be appending its last event.
            if not raw.endswith(b"\n") or b"send_message_to_thread" not in raw or b"item_completed" not in raw:
                continue
            event = json.loads(raw)
            payload = event.get("payload", {})
            if (event.get("type") != "event_msg" or payload.get("type") != "item_completed"
                    or payload.get("thread_id") != sender):
                continue
            item = payload.get("item", {})
            if (item.get("type") != "McpToolCall" or item.get("server") != "codex_app"
                    or item.get("tool") != "send_message_to_thread" or item.get("status") != "completed"):
                continue
            args_sent = item.get("arguments", {})
            at = instant(event["timestamp"])
            if (not start <= at <= end or args_sent.get("threadId") != args.to
                    or args.quote not in args_sent.get("prompt", "")):
                continue
            call_id = item.get("id")
            if call_id and acknowledged_target(item.get("result"), args.to):
                matches.setdefault(call_id, dict(call_id=call_id, line=line, sent_at=at.isoformat()))

    # Each row is one check. Several checks can refer to the same actual send.
    row = dict(checked_at=timestamp(), sender=sender, target=args.to, task=args.task,
               since=start.isoformat(), as_of=end.isoformat(), transcript=str(args.transcript.resolve()),
               status="matched" if matches else "unverified", receipts=list(matches.values()))
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with locked(directory, 2):
        fd = os.open(directory / "action-checks.jsonl", os.O_CREAT | os.O_WRONLY | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as output:
            output.write(encode(row))
    print(encode(row), end="")
    return 0 if matches else 1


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
            print(encode([dict(row, truncated=truncation(row)) for row in selected]), end="")
            return
        if args.action == "claimed":
            print(encode([dict(row, truncated=truncation(row)) for row in rows
                          if row["status"] == "claimed"]), end="")
            return

        row = claimed_row(rows, args.event_id)
        if args.next_thread and row.get("next_thread") not in (None, args.next_thread):
            raise ValueError("实际去向与登记的下一棒对话不同")
        if row["status"] == "done":
            if row["disposition"] != (args.next_thread or args.no_dispatch):
                raise ValueError("已完成记录的去向不同")
            return
        if truncation(row) is not False:
            if not row.get("full_read_at") or args.read_receipt != read_receipt(row):
                raise ValueError("请先 read-full 读取本条全文，done 时带 --read-receipt <文末回执>")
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
    full = modes.add_parser("read-full", help="读取本条完整交接及结单所需回执")
    full.add_argument("event_id")
    full.add_argument("--transcript", type=Path, help="从指定原会话按会话、轮次及摘要恢复正文")
    done.add_argument("event_id")
    done.add_argument("--read-receipt", help="本条 read-full 输出末尾的回执")
    disposition = done.add_mutually_exclusive_group(required=True)
    disposition.add_argument("--next-thread")
    disposition.add_argument("--no-dispatch")
    audit = modes.add_parser("audit-send", help="按收件对话、指令原句和成功回执核实汇报声明")
    audit.add_argument("transcript", type=Path, help="发送方的原始会话 jsonl")
    audit.add_argument("--to", required=True, help="接手对话完整 ID")
    audit.add_argument("--task", required=True, help="不含凭据的汇报事项简述，供登记复查")
    audit.add_argument("--quote", required=True, help="消息中交代动作与对象的非敏感原句")
    audit.add_argument("--since", help="核对起点，默认取截止时间所在时区当天零点")
    audit.add_argument("--as-of", help="核对截止时刻，默认当前；复盘用当时汇报时刻")
    args = parser.parse_args()
    if args.action == "stop":
        try:
            record_stop(args.state_dir, json.load(sys.stdin))
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            pass
        return 0
    try:
        if args.action == "audit-send":
            return audit_send(args.state_dir, args)
        if args.action == "read-full":
            read_full(args.state_dir, args)
            return 0
        manage(args.state_dir, args)
        return 0
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"交接登记失败：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
