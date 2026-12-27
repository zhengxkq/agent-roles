"""Validate role.result or adapt a direct child's verified native final reply.

The caller owns provenance checks. This module does not read evidence, write
receipts or grant authority.
"""
import json
import re

ID = r"[A-Za-z0-9][A-Za-z0-9_.-]*"
ROLE = r"[a-z]+(?:-[a-z]+)+"
REF = rf"{ID}(?:/{ID})*"
DIGEST = r"[0-9a-f]{64}"
STATUSES = ("passed", "failed", "changes_requested", "unknown")
CONTEXT = {"role", "work_id", "observation_id", "fingerprint", "review", "evidence"}
CONCLUSION = {"status", "open_fixes"}


def object_with(value, keys):
    if type(value) is not dict or set(value) != keys:
        raise ValueError(f"需要且仅允许字段 {', '.join(sorted(keys))}")


def unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError(f"重复 JSON 键：{key}")
        value[key] = item
    return value


def pattern(value, regex, label):
    if type(value) is not str or re.fullmatch(regex, value) is None:
        raise ValueError(f"{label} 格式无效")


def validate(result):
    """Check the full v1 shape and conclusion semantics, without trusting it."""
    object_with(result, CONTEXT | CONCLUSION | {"kind", "v"})
    if result["kind"] != "role.result" or type(result["v"]) is not int or result["v"] != 1:
        raise ValueError("role.result 格式版本不支持")
    pattern(result["role"], ROLE, "role")
    for key in ("work_id", "observation_id", "review"):
        pattern(result[key], ID, key)
    pattern(result["fingerprint"], DIGEST, "fingerprint")
    evidence = result["evidence"]
    object_with(evidence, {"ref", "sha256"})
    pattern(evidence["ref"], REF, "evidence.ref")
    pattern(evidence["sha256"], DIGEST, "evidence.sha256")
    status = result["status"]
    if status not in STATUSES:
        raise ValueError("status 无效")
    fixes = result["open_fixes"]
    if type(fixes) is not list:
        raise ValueError("open_fixes 须为数组")
    for fix in fixes:
        pattern(fix, ID, "open_fixes")
    if len(set(fixes)) != len(fixes):
        raise ValueError("open_fixes 含重复项")
    if status == "passed" and fixes:
        raise ValueError("通过时不能仍有必改问题")
    if status == "changes_requested" and (
        result["role"] != "code-reviewer" or result["review"] != "code-review" or not fixes
    ):
        raise ValueError("仅代码评审可要求返修，且须列出必改问题")
    if status == "failed" and not fixes:
        raise ValueError("失败须列出问题编号")
    return result


def adapt_native_final(reply, context):
    """Use the creator's checked context and a single raw JSON conclusion.

    The caller must first verify the actual native event, review independence,
    current candidate and evidence. Keep the original reply with that evidence.
    """
    object_with(context, CONTEXT)
    if type(reply) is not bytes:
        raise ValueError("原生回复须为 UTF-8 字节")
    conclusion = json.loads(reply.decode("utf-8"), object_pairs_hook=unique_object)
    object_with(conclusion, CONCLUSION)
    return validate({"kind": "role.result", "v": 1, **context, **conclusion})


# The host supplies the assignment from its verified plan, never from reply.
# Keep adapt_native_final for v1 readers and independent, project-defined roles.
REVIEWERS = {
    "code-review": "code-reviewer",
    "business": "qa-engineer",
    "database": "database-engineer",
    "security": "security-engineer",
}


def adapt_assigned_final(reply, context):
    """Check a supported assignment in addition to the original v1 contract."""
    result = adapt_native_final(reply, context)
    if REVIEWERS.get(result["review"]) != result["role"]:
        raise ValueError("复核职责与已核角色不匹配，未知职责请沿项目原流程复核")
    return result
