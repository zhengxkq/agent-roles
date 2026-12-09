#!/usr/bin/env python3
"""任务卡检查：validate 查卡，verify 查候选，export 导出独立副本，usage 统计 token。

退出码：0 通过；1 有问题；2 用法或格式错误。
"""
import argparse
import fnmatch
import io
import json
import os
import re
import subprocess
import sys
import tarfile
from pathlib import Path

BLOCK = re.compile(r"^```role-run[ \t]*\n(.*?)^```[ \t]*$", re.S | re.M)
REQUIRED = ("package", "role", "base", "owns", "verify", "entry", "params", "docs")
ITEM_KEYS = {"entry": ("caller", "how"), "params": ("name", "reader", "default", "inject"), "docs": ("path", "version")}


class CardError(Exception):
    pass


def load(card):
    blocks = BLOCK.findall(Path(card).read_text())
    if len(blocks) != 1:
        raise CardError(f"{card} 须正好有一个 role-run 代码块，实际 {len(blocks)} 个")
    try:
        data = json.loads(blocks[0])
    except json.JSONDecodeError as exc:
        raise CardError(f"role-run 不是合法 JSON：{exc}") from None
    if not isinstance(data, dict):
        raise CardError("role-run 须是 JSON 对象")
    return data


def card_problems(data):
    problems = []
    for key in REQUIRED:
        if key not in data:
            problems.append(f"缺少 {key}；不涉及时写 []")
    for key in ("package", "role", "base"):
        if key in data and (not isinstance(data[key], str) or not data[key].strip()):
            problems.append(f"{key} 须是非空字符串")
    for key in ("owns", "verify"):
        value = data.get(key)
        if key in data and (not isinstance(value, list) or not value
                            or not all(isinstance(item, str) and item.strip() for item in value)):
            problems.append(f"{key} 须是非空的字符串列表")
    for key, fields in ITEM_KEYS.items():
        value = data.get(key)
        if key not in data:
            continue
        if not isinstance(value, list):
            problems.append(f"{key} 须是列表")
            continue
        for index, item in enumerate(value, 1):
            missing = [field for field in fields if not isinstance(item, dict) or not str(item.get(field, "")).strip()]
            if missing:
                problems.append(f"{key} 第 {index} 项缺 {'、'.join(missing)}")
    return problems


def git(repo, *args):
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    if result.returncode:
        raise CardError(f"git {' '.join(args)} 失败：{result.stderr.strip()}")
    return result.stdout


def owned(path, patterns):
    return any(fnmatch.fnmatchcase(path, pattern) for pattern in patterns)


def validate(args):
    problems = card_problems(load(args.card))
    for problem in problems:
        print(f"问题：{problem}")
    if not problems:
        print("任务卡检查通过")
    return int(bool(problems))


def verify(args):
    data = load(args.card)
    problems = card_problems(data)
    if problems:
        for problem in problems:
            print(f"问题：{problem}")
        return 1
    repo = Path(args.repo).resolve()
    head = git(repo, "rev-parse", "HEAD").strip()
    print(f"候选：{head}")
    status = git(repo, "status", "--porcelain")
    if status.strip():
        problems.append("工作区不干净：\n" + status.rstrip())
    if args.commit and git(repo, "rev-parse", args.commit).strip() != head:
        problems.append(f"HEAD 不是指定候选 {args.commit}")
    base = git(repo, "rev-parse", data["base"]).strip()
    ancestor = subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", base, head])
    if ancestor.returncode:
        problems.append(f"候选不在基线 {data['base']} 之后")
    card = Path(args.card).resolve()
    card_path = str(card.relative_to(repo)) if card.is_relative_to(repo) else None
    changed = [line for line in git(repo, "diff", "--name-only", base, head).splitlines() if line]
    outside = [path for path in changed if path != card_path and not owned(path, data["owns"])]
    if outside:
        problems.append("改动超出 owns：" + "、".join(outside))
    print(f"改动文件 {len(changed)} 个")
    for command in data["verify"]:
        result = subprocess.run(command, shell=True, cwd=repo, capture_output=True, text=True,
                                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        print(f"[{'通过' if result.returncode == 0 else '失败'}] {command}（退出码 {result.returncode}）")
        if result.returncode:
            tail = (result.stdout + result.stderr).strip().splitlines()[-20:]
            problems.append(f"验证失败：{command}\n" + "\n".join(tail))
    for problem in problems:
        print(f"问题：{problem}")
    if not problems:
        print("候选检查通过")
    return int(bool(problems))


def export(args):
    target = Path(args.to)
    if target.exists() and any(target.iterdir()):
        raise CardError(f"导出目录须为空：{target}")
    commit = git(args.repo, "rev-parse", args.commit).strip()
    archive = subprocess.run(["git", "-C", str(args.repo), "archive", "--format=tar", commit], capture_output=True)
    if archive.returncode:
        raise CardError(f"git archive 失败：{archive.stderr.decode(errors='replace').strip()}")
    target.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as stream:
        stream.extractall(target)
    (target / ".card-export-commit").write_text(commit + "\n")
    print(f"已导出 {commit} 到 {target.resolve()}")
    return 0


def project_dirs(cwd, root):
    name = re.sub(r"[^A-Za-z0-9]", "-", str(Path(cwd).expanduser().resolve()))
    root = Path(root).expanduser()
    if len(name) <= 200:
        return [root / name]
    return sorted(root.glob(name[:200] + "-*"))


def usage(args):
    folders = project_dirs(args.cwd, args.projects)
    files = sorted(path for folder in folders for path in folder.glob("*.jsonl"))
    folder = folders[0] if folders else args.cwd
    if not files:
        raise CardError(f"没有找到会话记录：{folder}")
    seen = {}
    for path in files:
        for line in path.read_text(errors="replace").splitlines():
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            message = record.get("message") if isinstance(record, dict) else None
            if not isinstance(message, dict) or not isinstance(message.get("usage"), dict):
                continue
            key = message.get("id") or record.get("uuid") or f"{path}:{len(seen)}"
            seen[key] = message["usage"]
    total = {name: sum(int(item.get(name) or 0) for item in seen.values()) for name in (
        "input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")}
    prompt = total["input_tokens"] + total["cache_creation_input_tokens"] + total["cache_read_input_tokens"]
    print(f"会话 {len(files)} 个，模型调用 {len(seen)} 次")
    print(f"输入 {prompt}（其中缓存读取 {total['cache_read_input_tokens']}），输出 {total['output_tokens']}")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("validate", help="检查 role-run 块是否齐全")
    check.add_argument("card")
    check.set_defaults(run=validate)
    candidate = commands.add_parser("verify", help="检查候选并运行 verify 命令")
    candidate.add_argument("card")
    candidate.add_argument("--repo", default=".")
    candidate.add_argument("--commit", help="核对 HEAD 是这个候选")
    candidate.set_defaults(run=verify)
    copy = commands.add_parser("export", help="导出候选的独立副本")
    copy.add_argument("--repo", default=".")
    copy.add_argument("--commit", required=True)
    copy.add_argument("--to", required=True)
    copy.set_defaults(run=export)
    count = commands.add_parser("usage", help="统计某工作区的 Claude 会话 token")
    count.add_argument("--cwd", required=True)
    count.add_argument("--projects", default="~/.claude/projects")
    count.set_defaults(run=usage)
    args = parser.parse_args()
    try:
        return args.run(args)
    except (CardError, OSError) as exc:
        print(f"检查停止：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
