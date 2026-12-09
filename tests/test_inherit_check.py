from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "engineering-lead" / "scripts" / "inherit_check.py"
OLD = """# 设计 v1
## 1 背景
## 2 接收
### 2.1 长连接
### 2.2 何时切换回调
#### 2.2.1 触发条件
## 3 容量
"""


class InheritCheckTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        (self.root / "old.md").write_text(OLD)

    def check(self, new, expected):
        (self.root / "new.md").write_text(new)
        result = subprocess.run([sys.executable, str(SCRIPT), str(self.root / "old.md"), str(self.root / "new.md")],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return result.stdout

    def test_passes_when_every_old_section_has_a_destination(self):
        output = self.check("""# 设计 v2
## 1 背景
## 4 接收
### 4.1 扩展点
## 9 旧版去向
| 旧版章节 | 去向 | 新版 | 理由 |
|---|---|---|---|
| §1 | 已继承 | §1 | |
| §2 | 已继承 | §4、§4.1 | |
| §3 | 被替代 | | 改为多副本口径 |
""", 0)
        self.assertIn("6 个编号章节都有去向", output)

    def test_reports_lost_subsection_missing_target_and_vague_inherit(self):
        output = self.check("""# 设计 v2
## 4 接收
扩展点继承 v1，不再展开。
## 9 旧版去向
| 旧版章节 | 去向 | 新版 |
|---|---|---|
| §1 | 删除 | |
| §2.1 | 已继承 | §4.3 |
| §3 | 待定 | |
""", 1)
        self.assertIn("旧版 §2 没有去向，其下 §2.2、§2.2.1 也没有", output)
        self.assertIn("新版 §4.3 不存在", output)
        self.assertIn("§3 没写「已继承／被替代／删除」", output)
        self.assertIn("「继承 v1」没写旧版节号", output)

    def test_reports_missing_mapping_section(self):
        output = self.check("# 设计 v2\n## 1 背景\n", 1)
        self.assertIn("没有标题含「去向」或「对账」的节", output)

    def test_reads_columns_by_header_ranges_and_open_states(self):
        output = self.check("""# 设计 v2
## 4 接收
### 4.1 扩展点
## 9 改版继承对账
| # | 旧版节 | 新版声明 | 判定 | 新版落点 | 处置 |
|---|---|---|---|---|---|
| 1 | §1 | §4「沿用」 | 已继承 | §4 | 已替代旧写法 |
| 2 | §2.1–§2.2 | §4.1 | 已继承 | §4.1 | |
| 3 | §3 | | 丢失 | | 本版补回 |
""", 1)
        self.assertNotIn("§1 ", output.replace("§1 标", ""))
        self.assertNotIn("旧版 §2 ", output)
        self.assertIn("§3 标「丢失」", output)
        self.assertIn("旧版 §3 没有去向", output)


if __name__ == "__main__":
    unittest.main()
