import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "install.py"


class InstallationTest(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.home = self.root / "home"
        self.repo = self.root / "repo"
        self.repo.mkdir()
        shutil.copy(SCRIPT, self.repo / "install.py")
        role = self.repo / "product-manager"
        role.mkdir()
        (role / "role.json").write_text(json.dumps({
            "id": "product-manager", "chinese_name": "产品经理", "aliases": ["小满"],
            "version": "1.0.0", "preset": 3,
        }))
        self.skill = ".agents/skills/role-product-manager/SKILL.md"
        self.agent = ".codex/agents/product-manager.toml"
        self.rules = ".codex/AGENTS.md"
        self.config = ".codex/config.toml"
        skill = b"---\nname: role-product-manager\ndescription: PM\n---\nOriginal text\n"
        agent = b'name = "product_manager"\n'
        rules = b"Intro\n"
        rule = b"- PM\n"
        self.preset = b'[tui.presets.3]\nlabel = "PM"\n'
        self.unmanaged = b'[unmanaged]\r\nprivate = "private example"\r\n'
        original = {
            self.skill: skill, self.agent: agent, self.rules: b"User\n" + rules + rule,
            self.config: self.preset + b"\n" + self.unmanaged,
        }
        ledger = []
        for relative, data in original.items():
            path = self.home / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            ledger.append(f"{hashlib.sha256(data).hexdigest()}  {relative}\n")
        self.manifest = self.root / "SHA256.before"
        self.manifest.write_text("".join(ledger))
        (role / "SKILL.md").write_bytes(skill.replace(b"\n---\n", b"\nmetadata:\n  version: \"1.0.0\"\n---\n"))
        (role / "agent.toml").write_bytes(b"# role-version: 1.0.0\n" + agent)
        (role / "preset.toml").write_bytes(self.preset)
        (role / "AGENTS.md").write_bytes(rule)
        (self.repo / "AGENTS.fragment.md").write_bytes(rules)

    def install(self, *args, expected=0):
        result = subprocess.run(
            [sys.executable, str(self.repo / "install.py"), "--home", str(self.home), *args],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def test_bootstrap_and_read_only_check(self):
        lock = self.home / ".codex/agent-roles.lock.json"
        self.install("--check", "--bootstrap", str(self.manifest), expected=1)
        self.assertFalse(lock.exists())
        self.install("--bootstrap", str(self.manifest))
        before = lock.read_bytes()
        self.install("--check")
        self.assertEqual(lock.read_bytes(), before)
        self.assertIn(self.unmanaged, (self.home / self.config).read_bytes())
        records = json.loads(before)["files"]
        self.assertEqual(set(records), {self.skill, self.agent, self.rules, self.config})
        self.assertEqual(records[self.config]["sha256"], hashlib.sha256((self.home / self.config).read_bytes()).hexdigest())

    def test_upgrade_installs_role_script_and_leaves_external_rules_unchanged(self):
        self.install("--bootstrap", str(self.manifest))
        source = self.repo / "product-manager"
        metadata = source / "role.json"
        role = json.loads(metadata.read_text())
        role["scripts"] = ["kanban.py"]
        metadata.write_text(json.dumps(role))
        script = source / "scripts/kanban.py"
        script.parent.mkdir()
        script.write_text('print("board")\n')
        live_script = (self.home / self.skill).parent / "scripts/kanban.py"
        rules = self.home / self.rules
        changed_rules = rules.read_bytes() + b"# external rule\n"
        rules.write_bytes(changed_rules)
        scope = ("--role", "product-manager")
        self.install("--check", *scope, expected=1)
        self.assertFalse(live_script.parent.exists())
        self.install(*scope)
        self.assertEqual(live_script.read_bytes(), script.read_bytes())
        self.assertEqual(rules.read_bytes(), changed_rules)
        self.install("--check", *scope)
        self.install("--check", expected=2)
        role.pop("scripts")
        metadata.write_text(json.dumps(role))
        self.install("--check", *scope, expected=1)
        self.assertTrue(live_script.exists())
        self.install(*scope)
        self.assertFalse(live_script.exists())
        self.assertEqual(rules.read_bytes(), changed_rules)

    def test_upgrade_installs_and_removes_role_reference(self):
        self.install("--bootstrap", str(self.manifest))
        source = self.repo / "product-manager"
        metadata = source / "role.json"
        role = json.loads(metadata.read_text())
        role["references"] = ["checklist.md"]
        metadata.write_text(json.dumps(role))
        reference = source / "references/checklist.md"
        reference.parent.mkdir()
        reference.write_text("# 清单\n")
        live_reference = (self.home / self.skill).parent / "references/checklist.md"
        scope = ("--role", "product-manager")
        self.install("--check", *scope, expected=1)
        self.assertFalse(live_reference.parent.exists())
        self.install(*scope)
        self.assertEqual(live_reference.read_bytes(), reference.read_bytes())
        lock = json.loads((self.home / ".codex/agent-roles.lock.json").read_text())
        self.assertIn(".agents/skills/role-product-manager/references/checklist.md", lock["files"])
        self.install("--check", *scope)
        role.pop("references")
        metadata.write_text(json.dumps(role))
        self.install("--check", *scope, expected=1)
        self.install(*scope)
        self.assertFalse(live_reference.exists())

    def test_rejects_reference_names_outside_references_directory(self):
        self.install("--bootstrap", str(self.manifest))
        metadata = self.repo / "product-manager/role.json"
        role = json.loads(metadata.read_text())
        for name in ("../SKILL.md", "notes.txt", "sub/notes.md"):
            role["references"] = [name]
            metadata.write_text(json.dumps(role))
            output = self.install("--check", "--role", "product-manager", expected=2)
            self.assertIn("references", output)

    def test_codex_major_upgrade_requires_opt_in_and_backs_up(self):
        self.install("--bootstrap", str(self.manifest))
        for name in ("role.json", "SKILL.md", "agent.toml"):
            path = self.repo / "product-manager" / name
            path.write_bytes(path.read_bytes().replace(b"1.0.0", b"2.0.0"))
        before = (self.home / self.skill).read_bytes()
        output = self.install("--role", "product-manager", expected=2)
        self.assertIn("--upgrade-codex", output)
        self.install("--check", expected=2)
        self.install("--upgrade-codex", "--role", "product-manager", expected=2)
        self.install("--upgrade-codex", "--check", expected=1)
        self.assertEqual((self.home / self.skill).read_bytes(), before)
        self.install("--upgrade-codex")
        self.install("--check")
        self.assertEqual((self.home / self.skill).read_bytes(), before.replace(b"1.0.0", b"2.0.0"))
        backup, = (self.home / ".codex/agent-roles-backups").glob("codex-upgrade-*")
        self.assertEqual((backup / self.skill).read_bytes(), before)
        self.assertTrue((backup / ".codex/agent-roles.lock.json").exists())

    def test_codex_major_opt_in_does_not_override_managed_edits(self):
        self.install("--bootstrap", str(self.manifest))
        local = (self.home / self.skill).read_bytes() + b"local edit\n"
        (self.home / self.skill).write_bytes(local)
        self.install("--upgrade-codex", expected=2)
        self.assertEqual((self.home / self.skill).read_bytes(), local)

    def test_stops_on_managed_drift_and_backs_up_before_force(self):
        self.install("--bootstrap", str(self.manifest))
        config = self.home / self.config
        tampered = config.read_bytes().replace(b'label = "PM"', b'label = "changed"') + b"# external\n"
        config.write_bytes(tampered)
        result = self.install(expected=2)
        self.assertIn("preset-3", result)
        self.assertNotIn("private example", result)
        self.assertEqual(config.read_bytes(), tampered)
        self.install("--force")
        self.assertTrue(config.read_bytes().endswith(b"# external\n"))
        saved = list((self.home / ".codex/agent-roles-backups").glob("force-*/.codex/config.toml"))
        self.assertEqual([path.read_bytes() for path in saved], [tampered])
        self.install("--check")

    def test_detects_shared_file_changes_outside_markers(self):
        self.install("--bootstrap", str(self.manifest))
        config = self.home / self.config
        changed = config.read_bytes() + b"# unrelated change\n"
        config.write_bytes(changed)
        result = self.install("--check", expected=2)
        self.assertIn("整文件", result)
        self.install(expected=2)
        self.assertEqual(config.read_bytes(), changed)
        self.install("--force")
        self.assertEqual(config.read_bytes(), changed)
        self.install("--check")

    def prepare_new_role(self):
        self.install("--bootstrap", str(self.manifest))
        role = self.repo / "interaction-designer"
        role.mkdir()
        (role / "role.json").write_text(json.dumps({
            "id": "interaction-designer", "chinese_name": "交互设计师",
            "aliases": [], "version": "1.0.0",
        }))
        (role / "SKILL.md").write_bytes(
            b'---\nname: role-interaction-designer\ndescription: Design interactions\n'
            b'metadata:\n  version: "1.0.0"\n---\nRole skill\n'
        )
        (role / "agent.toml").write_bytes(
            b'# role-version: 1.0.0\nname = "interaction_designer"\n'
        )
        return role

    def test_registers_new_role_without_changing_existing_installation(self):
        source = self.prepare_new_role()
        new_skill = self.home / ".agents/skills/role-interaction-designer/SKILL.md"
        new_agent = self.home / ".codex/agents/interaction-designer.toml"
        lock = self.home / ".codex/agent-roles.lock.json"
        before = lock.read_bytes()
        options = ("--add-role", "interaction-designer")
        self.install("--check", *options, expected=1)
        self.assertFalse(new_skill.parent.exists())
        self.assertFalse(new_agent.exists())
        self.assertEqual(lock.read_bytes(), before)
        self.install(*options)
        self.assertEqual(new_skill.read_bytes(), (source / "SKILL.md").read_bytes())
        self.assertEqual(new_agent.read_bytes(), (source / "agent.toml").read_bytes())
        old_files = json.loads(before)["files"]
        new_files = json.loads(lock.read_bytes())["files"]
        self.assertEqual({path: new_files[path] for path in old_files}, old_files)
        self.assertEqual(len(new_files), len(old_files) + 2)
        self.install("--check")
        self.install("--check", "--role", "interaction-designer")

    def test_registration_refuses_to_overwrite_an_untracked_target(self):
        self.prepare_new_role()
        existing = self.home / ".codex/agents/interaction-designer.toml"
        existing.write_bytes(b'a locally managed agent\n')
        lock = self.home / ".codex/agent-roles.lock.json"
        before = lock.read_bytes()
        output = self.install("--add-role", "interaction-designer", expected=2)
        self.assertIn(str(existing.relative_to(self.home)), output)
        self.assertEqual(existing.read_bytes(), b'a locally managed agent\n')
        self.assertEqual(lock.read_bytes(), before)
        self.assertFalse((self.home / ".agents/skills/role-interaction-designer").exists())

    def test_named_role_can_install_global_rule_without_a_preset(self):
        source = self.prepare_new_role()
        meta = json.loads((source / "role.json").read_text())
        meta["global_rule"] = True
        (source / "role.json").write_text(json.dumps(meta))
        (source / "AGENTS.md").write_bytes(b"- Interaction Designer\n")
        config = self.home / self.config
        config_before = config.read_bytes()
        self.install("--add-role", "interaction-designer")
        self.assertEqual(config.read_bytes(), config_before)
        self.assertIn(b"- Interaction Designer\n", (self.home / self.rules).read_bytes())
        self.install("--check")

    def source_with_preset(self):
        source = self.prepare_new_role()
        meta = json.loads((source / "role.json").read_text())
        meta["preset"] = 4
        (source / "role.json").write_text(json.dumps(meta))
        (source / "AGENTS.md").write_bytes(b"- Interaction Designer\n")
        (source / "preset.toml").write_bytes(b'[tui.presets.4]\nlabel = "ID"\n')
        return source

    def test_registers_new_role_with_entrypoints_in_one_install(self):
        self.source_with_preset()
        config = self.home / self.config
        rules = self.home / self.rules
        lock = self.home / ".codex/agent-roles.lock.json"
        old_config, old_rules, old_lock = config.read_bytes(), rules.read_bytes(), lock.read_bytes()
        options = ("--add-role", "interaction-designer")
        self.install("--check", *options, expected=1)
        self.assertEqual(config.read_bytes(), old_config)
        self.assertEqual(rules.read_bytes(), old_rules)
        self.assertEqual(lock.read_bytes(), old_lock)
        self.install(*options)
        self.assertIn(b'[tui.presets.4]\nlabel = "ID"\n', config.read_bytes())
        self.assertIn(b'- Interaction Designer\n', rules.read_bytes())
        self.assertTrue(config.read_bytes().endswith(self.unmanaged))
        self.install("--check")
        backups = self.home / ".codex/agent-roles-backups"
        saved = list(backups.glob("entrypoints-*/.codex/config.toml"))
        self.assertEqual([path.read_bytes() for path in saved], [old_config])

    def test_new_role_with_entrypoints_rejects_shared_file_drift(self):
        self.source_with_preset()
        config = self.home / self.config
        changed = config.read_bytes() + b"# local edit\n"
        config.write_bytes(changed)
        result = self.install("--add-role", "interaction-designer", expected=2)
        self.assertIn(self.config, result)
        self.assertEqual(config.read_bytes(), changed)
        self.assertFalse((self.home / ".agents/skills/role-interaction-designer").exists())

    def release_new_role_with_entrypoints(self):
        source = self.prepare_new_role()
        self.install("--add-role", "interaction-designer")
        for name in ("role.json", "SKILL.md", "agent.toml"):
            p = source / name
            p.write_bytes(p.read_bytes().replace(b"1.0.0", b"1.1.0"))
        meta = json.loads((source / "role.json").read_text())
        meta["preset"] = 4
        (source / "role.json").write_text(json.dumps(meta))
        (source / "AGENTS.md").write_bytes(b"- Interaction Designer\n")
        (source / "preset.toml").write_bytes(b'[tui.presets.4]\nlabel = "ID"\n')
        return source

    def test_migrates_entrypoints_and_can_remove_them_on_rollback(self):
        source = self.release_new_role_with_entrypoints()
        lock = self.home / ".codex/agent-roles.lock.json"
        before = lock.read_bytes()
        rules = self.home / self.rules
        config = self.home / self.config
        old_rules, old_config = rules.read_bytes(), config.read_bytes()
        options = ("--role", "interaction-designer", "--migrate-entrypoints")
        self.install("--check", *options, expected=1)
        self.assertEqual(lock.read_bytes(), before)
        self.install(*options)
        self.assertEqual(
            rules.read_bytes(),
            old_rules + b'<!-- agent-roles:interaction-designer:begin -->\n'
            b'- Interaction Designer\n<!-- agent-roles:interaction-designer:end -->\n',
        )
        self.assertEqual(
            config.read_bytes(),
            old_config.replace(
                b'# agent-roles:preset-3:end\n',
                b'# agent-roles:preset-3:end\n# agent-roles:preset-4:begin\n'
                b'[tui.presets.4]\nlabel = "ID"\n# agent-roles:preset-4:end\n',
            ),
        )
        self.install("--check")
        for name in ("role.json", "SKILL.md", "agent.toml"):
            p = source / name
            p.write_bytes(p.read_bytes().replace(b"1.1.0", b"1.0.0"))
        meta = json.loads((source / "role.json").read_text())
        del meta["preset"]
        (source / "role.json").write_text(json.dumps(meta))
        self.install(*options)
        self.assertEqual(rules.read_bytes(), old_rules)
        self.assertEqual(config.read_bytes(), old_config)
        self.assertEqual(lock.read_bytes(), before)
        self.install("--check")

    def test_entrypoint_migration_refuses_shared_file_drift(self):
        self.release_new_role_with_entrypoints()
        config = self.home / self.config
        modified = config.read_bytes() + b"# another change\n"
        config.write_bytes(modified)
        lock = self.home / ".codex/agent-roles.lock.json"
        before = lock.read_bytes()
        result = self.install("--role", "interaction-designer", "--migrate-entrypoints", expected=2)
        self.assertIn(self.config, result)
        self.assertEqual(config.read_bytes(), modified)
        self.assertEqual(lock.read_bytes(), before)

    def test_bootstrap_rejects_changes_since_backup(self):
        config = self.home / self.config
        config.write_bytes(config.read_bytes() + b"# newer\n")
        self.install("--bootstrap", str(self.manifest), expected=2)
        self.assertNotIn(b"agent-roles:", config.read_bytes())


if __name__ == "__main__":
    unittest.main()
