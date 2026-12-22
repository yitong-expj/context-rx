<!-- 文档版本：6.3 ｜ 最后更新：2026-12-22 -->

# Changelog

## 41.3 - 2026-12-22

- Usage counts default to the current project. Cross-project tool checks require explicit permission and report totals for the requested tools. Unknown usage prevents automatic removal.
- Read-only subagent suggestions include only observed uses of Read, Grep and Glob. Bash and unrecognized tools disqualify a session.
- Reports require a fresh HTML and JSON pair. Choose a new `--out` filename for each run. New report files are private to the owner.
- The report script rejects malformed plans and duplicate fields. Only eligible project rules, memory, MCP servers and skills can enter “Apply all”. Approval conflicts and subagent changes require separate decisions.

## 41.2 - 2026-12-22

- Checkups now verify that the to-do list includes the plan items that passed review and the suggestions referenced in the analysis. If this check fails, the script stops before writing either report file.
- Scoped checkups keep the script’s extra suggestions visible and label their relevance separately. If the report would require access outside the permitted scope, the agent skips it and explains why.
- The default session advice uses the same command in the title and the instructions for each agent.

---

- 体检脚本会核对通过筛选的方案项和分析中引用的建议。待做清单不完整时，脚本会在写入 HTML 和 JSON 前停止。
- 专项体检保留脚本补充的建议，另行说明适用范围。生成报告需要读取未授权的数据时，助手会跳过报告并说明原因。
- 新会话建议的标题和操作步骤统一使用当前助手对应的命令。

## 40.3 - 2026-12-21

- Configuration checks return status only. Unsupported sources stay unverified. Codex TOML checks require Python 3.11 or later.
- Skill usage checks use local identifiers and counts. The checkup no longer requests third-party skill descriptions from diagnostic commands.
- Global and shared changes require individual approval. The installation guide explains how to review a specific release.

---

- 配置检查只返回状态。不支持的来源保留为未核实。检查 Codex 的 TOML 配置需要 Python 3.11 及以上。
- 技能用量只取本机标识和计数，体检不再请求含第三方技能描述的诊断输出。
- 全局和共享改动需要逐项确认。安装说明补充了指定版本的核验方式。

## 39.4 - 2026-12-20

- **Startup measurement.** Compare the first request from a fresh session before and after a change. Use the same opening message both times. The report shows cached input separately and flags missing or incomparable samples.
- **Usage reports.** An invalid first timestamp leaves startup input unmeasured. Later requests still count toward usage. Claude Code checks the session folder and shows earlier tool and skill use when the current count is zero.
- **Rule checks.** Review each rule against its original criteria. A regression takes priority over token savings. Optional scenarios test decisions with tools disabled. The report lists the extra usage when available.
- **Undo by item.** Preview the affected files and confirm recovery separately. Later edits block automatic restoration. A fresh check verifies the rules after the files are restored.
- **Tool review.** Review dependencies and cross-project usage before disabling an MCP server or skill. This check also applies during project setup. Items that need confirmation stay out of "Apply all".
- **AGY.** The instructions put the introduction before project checks and ask AGY to cite the relevant section of the skill guide. Project rule references use verified wording or line numbers.
- **Recheck.** Request a specific batch and review actual task evidence separately from the original check. Earlier reports remain readable. Missing evidence stays unknown.

---

- **启动复测。** 修改前后分别新开会话，发送相同首句。报告对比首条输入，单列缓存命中，标出缺测或不可比的样本。
- **用量报告。** 首条请求时间无效时保留缺测，后续有效请求仍计入用量。Claude Code 按会话工作目录核对项目，列出窗口内零调用的工具和技能的历史使用次数。
- **逐条核对。** 用原判据检查每条规则。发现退步时优先暂停相关改动。高风险规则可选禁用工具的模拟决策。报告单列可计量的额外用量。
- **按编号撤销。** 先预览文件范围，再单独确认恢复。文件有后续编辑时停止自动覆盖。文件恢复后另开会话复测规则。
- **工具核对。** 停用 MCP 服务或技能前先核对依赖和跨项目使用。项目初始化时也做同样的核对。待确认项不进入“全部执行”。
- **AGY。** 明确体检前的开场顺序。引用技能说明时按小节定位，引用项目规则时使用已核实的原文或行号。
- **主动复查。** 可以指定批次，分开查看即时复测和后续任务证据。旧报告仍可读取，缺失的证据保留为未知。

## 38.1 - 2026-12-19

- **Apply all** now includes only automatic changes explicitly recommended in your plan. This also applies to older reports. Select a "your call" item by number. The agent shows the details of any extra suggestion from the report script before asking for approval.
- **Recheck** uses the latest valid follow-up report for the same project and agent. It measures only sessions started after the changes. If no report matches, the agent runs a regular checkup.
- **Scores** based on 50–299 messages now carry a small-sample notice in the terminal. With fewer than 50 messages, the report shows no score.

---

- **全部执行**只改方案中明确推荐的自动执行项。旧报告也按这条规则处理。“你定”的项目需要按编号选择。对于脚本补充的建议，Agent 会先列出具体改动，再请你确认。
- **复查**选取同一项目、同一 Agent 最新的有效改后报告，只统计改动后新开的会话。找不到匹配报告时，Agent 会做一次定期体检。
- **评分**依据为 50–299 条消息时，终端会提示“仅供参考”。少于 50 条消息时不打分。

