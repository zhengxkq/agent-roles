#!/usr/bin/env python3
"""将版本库中的角色安装到本机。支持 Python 3.9。"""
import argparse
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from typing import Optional


REPO = Path(__file__).resolve().parent
RULES = ".codex/AGENTS.md"
CONFIG = ".codex/config.toml"
LOCK = ".codex/agent-roles.lock.json"
HOOKS = ".codex/hooks.json"
HANDOFF_SCRIPT = ".codex/role-handoff/handoff.py"
HANDOFF_MANIFEST = ".codex/role-handoff/install.json"
CLAUDE_RULES = ".claude/CLAUDE.md"
CLAUDE_LOCK = ".claude/agent-roles.lock.json"
CLAUDE_MARKERS = (b"<!-- agent-roles:claude:begin -->\n", b"<!-- agent-roles:claude:end -->\n")
SEMVER = r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
ROLE_ID = r"[a-z]+(?:-[a-z]+)+"
ROLE_ASSET = re.compile(
    rf"\.agents/skills/role-{ROLE_ID}/(?:scripts/[a-zA-Z0-9_-]+\.py|references/[a-zA-Z0-9_-]+\.md)"
)
ASSET_KINDS = (("scripts", r"[a-zA-Z0-9_-]+\.py", "Python"), ("references", r"[a-zA-Z0-9_-]+\.md", "Markdown"))


class InstallError(Exception):
    pass


def digest(data):
    return sha256(data).hexdigest() if data is not None else None


@dataclass(frozen=True)
class Part:
    path: str
    key: str
    data: bytes
    version: Optional[str] = None
    role: Optional[str] = None

    def markers(self):
        prefix = (
            f"<!-- agent-roles:{self.key}:{{}} -->" if self.path == RULES
            else f"# agent-roles:{self.key}:{{}}"
        )
        return tuple((prefix.format(edge) + "\n").encode() for edge in ("begin", "end"))

    def wrap(self):
        if not self.data or not self.data.endswith(b"\n") or b"agent-roles:" in self.data:
            raise InstallError(f"{self.path} [{self.key}] 的源片段须以换行结尾并且不能包含管理标记")
        begin, end = self.markers()
        return begin + self.data + end

    def record(self):
        return {"version": self.version, "role": self.role, "sha256": digest(self.data)}


def source(relative, tag):
    if tag is None:
        return (REPO / relative).read_bytes()
    obj = f"refs/tags/{tag}:{relative}"
    result = subprocess.run(
        ["git", "show", obj], cwd=REPO, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )
    if result.returncode:
        raise InstallError(f"无法从标签 {tag} 读取 {relative}")
    return result.stdout


def load_role(role, tag):
    if not re.fullmatch(ROLE_ID, role):
        raise InstallError(f"角色 ID 无效：{role}")
    meta = json.loads(source(f"{role}/role.json", tag))
    version = meta["version"]
    if meta["id"] != role or not re.fullmatch(SEMVER, version):
        raise InstallError(f"{role}/role.json 的 ID 或版本无效")
    if tag and tag != f"{role}@{version}":
        raise InstallError(f"标签版本与 {role}/role.json 不一致")
    skill = source(f"{role}/SKILL.md", tag)
    agent = source(f"{role}/agent.toml", tag)
    header, separator, _ = skill.partition(b"\n---\n")
    version_field = f'metadata:\n  version: "{version}"'.encode()
    if (not skill.startswith(b"---\n") or not separator
            or header.split(b"\n").count(f"name: role-{role}".encode()) != 1
            or len(re.findall(rb"(?m)^" + re.escape(version_field) + rb"$", header)) != 1
            or not agent.startswith(f"# role-version: {version}\n".encode())):
        raise InstallError(f"{role} 的 SKILL.md 或 agent.toml 版本与 role.json 不一致")
    parts = [
        Part(f".agents/skills/role-{role}/SKILL.md", "file", skill, version, role),
        Part(f".codex/agents/{role}.toml", "file", agent, version, role),
    ]
    for kind, pattern, label in ASSET_KINDS:
        names = meta.get(kind, [])
        if not isinstance(names, list) or any(
            not isinstance(name, str) or not re.fullmatch(pattern, name) for name in names
        ):
            raise InstallError(f"{role} 的 {kind} 须列出 {kind}/ 内的 {label} 文件名")
        for name in names:
            asset = source(f"{role}/{kind}/{name}", tag)
            parts.append(Part(f".agents/skills/role-{role}/{kind}/{name}", "file", asset, version, role))
    # Historical tags used the preset field to declare a global role rule.
    if meta.get("global_rule") or "preset" in meta:
        entries = source(f"{role}/AGENTS.md", tag)
        parts.append(Part(RULES, role, entries, version, role))
    # Keep legacy source compatibility without restoring retired shortcuts from tags.
    if "preset" in meta and tag is None:
        preset = meta["preset"]
        if type(preset) is not int or preset < 1:
            raise InstallError(f"{role} 的 preset 编号无效")
        stanza = source(f"{role}/preset.toml", tag)
        if not stanza.startswith(f"[tui.presets.{preset}]\n".encode()):
            raise InstallError(f"{role} 的 preset.toml 表头与 role.json 不一致")
        parts.append(Part(CONFIG, f"preset-{preset}", stanza, version, role))
    return parts


