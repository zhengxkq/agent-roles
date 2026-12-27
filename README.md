# 本机 AI 角色版本库

每个角色有一个以 ID 命名的目录。修改本仓库里的源文件，再安装到本机。

**两个安装目标。** 同一版角色分别安装到 Claude Code（`python3 install.py --target claude`）和 Codex（`python3 install.py --target codex`）。日常更新分别加 `--check` 核对再同步。首次跨大版本升级已安装的 Codex：先 `python3 install.py --upgrade-codex --check`，核清差异后 `python3 install.py --upgrade-codex`，自动备份到 `~/.codex/agent-roles-backups/codex-upgrade-*`。这个开关只允许全量跨版本，不跳过本地修改检查。旧版单角色仍支持 `--from-tag`。

Codex 用当前顶层会话担任阿程，按 [原生派发规则](codex-dispatch.md) 选择可用工具，不要求安装 Orca。安装器转换技能路径、消息通道和交回术语，Claude 安装与历史标签不转换。升级后开新对话；旧对话继续前重读 `~/.codex/AGENTS.md`、当前角色技能和项目规则，核对 Git 与在途任务，不沿用旧总控或旧授权。可用 `codex debug prompt-input` 本地核对加载内容，不需要发模型请求。

| 源文件 | Claude 安装位置 |
| --- | --- |
| `<角色>/SKILL.md`、`scripts/`、`references/` | `~/.claude/skills/role-<角色>/` 下同名文件 |
| `CLAUDE.fragment.md` 和各角色 `role.json` 的名字 | `~/.claude/CLAUDE.md` 内 `agent-roles:claude` 标记之间的角色列表 |

`--target claude` 每次同步全部角色，锁文件是 `~/.claude/agent-roles.lock.json`，写入前把原文件备份到 `~/.claude/agent-roles-backups/`。`--check` 只读，退出码含义与 Codex 目标相同；标记外的个人偏好保持不动。回退：用 `git checkout <旧标签> -- <角色目录>` 恢复源文件再安装，或删掉 `~/.claude/skills/role-*` 和 `CLAUDE.md` 里的受管段落。

下表是 Codex 目标：

| 源文件 | 安装位置 |
| --- | --- |
| `<角色>/SKILL.md` | `~/.agents/skills/role-<角色>/SKILL.md` |
| `<角色>/scripts/*.py` | 按 `role.json` 的 `scripts` 清单安装到技能目录下的 `scripts/` |
| `<角色>/references/*.md` | 按 `role.json` 的 `references` 清单安装到技能目录下的 `references/`，供角色按任务读取 |
| `<角色>/agent.toml` | `~/.codex/agents/<角色>.toml` |
| `AGENTS.fragment.md`、`<角色>/AGENTS.md` | `~/.codex/AGENTS.md` 内各自标记圈定的通用说明和角色条目 |
| `<角色>/role.json` | 仓库内的角色信息，包含 ID、中文职位、别名、版本，以及已有的显示名和全局角色条目开关 |

直接用昵称或职位交代任务，例如「库叔，评审这次数据库迁移」。小满负责需求、业务规则、产品整体流程与信息架构、原型验证和验收交接。小桥（`interaction-designer`）负责具体操作、控件状态和反馈的专项设计。大成负责跨角色总控和最终验收，研发负责人负责工程实施与集成。

阿程（研发负责人）、石头（后端工程师）、小鹿（前端工程师）、老严（独立代码评审员）、小准（测试工程师）、阿稳（发布与运维工程师）也可直接按昵称调用。小圆的原角色定义仍可查阅本地标签 `product-designer@1.2.0`。

## 用户级组合入口

组合安装、只读查询和原生结论适配见[用户级角色工具](docs/user-tools.md)。

## 专业参考

