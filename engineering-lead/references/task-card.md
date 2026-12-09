# 任务卡

一包一张卡，由阿程写，提交到集成分支上项目约定的卡目录（没有约定就用 `docs/cards/<包名>.md`）。启动 worker 时把整张卡当 spec 传过去，所以卡必须自带全部上下文：worker 只读卡和卡里点名的文档章节，不读别的对话，也不靠别人转述。

## 卡的结构

```markdown
> 执行人：石头（加载 role-backend-engineer 技能后按本卡执行）

# <包名>：<一句话目标，写用户能看到的结果>

## 背景
只摘本包要用的需求、设计和裁定原文，每段注明文档路径、版本（提交）和章节。

## 要做什么
范围、不做什么、文件所有权以外不许改。

## 停止条件
遇到哪些情况先用 `ask` 问协调者，不自己选口径。例如：卡和文档冲突、要改 owns 以外的文件、要动共享契约。

## 交付
worker_done 里写：候选提交、`card_check.py verify` 的结果、四项对账结果、未覆盖项。

```role-run
{
  "package": "login-retry",
  "role": "backend-engineer",
  "base": "<基线提交>",
  "owns": ["src/auth/**", "tests/auth/**"],
  "verify": ["python3 -m pytest tests/auth -q"],
  "entry": [{"caller": "部署清单里的启动命令", "how": "python -m app.worker，不带参数"}],
  "params": [{"name": "LOGIN_RETRY_MAX", "reader": "src/auth/retry.py", "default": "3，没配时按 3 次", "inject": "deploy/values.yaml 与本地 compose"}],
  "docs": [{"path": "docs/design.md", "version": "<提交>", "sections": ["§4.2"]}],
  "rulings": ["R-3"],
  "signoff": ["database-engineer"],
  "acceptance": ["AC-12"]
}
```
```

`role-run` 块的字段：`package`、`role`、`base`、`owns`、`verify`、`entry`、`params`、`docs` 必填；本包确实不涉及入口或参数时写空列表 `[]`，表示「核过，不涉及」。`rulings`、`signoff`、`acceptance` 可选。

## 四项对账

拆包、自测、评审都按这四项逐条核，任何一项对不上就不算完成。

1. **参数：谁读取、在哪注入。** 新读或改读的每个参数、开关、环境变量，写明读取它的代码、默认值、没配时的行为，以及注入点（本地启动、编排文件、部署清单、运维手册）。多实例服务分别写全局上限和每实例上限。只写了名字、没有读取方的参数等于假承诺。
2. **入口：谁调用、怎么调。** 写出真实调用方和原样的调用方式，比如是否带参数、走哪个 import 路径。至少一条测试按这个方式跑（子进程或真入口，不手工传参），再做一次变异，确认这条测试会失败。只在直接调函数时通过的测试，不能证明真实入口没问题。
3. **文档：依据的版本和裁定一致。** 有裁定记录时跑 `ruling_check.py`；设计文档改版时跑 `inherit_check.py`，确认旧版每一节都有去向：已继承到哪一节、被什么替代，或删除及理由。
4. **容量：目标有人测。** 影响容量目标的包，写明目标数字、由哪个包或发布门禁压测、谁回填结果。

## 检查命令

脚本在 `~/.claude/skills/role-engineering-lead/scripts/`，都用 `python3` 运行。退出码 0 表示通过，1 表示有问题，2 表示用法或格式错误。

- `card_check.py validate <卡>`：检查 `role-run` 块是否齐全。阿程交卡前运行。
- `card_check.py verify <卡> --repo <工作区>`：检查工作区是否干净、HEAD 是否在基线之后、改动是否只在 `owns` 范围内，再逐条运行 `verify` 命令。实施者交候选前运行，评审在自己的工作区复跑。
- `card_check.py export --repo <仓库> --commit <候选> --to <空目录>`：导出候选的独立副本，评审在副本里做变异，不改候选树。
- `card_check.py usage --cwd <worker 工作区>`：统计这个工作区里 Claude 会话的 token 用量，大成每包记一行。
- `inherit_check.py <旧版文档> <新版文档>`：检查新版标题含「去向」或「对账」的表是否覆盖了旧版每个编号章节，每行状态写「已继承」「被替代」或「删除」；「部分继承」「丢失」算没交代完。还检查标为已继承的目标节在新版是否存在，正文有没有不带节号的「继承旧版」。
- `ruling_check.py --template`：打印裁定记录的格式；用法见 `ruling_check.py --help`。

## 运行记录

大成在卡目录的 `RUN.md` 里维护运行记录：目标、各包状态、待决事项和下一步。每个事件记一行，格式为 `时间（含时区）｜包｜角色｜动作｜提交｜结论｜证据｜token`。动作取值：开卡、开工、交候选、review_passed、changes_requested、签认、验收、合入。换对话时，新对话从 `RUN.md` 接着做。