def native_child_boundary():
    intro = source("AGENTS.fragment.md", None).decode()
    rules = [line for line in intro.splitlines() if line.startswith("Codex 原生子智能体")]
    if len(rules) != 1:
        raise InstallError("需要唯一的 Codex 原生子智能体规则")
    return rules[0]


def codex_part(part):
    """Render current Codex instructions; tags and the Claude target stay byte-exact."""
    if part.path.startswith(".codex/agents/") and part.path.endswith(".toml"):
        opening = b'developer_instructions = """\n'
        if opening in part.data:
            rule = json.dumps(native_child_boundary(), ensure_ascii=False)[1:-1].encode()
            return replace(part, data=part.data.replace(opening, opening + rule + b"\n", 1))
    if part.key != "file" or not part.path.endswith(".md"):
        return part
    text = part.data.decode().replace("~/.claude/skills/", "~/.agents/skills/")
    if part.path.endswith("/role-engineering-lead/references/task-card.md"):
        start = text.index("## 消息投递\n")
        end = text.index("## 同一轮的交接\n", start)
        dispatch = (REPO / "codex-dispatch.md").read_text().rstrip()
        dispatch = dispatch.replace("{{native_child_boundary}}", native_child_boundary())
        text = text[:start] + dispatch + "\n\n" + text[end:]
        text = re.sub(r"(?m)^- `card_check.py usage .*?\n", "", text)
    text = text.replace("先读 `orca skills get orchestration`", "先读任务卡「消息投递」，用当前可用的原生子智能体工具")
    text = text.replace("在 Orca 里按阶段使用", "按阶段使用")
    text = text.replace("`worker_done`", "「最终回复」").replace("worker_done", "「最终回复」")
    text = text.replace("`ask`", "「阻塞反馈」")
    if part.path.endswith("/role-chief-executive/SKILL.md"):
        text = re.sub(r"否则在获准的工作区用 Orca .*?的 worker。", "否则提供给顶层阿程的短交接，不额外派一层管理者。", text)
    if any(token in text for token in ("`orca ", "`worker-start`", "`agent launch`", "~/.claude/")):
        raise InstallError(f"Codex 文档仍引用其他客户端：{part.path}")
    return replace(part, data=text.encode())


def load_parts(role, tag):
    if role:
        parts = load_role(role, tag)
        return parts if tag else [codex_part(part) for part in parts]
    parts = [Part(RULES, "intro", source("AGENTS.fragment.md", None))]
    for path in sorted(REPO.glob("*/role.json")):
        parts.extend(codex_part(part) for part in load_role(path.parent.name, None))
    return parts


def major(version):
    return int(version.split(".", 1)[0])


def refuse_codex_major(parts, lock_files):
    for part in parts:
        if part.key != "file" or not part.path.endswith("/SKILL.md"):
            continue
        record = lock_files.get(part.path, {}).get("parts", {}).get("file")
        if record and major(part.version) > major(record["version"]):
            raise InstallError(
                f"Codex 跨大版本：{part.role} 源版本 {part.version}，已装 {record['version']}。"
                "请先用 --upgrade-codex --check 核对全量变更，确认后去掉 --check。"
            )


def read(path):
    if path.is_symlink():
        raise InstallError(f"目标是符号链接：{path}")
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def match_once(data, token, label):
    pattern = rb"(?m)^" + re.escape(token)
    matches = list(re.finditer(pattern, data))
    if len(matches) != 1:
        raise InstallError(f"{label} 的定位内容缺失或重复")
    return matches[0]


