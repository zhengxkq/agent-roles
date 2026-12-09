#!/usr/bin/env python3
"""核对设计文档改版：新版的「去向」表是否交代了旧版每个编号章节。

去向表放在新版一个标题含「去向」或「对账」的节里。旧版节号列：表头含「旧」的列，
没有就取第一个写了 § 节号的列；新版落点列：表头含「新版」「落点」或「新口径」的列。
状态写「已继承」「被替代」（或「替代」）、「删除」；「部分继承」「丢失」算未交代完。
已继承的行要在落点列写出新版节号，且该节在新版存在。列出父节即覆盖全部子节，子节全部交代的父节也算交代，
「§9.1–§9.5」按区间展开。新版正文里不带节号的「继承 v…」也算问题。

退出码：0 无问题；1 有问题；2 参数或文件错误。
"""
import argparse
import re
import sys
from pathlib import Path

HEADING = re.compile(r"^(#{1,6})[ \t]+(?:§[ \t]*)?(\d+(?:\.\d+)*)(?=[ \t.、：:）)]|$)", re.M)
ANY_HEADING = re.compile(r"^(#{1,6})[ \t]+(.*)$")
REF = re.compile(r"§[ \t]*(\d+(?:\.\d+)*)")
BARE = re.compile(r"(?<![\d.v])(\d+(?:\.\d+)*)(?![\d.])")
STATES = ("部分继承", "已继承", "被替代", "替代", "删除", "丢失")
OPEN_STATES = ("部分继承", "丢失")
RANGE = re.compile(r"§[ \t]*((?:\d+\.)*)(\d+)[ \t]*[–—~-][ \t]*§?[ \t]*((?:\d+\.)*)(\d+)")
VAGUE = re.compile(r"继承[^\n|]{0,12}?v\d[\w.]*")


def sections(text):
    return [match.group(2) for match in HEADING.finditer(text)]


def mapping_rows(lines):
    start = None
    for index, line in enumerate(lines):
        match = ANY_HEADING.match(line)
        if match and ("去向" in match.group(2) or "对账" in match.group(2)):
            start, level = index, len(match.group(1))
            break
    if start is None:
        return None, None
    rows = []
    end = len(lines)
    for index in range(start + 1, len(lines)):
        match = ANY_HEADING.match(lines[index])
        if match and len(match.group(1)) <= level:
            end = index
            break
        line = lines[index].strip()
        if line.startswith("|") and not re.fullmatch(r"\|[\s:|-]*\|?", line):
            rows.append((index + 1, [cell.strip() for cell in line.strip("|").split("|")]))
    return rows, (start, end)


def expand(cell):
    refs = REF.findall(cell)
    for match in RANGE.finditer(cell):
        prefix, first, other_prefix, last = match.groups()
        if prefix == other_prefix and int(first) < int(last) <= int(first) + 50:
            refs.extend(f"{prefix}{value}" for value in range(int(first), int(last) + 1))
    return refs


def covered(number, listed, numbers):
    parts = number.split(".")
    if any(".".join(parts[:size]) in listed for size in range(1, len(parts) + 1)):
        return True
    children = [other for other in numbers if other.rsplit(".", 1)[0] == number and "." in other]
    return bool(children) and all(covered(child, listed, numbers) for child in children)


def check(old_text, new_text):
    old_sections = sections(old_text)
    new_sections = set(sections(new_text))
    lines = new_text.splitlines()
    rows, span = mapping_rows(lines)
    problems = []
    if rows is None:
        rows = []
        problems.append(f"新版没有标题含「去向」或「对账」的节，旧版 {len(old_sections)} 个编号章节都没有交代")
        span = (0, 0)
    listed = set()
    header = rows[0][1] if rows else []
    body = rows[1:] if header and not any(REF.search(cell) for cell in header) else rows
    source = next((i for i, cell in enumerate(header) if "旧" in cell), None)
    if source is None:
        source = next((i for i in range(max(len(c) for _, c in body) if body else 0)
                       if any(len(c) > i and REF.search(c[i]) for _, c in body)), 0)
    target = next((i for i, cell in enumerate(header)
                   if i != source and any(word in cell for word in ("新版", "落点", "新口径"))), None)
    status = next((i for i, cell in enumerate(header)
                   if i != source and any(word in cell for word in ("判定", "状态", "去向", "结论"))), None)
    for line_no, cells in body:
        old_cell = cells[source] if len(cells) > source else ""
        refs = expand(old_cell)
        if not refs:
            problems.append(f"新版第 {line_no} 行：旧版节号列没有 § 节号")
            continue
        others = [cell for index, cell in enumerate(cells) if index != source]
        judged = [cells[status]] if status is not None and len(cells) > status else others
        state = next((word for word in STATES if any(word in cell for cell in judged)), None)
        if state is None:
            problems.append(f"新版第 {line_no} 行：§{refs[0]} 没写「已继承／被替代／删除」")
            continue
        if state in OPEN_STATES:
            problems.append(f"新版第 {line_no} 行：§{refs[0]} 标「{state}」，补齐后改成已继承、被替代或删除")
            continue
        listed.update(refs)
        if state == "已继承":
            cell = cells[target] if target is not None and len(cells) > target else " ".join(others)
            targets = REF.findall(cell)
            if not targets:
                problems.append(f"新版第 {line_no} 行：§{refs[0]} 标已继承但没写新版节号")
            for number in targets:
                if number not in new_sections:
                    problems.append(f"新版第 {line_no} 行：§{refs[0]} 继承到的新版 §{number} 不存在")
    missing = [number for number in old_sections if not covered(number, listed, old_sections)]
    for number in missing:
        parent = number.rsplit(".", 1)[0] if "." in number else None
        if parent in missing:
            continue
        children = [other for other in missing if other.startswith(number + ".")]
        shown = "、".join(f"§{other}" for other in children[:5]) + ("等" if len(children) > 5 else "")
        suffix = f"，其下 {shown} 也没有" if children else ""
        problems.append(f"旧版 §{number} 没有去向{suffix}")
    for index, line in enumerate(lines):
        if span[0] <= index < span[1]:
            continue
        for match in VAGUE.finditer(line):
            if not REF.search(line):
                problems.append(f"新版第 {index + 1} 行：「{match.group(0)}」没写旧版节号")
    return problems


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("old", type=Path, help="旧版文档")
    parser.add_argument("new", type=Path, help="新版文档")
    args = parser.parse_args()
    try:
        old_text, new_text = args.old.read_text(), args.new.read_text()
    except OSError as exc:
        print(f"检查停止：{exc}", file=sys.stderr)
        return 2
    problems = check(old_text, new_text)
    for problem in problems:
        print(f"问题：{problem}")
    if not problems:
        print(f"检查通过：旧版 {len(sections(old_text))} 个编号章节都有去向")
    return int(bool(problems))


if __name__ == "__main__":
    sys.exit(main())
