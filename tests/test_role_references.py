import json
import os
from pathlib import Path
import re
import unittest

import install


REPO = Path(__file__).resolve().parents[1]
LINK = re.compile(r"~/\.claude/skills/role-([a-z]+(?:-[a-z]+)+)/references/([a-zA-Z0-9_-]+\.md)")
SCRIPT_LINK = re.compile(r"~/\.claude/skills/role-([a-z]+(?:-[a-z]+)+)/scripts/([a-zA-Z0-9_-]+\.py)")
PROJECT_WORDS = tuple(
    word.strip() for word in os.environ.get("AGENT_ROLES_FORBIDDEN_WORDS", "").split(",") if word.strip()
)
PINNED = re.compile(r"([a-z0-9-]+/[a-z0-9-]+)@([0-9a-f]{40})")


def roles():
    return {path.parent.name: json.loads(path.read_text()) for path in sorted(REPO.glob("*/role.json"))}


def role_documents():
    for role in roles():
        yield REPO / role / "SKILL.md"
        yield from sorted((REPO / role / "references").glob("*.md"))


class RoleReferenceTest(unittest.TestCase):
    def test_listed_references_match_reference_directory(self):
        for role, meta in roles().items():
            listed = set(meta.get("references", []))
            present = {path.name for path in (REPO / role / "references").glob("*")}
            self.assertEqual(listed, present, role)

    def test_reference_links_point_to_listed_files(self):
        meta = roles()
        links = 0
        for document in role_documents():
            for role, name in LINK.findall(document.read_text()):
                links += 1
                where = f"{document.relative_to(REPO)} -> {role}/{name}"
                self.assertIn(role, meta, where)
                self.assertIn(name, meta[role].get("references", []), where)
                self.assertTrue((REPO / role / "references" / name).is_file(), where)
        self.assertGreater(links, 0)

    def test_every_listed_reference_is_linked_from_a_skill(self):
        linked = {link for path in REPO.glob("*/SKILL.md") for link in LINK.findall(path.read_text())}
        for role, meta in roles().items():
            for name in meta.get("references", []):
                self.assertIn((role, name), linked, f"{role}/{name}")

    def test_pinned_third_party_sources_have_notices(self):
        notices = (REPO / "THIRD_PARTY_NOTICES.md").read_text()
        for document in role_documents():
            for repository, commit in PINNED.findall(document.read_text()):
                self.assertIn(f"{repository}@{commit}", notices, document.relative_to(REPO))

    def test_codex_uses_native_dispatch_and_resolvable_local_assets(self):
        parts = install.load_parts(None, None)
        paths = {part.path for part in parts}
        for part in parts:
            if not part.path.endswith(".md"):
                continue
            text = part.data.decode()
            for other in ("~/.claude/", "worker_done", "`ask`", "worker-start", "orca skills get"):
                self.assertNotIn(other, text, part.path)
            for target in re.findall(r"~/(.agents/skills/role-[\w-]+/(?:references|scripts)/[\w.-]+)", text):
                self.assertIn(target, paths, part.path)
            if part.path.endswith("/SKILL.md"):
                self.assertLessEqual(len(part.data), 4096, part.path)
            if part.path.endswith("/task-card.md"):
                self.assertIn("spawn_agent", text)
                self.assertIn("独立复验", text)
        self.assertEqual(install.load_parts("engineering-lead", None),
                         [part for part in parts if part.role == "engineering-lead"])

    def test_source_skills_stay_small_generic_and_claude_compatible(self):
        for role, meta in roles().items():
            skill = (REPO / role / "SKILL.md").read_bytes()
            self.assertLessEqual(len(skill), 4096, role)
            text = skill.decode()
            self.assertIn(meta["display_name"], text.split("\n---\n", 1)[0], role)
            self.assertNotIn("~/.agents/", text, role)
            self.assertNotIn("~/.codex/", text, role)
        for document in [*role_documents(), REPO / "CLAUDE.fragment.md"]:
            for word in PROJECT_WORDS:
                self.assertNotIn(word, document.read_text(), f"{document.relative_to(REPO)}: {word}")

    def test_script_links_point_to_listed_files(self):
        meta = roles()
        links = 0
        for document in [*role_documents(), REPO / "CLAUDE.fragment.md"]:
            for role, name in SCRIPT_LINK.findall(document.read_text()):
                links += 1
                self.assertIn(name, meta[role].get("scripts", []), f"{document.relative_to(REPO)} -> {name}")
        self.assertGreater(links, 0)


class DiagnosticsReferenceTest(unittest.TestCase):
    def test_shared_in_both_clients(self):
        codex = {part.path: part.data for part in install.load_parts(None, None)}
        claude = {key: value["data"] for key, value in install.claude_targets()[0].items()}
        for root, files in ((".agents", codex), (".claude", claude)):
            card = f"{root}/skills/role-engineering-lead/references/task-card.md"
            text = files[card].decode().split("## 业务日志与线上排障\n")[1].split("\n## ")[0]
            for term in ("生产默认级别", "脱敏", "互换", "采集不完整", "未到达目标分支"):
                self.assertIn(term, text)
            for role in ("engineering-lead", "backend-engineer", "frontend-engineer",
                         "code-reviewer", "qa-engineer", "security-engineer",
                         "software-architect", "release-engineer"):
                skill = files[f"{root}/skills/role-{role}/SKILL.md"].decode()
                self.assertIn(f"`~/{card}`", skill, role)
                self.assertIn("「业务日志与线上排障」", skill, role)


if __name__ == "__main__":
    unittest.main()