def block_slice(data, part, bootstrap):
    label = f"{part.path} [{part.key}]"
    begin, end = part.markers()
    if bootstrap:
        if begin in data or end in data:
            raise InstallError(f"{label} 已有管理标记")
        match = match_once(data, part.data, label)
        return match.start(), match.end(), part.data
    first = match_once(data, begin, label)
    last = match_once(data, end, label)
    managed = data[first.end():last.start()]
    if first.end() > last.start() or re.search(rb"(?m)^(?:<!-- |# )agent-roles:", managed):
        raise InstallError(f"{label} 的管理标记顺序异常或有嵌套")
    return first.start(), last.end(), managed


def verify_bootstrap(manifest, originals):
    hashes = {}
    for line in manifest.read_text().splitlines():
        value, relative = line.split("  ", 1)
        hashes[relative] = value
    if hashes.keys() != originals.keys():
        raise InstallError("首次迁移清单与目标文件集不一致")
    for relative, data in originals.items():
        if hashes[relative] != digest(data):
            raise InstallError(f"备份后目标已变化：{relative}，预期 {hashes[relative]}，实际 {digest(data)}")


def installed_parts(lock_files, role):
    return {
        (path, key)
        for path, info in lock_files.items()
        for key, record in info["parts"].items()
        if role is None or record["role"] == role
    }


def verify_topology(lock_files, parts, role):
    installed = installed_parts(lock_files, role)
    desired = {(part.path, part.key) for part in parts}
    if installed != desired:
        raise InstallError("管理范围与锁文件不一致，请先迁移角色或快捷入口的增删")


def plan_role_update(home, parts, lock_files, role):
    installed = installed_parts(lock_files, role)
    desired = {(part.path, part.key) for part in parts}
    asset_changes = {
        (path, key) for path, key in installed ^ desired
        if key == "file" and ROLE_ASSET.fullmatch(path)
    }
    if (installed ^ desired) - asset_changes:
        raise InstallError("管理范围与锁文件不一致，请先迁移角色或快捷入口的增删")
    retained = [part for part in parts if (part.path, part.key) in installed]
    shared_hashes = {path: lock_files[path]["sha256"] for path in (RULES, CONFIG) if path in lock_files}
    originals, changes, drift = plan(home, retained, lock_files, None)
    if role:
        for path, previous in shared_hashes.items():
            if path in originals and path not in changes and digest(originals[path]) != previous:
                drift = [item for item in drift if not item.startswith(f"{path} [整文件]")]
                lock_files[path]["sha256"] = previous
                print(f"{path} 存在本次角色更新之外的变化，保留文件和原锁记录", file=sys.stderr)
    by_path = {part.path: part for part in parts}
    for path, key in sorted(asset_changes):
        parent = (home / path).parent
        if parent != parent.resolve():
            raise InstallError(f"目标父目录含符号链接：{parent}")
        previous = originals[path] = read(home / path)
        if path in by_path:
            if previous is not None:
                raise InstallError(f"新增技能附件目标已存在：{path}")
            part = by_path[path]
            changes[path] = part.data
            lock_files[path] = {"sha256": digest(part.data), "parts": {key: part.record()}}
        else:
            expected = lock_files[path]["sha256"]
            if digest(previous) != expected:
                raise InstallError(f"待移除技能附件已偏离锁文件：{path}")
            changes[path] = None
            del lock_files[path]
    return originals, changes, drift


def plan_new_role(home, parts, lock_files):
    originals = {}
    changes = {}
    for part in parts:
        path = part.path
        if path in (RULES, CONFIG):
            originals[path] = read_locked_entrypoint(home, path, lock_files)
            records = lock_files[path]["parts"]
            changes[path] = insert_entrypoint(originals[path], part, records)
            records[part.key] = part.record()
            lock_files[path]["sha256"] = digest(changes[path])
        else:
            if path in lock_files or read(home / path) is not None:
                raise InstallError(f"新增角色的目标已存在：{path}")
            originals[path] = None
            changes[path] = part.data
            lock_files[path] = {"sha256": digest(part.data), "parts": {part.key: part.record()}}
    return originals, changes


