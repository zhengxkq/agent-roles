#!/usr/bin/env python3
"""Plan, install or check standalone user-level role tools."""
import argparse
from pathlib import Path
import runpy
import sys

SOURCE = Path(__file__).resolve().parent
# Isolated Python does not add the script directory to sys.path.
LEGACY = runpy.run_path(str(SOURCE / "install.py"))
QUERY = runpy.run_path(str(SOURCE / "describe.py"))
InstallError = LEGACY["InstallError"]
RUNTIMES = ("describe.py", "role_result.py")


def release_targets(clients):
    targets = {}
    manifests = {client: {} for client in clients}
    for manifest in sorted(SOURCE.glob("*/role.json")):
        role = manifest.parent.name
        parts = LEGACY["load_role"](role, None)
        for client in clients:
            files = {}
            for part in parts:
                if part.key != "file":
                    continue
                if client == "codex":
                    rendered = LEGACY["codex_part"](part)
                    path, data = rendered.path, rendered.data
                elif part.path.startswith(".agents/skills/"):
                    path = part.path.replace(".agents/", ".claude/", 1)
                    data = part.data
                else:
                    continue
                targets[path] = data
                files[path] = LEGACY["digest"](data)
            manifests[client][role] = {"version": parts[0].version, "files": files}
    for runtime in RUNTIMES:
        targets[f'{QUERY["ROOT"]}/{runtime}'] = (SOURCE / runtime).read_bytes()
    for client, roles in manifests.items():
        if not roles:
            raise InstallError("源码未提供任何角色清单")
        targets[QUERY["inventory_path"](client)] = QUERY["json_bytes"]({"v": 1, "roles": roles})
    return targets


def plan(home, targets):
    originals, changes, conflicts = {}, {}, []
    for path, desired in targets.items():
        try:
            current = originals[path] = QUERY["read_file"](home, path)
        except (OSError, ValueError) as exc:
            conflicts.append({"path": str(home / path), "reason": str(exc)})
            continue
        if current is None:
            changes[path] = desired
        elif current != desired:
            conflicts.append({"path": str(home / path), "reason": "现有内容与发行内容不同"})
    return originals, changes, conflicts


def apply(home, originals, changes):
    # The existing writer stages files, rechecks originals, publishes without
    # overwriting newly appeared files and rolls back changes on exceptions.
    created = []
    try:
        for relative in changes:
            parent = (home / relative).parent
            missing = []
            while parent != home and not parent.exists():
                missing.append(parent)
                parent = parent.parent
            for directory in reversed(missing):
                directory.mkdir()
                created.append(directory)
        LEGACY["write_changes"](home, originals, changes, adding_role=True)
    except BaseException:
        for directory in reversed(created):
            try:
                directory.rmdir()
            except OSError as exc:
                print(exc, file=sys.stderr)
        raise


def doctor(home, clients):
    for runtime in RUNTIMES:
        installed = f'{QUERY["ROOT"]}/{runtime}'
        if QUERY["read_file"](home, installed) != (SOURCE / runtime).read_bytes():
            raise InstallError(f"运行入口缺失或与发行版不同：{home / installed}")
    descriptions = []
    for client in clients:
        roles = QUERY["read_inventory"](home, client)
        for role in sorted(roles):
            descriptions.append(QUERY["describe"](home, client, role, roles))
    return {"status": "ready", "roles": descriptions}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("plan", "install", "doctor"):
        subparser = commands.add_parser(command)
        subparser.add_argument("--client", action="append", choices=QUERY["CLIENTS"])
    args = parser.parse_args()
    clients = tuple(dict.fromkeys(args.client or QUERY["CLIENTS"]))
    try:
        home = QUERY["home_directory"]()
        if args.command == "doctor":
            result = doctor(home, clients)
        else:
            targets = release_targets(clients)
            # Lock the existing HOME inode, so even the write-side preflight
            # needs no lock file and serializes simultaneous installers.
            with LEGACY["installation_lock"](home, args.command == "plan"):
                originals, changes, conflicts = plan(home, targets)
                if args.command == "install" and not conflicts and changes:
                    apply(home, originals, changes)
            result = {
                "status": "conflict" if conflicts else "ready",
                "clients": clients,
                "create": sorted(changes),
                "reuse": sorted(path for path, data in originals.items() if data is not None and data == targets[path]),
                "conflicts": conflicts,
            }
        sys.stdout.buffer.write(QUERY["json_bytes"](result))
        return 2 if result["status"] == "conflict" else 0
    except (InstallError, KeyError, ValueError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