Orca 单项目由顶层阿程亲自承担一条开发主线，主动识别可并行的前后端和测试准备，直接派发独立任务。默认含主线最多 3 个并发，按难度选模型，只开一层，交回即退。不让大成中转，不双写 Git 和补丁链。按[交接规则](engineering-lead/references/task-card.md#同一轮的交接)只保留短状态，先交可操作路径，再围绕同一 SHA 完成独立评审、适用签认和全量验收。

阿程的 `references/task-card.md` 是任务卡格式和四项对账，所有角色共用。大壮、石头、小鹿和老严的 `references/` 存放实现与评审规范，在 `SKILL.md` 的「专业参考」一节写明什么任务读哪份。老严直接读取实现方使用的同一份规范，不另存副本。新增或改名参考文件时，同步修改 `role.json` 的 `references` 和引用它的 `SKILL.md`；`tests/test_role_references.py` 检查清单、文件和引用路径三者一致。部分内容改写自开源技能，来源、锁定提交和许可见 [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。

### 提示词与共用任务卡

先在技能正文写明触发场景、责任、停止条件和必交证据。共用步骤引用 [任务卡](engineering-lead/references/task-card.md)，首次给出完整路径和「章节名」，其余可写按卡「章节名」。读取对应二级标题到下一同级标题前的内容，跟进必要引用。标题缺失或重名时核对版本与原文。示例代码块内的标题不参与定位。同一版本读过的段落可复用。读卡无需为小改动另建任务卡。

[格式测试](tests/test_skill_format.py)核对源文件、两端渲染、任务卡引用和版本。每份 `SKILL.md` 按 UTF-8 字节计算，超过 3500 提醒，超过 4096 阻断。名称最多 64 字符，描述非空且最多 1024 字符。选角与执行效果用[同题对照](docs/plan/role-prompt-refinement.md)验证。

现有十二个角色保留顶层 `display_name` 的历史例外，值须与清单一致。本仓测试通过并不表示通过 Codex 严格格式检查。新角色将显示名写在 `metadata.version` 之后、与版本同级的 `metadata.display_name`，保留 `role.json` 的显示名。两个客户端的安装程序无需 YAML 依赖。

## 研发工作流对照测试

同一个任务跑两组，一组直接交给 Codex，一组交给大成编排。两组从同一基线提交起步，使用相同的初始需求、验收用例、主模型和环境。各自在独立工作区运行。记录模型、流程配置、耗时和可取得的模型用量。验收用例由同一套外部检查执行，两组都要先达到相同的功能标准。

| 指标 | 怎么记 |
| --- | --- |
| 人工纠正次数 | 记录用户纠正已明确的需求、错误分工、错误实现或错误验收结论的次数。同一问题在一条消息里重复提及只算一次，未修正而需要用户再提醒算一次。正常补充新需求、拍板和计划内验收另记。 |
| 换会话续做 | 在两组的同一个阶段停一次，例如候选提交产生后、验收前。新会话只拿任务入口和该组已有的交付记录。记录它能否找回当前提交、已完成项、待办和下一步，另外记录追问次数或重复劳动。 |
| 同一提交独立验收 | 在各组内部，代码评审和 QA 分别核对该组同一个候选提交 SHA，并独立记录结论和证据。缺任一方的记录、提交不一致，或只有实现者自测时，标为未验证。不同组产生的候选提交可以不同。 |

首轮完成后给两组同一个之前未披露的小变更，再检查新需求和旧功能回归。记录表可直接填写：

| 组别 | 初始验收／追加变更及回归 | 人工纠正次数 | 续做结果／追问或返工 | 候选 SHA／评审与 QA 证据 | 耗时／用量 |
| --- | --- | --- | --- | --- | --- |
| 直接交给 Codex |  |  |  |  |  |
| 大成编排 |  |  |  |  |  |

## 修改与发版

- **大版本**（如 `2.0.0`）用于职责边界或交接对象变化。
- **小版本**（如 `1.1.0`）用于增删工作步骤、检查项或使用入口。
- **补丁版本**（如 `1.0.1`）用于只改措辞。

在角色目录修改正文。同步更新 `role.json` 的 `version`、`SKILL.md` 前置信息的 `metadata.version` 和 `agent.toml` 首行的 `# role-version: x.y.z`，再记入 `CHANGELOG.md`。全局角色条目的文案在同一角色目录中修改。Agent TOML 的版本使用注释。

以小满发布 `1.0.1` 为例。检查在存在待同步变更时返回 1，确认列出的文件符合预期再安装。

```sh
cd ~/project/agent-roles
# Python 3.11 以上，在独立测试环境安装依赖
test_env="$(mktemp -d)"
python3.12 -m venv "$test_env"
"$test_env/bin/python" -m pip install -r requirements-test.txt
"$test_env/bin/python" -B -m unittest discover -s tests
python3 install.py --target claude --check
python3 install.py --target claude
python3 install.py --target claude --check
git add product-manager CHANGELOG.md
git diff --cached
git commit -m "发布 product-manager 1.0.1"
git tag product-manager@1.0.1
```

## 安装与检查

需要 Python 3.9 或更高版本，安装脚本只使用标准库。常用命令在本仓库根目录执行。

```sh
python3 install.py --check
python3 install.py
python3 install.py --check --role product-manager
python3 install.py --role product-manager
```

- `--check` 只读。退出码 0 表示已同步，1 表示有待同步的源变更，2 表示发现本地改动或安装条件不满足。
- `~/.codex/agent-roles.lock.json` 记录每个目标的整文件 SHA-256。每个受管文件或共享片段有独立 SHA-256 和对应的角色版本。通用角色说明没有单独的角色版本。
- 本地改动会让安装停止。脚本报告变更文件、可定位的角色段落及新旧哈希。共享文件在标记外发生改动也会触发检查。
- 要保留受管段落中的手工编辑，先把相应修改合入仓库，再执行 `python3 install.py --force --role product-manager`（全量安装可省略 `--role`）。强制安装在写入前把本次目标和旧锁文件备份至 `~/.codex/agent-roles-backups/force-*`。共享文件只替换完整标记之间的受管内容，保留标记外的原字节。若标记缺失、重复或嵌套，先按备份修复边界。
- 新增角色时，先运行 `python3 install.py --check --add-role <新角色ID>`，再运行 `python3 install.py --add-role <新角色ID>`。已有同名目标或全局文件与锁记录不一致时会停止。新增角色带全局规则时，先备份受影响的文件再一起安装。登记后，用普通安装或 `--role <新角色ID>` 同步版本。
- 已安装角色增删全局规则时，先运行 `python3 install.py --check --role interaction-designer --migrate-entrypoints`，再去掉 `--check` 执行。迁移会先备份到 `~/.codex/agent-roles-backups/entrypoints-*`。普通安装遇到锁文件和源目录范围不一致时会停止。
- 首次接管使用 `python3 install.py --bootstrap /绝对路径/SHA256.before`。清单的每行是 64 位 SHA-256、两个空格、目标相对用户目录的路径。先备份清单中的全部目标文件，并用 `--check --bootstrap` 预检。清单仅在锁文件尚未生成时使用。

## 旧版角色对话交接（仅兼容已登记会话，新工作流不需要）

用 `python3 install.py --handoff` 安装，用 `python3 install.py --handoff --check` 核对安装。安装先备份，再向 `~/.codex/hooks.json` 的 Stop 列表追加一个命令。前后哈希在 `~/.codex/role-handoff/install.json`。部署脚本在 `~/.codex/role-handoff/handoff.py`。

安装后，在 Codex CLI 运行 `/hooks`，或在桌面端打开「设置 → Hooks」，逐条审查并信任「登记角色交接」的 Stop hook。信任记录由 Codex 写入。部署命令保留原有 hooks。

大成在角色开始执行前用 `register <对话ID> <角色ID> <工作包> <下一角色ID>` 登记。Hook 按会话和轮次去重，摘要取最后回复的前 1,000 字。普通未登记对话和通常的 `codex exec` 会话不写入。用 `claim` 领取新记录，用 `claimed` 看领取后尚未确认的记录，核实下一棒实际派发后用 `done <记录ID> --next-thread <对话ID>` 确认。非交付轮次用 `--no-dispatch <理由>` 确认。所有这些子命令都通过部署脚本执行。

长于 1,000 字符的交接在 `full/` 单独存全文。`claim` 和 `claimed` 标出 `truncated` 及相对交接目录的 `full_text_ref`。运行 `read-full <记录ID>` 取得全文和文末回执，逐条核完后在原 `done` 命令加 `--read-receipt <回执>`。短消息用原命令即可。旧摘要恰有 1,000 字符时显示 `truncated: null`，可通过 `read-full <记录ID> --transcript <原会话jsonl>` 按发送对话、轮次及原摘要恢复；存档损坏时用同一入口核对原文。

收件箱留在本机，持久化状态为 `new`、`claimed`、`done`。已领取的轮次需要核对实际派发记录后再恢复。Hook 遇到锁超时或本地写入故障会让原对话继续，使用大成技能里约定的 `wait_threads` 回退。

## 从标签回退

从本地标签恢复指定角色的技能、子 Agent 配置、和全局角色条目。历史标签原有的编号快捷入口已退役。仓库当前分支的文件和其他角色的来源保持原样。

```sh
python3 install.py --check --role product-manager --from-tag product-manager@1.0.0
python3 install.py --role product-manager --from-tag product-manager@1.0.0
python3 install.py --check --role product-manager --from-tag product-manager@1.0.0
```

跨越入口变更的版本时，需要加 `--migrate-entrypoints`。例如回到小桥还没有全局入口的版本，运行 `python3 install.py --role interaction-designer --from-tag interaction-designer@1.0.0 --migrate-entrypoints`。

日后全量安装会再次使用当前分支的源文件。需要长期保持旧版时，在工作分支把该角色目录和发布记录改成你希望下一次安装使用的版本，再提交。

[架构决策 · 用户工具与项目规则的边界](docs/adrs/001-role-boundary.md)
