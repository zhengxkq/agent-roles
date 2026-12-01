# 本机 AI 角色版本库

每个角色有一个以 ID 命名的目录。修改本仓库里的源文件，再安装到本机。

| 源文件 | 安装位置 |
| --- | --- |
| `<角色>/SKILL.md` | `~/.agents/skills/role-<角色>/SKILL.md` |
| `<角色>/agent.toml` | `~/.codex/agents/<角色>.toml` |
| `AGENTS.fragment.md`、`<角色>/AGENTS.md` | `~/.codex/AGENTS.md` 内各自标记圈定的通用说明和角色条目 |
| `<角色>/preset.toml` | `~/.codex/config.toml` 内对应快捷入口的标记段 |
| `<角色>/role.json` | 仓库内的角色信息，包含 ID、中文职位、别名、版本，以及已有的显示名和 preset 编号 |

大壮（软件架构师）、黑猫（安全工程师）、小满（产品经理）、小桥（交互设计师）、库叔（数据库工程师）、大成（CEO）分别使用 preset 1、2、3、4、5、6。小桥（`interaction-designer`）负责具体操作、控件状态和反馈。产品设计师（`product-designer`）负责产品整体流程和信息架构。大成负责跨角色总控和最终验收，研发负责人负责工程实施与集成。

## 修改与发版

- **大版本**（如 `2.0.0`）用于职责边界或交接对象变化。
- **小版本**（如 `1.1.0`）用于新增工作步骤、检查项或使用入口。
- **补丁版本**（如 `1.0.1`）用于只改措辞。

在角色目录修改正文。同步更新 `role.json` 的 `version`、`SKILL.md` 前置信息的 `metadata.version` 和 `agent.toml` 首行的 `# role-version: x.y.z`，再记入 `CHANGELOG.md`。角色条目和快捷入口的文案在同一角色目录中修改。Agent TOML 的版本使用注释。

以小满发布 `1.0.1` 为例。检查在存在待同步变更时返回 1，确认列出的文件符合预期再安装。

```sh
cd ~/project/agent-roles
python3 -m unittest discover -s tests
python3 install.py --check --role product-manager
python3 install.py --role product-manager
python3 install.py --check --role product-manager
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
- 新增角色时，先运行 `python3 install.py --check --add-role <新角色ID>`，再运行 `python3 install.py --add-role <新角色ID>`。已有同名目标、重复 preset 或全局文件与锁记录不一致时会停止。新增角色带全局规则和 preset 时，先备份受影响的文件再一起安装。登记后，用普通安装或 `--role <新角色ID>` 同步版本。
- 已安装角色增删全局规则和 preset 时，先运行 `python3 install.py --check --role interaction-designer --migrate-entrypoints`，再去掉 `--check` 执行。迁移会先备份到 `~/.codex/agent-roles-backups/entrypoints-*`。普通安装遇到锁文件和源目录范围不一致时会停止。
- 首次接管使用 `python3 install.py --bootstrap /绝对路径/SHA256.before`。清单的每行是 64 位 SHA-256、两个空格、目标相对用户目录的路径。先备份清单中的全部目标文件，并用 `--check --bootstrap` 预检。清单仅在锁文件尚未生成时使用。

## 从标签回退

从本地标签恢复指定角色的技能、子 Agent 配置、角色条目和快捷入口。仓库当前分支的文件和其他角色的来源保持原样。

```sh
python3 install.py --check --role product-manager --from-tag product-manager@1.0.0
python3 install.py --role product-manager --from-tag product-manager@1.0.0
python3 install.py --check --role product-manager --from-tag product-manager@1.0.0
```

跨越入口变更的版本时，需要加 `--migrate-entrypoints`。例如回到小桥还没有全局入口的版本，运行 `python3 install.py --role interaction-designer --from-tag interaction-designer@1.0.0 --migrate-entrypoints`。

日后全量安装会再次使用当前分支的源文件。需要长期保持旧版时，在工作分支把该角色目录和发布记录改成你希望下一次安装使用的版本，再提交。
