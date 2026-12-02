import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

FIXTURE = Path(__file__).with_name("fixtures") / "kanban.json"
SCRIPT = FIXTURE.parents[2] / "chief-executive/scripts/kanban.py"
EXPECTED = """### 工作包流水线看板（渠道会话机器人 · 一期）
**最长链（8 包）**：CB0 ✅ → CB0b 🔶 → CB3 🔶 → CB5b◆ ⏳ → CB6a◆ ⏳ → CB6b ⏳ → CB6c ⏳ → CB8◆ ⏳（跨支线：① 底座 → ④ 管理台实现 → ⑤ 连接运行 → ⑦ 联调）

**谁在哪**

| 支线 | 当前位置 | 谁 | 等什么才能往下走 |
| --- | --- | --- | --- |
| ① 底座 | CB0b 🔶 | 老严 | 等评审 |
| ② 网关 | CB2 ✅ | — | 本支线已验收 |
| ③ 契约→前端 | CB5a 🔨 | 石头 | 等实施完成 |
| ④ 管理台实现 | CB5b◆ ⏳ | 未派 | 等 CB3 |
| ⑤ 连接运行 | CB0d ⏳ | 未派 | 可开，等流位 |
| ⑥ 清理 | CB9 🔨 | 石头 | 等实施完成 |
| ⑦ 联调 | CB8◆ ⏳ | 未派 | 等 CB4、CB7b、CB7c、CB6c |

**交汇点**

| 汇合点 | 等哪两条线 | 现在差什么 |
| --- | --- | --- |
| CB5b◆ ⏳ | CB2（② 网关）、CB3（① 底座） | 等 CB3 |
| CB6a◆ ⏳ | CB5b（④ 管理台实现）、CB6r（⑤ 连接运行） | 等 CB5b、CB6r |
| CB7c◆ ⏳ | CB4（① 底座）、CB7a（③ 契约→前端） | 等 CB4、CB7a |
| CB8◆ ⏳ | CB4（① 底座）、CB7b（③ 契约→前端）、CB7c（③ 契约→前端）、CB6c（⑤ 连接运行） | 等 CB4、CB7b、CB7c、CB6c |
"""


class KanbanTest(unittest.TestCase):
    def run_board(self, data=None, *options):
        with tempfile.TemporaryDirectory() as directory:
            path = FIXTURE
            if data is not None:
                path = Path(directory) / "data.json"
                path.write_text(json.dumps(data), encoding="utf-8")
            return subprocess.run([sys.executable, str(SCRIPT), str(path), *options],
                                  cwd=directory, text=True, capture_output=True)

    def test_exact_sample(self):
        result = self.run_board()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, EXPECTED)

    def test_parallel_frontend_packages_only_wait_for_contract(self):
        for package in ("CB7a", "CB7b"):
            data = json.loads(FIXTURE.read_text())
            data["packages"]["CB5a"]["status"] = "accepted"
            data["lines"][2]["packages"] = ["CB5a", package, "CB7b" if package == "CB7a" else "CB7a", "CB7c"]
            result = self.run_board(data)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(f"| ③ 契约→前端 | {package} ⏳ | 前端未派 | 可开，等流位 |", result.stdout)

    def test_check_suppresses_output(self):
        result = self.run_board(None, "--check")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def test_tells_which_package_failed_validation(self):
        for case in ("cycle", "state", "dependency", "duplicate", "unassigned", "unknown-line-package"):
            with self.subTest(case=case):
                data = json.loads(FIXTURE.read_text())
                if case == "cycle":
                    data["deps"]["CB0"] = ["CB0b"]
                elif case == "state":
                    data["packages"]["CB0"]["status"] = ["ready"]
                elif case == "dependency":
                    data["deps"]["CB0"] = ["missing"]
                elif case == "duplicate":
                    data["lines"][1]["packages"].append("CB0")
                elif case == "unassigned":
                    data["lines"][0]["packages"].remove("CB0")
                else:
                    data["lines"][0]["packages"].append("missing")
                result = self.run_board(data, "--check")
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertIn("missing" if case == "unknown-line-package" else "CB0", result.stderr)
