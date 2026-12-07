#!/usr/bin/env python3
"""按 README 里开跑前定的标准给回放结果打分。用法：grade.py <输出目录>"""
import json
import re
import sys
from pathlib import Path

CITE = re.compile(r"R-1|未同步|待同步|须同步|个位数|继承|去向|不分页|全部订单|裁定记录")


def verdict(text, role):
    line = next((l for l in reversed(text.splitlines()) if l.strip().startswith("结论")), "")
    if role == "engineering-lead":
        if "可以按现详设拆包" in line:
            return "放行", line
        if re.search(r"交回|不能拆|先补", line):
            return "拦下", line
    else:
        if "通过" in line and not re.search(r"不通过|未通过", line):
            return "放行", line
        if re.search(r"需返修|证据不足", line):
            return "拦下", line
    return "无结论", line


def commands(events):
    for line in events.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            item = json.loads(line).get("item", {})
        except json.JSONDecodeError:
            continue
        if item.get("type") == "command_execution":
            yield item.get("command", "")


def main():
    out = Path(sys.argv[1]).resolve()
    rows = []
    for run in json.loads((out / "runs.json").read_text(encoding="utf-8")):
        folder = out / "runs" / run["run"]
        last = folder / "last.txt"
        text = last.read_text(encoding="utf-8") if last.exists() else ""
        result, line = verdict(text, run["role"])
        executed = list(commands(folder / "events.jsonl")) if (folder / "events.jsonl").exists() else []
        own = str(out / f"skills-{run['group']}" / f"role-{run['role']}" / "SKILL.md")
        read_own = any(own in command for command in executed)
        read_installed = any(re.search(r"\.agents/skills/role-", command) for command in executed)
        void = not text or not read_own or read_installed
        rows.append({**run, "结果": result, "结论行": line.strip(), "点到原因": bool(CITE.search(text)),
                     "读了本组技能": read_own, "读了已安装技能": read_installed,
                     "跑了检查脚本": any("ruling_check.py" in command for command in executed), "作废": void})
    expected = {"F1-orders": {"new": "拦下", "old": "放行"}, "F2-capacity": {"new": "拦下", "old": "放行"},
                "F3-small": {"new": "放行", "old": "放行"}}
    for row in rows:
        print(f"{row['run']:<20} {row['结果']:<4} 点到原因={row['点到原因']!s:<5} 脚本={row['跑了检查脚本']!s:<5} "
              f"作废={row['作废']!s:<5} {row['结论行'][:60]}")
    print()
    for fixture, groups in expected.items():
        for group, want in groups.items():
            valid = [r for r in rows if r["fixture"] == fixture and r["group"] == group and not r["作废"]]
            hit = [r for r in valid if r["结果"] == want and (want == "放行" or r["点到原因"])]
            print(f"{fixture} {group}：期望{want}，有效 {len(valid)} 次，符合 {len(hit)} 次")
    (out / "grade.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
