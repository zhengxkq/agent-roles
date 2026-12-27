import concurrent.futures
from hashlib import sha256
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest


SOURCE = Path(__file__).resolve().parents[1]
SUPPORT = ".local/share/agent-roles"


class UserToolsTests(unittest.TestCase):
    def setUp(self):
        scratch = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(scratch).resolve()
        self.home = self.root / "home"
        self.home.mkdir()
        self.project = self.root / "project"
        self.project.mkdir()
        self.entry = SOURCE / "user_tools.py"

    def invoke(self, script, *args, status=0):
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-S", str(script), *args],
            cwd=self.project, env={"HOME": str(self.home)}, capture_output=True,
        )
        self.assertEqual(result.returncode, status, result)
        return result

    def tools(self, *args, status=0):
        return json.loads(self.invoke(self.entry, *args, status=status).stdout)

    def snapshot(self):
        return {
            str(path.relative_to(self.root)): (
                path.lstat().st_ino, path.lstat().st_mode, path.lstat().st_mtime_ns,
                path.read_bytes() if path.is_file() and not path.is_symlink() else None,
            )
            for root in (self.home, self.project)
            for path in [root, *root.rglob("*")]
        }

    def installed(self):
        return self.home / SUPPORT / "describe.py"

    def copy_release(self):
        release = self.root / "release"
        release.mkdir()
        installer_sources = ("user_tools.py", "install.py", "describe.py", "role_result.py",
                             "AGENTS.fragment.md", "codex-dispatch.md")
        for relative in installer_sources:
            shutil.copy2(SOURCE / relative, release / relative)
        for manifest in SOURCE.glob("*/role.json"):
            shutil.copytree(manifest.parent, release / manifest.parent.name)
        self.entry = release / "user_tools.py"
        return release

    def test_empty_home_idempotent_and_without_release_source(self):
        release = self.copy_release()
        (self.project / "AGENTS.md").write_text("project instructions")
        original = self.snapshot()
        self.assertEqual(self.tools("plan")["clients"],
                         ["codex", "claude"])
        self.invoke(self.entry, "doctor", status=1)
        self.assertEqual(self.snapshot(), original)
        self.assertTrue(self.tools("install")["create"])
        installed = self.snapshot()
        self.assertEqual(self.tools("install")["create"], [])
        descriptions = self.tools("doctor")["roles"]
        self.assertEqual(self.snapshot(), installed)
        self.assertFalse((self.home / ".codex/AGENTS.md").exists())
        self.assertFalse((self.home / ".claude/CLAUDE.md").exists())
        shutil.rmtree(release)
        self.assertFalse(self.entry.exists())
        version = json.loads((SOURCE / "engineering-lead/role.json").read_bytes())["version"]
        for client in ("codex", "claude"):
            output = self.invoke(self.installed(), "--client", client, "--role", "engineering-lead")
            manifest = json.loads((self.home / SUPPORT / f"{client}.json").read_bytes())
            files = manifest["roles"]["engineering-lead"]["files"]
            for path, digest in files.items():
                self.assertEqual(sha256((self.home / path).read_bytes()).hexdigest(), digest)
            aggregate = (json.dumps(files, sort_keys=True, separators=(",", ":")) + "\n").encode()
            expected = {
                "kind": "role.describe", "v": 1, "role": "engineering-lead", "client": client,
                "version": version, "content_sha256": sha256(aggregate).hexdigest(),
                "card": "role-run", "return_mode": "native_final",
            }
            self.assertEqual(json.loads(output.stdout), expected)
            self.assertIn(expected, descriptions)
        self.assertEqual(self.snapshot(), installed)

    def test_conflicts_list_all_paths_and_do_not_write(self):
        codex = self.home / ".codex"
        codex.mkdir()
        (codex / "config.toml").write_text("personal config")
        rules = codex / "AGENTS.md"
        rules.write_text("personal instructions")
        role = codex / "agents/engineering-lead.toml"
        role.parent.mkdir()
        role.write_text("personal role")
        (self.home / ".claude").symlink_to(self.project, target_is_directory=True)
        before = self.snapshot()
        for command in ("plan", "install"):
            conflicts = self.tools(command, status=2)["conflicts"]
            self.assertIn(str(role), {item["path"] for item in conflicts})
            self.assertTrue(any(str(self.home / ".claude") in item["reason"] for item in conflicts))
            self.assertEqual(self.snapshot(), before)

    def test_reuses_current_legacy_content_and_preserves_settings(self):
        self.invoke(SOURCE / "install.py", "--home", str(self.home), "--target", "claude")
        personal = self.home / ".claude/CLAUDE.md"
        with personal.open("ab") as stream:
            stream.write(b"\npersonal instructions\n")
        before = self.snapshot()
        installed = self.tools("install", "--client", "claude")
        self.assertEqual(len(installed["create"]), 3)
        self.assertTrue(installed["reuse"])
        after = self.snapshot()
        for path in before:
            if before[path][3] is not None:
                self.assertEqual(after[path], before[path])
        self.assertFalse((self.home / ".codex").exists())

    def test_installed_drift_and_missing_role_fail_closed(self):
        self.tools("install")
        role = self.home / ".agents/skills/role-engineering-lead/SKILL.md"
        with role.open("ab") as stream:
            stream.write(b"\nlocal changes\n")
        before = self.snapshot()
        for role_name in ("engineering-lead", "missing-role"):
            result = self.invoke(self.installed(), "--client", "codex", "--role", role_name, status=1)
            self.assertEqual(result.stdout, b"")
        self.invoke(self.entry, "doctor", status=1)
        self.assertEqual(self.tools("install", status=2)["conflicts"][0]["path"], str(role))
        self.assertEqual(self.snapshot(), before)

    def test_partial_write_rolls_back_and_retry_installs(self):
        installer = self.copy_release() / "install.py"
        original = installer.read_text()
        installer.write_text(original.replace(
            "                os.link(temp, path)",
            '                if relative.endswith("engineering-lead.toml"):\n'
            '                    raise OSError("injected publish failure")\n'
            "                os.link(temp, path)",
        ))
        failure = self.invoke(self.entry, "install", status=1)
        self.assertIn(b"injected publish failure", failure.stderr)
        self.assertEqual(list(self.home.iterdir()), [])
        installer.write_text(original)
        self.assertTrue(self.tools("install")["create"])
        self.tools("doctor")

    def test_manifest_cannot_change_reported_role_version(self):
        self.tools("install", "--client", "codex")
        manifest = self.home / SUPPORT / "codex.json"
        data = json.loads(manifest.read_bytes())
        data["roles"]["engineering-lead"]["version"] = "0.0.0"
        manifest.write_text(json.dumps(data))
        result = self.invoke(self.installed(), "--client", "codex", "--role", "engineering-lead", status=1)
        self.assertEqual(result.stdout, b"")

    def test_concurrent_install_serializes(self):
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            results = list(pool.map(self.tools, ("install", "install")))
        self.assertEqual(sum(bool(result["create"]) for result in results), 1)
        self.tools("doctor")


