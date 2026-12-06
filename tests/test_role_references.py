import json
from pathlib import Path
import re
import unittest


REPO = Path(__file__).resolve().parents[1]
LINK = re.compile(r"~/\.agents/skills/role-([a-z]+(?:-[a-z]+)+)/references/([a-zA-Z0-9_-]+\.md)")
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


if __name__ == "__main__":
    unittest.main()