def plan(home, parts, lock_files, manifest):
    paths = {part.path for part in parts}
    originals = {path: read(home / path) for path in paths}
    if manifest:
        verify_bootstrap(manifest, originals)
    replacements = originals.copy()
    drift = []
    if not manifest:
        for path in sorted(paths.intersection({RULES, CONFIG})):
            old_hash = lock_files[path]["sha256"]
            actual = digest(originals[path])
            if actual != old_hash:
                drift.append(f"{path} [整文件] SHA-256 {old_hash} → {actual or '文件缺失'}")
    for part in parts:
        is_block = part.path in (RULES, CONFIG)
        data = replacements[part.path]
        if is_block:
            if data is None:
                raise InstallError(f"共享文件缺失：{part.path}")
            start, end, current = block_slice(data, part, manifest is not None)
            replacements[part.path] = data[:start] + part.wrap() + data[end:]
        else:
            current = data
            replacements[part.path] = part.data
        if not manifest:
            old_hash = lock_files[part.path]["parts"][part.key]["sha256"]
            actual = digest(current)
            if old_hash != actual:
                drift.append(f"{part.path} [{part.key}] SHA-256 {old_hash} → {actual or '文件缺失'}")
        lock_files.setdefault(part.path, {"parts": {}})["parts"][part.key] = part.record()
    for path, data in replacements.items():
        lock_files[path]["sha256"] = digest(data)
    changed = {path: data for path, data in replacements.items() if data != originals[path]}
    return originals, changed, drift


def insert_entrypoint(data, part, records):
    if part.key in records:
        raise InstallError(f"{part.path} 已登记入口 {part.key}")
    if part.path == CONFIG:
        number = part.key.removeprefix("preset-").encode()
        keys = [rb"""(?:%s|"%s"|'%s')""" % (key, key, key) for key in (b"tui", b"presets", number)]
        table = rb"(?m)^[ \t]*\[\[?[ \t]*" + rb"[ \t]*\.[ \t]*".join(keys)
        if re.search(table + rb"[ \t]*[.\]]", data):
            raise InstallError(f"{part.path} 的 preset {number.decode()} 已存在")
    if any(marker in data for marker in part.markers()):
        raise InstallError(f"{part.path} 存在未登记的入口标记 {part.key}")
    if not records:
        raise InstallError(f"{part.path} 缺少可定位的已有入口标记")
    offset = max(
        match_once(data, Part(part.path, key, b"").markers()[1], f"{part.path} [{key}]").end()
        for key in records
    )
    return data[:offset] + part.wrap() + data[offset:]


def read_locked_entrypoint(home, path, lock_files):
    if path not in lock_files:
        raise InstallError(f"{path} 尚未登记，无法定位角色入口")
    data = read(home / path)
    expected = lock_files[path]["sha256"]
    if data is None or digest(data) != expected:
        raise InstallError(f"{path} [整文件] SHA-256 {expected} → {digest(data) or '文件缺失'}")
    return data


def plan_entrypoints(home, parts, lock_files, role):
    installed = installed_parts(lock_files, role)
    desired = {(part.path, part.key): part for part in parts}
    shared = {RULES, CONFIG}
    if not installed or any(path not in shared for path, _ in installed ^ desired.keys()):
        raise InstallError("只能迁移已安装角色的全局规则和快捷入口")
    adding = desired.keys() - installed
    removing = installed - desired.keys()
    paths = {path for path, _ in adding | removing}
    snapshots = {path: read_locked_entrypoint(home, path, lock_files) for path in paths}

    retained = [part for key, part in desired.items() if key in installed]
    originals, changes, drift = plan(home, retained, lock_files, None)
    originals.update(snapshots)
    if drift:
        return originals, changes, drift
    for path in sorted(paths):
        data = changes.get(path, snapshots[path])
        info = lock_files[path]
        records = info["parts"]
        for key in sorted(key for candidate, key in adding if candidate == path):
            part = desired[path, key]
            data = insert_entrypoint(data, part, records)
            records[key] = part.record()
        for key in sorted(key for candidate, key in removing if candidate == path):
            start, end, _ = block_slice(data, Part(path, key, b""), False)
            data = data[:start] + data[end:]
            del records[key]
        if records:
            info["sha256"] = digest(data)
        else:
            del lock_files[path]
        changes[path] = data
    return originals, changes, drift


