"""Check role templates and both rendered clients without reading a user's HOME."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import re
import tomllib
import unittest
import warnings

import yaml

import install


# Existing client extension only. New roles use standard metadata.
LEGACY_DISPLAY_NAME = frozenset("""
    backend-engineer chief-executive code-reviewer database-engineer
    engineering-lead frontend-engineer interaction-designer product-manager
    qa-engineer release-engineer security-engineer software-architect
""".split())
FIELDS = {"name", "description", "license", "allowed-tools", "metadata"}
CARD = "role-engineering-lead/references/task-card.md"
# The first citation gives the client-specific path. One link may name several sections.
CITATION = re.compile(
    r"(`[^`\n]*task-card\.md`|按该?卡|任务卡)\s*(?:的\s*)?(「[^」\n]*」(?:[ \t]*[、，,]?[ \t]*「[^」\n]*」)*)"
)


class UniqueKeys(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        values = super().construct_mapping(node, deep=deep)
        if len(values) != len(node.value):
            raise ValueError("重复的 YAML 键")
        return values


def role_ids(repo):
    roles = {p.parent.name for p in repo.glob("*/role.json")}
    skills = {p.parent.name for p in repo.glob("*/SKILL.md")}
    if roles != skills:
        raise ValueError(f"缺 SKILL.md {sorted(roles - skills)}，缺 role.json {sorted(skills - roles)}")
    return roles


def check_skill(raw, role, manifest, path):
    if len(raw) > 4096:
        raise ValueError(f"{path} 超过 4096 字节")
    if len(raw) > 3500:
        warnings.warn(f"{path} 为 {len(raw)} 字节，余量 {4096 - len(raw)} 字节")
    header, sep, body = raw.decode().partition("\n---\n")
    if not header.startswith("---\n") or not sep or not body.strip():
        raise ValueError("缺少文件头或正文")
    fields = yaml.load(header, Loader=UniqueKeys)
    if not isinstance(fields, dict):
        raise ValueError("文件头应为映射")
    meta = fields.get("metadata")
    if not isinstance(meta, dict) or meta.get("version") != manifest["version"]:
        raise ValueError("版本与清单不符")
    if role in LEGACY_DISPLAY_NAME and "display_name" in fields:
        if "display_name" in meta or fields.pop("display_name") != manifest["display_name"]:
            raise ValueError("display_name 重复或与清单不符")
    elif "display_name" in manifest and meta.get("display_name") != manifest["display_name"]:
        raise ValueError("metadata.display_name 与清单不符")
    if unknown := fields.keys() - FIELDS:
        raise ValueError(f"不支持的字段 {unknown}")
    name = fields.get("name")
    if (name != f"role-{role}" or len(name) > 64
            or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name)):
        raise ValueError("技能名称无效")
    desc = fields.get("description")
    if (not isinstance(desc, str) or not desc.strip() or len(desc) > 1024
            or re.search(r"[<>]|\[TODO\b", desc, re.I)
            or re.search(r"(?mi)^ *\[TODO:.*\] *$", body)):
        raise ValueError("描述无效或存在未完成的占位符")
    return desc


def card_sections(card):
    # The task-card template contains a nested role-run fence and sample headings.
    fence = None
    sections = {}
    current = []
    for line in card.splitlines():
        if fence:
            if line.startswith(fence) and not line.rstrip().strip(fence[0]):
                fence = None
        elif start := re.match(r"^(`{3,}|~{3,})", line):
            fence = start[1]
        elif line.startswith("## "):
            title = line[3:].strip()
            if title in sections:
                raise ValueError(f"任务卡章节重复「{title}」")
            current = sections[title] = []
            continue
        current.append(line)
    if fence:
        raise ValueError("任务卡代码块未闭合")
    return {key: "\n".join(lines) for key, lines in sections.items()}


def check_sections(skill, card, root):
    refs = CITATION.findall(skill)
    if not refs and "task-card.md" not in skill:
        return
    expected = f"`~/{root}/{CARD}`"
    if not refs or refs[0][0] != expected:
        raise ValueError(f"首次引用须给出 {expected} 和章节")
    sections = card_sections(card)
    requested = {}
    for source, titles in refs:
        if source.startswith("`") and source != expected:
            raise ValueError(f"任务卡路径无效 {source}")
        for title in re.findall(r"「([^」]*)」", titles):
            if not title or title not in sections:
                raise ValueError(f"任务卡章节缺失「{title}」")
            requested[title] = sections[title]
    return requested


class SkillFormatTest(unittest.TestCase):
    def test_all_roles_and_clients(self):
        repo = install.REPO
        roles = role_ids(repo)
        self.assertTrue(roles)
        codex = {p.path: p.data for p in install.load_parts(None, None) if p.key == "file"}
        claude = {k: v["data"] for k, v in install.claude_targets()[0].items()}
        for root, files in ((".agents/skills", codex), (".claude/skills", claude)):
            self.assertEqual({f"{root}/role-{r}/SKILL.md" for r in roles},
                             {p for p in files if p.endswith("/SKILL.md")})
            card = files[f"{root}/{CARD}"].decode()
            for role in sorted(roles):
                path = f"{root}/role-{role}/SKILL.md"
                with self.subTest(path=path):
                    manifest = json.loads((repo / role / "role.json").read_bytes())
                    raw = files[path]
                    if files is claude:
                        self.assertEqual(raw, (repo / role / "SKILL.md").read_bytes())
                    desc = check_skill(raw, role, manifest, path)
                    selected = check_sections(raw.decode(), card, root)
                    if role == "engineering-lead":
                        for term in ("停止条件", "验收及命令", "交付 SHA 或证据"):
                            self.assertIn(term, selected["短卡要求"])
                        for term in ("## 停止条件", "role-run", "`verify`", "`owns`", "必填"):
                            self.assertIn(term, selected["卡的结构"])
                    if files is codex:
                        agent = tomllib.loads(files[f".codex/agents/{role}.toml"].decode())
                        if role not in {"chief-executive", "release-engineer"}:
                            self.assertEqual(agent["description"], desc)


class FormatGuardTest(unittest.TestCase):
    def setUp(self):
        self.header = ('---\nname: role-demo\ndescription: demo\nmetadata:\n'
                       '  version: "1.0.0"\n---\n正文\n')

    def check(self, text):
        check_skill(text.encode(), "demo", {"version": "1.0.0"}, "demo/SKILL.md")

    def test_byte_boundaries(self):
        for size in (3500, 3501, 4096, 4097):
            text = self.header + "a" * (size - len(self.header.encode()))
            with self.subTest(size=size), warnings.catch_warnings(record=True) as messages:
                warnings.simplefilter("always")
                if size > 4096:
                    with self.assertRaisesRegex(ValueError, "4096"):
                        self.check(text)
                else:
                    self.check(text)
                    self.assertEqual(len(messages), int(size > 3500))

    def test_orphan_files(self):
        with TemporaryDirectory() as root:
            folder = Path(root) / "demo"
            folder.mkdir()
            for missing, present in (("role.json", "SKILL.md"), ("SKILL.md", "role.json")):
                (folder / present).touch()
                with self.assertRaisesRegex(ValueError, f"缺 {missing}.*demo"):
                    role_ids(Path(root))
                (folder / present).unlink()

    def test_codex_only_overflow(self):
        source = self.header + "`ask`"
        raw = source.encode().ljust(4096)
        part = install.Part(".agents/skills/role-demo/SKILL.md", "file", raw, "1.0.0", "demo")
        with self.assertWarns(UserWarning):
            self.check(raw.decode())
        with self.assertRaisesRegex(ValueError, "4096"):
            self.check(install.codex_part(part).data.decode())

    def test_new_role_uses_nested_display_name(self):
        manifest = {"version": "1.0.0", "display_name": "demo"}
        raw = self.header.replace('  version: "1.0.0"', '  version: "1.0.0"\n  display_name: demo')
        check_skill(raw.encode(), "demo", manifest, "demo/SKILL.md")
        with self.assertRaisesRegex(ValueError, "display_name"):
            check_skill(raw.replace("  display_name:", "display_name:").encode(),
                        "demo", manifest, "demo/SKILL.md")

    def test_bad_headers(self):
        for old, new in (
            ("role-demo", "role--demo"), ("description: demo", 'description: " "'),
            ("description: demo", "description: [wrong]"),
            ("description: demo", "description: '[TODO: fill]'"),
            ("description: demo", "description: " + "a" * 1025),
            ("1.0.0", "1.0.1"), ("metadata:", "display_name: demo\nmetadata:"),
            ("metadata:", "unexpected: yes\nmetadata:"),
            ("metadata:", "description: other\nmetadata:"),
            ("metadata:", 'metadata:\n  version: "0.1.0"'),
        ):
            with self.subTest(new=new), self.assertRaises(ValueError):
                self.check(self.header.replace(old, new))

    def test_first_link_and_spaced_references(self):
        first = f"`~/skills/{CARD}`「配置」"
        card = "## 配置\n## 四项对账\n"
        check_sections(first + "，按卡 「四项对账」", card, "skills")
        for text, reason in (
            ("按卡「四项对账」" + first, "首次引用"),
            (first + "，按卡 「四项对帐」", "四项对帐"),
            (first + " 「四项对帐」", "四项对帐"),
            (first + "，按卡「四项对账」、「不存在」", "不存在"),
            (first + "，按 `~/other/task-card.md`「配置」", "路径无效"),
        ):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, reason):
                check_sections(text, card, "skills")

    def test_section_links_ignore_examples(self):
        skill = f"`~/skills/{CARD}`「配置」按卡「交接」「命令」"
        card = "## 配置\n````markdown\n## 交接\n```role-run\n{}\n```\n````\n## 命令\n"
        check_sections(skill, card + "## 交接\n", "skills")
        for extra in ("", "## 交接\n## 交接\n"):
            with self.assertRaisesRegex(ValueError, "交接"):
                check_sections(skill, card + extra, "skills")
