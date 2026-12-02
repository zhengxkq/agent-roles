#!/usr/bin/env python3
"""校验工作包依赖并输出 Markdown 看板。"""
import argparse
from collections import deque
import json
from pathlib import Path
import sys


STATUS = {"accepted": "✅", "review": "🔶", "in_progress": "🔨", "entry": "📄", "blocked": "⏳"}
WAIT = {"accepted": "已验收", "review": "等评审", "in_progress": "等实施完成", "entry": "等 Entry 核验"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def longest_paths(deps):
    following = {key: [] for key in deps}
    remaining = {key: len(previous) for key, previous in deps.items()}
    for key, previous in deps.items():
        for parent in previous:
            following[parent].append(key)
    ready = deque(key for key, count in remaining.items() if count == 0)
    lengths = {key: 1 for key in ready}
    parents = {}
    while ready:
        key = ready.popleft()
        for child in following[key]:
            if lengths[key] + 1 > lengths.get(child, 0):
                lengths[child] = lengths[key] + 1
                parents[child] = key
            remaining[child] -= 1
            if remaining[child] == 0:
                ready.append(child)
    # A remaining node can be downstream of the cycle, so trace predecessors
    # inside the remaining graph to identify the cycle itself.
    blocked = {key for key, count in remaining.items() if count}
    if blocked:
        key = next(key for key in deps if key in blocked)
        seen = {}
        while key not in seen:
            seen[key] = len(seen)
            key = next(parent for parent in deps[key] if parent in blocked)
        cycle = list(seen)[seen[key]:] + [key]
        raise ValueError("发现循环依赖：" + " 依赖 ".join(cycle))
    target = "CB8" if "CB8" in deps else max(lengths, key=lengths.get)
    chain = [target]
    while chain[-1] in parents:
        chain.append(parents[chain[-1]])
    return chain[::-1]


def validate(data):
    require(isinstance(data, dict), "输入必须是 JSON 对象")
    for field in ("program", "scope"):
        require(nonempty(data.get(field)), f"{field} 必须是非空字符串")
    packages = data.get("packages")
    require(isinstance(packages, dict) and packages, "packages 必须是非空对象")
    for key, item in packages.items():
        require(nonempty(key) and isinstance(item, dict), f"工作包 {key!r} 的定义无效")
        status = item.get("status")
        require(isinstance(status, str) and status in STATUS, f"工作包 {key} 的状态无效：{status!r}")
        owner = item.get("owner")
        require(owner is None or nonempty(owner), f"工作包 {key} 的负责人须为字符串或 null")

    lines = data.get("lines")
    require(isinstance(lines, list) and lines, "lines 必须是非空数组")
    line_ids = set()
    by_package = {}
    for line in lines:
        require(isinstance(line, dict), "每条支线必须是对象")
        line_id, name, members = line.get("id"), line.get("name"), line.get("packages")
        require(nonempty(line_id) and nonempty(name), "支线编号和名称须为非空字符串")
        require(line_id not in line_ids, f"支线编号 {line_id} 重复")
        line_ids.add(line_id)
        require(isinstance(members, list) and members, f"支线 {line_id} 须登记工作包")
        for key in members:
            require(nonempty(key) and key in packages, f"支线 {line_id} 登记了不存在的工作包 {key!r}")
            require(key not in by_package, f"工作包 {key} 被重复登记在支线中")
            by_package[key] = line_id, name
    for key in packages:
        require(key in by_package, f"工作包 {key} 未登记到支线")

    raw_deps = data.get("deps")
    require(isinstance(raw_deps, dict), "deps 必须是对象")
    deps = {key: [] for key in packages}
    for key, previous in raw_deps.items():
        require(key in packages, f"依赖列表包含不存在的工作包 {key}")
        require(isinstance(previous, list), f"工作包 {key} 的依赖须为数组")
        for parent in previous:
            require(nonempty(parent) and parent in packages, f"工作包 {key} 依赖不存在的工作包 {parent!r}")
        require(len(set(previous)) == len(previous), f"工作包 {key} 的依赖列表有重复")
        deps[key] = previous

    return by_package, deps, longest_paths(deps)


def cell(value):
    return value.replace("\\", "\\\\").replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def label(line):
    return f"{line[0]} {line[1]}"


def render(data, by_package, deps, chain):
    packages = data["packages"]
    junctions = sorted(key for key in packages if any(by_package[parent] != by_package[key] for parent in deps[key]))
    diamonds = set(junctions)

    def marked(key):
        diamond = "◆" if key in diamonds else ""
        return f'{cell(key)}{diamond} {STATUS[packages[key]["status"]]}'

    def wait_for(key):
        status = packages[key]["status"]
        missing = [cell(parent) for parent in deps[key] if packages[parent]["status"] != "accepted"]
        if status == "accepted":
            return WAIT[status]
        if missing:
            return "等 " + "、".join(missing)
        return WAIT.get(status, "可开，等流位")

    route = dict.fromkeys(by_package[key] for key in chain)
    out = [
        f'### 工作包流水线看板（{cell(data["program"])} · {cell(data["scope"])}）',
        f'**最长链（{len(chain)} 包）**：{" → ".join(map(marked, chain))}'
        f'（跨支线：{" → ".join(cell(label(line)) for line in route)}）',
        "", "**谁在哪**", "",
        "| 支线 | 当前位置 | 谁 | 等什么才能往下走 |",
        "| --- | --- | --- | --- |",
    ]
    for line in data["lines"]:
        members = line["packages"]
        key = next((key for key in members if packages[key]["status"] != "accepted"), None)
        position = key if key is not None else members[-1]
        wait = wait_for(key) if key is not None else "本支线已验收"
        owner = packages[position].get("owner") or "—"
        out.append(f'| {cell(label((line["id"], line["name"])))} | {marked(position)} | {cell(owner)} | {wait} |')

    out.extend(["", "**交汇点**", "", "| 汇合点 | 等哪两条线 | 现在差什么 |", "| --- | --- | --- |"])
    for key in junctions:
        lines = "、".join(f"{cell(parent)}（{cell(label(by_package[parent]))}）" for parent in deps[key])
        out.append(f"| {marked(key)} | {lines} | {wait_for(key)} |")
    return "\n".join(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--check", action="store_true", help="只校验，不输出看板")
    args = parser.parse_args()
    try:
        data = json.loads(args.input.read_text(encoding="utf-8"))
        validated = validate(data)
        if not args.check:
            print(render(data, *validated))
    except (OSError, ValueError) as exc:
        print(f"看板输入无效：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
