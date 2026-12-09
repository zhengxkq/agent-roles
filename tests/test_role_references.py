import json
from pathlib import Path
import re
import unittest


REPO = Path(__file__).resolve().parents[1]
LINK = re.compile(r"~/\.claude/skills/role-([a-z]+(?:-[a-z]+)+)/references/([a-zA-Z0-9_-]+\.md)")
SCRIPT_LINK = re.compile(r"~/\.claude/skills/role-([a-z]+(?:-[a-z]+)+)/scripts/([a-zA-Z0-9_-]+\.py)")
PROJECT_WORDS = tuple(w.strip() for w in __import__("os").environ.get("AGENT_ROLES_FORBIDDEN_WORDS", "").split(",") if w.strip())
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

    def test_skills_stay_small_generic_and_claude_only(self):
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


if __name__ == "__main__":
    unittest.main()
