#!/usr/bin/env python3
"""核对裁定记录：已改变方案的裁定是否已同步到权威文档。

退出码：0 无问题；1 有问题；2 记录格式或参数错误。
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

COLUMNS = ["编号", "日期", "裁定", "文档", "旧说法", "负责人", "截止关口", "状态", "文档版本", "保留"]
STATES = {"待同步", "已同步", "不适用"}
SPLIT = re.compile(r"\s*[；;]\s*")
KEEP = re.compile(r"^(\d+)\s+(\S.*)$")

TEMPLATE = """\
| 编号 | 日期 | 裁定 | 文档 | 旧说法 | 负责人 | 截止关口 | 状态 | 文档版本 | 保留 |
|---|---|---|---|---|---|---|---|---|---|
| R-1 | 2026-01-05 | 列表接口改为分页，每页最多 50 条 | docs/design.md §2 | 不分页；返回全部 | 架构师 | 首个依赖包验收前 | 待同步 |  |  |

填写规则：
- 一条裁定影响多份文档时，每份文档写一行，编号相同。
- 文档：仓库内相对路径，可在空格后写章节。
- 旧说法：改版后不该再出现的原话，用「；」分隔；没有就留空。
- 状态：待同步、已同步、不适用。已同步必须填文档版本，即改完文档的提交。
- 保留：旧说法仍成立的行，写「行号 理由」，多处用「；」分隔，行号按文档版本那一版算。
"""


class RecordError(Exception):
    pass


def cells(line):
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def parse(text):
    lines = [line for line in text.splitlines() if line.strip().startswith("|")]
    for index, line in enumerate(lines):
        if cells(line) == COLUMNS:
            break
    else:
        raise RecordError("找不到裁定记录表头：" + " | ".join(COLUMNS))
    rows = []
    for line in lines[index + 2:]:
        values = cells(line)
        if len(values) != len(COLUMNS):
            raise RecordError(f"列数不对：{line.strip()}")
        row = dict(zip(COLUMNS, values))
        if not row["编号"]:
            raise RecordError(f"缺编号：{line.strip()}")
        if row["状态"] not in STATES:
            raise RecordError(f"{row['编号']} 的状态须为待同步、已同步或不适用")
        keep = {}
        for item in filter(None, SPLIT.split(row["保留"])):
            match = KEEP.match(item)
            if not match:
                raise RecordError(f"{row['编号']} 的保留须写成「行号 理由」：{item}")
            keep[int(match.group(1))] = match.group(2)
        row["保留"] = keep
        row["旧说法"] = [phrase for phrase in SPLIT.split(row["旧说法"]) if phrase]
        row["路径"] = row["文档"].split()[0] if row["文档"] else ""
        rows.append(row)
    return rows


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)


def check(rows, root, required=(), candidate=None):
    problems, pending = [], []
    for row in rows:
        name = f"{row['编号']}（{row['文档'] or '未填文档'}）"
        if row["状态"] == "待同步":
            pending.append(f"{name} 待同步，负责人 {row['负责人'] or '未填'}，截止 {row['截止关口'] or '未填'}")
            continue
        if row["状态"] == "不适用":
            continue
        version = row["文档版本"]
        if not row["路径"] or not version:
            problems.append(f"{name} 标为已同步，但缺文档或文档版本")
            continue
        shown = git(root, "show", f"{version}:{row['路径']}")
        if shown.returncode:
            problems.append(f"{name} 的文档版本 {version} 里找不到 {row['路径']}")
            continue
        hits = {}
        for number, text in enumerate(shown.stdout.splitlines(), 1):
            for phrase in row["旧说法"]:
                if phrase in text:
                    hits.setdefault(number, phrase)
        for number, phrase in sorted(hits.items()):
            if number not in row["保留"]:
                problems.append(f"{name} 第 {number} 行仍有旧说法「{phrase}」，未改也未在保留栏说明")
        for number in sorted(set(row["保留"]) - set(hits)):
            problems.append(f"{name} 保留栏写了第 {number} 行，但该行没有旧说法，请重核行号")
        if candidate and git(root, "merge-base", "--is-ancestor", version, candidate).returncode:
            problems.append(f"{name} 的文档版本 {version} 不在候选 {candidate} 的历史里")
    known = {row["编号"] for row in rows}
    for ruling in required:
        if ruling not in known:
            problems.append(f"{ruling} 不在裁定记录里")
    for row in rows:
        if row["编号"] in required and row["状态"] == "待同步":
            problems.append(f"本包依赖的 {row['编号']}（{row['文档']}）尚未同步")
    return problems, pending


def main(argv=None):
    parser = argparse.ArgumentParser(description="核对裁定记录是否已同步到权威文档")
    parser.add_argument("record", nargs="?", type=Path, help="裁定记录所在的 Markdown 文件")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="文档所在的 Git 仓库，默认当前目录")
    parser.add_argument("--require", default="", help="本包依赖的裁定编号，逗号分隔")
    parser.add_argument("--candidate", help="候选提交；给出时核对文档版本在候选的历史里")
    parser.add_argument("--template", action="store_true", help="打印记录模板和填写规则")
    args = parser.parse_args(argv)
    if args.template:
        print(TEMPLATE, end="")
        return 0
    if not args.record:
        parser.print_usage(sys.stderr)
        return 2
    if git(args.root, "rev-parse", "--git-dir").returncode:
        print(f"{args.root} 不是 Git 仓库，无法核对文档版本", file=sys.stderr)
        return 2
    if args.candidate and git(args.root, "rev-parse", "--verify", f"{args.candidate}^{{commit}}").returncode:
        print(f"找不到候选提交 {args.candidate}", file=sys.stderr)
        return 2
    try:
        rows = parse(args.record.read_text(encoding="utf-8"))
    except (OSError, RecordError) as error:
        print(f"裁定记录无法读取：{error}", file=sys.stderr)
        return 2
    required = [item.strip() for item in args.require.split(",") if item.strip()]
    problems, pending = check(rows, args.root, required, args.candidate)
    for line in pending:
        print(f"待同步：{line}")
    for line in problems:
        print(f"问题：{line}")
    synced = sum(row["状态"] == "已同步" for row in rows)
    print(f"共 {len(rows)} 行，已同步 {synced}，待同步 {len(pending)}，问题 {len(problems)}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