@contextmanager
def installation_lock(directory, check):
    fd = os.open(directory, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_SH if check else fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def backup(home, snapshots, prefix="force"):
    base = home / ".codex/agent-roles-backups"
    base.mkdir(mode=0o700, exist_ok=True)
    # mkdtemp also ensures a private directory and a unique name for close calls.
    stamp = datetime.now().astimezone().strftime("%Y%m%dT%H%M%S%z")
    root = Path(tempfile.mkdtemp(prefix=f"{prefix}-{stamp}-", dir=base))
    hashes = {}
    for relative, data in snapshots.items():
        hashes[relative] = digest(data)
        if data is not None:
            dst = root / relative
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(home / relative, dst)
            if dst.read_bytes() != data:
                raise InstallError(f"做强制备份时文件发生变化：{relative}")
    (root / "SHA256.json").write_text(json.dumps(hashes, indent=2, sort_keys=True) + "\n")
    print(f"覆盖前备份：{root}")


def stage(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".agent-roles-", delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            if path.exists():
                shutil.copystat(path, temp)
                os.utime(temp, None)
            elif path.name != Path(LOCK).name:
                temp.chmod(0o644)
            os.fsync(stream.fileno())
        except BaseException:
            temp.unlink()
            raise
    return temp


def write_changes(home, originals, changes, adding_role=False):
    staged = {}
    applied = []
    created_dirs = []
    completed = False
    try:
        for relative, data in changes.items():
            path = home / relative
            if data is not None and (adding_role or ROLE_ASSET.fullmatch(relative)) and not path.parent.exists():
                path.parent.mkdir()
                created_dirs.append(path.parent)
            staged[relative] = stage(path, data) if data is not None else None
        for relative, previous in originals.items():
            if read(home / relative) != previous:
                raise InstallError(f"安装期间目标已变化：{relative}")
        for relative, temp in staged.items():
            path = home / relative
            if read(path) != originals[relative]:
                raise InstallError(f"覆盖前目标已变化：{relative}")
            if temp is None:
                path.unlink()
            elif originals[relative] is None and (adding_role or ROLE_ASSET.fullmatch(relative)):
                os.link(temp, path)
            else:
                os.replace(temp, path)
            applied.append(relative)
        completed = True
    except BaseException:
        for relative in reversed(applied):
            path = home / relative
            if read(path) != changes[relative]:
                print(f"恢复时发现外部修改，请检查：{relative}", file=sys.stderr)
                continue
            try:
                previous = originals[relative]
                if previous is None:
                    path.unlink(missing_ok=True)
                else:
                    os.replace(stage(path, previous), path)
            except OSError:
                print(f"恢复失败，请检查：{relative}", file=sys.stderr)
        raise
    finally:
        for temp in staged.values():
            if temp is not None:
                temp.unlink(missing_ok=True)
        if not completed:
            for directory in reversed(created_dirs):
                try:
                    directory.rmdir()
                except OSError:
                    print(f"新增目录未清理，请检查：{directory}", file=sys.stderr)


def install(args):
    home = args.home.resolve()
    parts = load_parts(args.add_role or args.role, args.from_tag)
    if len({(part.path, part.key) for part in parts}) != len(parts):
        raise InstallError("管理范围重复，请检查角色或 preset 编号")
    for part in parts:
        parent = (home / part.path).parent
        if parent != parent.resolve():
            raise InstallError(f"目标父目录含符号链接：{parent}")
    with installation_lock(home / ".codex", args.check):
        old_lock = read(home / LOCK)
        if args.bootstrap:
            if old_lock is not None:
                raise InstallError("锁文件已存在，首次迁移模式不能重复运行")
            files = {}
        else:
            if old_lock is None:
                raise InstallError("缺少锁文件，首次迁移须提供 --bootstrap SHA256.before")
            lock = json.loads(old_lock)
            if lock["schema"] != 1:
                raise InstallError("锁文件格式版本不支持")
            files = lock["files"]
        if not args.from_tag and not args.bootstrap and not args.upgrade_codex:
            refuse_codex_major(parts, files)
        if args.add_role:
            originals, changes = plan_new_role(home, parts, files)
            drift = []
        elif args.migrate_entrypoints:
            originals, changes, drift = plan_entrypoints(home, parts, files, args.role)
        elif args.bootstrap:
            originals, changes, drift = plan(home, parts, files, args.bootstrap)
        else:
            originals, changes, drift = plan_role_update(home, parts, files, args.role)
        if drift:
            print("发现已安装内容偏离锁文件：\n" + "\n".join(drift), file=sys.stderr)
            if not args.force:
                return 2
        if args.check:
            for relative in sorted(changes):
                print(f"待同步：{relative}")
            if not changes:
                print(f"检查通过，{len(originals)} 个目标文件的受管内容已同步")
            return int(bool(changes))

        lock_bytes = (json.dumps({"schema": 1, "files": files}, indent=2, sort_keys=True,
                                 ensure_ascii=False) + "\n").encode()
        originals[LOCK] = old_lock
        if lock_bytes != old_lock:
            changes[LOCK] = lock_bytes
        if changes and args.upgrade_codex:
            backup(home, originals, prefix="codex-upgrade")
        elif changes and (args.force or any(data is None for data in changes.values())):
            backup(home, originals, prefix="force" if args.force else "role-scripts")
        adds_entrypoints = args.add_role and any(path in (RULES, CONFIG) for path in changes)
        if changes and (args.migrate_entrypoints or adds_entrypoints):
            backup(home, originals, prefix="entrypoints")
        write_changes(home, originals, changes, adding_role=bool(args.add_role))
        print(f"已同步 {len(originals) - 1} 个目标文件，锁文件：{home / LOCK}")
        return 0


def install_handoff(args):
    home = args.home.resolve()
    command = f"/usr/bin/python3 -B {shlex.quote(str(home / HANDOFF_SCRIPT))} stop"
    handler = {"type": "command", "command": command, "timeout": 1,
               "statusMessage": "登记角色交接"}
    group = {"hooks": [handler]}
    with installation_lock(home / ".codex", args.check):
        if (home / HANDOFF_SCRIPT).parent.is_symlink():
            raise InstallError("交接目录是符号链接")
        paths = (HOOKS, HANDOFF_SCRIPT, HANDOFF_MANIFEST)
        original = {path: read(home / path) for path in paths}
        before = original[HOOKS]
        updated = append_handoff_hook(before, group)
        script = (REPO / "role-handoff/handoff.py").read_bytes()
        previous = original[HANDOFF_MANIFEST]
        if previous:
            recorded = json.loads(previous)["script_sha256"]
            if recorded != digest(original[HANDOFF_SCRIPT]):
                raise InstallError("已安装的交接脚本偏离安装记录")
        elif original[HANDOFF_SCRIPT] is not None:
            raise InstallError("交接脚本已存在但未登记")
        manifest = {
            "hooks_before_sha256": digest(before),
            "hooks_after_sha256": digest(updated),
            "script_sha256": digest(script),
        }
        if before == updated and previous:
            previous_manifest = json.loads(previous)
            if previous_manifest["hooks_after_sha256"] == digest(updated):
                manifest["hooks_before_sha256"] = previous_manifest["hooks_before_sha256"]
        encoded = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode()
        desired = {HANDOFF_SCRIPT: script, HOOKS: updated, HANDOFF_MANIFEST: encoded}
        changes = {path: value for path, value in desired.items() if value != original[path]}
        if args.check:
            print("待同步：" + "、".join(changes) if changes else "角色交接安装检查通过")
            return int(bool(changes))
        if changes:
            backup(home, {path: original[path] for path in paths}, prefix="handoff")
            (home / HANDOFF_SCRIPT).parent.mkdir(mode=0o700, exist_ok=True)
            write_changes(home, original, changes)
        print(f"交接安装记录：{home / HANDOFF_MANIFEST}")
        return 0


def append_handoff_hook(before, group):
    if before is None:
        return (json.dumps({"hooks": {"Stop": [group]}}, ensure_ascii=False, indent=2) + "\n").encode()
    raw = before.decode()
    parsed = json.loads(raw)
    stop = parsed["hooks"].setdefault("Stop", [])
    handler = group["hooks"][0]
    matching = [
        item for entry in stop for item in entry["hooks"]
        if item.get("statusMessage") == handler["statusMessage"]
        or item.get("command") == handler["command"]
    ]
    if matching:
        if matching != [handler]:
            raise InstallError("已有角色交接 hook 与安装定义不符")
        return before
    stop.append(group)
    decoder = json.JSONDecoder()
    stops = list(re.finditer(r'"Stop"\s*:\s*(?=\[)', raw))
    if len(stops) == 1:
        start = stops[0].end()
        old_items, end = decoder.raw_decode(raw, start)
        chunk = json.dumps(group, ensure_ascii=False)
        # Insert before the original trailing whitespace and closing bracket.
        offset = len(raw[:end - 1].rstrip())
        new = raw[:offset] + ("," if old_items else "") + "\n      " + chunk + raw[offset:]
    elif not stops and len(list(re.finditer(r'"hooks"\s*:\s*(?=\{)', raw))) == 1:
        start = re.search(r'"hooks"\s*:\s*(?=\{)', raw).end()
        events, end = decoder.raw_decode(raw, start)
        offset = len(raw[:end - 1].rstrip())
        new = (raw[:offset] + ("," if events else "") + '\n    "Stop": '
               + json.dumps([group], ensure_ascii=False) + raw[offset:])
    else:
        raise InstallError("无法唯一定位 hooks.json 的 Stop 数组")
    if json.loads(new) != parsed:
        raise InstallError("交接 hook 安装改变了现有配置")
    return new.encode()


def claude_targets():
    files = {}
    roles = []
    for path in sorted(REPO.glob("*/role.json")):
        role = path.parent.name
        meta = json.loads(path.read_bytes())
        roles.append(meta)
        for part in load_role(role, None):
            if part.path.startswith(".agents/skills/"):
                relative = ".claude/skills/" + part.path[len(".agents/skills/"):]
                files[relative] = {"data": part.data, "version": part.version, "role": role}
    lines = [(REPO / "CLAUDE.fragment.md").read_text().rstrip("\n"), ""]
    for meta in roles:
        names = [meta["chinese_name"]]
        for alias in meta.get("aliases", []):
            inside = "（" in meta["chinese_name"] and alias in meta["chinese_name"]
            if alias not in names and not inside and not re.fullmatch(r"[A-Z][a-z]*(?:[A-Z][a-z]+)+", alias):
                names.append(alias)
        names = "、".join(names)
        lines.append(f"- **{meta.get('display_name', meta['id'])}**（{names}）：`role-{meta['id']}`")
    block = ("\n".join(lines) + "\n").encode()
    if b"agent-roles:" in block:
        raise InstallError("CLAUDE.fragment.md 不能包含管理标记")
    return files, block


def claude_rules_slice(data):
    begin, end = CLAUDE_MARKERS
    if data is None or (data.count(begin), data.count(end)) == (0, 0):
        return None
    if data.count(begin) != 1 or data.count(end) != 1 or data.index(begin) > data.index(end):
        raise InstallError(f"{CLAUDE_RULES} 的管理标记缺失、重复或顺序异常")
    start = data.index(begin)
    stop = data.index(end) + len(end)
    return start, stop, data[start + len(begin):data.index(end)]


def install_claude(args):
    home = args.home.resolve()
    files, block = claude_targets()
    (home / ".claude").mkdir(exist_ok=True)
    with installation_lock(home / ".claude", args.check):
        old_lock = read(home / CLAUDE_LOCK)
        lock = json.loads(old_lock) if old_lock else {"schema": 1, "files": {}, "rules_sha256": None}
        if lock.get("schema") != 1:
            raise InstallError("Claude 锁文件格式版本不支持")
        recorded = lock["files"]
        drift = []
        originals = {}
        changes = {}
        for relative in sorted(set(files) | set(recorded)):
            path = home / relative
            if path.parent.exists() and path.parent != path.parent.resolve():
                raise InstallError(f"目标父目录含符号链接：{path.parent}")
            current = originals[relative] = read(path)
            expected = recorded.get(relative, {}).get("sha256")
            if digest(current) != expected:
                drift.append(f"{relative} SHA-256 {expected or '未登记'} → {digest(current) or '文件缺失'}")
            desired = files.get(relative, {}).get("data")
            if desired != current:
                changes[relative] = desired
        rules = originals[CLAUDE_RULES] = read(home / CLAUDE_RULES)
        found = claude_rules_slice(rules)
        if found is None:
            if lock["rules_sha256"]:
                drift.append(f"{CLAUDE_RULES} 受管段落缺失")
            updated = (rules or b"").rstrip(b"\n") + (b"\n\n" if rules else b"")
            updated += CLAUDE_MARKERS[0] + block + CLAUDE_MARKERS[1]
        else:
            start, stop, managed = found
            if digest(managed) != lock["rules_sha256"]:
                drift.append(f"{CLAUDE_RULES} 受管段落 SHA-256 {lock['rules_sha256'] or '未登记'} → {digest(managed)}")
            updated = rules[:start] + CLAUDE_MARKERS[0] + block + CLAUDE_MARKERS[1] + rules[stop:]
        if updated != rules:
            changes[CLAUDE_RULES] = updated
        if drift:
            print("发现 Claude 目标偏离锁文件：\n" + "\n".join(drift), file=sys.stderr)
            if not args.force:
                return 2
        if args.check:
            for relative in sorted(changes):
                print(f"待同步：{relative}" + ("（移除）" if changes[relative] is None else ""))
            if not changes:
                print(f"检查通过，{len(files)} 个技能文件和 {CLAUDE_RULES} 受管段落已同步")
            return int(bool(changes))
        new_lock = {
            "schema": 1,
            "files": {
                relative: {"sha256": digest(info["data"]), "version": info["version"], "role": info["role"]}
                for relative, info in sorted(files.items())
            },
            "rules_sha256": digest(block),
        }
        lock_bytes = (json.dumps(new_lock, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()
        if lock_bytes != old_lock:
            changes[CLAUDE_LOCK] = lock_bytes
            originals[CLAUDE_LOCK] = old_lock
        if not changes:
            print("Claude 目标已同步，无需写入")
            return 0
        claude_backup(home, originals)
        for relative, data in changes.items():
            path = home / relative
            if read(path) != originals[relative]:
                raise InstallError(f"安装期间目标已变化：{relative}")
            if data is None:
                path.unlink(missing_ok=True)
                skills = home / ".claude/skills"
                for parent in (path.parent, path.parent.parent):
                    if parent != skills and parent.is_relative_to(skills):
                        try:
                            parent.rmdir()
                        except OSError:
                            pass
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            os.replace(stage(path, data), path)
        print(f"已同步 {len(changes)} 个 Claude 目标文件，锁文件：{home / CLAUDE_LOCK}")
        return 0


def claude_backup(home, snapshots):
    base = home / ".claude/agent-roles-backups"
    base.mkdir(mode=0o700, exist_ok=True)
    stamp = datetime.now().astimezone().strftime("%Y%m%dT%H%M%S%z")
    root = Path(tempfile.mkdtemp(prefix=f"claude-{stamp}-", dir=base))
    hashes = {}
    for relative, data in snapshots.items():
        hashes[relative] = digest(data)
        if data is not None:
            dst = root / relative
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(data)
    (root / "SHA256.json").write_text(json.dumps(hashes, indent=2, sort_keys=True) + "\n")
    print(f"写入前备份：{root}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="只检查，不写入")
    parser.add_argument("--force", action="store_true", help="先备份，再覆盖受管内容")
    parser.add_argument("--target", choices=("codex", "claude"), default="codex",
                        help="codex 装到 ~/.agents 与 ~/.codex；claude 装到 ~/.claude")
    parser.add_argument("--upgrade-codex", action="store_true", help="显式允许全量升级 Codex 大版本，写入前备份")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--role", help="只安装指定角色")
    selection.add_argument("--add-role", help="登记新角色及其全局规则和快捷入口")
    selection.add_argument("--handoff", action="store_true", help="安装角色交接脚本及 Stop hook")
    parser.add_argument("--migrate-entrypoints", action="store_true", help="为已安装角色增删全局规则和快捷入口")
    parser.add_argument("--from-tag", help="从本地标签安装指定角色")
    parser.add_argument("--bootstrap", type=Path, metavar="SHA256.before", help="用迁移清单初始化")
    parser.add_argument("--home", type=Path, default=Path.home(), help="目标用户目录，默认当前用户")
    args = parser.parse_args()
    if args.upgrade_codex and (args.target != "codex" or args.role or args.add_role or args.handoff
                               or args.from_tag or args.bootstrap or args.migrate_entrypoints):
        parser.error("--upgrade-codex 仅用于已安装的 Codex 全量升级")
    if args.target == "claude" and (args.role or args.add_role or args.handoff or args.from_tag
                                    or args.bootstrap or args.migrate_entrypoints):
        parser.error("--target claude 每次同步全部角色，只能和 --check、--force、--home 搭配")
    if args.handoff and (args.bootstrap or args.force or args.from_tag or args.migrate_entrypoints):
        parser.error("--handoff 可以和 --check、--home 搭配")
    if args.check and args.force:
        parser.error("--check 与 --force 不能同时使用")
    if args.add_role and (args.bootstrap or args.force or args.from_tag):
        parser.error("--add-role 可以和 --check 搭配")
    if args.migrate_entrypoints and (not args.role or args.force or args.bootstrap):
        parser.error("--migrate-entrypoints 需要 --role，可以和 --check 或 --from-tag 搭配")
    if args.bootstrap and (args.role or args.force or args.from_tag):
        parser.error("--bootstrap 只支持全量迁移，可以和 --check 搭配")
    if args.from_tag and (not args.role or not re.fullmatch(rf"{ROLE_ID}@{SEMVER}", args.from_tag)):
        parser.error("--from-tag 需要合法的「角色@版本」和 --role")
    try:
        if args.target == "claude":
            return install_claude(args)
        return install_handoff(args) if args.handoff else install(args)
    except InstallError as exc:
        print(f"安装停止：{exc}", file=sys.stderr)
    except (OSError, KeyError, TypeError, AttributeError, ValueError) as exc:
        reason = exc.strerror if isinstance(exc, OSError) else "输入或锁文件格式无效"
        print(f"安装停止：{reason}（{type(exc).__name__}）", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
