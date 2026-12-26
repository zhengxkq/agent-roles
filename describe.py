#!/usr/bin/env python3
"""Read and verify the role inventory in HOME without source checkout access."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import sys

ROOT = ".local/share/agent-roles"
CLIENTS = ("codex", "claude")
ROLE = r"[a-z]+(?:-[a-z]+)+"
VERSION = r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}"
SHA256 = r"[0-9a-f]{64}"


def matches(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def reject_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"重复 JSON 键：{key}")
        result[key] = value
    return result


def load_json(data):
    return json.loads(data.decode("utf-8"), object_pairs_hook=reject_duplicate_keys)


def json_bytes(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def home_directory():
    home = Path(os.environ["HOME"])
    if not home.is_absolute():
        raise ValueError("HOME 必须为绝对路径")
    home = home.resolve(strict=True)
    if not home.is_dir():
        raise ValueError("HOME 必须为现有目录")
    return home


def read_file(home, relative):
    path = home
    segments = Path(relative).parts
    for index, segment in enumerate(segments, 1):
        path = path / segment
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            return None
        is_target = index == len(segments)
        if not (stat.S_ISREG(mode) if is_target else stat.S_ISDIR(mode)):
            raise ValueError(f"目标路径类型冲突：{path}")
    return path.read_bytes()


def skill_root(client, role):
    prefix = ".agents" if client == "codex" else ".claude"
    return f"{prefix}/skills/role-{role}"


def inventory_path(client):
    return f"{ROOT}/{client}.json"


def read_inventory(home, client):
    relative = inventory_path(client)
    data = read_file(home, relative)
    if data is None:
        raise ValueError(f"缺少角色安装清单：{home / relative}")
    manifest = load_json(data)
    if (type(manifest) is not dict or set(manifest) != {"v", "roles"}
            or type(manifest["v"]) is not int or manifest["v"] != 1
            or type(manifest["roles"]) is not dict or not manifest["roles"]
            or not all(matches(ROLE, role) for role in manifest["roles"])):
        raise ValueError(f"角色安装清单格式无效：{home / relative}")
    return manifest["roles"]


def describe(home, client, role, roles):
    if not matches(ROLE, role) or role not in roles:
        raise ValueError(f"角色未安装：{client}/{role}")
    entry = roles[role]
    if (type(entry) is not dict or set(entry) != {"version", "files"}
            or not matches(VERSION, entry["version"]) or type(entry["files"]) is not dict):
        raise ValueError(f"角色安装记录无效：{client}/{role}")

    root = skill_root(client, role)
    skill = f"{root}/SKILL.md"
    required = {skill}
    agent = f".codex/agents/{role}.toml"
    if client == "codex":
        required.add(agent)
    files = entry["files"]
    assets = rf"{re.escape(root)}/(?:scripts/[a-zA-Z0-9_-]+\.py|references/[a-zA-Z0-9_-]+\.md)"
    if required - files.keys() or any(
        (path not in required and not matches(assets, path)) or not matches(SHA256, digest)
        for path, digest in files.items()
    ):
        raise ValueError(f"角色文件清单无效：{client}/{role}")

    version = entry["version"]
    for path, expected in sorted(files.items()):
        data = read_file(home, path)
        if data is None or sha256(data).hexdigest() != expected:
            raise ValueError(f"角色文件缺失或摘要不符：{home / path}")
        if path == skill:
            header, separator, _ = data.partition(b"\n---\n")
            version_line = f'  version: "{version}"'.encode()
            if not separator or header.splitlines().count(version_line) != 1:
                raise ValueError(f"角色版本不符：{home / path}")
        if path == agent and not data.startswith(f"# role-version: {version}\n".encode()):
            raise ValueError(f"角色版本不符：{home / path}")
    return {
        "kind": "role.describe", "v": 1, "role": role, "client": client,
        "version": version, "content_sha256": sha256(json_bytes(files)).hexdigest(),
        "card": "role-run", "return_mode": "native_final",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client", required=True, choices=CLIENTS)
    parser.add_argument("--role", required=True)
    args = parser.parse_args()
    try:
        home = home_directory()
        roles = read_inventory(home, args.client)
        sys.stdout.buffer.write(json_bytes(describe(home, args.client, args.role, roles)))
    except (KeyError, ValueError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
