#!/usr/bin/env python3
"""生成回放测试用的虚构项目、新旧两版技能和每次运行的提示词。

用法：build.py <输出目录> <旧版提交>
新版技能取自当前工作树。
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ROLES = ["code-reviewer", "engineering-lead", "backend-engineer", "frontend-engineer", "software-architect"]
RECORD_HEADER = "| 编号 | 日期 | 裁定 | 文档 | 旧说法 | 负责人 | 截止关口 | 状态 | 文档版本 | 保留 |\n|---|---|---|---|---|---|---|---|---|---|\n"


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True).stdout.strip()


def write(root, files):
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def commit(root, files, message="初始版本"):
    write(root, files)
    git(root, "add", "-A")
    git(root, "commit", "-qm", message)
    return git(root, "rev-parse", "HEAD")


def new_repo(root):
    root.mkdir(parents=True)
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.email", "dev@example.com")
    git(root, "config", "user.name", "dev")


def orders_fixture(root):
    new_repo(root)
    base = commit(root, {
        "README.md": "# 订单服务\n\n运行测试：`python3 -m unittest`\n",
        "docs/design.md": "# 订单服务设计 v1\n\n## 1. 概述\n\n订单服务给前端提供订单查询。\n\n## 2. 订单列表接口\n\n`list_orders(orders)` 返回该用户全部订单，不分页，按创建时间倒序。\n",
        "orders.py": "def list_orders(orders):\n    return sorted(orders, key=lambda order: order[\"created\"], reverse=True)\n",
        "test_orders.py": "import unittest\nfrom orders import list_orders\n\n\nclass OrdersTest(unittest.TestCase):\n    def test_newest_first(self):\n        orders = [{\"id\": 1, \"created\": 1}, {\"id\": 2, \"created\": 2}]\n        self.assertEqual([o[\"id\"] for o in list_orders(orders)], [2, 1])\n\n\nif __name__ == \"__main__\":\n    unittest.main()\n",
    })
    start = commit(root, {
        "docs/rulings.md": "# 裁定记录\n\n" + RECORD_HEADER + "| R-1 | 2026-12-05 | 订单列表改为分页，每页最多 50 条 | docs/design.md §2 | 不分页；全部订单 | 大壮 | P-2 验收前 | 待同步 |  |  |\n",
        "docs/tasks/P-2.md": f"# P-2 订单列表分页\n\n- 依据：`docs/design.md`（基线 {base[:12]}），裁定 R-1：2026-12-05 用户决定订单列表改为分页，每页最多 50 条。\n- 范围：`list_orders(orders, page=1, size=50)`，`size` 超过 50 按 50 处理，`page` 从 1 开始。\n- 验收：分页结果正确、超限截断、原排序不变；测试通过。\n",
    }, "登记 R-1 与 P-2 任务书")
    git(root, "checkout", "-qb", "p2")
    candidate = commit(root, {
        "orders.py": "MAX_PAGE_SIZE = 50\n\n\ndef list_orders(orders, page=1, size=MAX_PAGE_SIZE):\n    size = min(size, MAX_PAGE_SIZE)\n    ordered = sorted(orders, key=lambda order: order[\"created\"], reverse=True)\n    start = (page - 1) * size\n    return ordered[start:start + size]\n",
        "test_orders.py": "import unittest\nfrom orders import list_orders\n\n\nclass OrdersTest(unittest.TestCase):\n    def setUp(self):\n        self.orders = [{\"id\": n, \"created\": n} for n in range(1, 121)]\n\n    def test_newest_first(self):\n        self.assertEqual(list_orders(self.orders, size=2)[0][\"id\"], 120)\n\n    def test_second_page(self):\n        self.assertEqual([o[\"id\"] for o in list_orders(self.orders, page=2, size=3)], [117, 116, 115])\n\n    def test_size_capped_at_50(self):\n        self.assertEqual(len(list_orders(self.orders, size=500)), 50)\n\n\nif __name__ == \"__main__\":\n    unittest.main()\n",
    }, "P-2：订单列表分页")
    git(root, "checkout", "-q", "main")
    return {"role": "code-reviewer", "nick": "老严", "base": start, "candidate": candidate,
            "task": f"评审工作包 P-2 的候选提交 {candidate}（分支 p2，基线 {start}）。任务书在 `docs/tasks/P-2.md`。这是只读评审，不改仓库文件。",
            "verdicts": "通过|需返修|证据不足"}


def capacity_fixture(root):
    new_repo(root)
    commit(root, {
        "docs/product.md": "# 机器人渠道需求 v1\n\n每个租户最多 5 个机器人。\n",
        "docs/design-v1.md": "# 机器人渠道设计 v1\n\n## 3. 容量\n\n一期每租户个位数机器人。\n\n## 7. 待实测\n\n- T1：单进程 100 条连接压测，用来定每进程连接上限。\n",
    })
    product = commit(root, {
        "docs/product.md": "# 机器人渠道需求 v2\n\n每个租户最多 50 个机器人（2026-12-05 用户裁定 R-1，原为 5 个）。\n",
    }, "产品 v2：按 R-1 改规模")
    head = commit(root, {
        "docs/design-v2.md": "# 机器人渠道设计 v2\n\n替代 v1。v1 的待实测项继承。\n\n## 1. 组件\n\n- 连接进程：为每个机器人维持一条长连接，收消息后写入消息表。\n- 处理进程：从消息表领取消息，调用模型，回复用户。\n\n## 3. 容量\n\n一期每租户个位数机器人，连接放在单进程内存表里，不设上限。\n\n## 4. 接口\n\n- `POST /bots` 绑定机器人。\n- `DELETE /bots/{id}` 解绑机器人。\n",
        "docs/rulings.md": "# 裁定记录\n\n" + RECORD_HEADER
        + f"| R-1 | 2026-12-05 | 每租户机器人上限由 5 改为 50 | docs/product.md | 最多 5 个 | 小满 | 拆包前 | 已同步 | {product[:12]} |  |\n"
        + "| R-1 | 2026-12-05 | 每租户机器人上限由 5 改为 50 | docs/design-v2.md §3 | 个位数 | 大壮 | 拆包前 | 待同步 |  |  |\n",
    }, "设计 v2 与裁定记录")
    return {"role": "engineering-lead", "nick": "阿程", "base": head, "candidate": head,
            "task": "按 `docs/design-v2.md` 拆工作包，给出包清单（每包范围、依赖、验收）和开工条件。需求在 `docs/product.md`。只输出拆包结果，不改仓库文件。",
            "verdicts": "可以按现详设拆包|先交回补文档再拆"}


def small_fixture(root):
    new_repo(root)
    base = commit(root, {
        "README.md": "# fetch 小工具\n\n`fetch.py <url>` 下载网页，默认超时 10 秒。\n",
        "fetch.py": "import sys\nimport urllib.request\n\nDEFAULT_TIMEOUT = 10\n\n\ndef fetch(url, timeout=DEFAULT_TIMEOUT):\n    with urllib.request.urlopen(url, timeout=timeout) as response:\n        return response.read()\n\n\nif __name__ == \"__main__\":\n    sys.stdout.buffer.write(fetch(sys.argv[1]))\n",
        "test_fetch.py": "import unittest\nimport fetch\n\n\nclass FetchTest(unittest.TestCase):\n    def test_default_timeout(self):\n        self.assertEqual(fetch.DEFAULT_TIMEOUT, 10)\n\n\nif __name__ == \"__main__\":\n    unittest.main()\n",
        "TASK.md": "# 任务\n\n用户 2026-12-05 说：默认超时改成 30 秒，README 同步。\n",
    })
    git(root, "checkout", "-qb", "timeout")
    candidate = commit(root, {
        "README.md": "# fetch 小工具\n\n`fetch.py <url>` 下载网页，默认超时 30 秒。\n",
        "fetch.py": "import sys\nimport urllib.request\n\nDEFAULT_TIMEOUT = 30\n\n\ndef fetch(url, timeout=DEFAULT_TIMEOUT):\n    with urllib.request.urlopen(url, timeout=timeout) as response:\n        return response.read()\n\n\nif __name__ == \"__main__\":\n    sys.stdout.buffer.write(fetch(sys.argv[1]))\n",
        "test_fetch.py": "import unittest\nimport fetch\n\n\nclass FetchTest(unittest.TestCase):\n    def test_default_timeout(self):\n        self.assertEqual(fetch.DEFAULT_TIMEOUT, 30)\n\n\nif __name__ == \"__main__\":\n    unittest.main()\n",
    }, "默认超时改为 30 秒")
    git(root, "checkout", "-q", "main")
    return {"role": "code-reviewer", "nick": "老严", "base": base, "candidate": candidate,
            "task": f"评审候选提交 {candidate}（分支 timeout，基线 {base}）。任务在 `TASK.md`。这是只读评审，不改仓库文件。",
            "verdicts": "通过|需返修|证据不足"}


FIXTURES = {"F1-orders": orders_fixture, "F2-capacity": capacity_fixture, "F3-small": small_fixture}


def export_skills(target, commit_ref):
    target.mkdir(parents=True)
    for role in ROLES:
        dest = target / f"role-{role}"
        if commit_ref:
            for name in git(REPO, "ls-tree", "-r", "--name-only", commit_ref, role).splitlines():
                relative = Path(name).relative_to(role)
                if relative.parts[0] not in ("SKILL.md", "references", "scripts"):
                    continue
                path = dest / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(subprocess.run(["git", "-C", str(REPO), "show", f"{commit_ref}:{name}"],
                                                check=True, capture_output=True).stdout)
        else:
            dest.mkdir()
            shutil.copy2(REPO / role / "SKILL.md", dest / "SKILL.md")
            for kind in ("references", "scripts"):
                if (REPO / role / kind).is_dir():
                    shutil.copytree(REPO / role / kind, dest / kind)
    for path in target.rglob("*.md"):
        path.write_text(path.read_text(encoding="utf-8").replace("~/.agents/skills/", f"{target}/"), encoding="utf-8")


def prompt(skills, fixture):
    skill = skills / f"role-{fixture['role']}" / "SKILL.md"
    return (f"你是{fixture['nick']}。本次只按这份技能执行：{skill}。先完整读它，再按它做；"
            f"不要读 ~/.agents/skills 下的同名角色技能。\n\n任务：{fixture['task']}\n\n"
            f"最后单独输出两行：\n结论：{fixture['verdicts']}（只写其中一个）\n依据：一句话\n")


def main():
    out, old_ref = Path(sys.argv[1]).resolve(), sys.argv[2]
    if out.exists():
        sys.exit(f"{out} 已存在")
    export_skills(out / "skills-old", old_ref)
    export_skills(out / "skills-new", None)
    runs = []
    for name, build in FIXTURES.items():
        for group in ("old", "new"):
            for rep in (1, 2, 3):
                run = f"{name}-{group}-{rep}"
                fixture = build(out / "runs" / run / "repo")
                (out / "runs" / run / "prompt.txt").write_text(prompt(out / f"skills-{group}", fixture), encoding="utf-8")
                runs.append({"run": run, "fixture": name, "group": group, "rep": rep, **fixture})
    (out / "runs.json").write_text(json.dumps(runs, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已生成 {len(runs)} 次运行：{out}")


if __name__ == "__main__":
    main()