## 37.2 - 2026-12-17

The repository page now shows the English README first. The skill works the same as 37.1.

- `README.md` is now in English. The Chinese README moves to `README.zh-CN.md`.

---

仓库首页改为先显示英文介绍，Skill 和 37.1 相同：`README.md` 改为英文，中文介绍改名为 `README.zh-CN.md`。

## 37.1 - 2026-12-17

context-rx now has its own repository: [yitong-expj/context-rx](https://github.com/yitong-expj/context-rx). The skill works the same as 36.9.

- New install command: `npx skills add yitong-expj/context-rx -g -a claude-code -a codex`.
- The copy in `yitong-expj/skill-repo` stays at 36.9 and gets no more updates. If you installed from there, run the new command once.

---

context-rx 搬到独立仓库 [yitong-expj/context-rx](https://github.com/yitong-expj/context-rx)，功能和 36.9 相同。新安装命令：`npx skills add yitong-expj/context-rx -g -a claude-code -a codex`。`yitong-expj/skill-repo` 里的那份停在 36.9，不再更新；从那里装过的，用新命令重装一次。

## 36.9 - 2026-12-16

Five more agents can run the rules part of the checkup. Claude Code and Codex work the same as 36.8.

- New agents: AGY (Antigravity), Cursor, Grok Build, Kimi Code and Qoder. They check rule files, skills and MCP; they do not measure 30-day usage or write the report. AGY and Cursor can measure how much a new session reads first.
- One table (`references/agents.md`) now lists, for each agent, which rule files it reads, where its skills and MCP config live, and its one-shot command.
- Cursor: rule files in `.cursor/rules/` must end in `.mdc`; a `.md` file there is not read, and the checkup now says so.
- The script commands no longer show `--agent claude` as the only choice.
- Tested once each in Claude Code, Codex, AGY and Cursor. Grok Build, Kimi Code and Qoder are not tested yet.

---

多支持 5 个 Agent 的规则体检，Claude Code、Codex 的用法和 36.8 相同：新增 AGY、Cursor、Grok Build、Kimi Code、Qoder，只查规则文件、技能和 MCP，不量 30 天用量、不出报告（AGY、Cursor 能量出每次开会话先读多少）；各 Agent 读哪些规则文件、技能和 MCP 配置在哪、单次命令怎么写，集中在一张表（`references/agents.md`）；Cursor 的 `.cursor/rules/` 里只认 `.mdc`，写成 `.md` 的读不到，体检会指出来；脚本命令不再只写 `--agent claude`。Claude Code、Codex、AGY、Cursor 各实测一次；Grok Build、Kimi Code、Qoder 还没实测。

## 36.8 - 2026-12-16

Report layout fixes. The checkup itself works the same as 36.7.

- Recheck cards: the "N% lower than before" stamp now sits under the "Now" bar. Before, it could cover the bar above it, or the number in the "Now" bar (English text, narrow cards).
- Recheck cards: the "Before" bar shows only the number; the details move to a tooltip. Before, long text ran past the bar and was hard to read in light mode.
- The project path no longer makes the English report scroll sideways at 601–690 px.
- README: added the skills.sh install badge.

---

报告排版修正，体检本身和 36.7 相同：复查卡片的“比改前少 N%”章挪到“现在”那条下面，不再压住上一行或“现在”条里的数字；“改前”那条只放数字，说明放到悬停提示里，免得长字跑出灰条、浅色模式下看不清；英文报告在 601–690 像素宽时项目路径不再撑出横向滚动；README 加 skills.sh 安装数徽章。

## 36.7 - 2026-12-16

New Chinese name: 上下文体检 (context checkup). The English name stays context-rx. The skill works the same as 36.6.

- The Chinese README title, the skill title and the Chinese report footer use the new name.

---

中文名改为“上下文体检”，英文名仍是 context-rx，Skill 行为和 36.6 相同：中文介绍页标题、Skill 标题、中文报告页脚换成新名字。

## 36.6 - 2026-12-16

README only. The skill works the same as 36.5.

- The top of the README now shows a report screenshot and a one-line install.
- Added "See it work" (a real reply) and "Check the install".
- The problem section now uses a measured example.
- Fixed the date of 36.5 below.

---

只改说明文档，Skill 行为和 36.5 相同：README 开头加报告截图和一行安装命令；加“看它怎么工作”（真实回复）和“验证安装”；问题一节改用实测例子；补上 36.5 的发布日期。

## 36.5 - 2026-12-16

First public release. Version numbers continue from private development.

- Four tasks: set up, checkup, recheck, usage data only.
- Works with Claude Code and Codex. Antigravity (AGY) checks rules only and gives no numbers.
- Every run writes an offline HTML report with a score (0–100, five tiers), current values, baselines, a to-do list and expected savings.
- Changes only what you agree to. Backs up first, gives undo commands, then measures the result in a new session.
- Replies and reports in English or Chinese.
- Scripts need Python 3.8 or later, use only the standard library, and do not use the network.

---

首次公开发布，版本号沿用私有开发时的编号。四种用法：初始化、定期体检、复查、只看数据；支持 Claude Code、Codex（AGY 只查规则、不出数字）；每次出离线 HTML 报告，含体检分（0–100，五档）；只改你同意的项，改前备份、给撤销命令、新会话实测；回复和报告支持中文、英文；脚本要 Python 3.8 或更高版本，只用标准库，不联网。
