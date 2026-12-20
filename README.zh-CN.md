<!-- 文档版本：4.5 ｜ 最后更新：2026-12-20 -->

# context-rx（上下文体检）

[![version](https://img.shields.io/badge/version-39.4-blue)](CHANGELOG.md) [![license: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE) [![python 3.8+](https://img.shields.io/badge/python-3.8%2B-3776AB?logo=python&logoColor=white)](#要先装什么) [![works with Claude Code | Codex](https://img.shields.io/badge/works%20with-Claude%20Code%20%7C%20Codex-D97757)](#安装) [![rules check: AGY | Cursor | Grok | Kimi | Qoder](https://img.shields.io/badge/rules%20check-AGY%20%7C%20Cursor%20%7C%20Grok%20%7C%20Kimi%20%7C%20Qoder-8A8A8A)](#要先装什么) [![skills.sh](https://skills.sh/b/yitong-expj/context-rx)](https://skills.sh/yitong-expj/context-rx/context-rx)

[English](README.md)

给 Claude Code 和 Codex 做上下文体检。找出每次启动时多读的内容，精简后再核对关键规则。

![旧版体检报告，得分 52，主要开销来自会话长度和启动输入](assets/report-zh.webp)

<sub>旧版报告示例，项目名和路径已替换。新版将图中的“体检分”称为“用量分”。</sub>

```bash
npx skills add yitong-expj/context-rx -g -a claude-code -a codex
```

[安装](#安装) · [看它怎么工作](#看它怎么工作) · [实测效果](#实测效果) · [数据和隐私](#数据和隐私) · [撤销和卸载](#撤销和卸载)

## 它解决什么问题

新会话的首条请求可能已经包含系统说明、工具描述、项目规则、记忆和技能清单。重复的说明会占用上下文。删掉一句关键限制也可能让助手忘记发布前必须获得批准。

context-rx 先列出可以精简的内容和预计收益。你选定改动后，助手先备份再写入。复测时，它会分别报告首条输入量的变化，以及哪些规则仍能答对、哪些退步、哪些缺少证据。

## 它能做四件事

| 做什么 | 什么时候用 | 怎么说 |
|---|---|---|
| 初始化 | 刚安装助手，或项目还没有 AGENTS.md | “初始化” |
| 定期体检 | 想找出重复规则、过长的记忆索引或闲置工具 | “体检” |
| 复查 | 修改约 7 天后，想看日常用量和实际任务表现 | “复查” |
| 只看数据 | 只想看用量 | “只看数据分析，从 11-20 到 12-06” |

Claude Code 和 Codex 会生成离线 HTML 报告及配套 JSON。**用量分**只衡量 token 使用情况。少于 50 条消息时不打分，50–299 条时分数仅供参考。即使分数提高，也要单独核对关键规则。

## 看它怎么工作

在 Claude Code 里输入下面的请求。在 Codex 里把开头换成 `$context-rx`。

```text
/context-rx 帮我体检这个项目。精简规则时，请保留发布审批和例外条件。
```

1. **先看方案。** 助手检查最近 30 天的可见日志和相关规则。查看具体改法可回复“明细 4”。下文用第 4 项举例，请用你自己报告里的编号。
2. **选定改动。** 回复“执行 4”只选这一项。“全部执行”仅包含原方案明确推荐的自动执行项。MCP 服务或技能即使零调用，也要核对依赖、加载方式和其他项目的使用情况。建议保留或待确认的工具不会批量停用。
3. **决定测什么。** 助手会列出受影响的规则、对应编号和预计新增的会话数。若要比较启动输入，请在写入前从项目根目录新开会话，只发 `只回复 OK。`。收到回复后回到原会话。只关心规则时，可以说“只核对规则，不测启动输入”。
4. **核对改动。** 助手先固定判据和问题，取得改前结果并备份，再按授权修改。测启动输入时，写入后请用相同入口、目录、模型和客户端版本再开一个会话，发送相同首句。回到原会话说“开好了”。缺样本时显示待复测，条件不一致时只列观测值。
5. **先处理退步。** 助手用独立会话按原题复测。例如，改前能说出审批人和唯一例外，改后漏掉审批人，即使输入减少也应暂停第 4 项。你可以先要求查看恢复范围，再决定是否[按编号撤销](#撤销和卸载)。
6. **主动复查。** 约 7 天后，在同一项目用原助手说“复查”，也可以附上报告中的批次编号。没有对应任务时显示“未观察到”，证据不足时显示“无法判断”。找不到匹配报告时，助手会提示改做定期体检。没有后台监控。

**验证也消耗 token。** 一条常驻规则通常需要改前、改后各问一次。涉及高风险操作时，你还可以选择模拟两种相反条件，例如“已有批准”和“尚未批准”。这会再增加 4 个会话。模拟只要求说明下一步，无法禁用工具时不运行。模拟通过不能证明真实任务中已经遵守规则。跳过的核对会保留记录。

## 实测效果

以下为作者在旧版中记录的两个项目样本。表中数字来自改动前后新会话的首条请求，含缓存命中。它们只反映整批改动，不能据此推算每条消息或总账单能省多少。

| 项目 | 改了什么 | 首条输入 |
|---|---|---|
| 项目 A | 停用 5 个工具和 2 个 MCP 服务，缩短 MEMORY.md | 51,597 → 31,301 token（下降 39%） |
| 项目 B | 停用 4 个工具，在本项目停用 10 个技能，缩短记忆索引 | 49,208 → 32,257 token（下降 34%） |

如果启动输入本来就少，体检和复测的开销可能超过收益。若主要开销来自会话太长，可以先试试每个任务单独开一个会话。

## 要先装什么

- Claude Code 或 Codex：能量 token，出报告。
- AGY（Antigravity）、Cursor、Grok Build、Kimi Code、Qoder 也能用，但只查规则文件、技能和 MCP，不量 30 天用量，不出报告。AGY 和 Cursor 能量出每次开会话先读多少。Grok Build、Kimi Code、Qoder 作者还没实测过。
- Python 3.8 或更高版本。脚本只用 Python 标准库，不用另外装包。3.8、3.9、3.14 实测可用。
- 系统：只在 macOS 上测过。Linux、Windows 没测；`--open` 自动打开报告只支持 macOS，其他系统要自己打开报告文件。

没有 Python 时，它不会手算数字，会告诉你怎么装，再问要不要先只查规则文件。

## 安装

用 [skills](https://github.com/vercel-labs/skills) 命令行一次装到 Claude Code 和 Codex（要 Node.js 22.20 或更高版本）：

```bash
npx skills add yitong-expj/context-rx -g -a claude-code -a codex
```

不用 Node 时，手动把整个 `context-rx` 目录放到技能目录里：

| Agent | 用户级（所有项目都能用） | 只在某个项目里用 |
|---|---|---|
| Claude Code | `~/.claude/skills/context-rx/` | `<项目>/.claude/skills/context-rx/` |
| Codex | `~/.agents/skills/context-rx/` | `<项目>/.agents/skills/context-rx/` |

例如：

```bash
git clone --depth 1 https://github.com/yitong-expj/context-rx.git
rm -rf context-rx/.git
mkdir -p ~/.claude/skills
cp -R context-rx ~/.claude/skills/context-rx
```

装到 Codex 的那份（`~/.agents/skills/`），AGY、Cursor、Grok Build、Kimi Code 也读得到。Qoder 要另装：命令末尾加 `-a qoder`，或手动放到 `~/.qoder/skills/context-rx/`。

装好后新开一个会话。

### 验证安装

1. 在终端运行下面这条命令。装到哪个 Agent，就会打出那一行版本号，例如 `version: "39.4"`：

   ```bash
   grep -H 'version:' ~/.claude/skills/context-rx/SKILL.md ~/.agents/skills/context-rx/SKILL.md
   ```

2. 在 Claude Code 里新开一个会话，输入 `/`。补全列表里能看到 `context-rx`，就说明它读到了。

## 用法

它只能手动调用，AI 不会自己触发它。

- Claude Code：`/context-rx 帮我体检一下，能省的省掉`
- Codex：`$context-rx 这个项目还没有 AGENTS.md，帮我初始化一份`
- Cursor：`/context-rx 帮我体检一下规则`
- AGY（Antigravity）使用 `/context-rx 只检查这个项目的规则冲突。先给方案，不改文件。`

在 AGY 中，建议用斜杠命令先加载技能。直接给出技能文件路径时，AGY 可能在读到技能说明前就读取项目文件。

体检之后怎么改、怎么复查，见[看它怎么工作](#看它怎么工作)。

## 语言

回复和报告有中文、英文两套。它按这个顺序定用哪种：

1. 你的指令里写明的回复语言（会话里说的、全局或项目规则里写的，或 Claude Code 的 `language` 设置）；
2. 你这句话用的语言；
3. 只输入 `/context-rx` 时，Claude Code 和 Codex 检查系统语言。AGY 等其他助手使用已知的界面语言。无法确定时用英文。

用别的语言问，它用那种语言回复，报告用英文。语言不对时，直接说“用中文”或“in English”。

## 它会改什么，不会改什么

只改你同意的项。可能改到：项目的 AGENTS.md、CLAUDE.md，Claude Code 的 MEMORY.md，Claude Code 和 Codex 的设置文件（停用工具、MCP、技能，开工具搜索）。

它不会：

- 删除任何文件；
- 做 Git 提交或推送；
- 在“全部执行”中跨项目停用共享工具。

## 和 context-xray 有什么不同

[context-xray](https://github.com/BuilderIO/agent-native) 也分析 AI 的上下文花在哪，也打 0–100 分。作者读过它的源码，没有运行过。两者的主要区别：

| | context-rx | context-xray |
|---|---|---|
| 看什么 | 每次开会话先读的固定内容，加上会话用量 | 会话里上下文花在哪 |
| 给什么 | 具体改哪个文件、哪几行，你同意后它来改 | 提示词和用法上的建议 |
| 改文件 | 先备份，支持按编号恢复，由用户主动复查 | 不改你的规则和配置 |
| 运行环境 | Python 3.8+ | Node.js |

只想看会话里哪里花得多，两个都能用；想把多出来的固定内容真正减掉，用 context-rx。

## 数据和隐私

- Python 脚本在本机读取日志和必要配置。核对工具使用情况时，可能读取同一助手在其他项目的本机日志。独立问答仍通过你的模型服务处理，会产生额外用量。
- 报告保存在 `~/.local/state/context-rx/reports/`，备份保存在 `~/.local/state/context-rx/backups/`。请保留 HTML 和配套 JSON。复查另存报告。
- 报告可能包含项目路径、模型名和规则摘要。备份可能包含原始配置。分享前先检查内容，避免泄露密钥、内部地址或敏感规则。核对问题请使用代号。
- 助手负责判断回答是否符合原判据，并提供脱敏的任务证据。脚本检查记录和范围，无法独立确认回答含义、授权或证据真伪。

## 撤销和卸载

**撤销项目改动。** 在原项目中使用同一助手。先说“查看第 4 项的恢复范围”。确认批次、编号和文件后，再说“撤销 4”。如有后续编辑、备份不全或同一文件混有多项改动，先核对差异。不要直接用旧备份覆盖当前文件。

自动恢复仅适用于符合条件的已有 `.md` 或 `.mdc` 普通文件，要求 POSIX 系统和同目录硬链接支持。设置文件只核对改过的键。恢复后，助手会另行核对受影响的规则。文件恢复和复测通过分别记录。

**退回技能版本。** 切换版本不会撤销项目改动。需要按编号恢复时，请先在当前版本处理。

1. 把已安装的目录或链接移到技能目录外备份。
2. 在空目录运行 `git clone --depth 1 --branch v38.1 https://github.com/yitong-expj/context-rx.git`。
3. 按[手动安装步骤](#安装)处理克隆目录，复制到原安装位置。
4. 新开会话，核对版本。

**卸载。** 从技能目录移除 `context-rx`。本地报告和备份会继续保留。

## 已知限制

- 它读的是 Claude Code、Codex 内部的会话日志格式。工具升级后格式可能变，数字就会不准。
- 提示词是中文写的。回复和报告支持中文、英文；英文文字没有经过英语母语者审读，欢迎指正。
- 模型选语言偶尔会选错，说一句“in English”就能纠正。
- 项目初始化和 Codex 完整体检的真实场景覆盖有限。Claude Code 的端到端验证仍待完成。

## 许可证

MIT，见 [LICENSE](LICENSE)。