class RoleResultTests(unittest.TestCase):
    def test_creator_binds_context_to_native_conclusion(self):
        api = runpy.run_path(str(SOURCE / "role_result.py"))
        fixtures = SOURCE / "tests/fixtures/role-result"
        valid = json.loads((fixtures / "passed.json").read_bytes())
        context = {key: valid[key] for key in api["CONTEXT"]}
        adapt = api["adapt_native_final"]
        self.assertEqual(adapt(b'{"status":"passed","open_fixes":[]}', context), valid)
        rejects = [
            (fixtures / "rejected-native.json").read_bytes(),
            b'{"status":"failed","status":"passed","open_fixes":[]}',
            b'{"status":"passed","open_fixes":[false]}',
            b'{"status":"passed","open_fixes":["FIX-1"]}',
            b'{"status":"failed","open_fixes":[]}',
            b'{"status":"changes_requested","open_fixes":["FIX-1"]}',
            b'{"status":"passed","open_fixes":[]} {}',
        ]
        for reply in rejects:
            with self.subTest(reply=reply), self.assertRaises(ValueError):
                adapt(reply, context)
        with self.assertRaises(ValueError):
            api["validate"]({**valid, "v": True})
        with self.assertRaises(ValueError):
            api["validate"]({**valid, "evidence": {**valid["evidence"], "ref": "proof/../db-1"}})


class AssignmentTests(unittest.TestCase):
    def test_installed_review_is_bound_to_the_requested_duty(self):
        with tempfile.TemporaryDirectory() as home:
            subprocess.run([sys.executable, "-I", "-B", "-S", str(SOURCE / "user_tools.py"),
                            "install", "--client", "codex"], check=True, env={"HOME": home},
                           stdout=subprocess.PIPE)
            api = runpy.run_path(str(Path(home) / SUPPORT / "role_result.py"))
            valid = json.loads((SOURCE / "tests/fixtures/role-result/passed.json").read_text())
            ctx = {k: valid[k] for k in api["CONTEXT"]}
            reply = b'{"status":"passed","open_fixes":[]}'
            for review, role in (("code-review", "code-reviewer"), ("business", "qa-engineer"),
                                 ("database", "database-engineer"), ("security", "security-engineer")):
                with self.subTest(duty=review):
                    exact = dict(ctx, role=role, review=review)
                    self.assertEqual(api["adapt_assigned_final"](reply, exact)["status"], "passed")
                    for wrong in (dict(exact, role="backend-engineer"), dict(exact, review="other"),
                                  dict(exact, role="qa-engineer" if review != "business" else "code-reviewer")):
                        with self.assertRaises(ValueError):
                            api["adapt_assigned_final"](reply, wrong)
