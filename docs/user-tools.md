# 用户级角色工具

组合入口使用调用进程的 `HOME`。先由调用方核定 Python 3.12 的绝对路径、受信角色发行目录和目标用户。目标 HOME 必须是已存在的目录。安装和查询使用 Python 标准库与本地文件系统。安装依赖 Unix `flock` 和目标文件系统支持硬链接。两个入口均支持 `-I -B -S`，无需 Git、其他仓库、联网或已登录的客户端。

```sh
"$PYTHON312" -I -B -S "$ROLE_RELEASE/user_tools.py" plan
"$PYTHON312" -I -B -S "$ROLE_RELEASE/user_tools.py" install
"$PYTHON312" -I -B -S "$ROLE_RELEASE/user_tools.py" doctor
"$PYTHON312" -I -B -S "$HOME/.local/share/agent-roles/describe.py" \
  --client codex --role engineering-lead
```

默认核对 Codex 和 Claude Code。前三个命令可用 `--client codex` 或 `--client claude` 选定单端。

| 命令 | 用途 |
| --- | --- |
| `plan` | 只读预览。返回单个 UTF-8 JSON 对象，`create` 和 `reuse` 列 HOME 相对路径，`conflicts` 列冲突的绝对路径与原因。 |
| `install` | 按当前文件重新计算同形计划。全部目标无冲突才写入。已有文件只有字节与发行内容相同才复用，包括旧安装器已正确写入的角色文件。 |
| `doctor` | 核对查询程序、回执适配程序和已登记文件。成功输出 `status: ready` 及验过的角色列表。 |
| `describe.py` | 输出单个 `role.describe` v1 JSON 对象。找不到角色，或角色版本、文件摘要和路径类型核对失败时，标准输出为空，退出非零。 |

`plan` 与 `install` 返回 0 表示无冲突，返回 2 表示有冲突。其余运行错误写到标准错误，退出 1。命令行用法错误由 argparse 输出，退出 2。

技能保存在 `~/.agents/skills/` 或 `~/.claude/skills/`，Codex 另有 `~/.codex/agents/` 角色文件。每端的安装清单、`describe.py` 和 `role_result.py` 保存在 `~/.local/share/agent-roles/`。组合安装范围只有这些路径。全局指令、客户端设置、钩子和既有安装器锁属于原入口管理。发现版本差异、用户改动或目标路径含符号链接时，先审查输出里的冲突路径。旧入口仍可独立使用，组合入口目前只支持首次安装、同内容复用和补齐同版本缺失文件。升级或显式接管需要单独处理。

并发的组合安装使用现有 HOME 目录锁。安装先预检两端，再暂存并核对文件，发布新文件时使用独占创建，每端清单在角色文件写完后发布。普通写入异常会回滚本次创建的文件。被强制终止后，可重新运行计划，确认文件与同一发行内容一致后补齐缺项。若看到残留的 `.agent-roles-*` 暂存文件，先确认安装进程已退出，再核查后清理。其他安装器或手工编辑操作应与组合安装错开。

`role.describe.version` 源自 `role.json`，并用已安装技能和 Codex 角色配置中的版本复核。`content_sha256` 是成功逐文件核对后的「HOME 相对路径 → 文件 SHA-256」对象摘要。对象按键排序，UTF-8 编码，紧凑 JSON，以 LF 结尾。该摘要核对角色发行内容，实际加载、原生派发和回执能力由宿主另核。

## 原生结论适配

直接创建者先从宿主核对原生最终回复的实际来源、独立性、当前候选和可读原件，再用受信安装位置的 `role_result.py`。若宿主只有人工可读文本或无法核实来源，保留原文并将复核标为待核。

`adapt_native_final(reply, context)` 接收单个 UTF-8 JSON 字节对象，例如 `{"status":"passed","open_fixes":[]}`。直接创建者提供已核的 `role`、`work_id`、`observation_id`、`fingerprint`、`review` 和 `evidence`。适配器返回 `role.result` v1 数据，`validate(result)` 可独立验证其结构。上下文和原生结论严格拒绝额外字段或重复键。证据引用是受信范围内的逻辑名，格式为以斜杠分开的字母、数字、点、下划线或连字符段，每段以字母或数字开头。直接创建者保留原文和宿主证据，由有权的消费方完成登记、去重与时效判定。

[完整的合成正例](../tests/fixtures/role-result/passed.json)用于格式测试。[负例](../tests/fixtures/role-result/rejected-native.json)试图从角色回复指定候选指纹，会被拒绝。

### 按已确定的复核职责接收

组合宿主核过项目、任务版本、直接创建关系、实施者与独立复核身份及原件后，使用 `adapt_assigned_final(reply, context)`。沿用 v1 回执，代码评审、业务验收、数据库和安全复核分别只接收对应角色。不能由回复自身指定职责。未知职责转原项目人工复核。原 `adapt_native_final` 的格式用途不变。两者均无入账或交付权限。方法参考[评审选例](../code-reviewer/references/review-quality.md)。
