<!-- Version: 6.3 | Updated: 2026-12-22 -->

# context-rx

[![version](https://img.shields.io/badge/version-41.3-blue)](CHANGELOG.md) [![license: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE) [![python 3.8+](https://img.shields.io/badge/python-3.8%2B-3776AB?logo=python&logoColor=white)](#requirements) [![works with Claude Code | Codex](https://img.shields.io/badge/works%20with-Claude%20Code%20%7C%20Codex-D97757)](#install) [![rules check: AGY | Cursor | Grok | Kimi | Qoder](https://img.shields.io/badge/rules%20check-AGY%20%7C%20Cursor%20%7C%20Grok%20%7C%20Kimi%20%7C%20Qoder-8A8A8A)](#requirements) [![skills.sh](https://skills.sh/b/yitong-expj/context-rx)](https://skills.sh/yitong-expj/context-rx/context-rx)

[中文](README.zh-CN.md)

Check what Claude Code and Codex load at startup. Trim unnecessary context and verify that the agent still knows your critical rules.

![Earlier report showing a score of 52 and the contributions of startup input and session length](assets/report-en.webp)

<sub>Earlier report with the project name and path replaced. The current report calls this the usage score.</sub>

This is a community skill maintained by an individual. The command below installs from the current GitHub default branch. Review the repository and scripts first. To pin a revision, use the [manual installation steps](#install).

```bash
npx skills add yitong-expj/context-rx -g -a claude-code -a codex
```

[Install](#install) · [See it work](#see-it-work) · [Measured results](#measured-results) · [Data and privacy](#data-and-privacy) · [Undo and uninstall](#undo-and-uninstall)

## The problem

A session's first request can include system instructions, tool descriptions, project rules, memory and a list of skills. Repeated instructions take up space. Removing a single line can also leave the agent unaware that a release needs approval.

context-rx lists possible changes and estimates their impact. You choose what to apply. The agent backs up the files before editing them. The follow-up report shows how the first request changed and which rules the agent could still recall, missed or couldn't verify.

## What it does

| Task | When to use it | What to say |
|---|---|---|
| Set up | You just installed an agent or the project has no AGENTS.md | "set up" |
| Checkup | Look for duplicate rules, a long memory index or idle tools | "checkup" |
| Recheck | Review everyday usage and task evidence about a week after a change | "token checkup recheck" |
| Usage data only | Inspect usage over a specific period | "usage data only, from 11-20 to 12-06" |

Claude Code and Codex normally produce an offline HTML report and a companion JSON file. If generating the report would require reading data outside the permitted scope, the agent skips it and explains why. The **usage score** measures token usage. Fewer than 50 messages yield no score. With 50–299 messages, treat it as a rough guide. Review critical rules separately, even if the score improves.

## See it work

In Claude Code, try the following request. In Codex, replace the prefix with `$context-rx`.

```text
/context-rx Give this project a checkup. Preserve the release approval rule and its exceptions.
```

1. **Read the plan.** The agent checks the last 30 days of available logs and the relevant instructions. Ask for "details 4" to preview an edit. Replace 4 with the item number from your plan.
2. **Choose a change.** Reply "apply 4" for that item alone. "Apply all" covers recommended changes to project rules and memory, plus project MCP servers and skills that pass review. Resolve approval conflicts and confirm subagent changes separately. Approve global and shared changes individually. Zero calls in this project still require dependency and loading checks. Without permission to check other projects, usage there stays unknown and the agent skips disabling or moving the tool. Tools marked "Keep" or "Needs confirmation" stay out of bulk changes.
3. **Choose what to measure.** The agent lists affected rules, item numbers and expected extra sessions. To compare startup input, open a new session at the project root before the edit and send only `Reply only OK.` Return to the original session after the reply. To skip both startup samples, say "Check the rules only. Skip startup measurement."
4. **Check the result.** The agent sets the criteria and questions before editing, records the baseline, backs up the files and applies the approved changes. If you chose startup measurement, open another session with the same entry point, folder, model and client version. Send the same opening message. Return to the original session and say "done". Missing samples leave the measurement pending. Mismatched conditions give observations only.
5. **Address regressions first.** The agent repeats the questions in fresh sessions. Suppose it could name the approver and the sole exception before the edit but now misses the approver. Pause item 4 even if input dropped. Ask to preview the [recovery scope](#undo-and-uninstall) before deciding whether to undo it.
6. **Request a recheck.** About a week later, say "token checkup recheck" in the same project with the same agent. You can include a batch ID from the report. No matching tasks means "Not observed". Incomplete evidence means "Inconclusive". If no report matches, the agent suggests a regular checkup. There is no background monitoring.

**Verification uses tokens.** A standing rule usually takes one question before the edit and one after. For a high-risk rule, you can also request two scenarios with opposite conditions, such as approval present and approval missing. That adds four sessions. The agent describes its next step in text. If tools cannot be disabled, the simulation is skipped. A successful simulation gives no guarantee about real tasks. Skipped checks remain visible.

## Measured results

These two examples come from earlier versions used on the author's projects. The numbers are first-request inputs from fresh sessions before and after each batch of changes. They include cached input. They do not predict savings on each message or on your bill.

| Project | Changes | First-request input |
|---|---|---|
| A | Disabled 5 tools and 2 MCP servers and shortened MEMORY.md | 51,597 → 31,301 tokens (down 39%) |
| B | Disabled 4 tools and 10 project skills and shortened the memory index | 49,208 → 32,257 tokens (down 34%) |

If startup input is already small, the checkup and verification may cost more than they save. If long sessions account for most of the overhead, try starting a fresh session for each task.

## Requirements

- Claude Code or Codex: measures tokens and writes the report.
- AGY (Antigravity), Cursor, Grok Build, Kimi Code and Qoder also work, but only check rule files, skills and MCP. They give no 30-day usage and no report. AGY and Cursor can measure how much a new session reads first. The author has not tested Grok Build, Kimi Code or Qoder yet.
- Python 3.8 or later. The scripts use only the Python standard library. Tested on 3.8, 3.9 and 3.14.
- OS: tested on macOS only. Linux and Windows are not tested. `--open` (open the report automatically) works on macOS only; on other systems, open the report file yourself.

Without Python, it does not calculate numbers by hand. It tells you how to install Python, then asks whether to check the rule files only.

## Install

Install it for Claude Code and Codex with the [skills](https://github.com/vercel-labs/skills) CLI (needs Node.js 22.20 or later):

```bash
npx skills add yitong-expj/context-rx -g -a claude-code -a codex
```

Manual installation does not require Node. Follow the verification steps below the table before copying the reviewed skill files.

| Agent | For all projects | For one project |
|---|---|---|
| Claude Code | `~/.claude/skills/context-rx/` | `<project>/.claude/skills/context-rx/` |
| Codex | `~/.agents/skills/context-rx/` | `<project>/.agents/skills/context-rx/` |

For a manual install, fetch the release you reviewed in an empty directory. This example uses 41.3. Compare the full commit ID with a trusted record. Once verified, copy the skill files, excluding `.git`, to an empty destination from the table. Back up existing installations first and preserve managed links.

```bash
git clone --depth 1 --branch v41.3 https://github.com/yitong-expj/context-rx.git
git -C context-rx rev-parse HEAD
```

AGY, Cursor, Grok Build and Kimi Code also read the Codex copy (`~/.agents/skills/`). Qoder needs its own copy: add `-a qoder` to the command, or put it in `~/.qoder/skills/context-rx/` by hand.

Then start a new session.

### Check the install

1. Run this command in a terminal. It prints one version line for each agent you installed it for, for example `version: "41.3"`:

   ```bash
   grep -H 'version:' ~/.claude/skills/context-rx/SKILL.md ~/.agents/skills/context-rx/SKILL.md
   ```

2. In Claude Code, start a new session and type `/`. If `context-rx` is in the list, Claude Code has found it.

## Usage

You must call it by name. The AI does not start it by itself.

- Claude Code: `/context-rx give this project a checkup and cut what you can`
- Codex: `$context-rx this project has no AGENTS.md yet, set one up`
- Cursor: `/context-rx check my rules`
- AGY (Antigravity) — `/context-rx Check this project’s rules for conflicts. Show me the plan before making changes.`

In AGY, use the slash command to load the skill before the checkup. If you give AGY a file path instead, it may read project files before it sees the skill instructions.

For what happens after the checkup (apply, undo, recheck), see [See it work](#see-it-work).

## Language

Replies and reports come in English or Chinese. It picks the language in this order:

1. the reply language set in your own instructions (said in the chat, written in your global or project rules, or the Claude Code `language` setting);
2. the language of your message;
3. If you type only `/context-rx`, Claude Code and Codex check the system language. AGY and the other assistants use the interface language if known. The fallback is English.

If you write in another language, it replies in that language and writes the report in English. If the language is wrong, just say "in English".

## What it changes, and what it does not

It changes only the items you agree to. It may change: the project's AGENTS.md and CLAUDE.md, Claude Code's MEMORY.md, and verified switches for Claude Code tool search or existing Codex project MCP servers. You handle other settings and permissions yourself.

It does not:

- delete any file;
- make Git commits or pushes;
- change global settings, shared rules or user-level skills as part of "Apply all".

## How it differs from context-xray

[context-xray](https://github.com/BuilderIO/agent-native) also shows where an AI's context goes, and also gives a 0–100 score. The author has read its source code but has not run it. The main differences:

| | context-rx | context-xray |
|---|---|---|
| Looks at | The fixed load at session start, plus session usage | Where context goes inside sessions |
| Gives you | Which file and which lines to change; it makes the change after you agree | Tips on prompts and habits |
| Changes files | Backs up first, supports item-by-item recovery and rechecks on request | Does not change your rules or settings |
| Runs on | Python 3.8+ | Node.js |

To see where a session spends most, either tool works. To actually cut the extra fixed load, use context-rx.

## Data and privacy

- The local configuration check returns only the tool search state or the registration status of a known MCP server. Checking Codex TOML requires Python 3.11 or later. Skip changes when status is unknown. Keep raw settings out of chat.
- The scripts read local session metadata to identify the project. By default, they count usage only in this project. Running `usage_report.py` with `--file` selects specific Claude Code logs. Only with your explicit permission may the agent use `--cross-project` to count calls to the listed tools in other projects using the same agent. Reports omit those project paths. Fresh verification sessions use your model service and incur additional usage.
- Reports go to `~/.local/state/context-rx/reports/` and backups to `~/.local/state/context-rx/backups/`. Keep the HTML and JSON files together. Every run creates a new pair and stops if either file already exists. New reports use mode 0600 and new report directories use 0700. Existing directory permissions stay unchanged.
- Reports can include project paths, model names and rule summaries. Backups can contain original settings. Review files before sharing them. Keep secrets, internal addresses and sensitive rules out of verification questions by using aliases.
- The agent evaluates answers against the original criteria and supplies redacted task evidence. The scripts check records and scope. They cannot independently verify a response's meaning, authorization or the authenticity of evidence.

## Undo and uninstall

**Undo a project change.** Use the same agent in the original project. Ask "Preview the recovery scope for item 4". Check the batch, item and files before saying "undo 4". If a file has changed since the edit, the backup is incomplete or multiple changes share the file, review the differences first. Never overwrite later edits with an old backup.

Automatic recovery covers eligible existing regular `.md` and `.mdc` files on POSIX systems with hard-link support in the same directory. For settings, review only the keys that changed. After recovery, the agent checks the affected rules again. File restoration and rule verification have separate results.

**Roll back the skill.** Changing the skill version leaves project edits in place. If you need to undo a numbered change, handle it before switching versions.

1. Move the installed folder or link to a backup location outside the skills folders.
2. In an empty directory, run `git clone --depth 1 --branch v41.2 https://github.com/yitong-expj/context-rx.git`.
3. Follow the [manual installation steps](#install) for the cloned directory and copy it to the original install location.
4. Start a new session and check the version.

**Uninstall.** Remove `context-rx` from the skills folder. Local reports and backups remain available.

## Known limits

- Skill usage counts cover common ASCII identifiers up to 96 characters. Markdown rechecks skip links and files over 2 MiB. Missing records do not prove that a skill was unused.

- It reads the internal session log formats of Claude Code and Codex. When those tools update, the format may change and the numbers may become wrong.
- The skill's instructions are written in Chinese. Replies and reports support English and Chinese. A native English speaker has not yet reviewed the English text; corrections are welcome.
- The model sometimes picks the wrong language. Say "in English" to fix it.
- Project setup and full checkups in Codex have limited real-world coverage. End-to-end verification in Claude Code is still pending.

## License

MIT. See [LICENSE](LICENSE).
