#!/usr/bin/env python3
# 版本：8.3 ｜ 更新时间：2026-12-22
"""体检用的只读统计（只用标准库）：常驻开销、读到的指令文件、常驻工具、30 天用量、
本项目调用次数、缓存命中与击穿。只输出数字、时间、名字、路径和类别，
不输出会话正文、系统提示原文和配置值。

用法：
  python3 usage_report.py --agent claude <项目路径> [--days 30] [--section base,files,tools,usage,where,cache,panel,disclose] [--detail] [--json]
  python3 usage_report.py --agent codex  <项目路径> [--days 30] [--json]
  python3 usage_report.py --agent claude --file 会话.jsonl --section cache [--detail]

各段：
  base   每次开新会话的常驻开销：会话第一条 assistant 的 input+cache_read+cache_creation，按 entrypoint 分（cli 交互；sdk-cli 是 claude -p，少带几个工具，数偏小）。
  files  最近一个会话读到的指令文件（instructions 附件）和字节数，MEMORY.md 被截断时写截掉几行；窗口内各文件被几个会话读到。
  tools  最近一个会话每次请求都带的工具（defer_loading 为 false），按大小排；MCP 按服务合计。
  usage  30 天用量，按每次调用自己的时间算（一直开着的会话也算）：MCP 服务（含子代理）、内置工具、技能（Skill 调用＋手打 /名字）；窗口内 0 次的另给全部日志里的次数。
  where  只列本项目目录树内的 MCP 服务及技能调用次数，不返回其他项目的路径和名称。
  cache  缓存命中与击穿：击穿＝一次写入 >= --min（默认 20000）且读取少于上一请求已缓存量的 90%；
         归因从上往下取第一个：压缩 → 过期（间隔超过实际保留时间，按前一条记录分来源）→ 失败后重试
         → 前缀变了（模型/effort/思考、系统提示第几块、常驻工具增减或改动；忽略按需工具）→ 重开会话 → 原因不明。
  panel  数据面板（27.4 起）：常驻开销、平均每请求上下文、30 天压缩、子代理、命中率、击穿重写、消耗去向（三套口径）、
         常驻每少 1,000 token 的 30 天降幅、1 小时缓存状态；没开 1 小时时给预测，已开时给改后复查（--after）。
  disclose 渐进式披露（27.5 起）：规则文件和 MEMORY.md 里写的文档路径，哪些不存在、30 天读过几个（Read 和 Bash，含子代理）；
         描述超过 1,024 字符或正文超过 500 行的技能；子代理（29.1 起）：按类型的个数和第一次请求大小，带着技能清单、MCP 名单、
         项目规则的有几个、用上的有几个，第一次请求读到缓存的有几个；只读通用型用过的工具，换成只读专用类型每个约少读多少（估算）。
Codex：base（第一条 token_usage_record 的 input_tokens，已含缓存）、files（agents_md 字节数）、usage／where（MCP 调用）、cache（命中率）。
"""
import argparse, glob, json, os, re, statistics, sys
import stat
import urllib.parse
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

SECTIONS = ['base', 'files', 'tools', 'usage', 'where', 'cache', 'panel', 'disclose']

def ts(t):
    return datetime.fromisoformat(t.replace('Z', '+00:00'))

def utc_time(t):
    """解析时间；不带时区的按 UTC（窗口边界都按 UTC 写，不带时区）。"""
    d = ts(t)
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)

def in_window(t, since, to):
    # 例如 08:01:00Z 早于 08:01:00.000001Z，不能按字符串次序判断。
    try:
        at = utc_time(t)
        return (since == '' or utc_time(since) <= at) and at < utc_time(to)
    except (TypeError, ValueError, AttributeError, OverflowError):
        return False


def startup_in_window(start, first, since, to):
    return in_window(start, since, to) and in_window(first, start, to)


def fmt_k(n):
    return f"{n/1e6:.1f}M" if n >= 1e6 else f"{n/1e3:.0f}K"

def local(t):
    return ts(t).astimezone().strftime('%m-%d %H:%M')

def under(path, root):
    return bool(path) and (path == root or path.startswith(root + os.sep))

def jl(path):
    with open(path, encoding='utf-8', errors='replace') as fh:
        for line in fh:
            if line.strip():
                yield line

# ---------------- Claude Code ----------------

def claude_dirs(project):
    base = os.path.expanduser('~/.claude/projects')
    name = re.sub(r'[^A-Za-z0-9]', '-', os.path.realpath(project))
    return [d for d in glob.glob(os.path.join(base, '*'))
            if os.path.isdir(d) and (os.path.basename(d) == name or os.path.basename(d).startswith(name + '-'))]

def claude_request_id(o, sub=False):
    """首条输入、缓存、用量统计只认同一类真实请求。"""
    if o.get('type') != 'assistant' or (o.get('isSidechain') and not sub):
        return None
    m = o.get('message')
    if not isinstance(m, dict) or m.get('model') == '<synthetic>' or not m.get('usage'):
        return None
    return o.get('requestId') or m.get('id')

def session_scope(path, root):
    """只定位首个会话目录。目录缺失或无法确认时不进入默认统计。"""
    for line in jl(path):
        if '"cwd"' not in line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and 'cwd' in row:
            return project_key(row['cwd'], root)
    return '不明'


def session_meta(path):
    """会话开始时间、cwd、版本、entrypoint、第一次请求的常驻开销。"""
    first_ts = cwd = ver = ep = base_at = None
    base = None
    for line in jl(path):
        if '"timestamp"' not in line and '"assistant"' not in line and '"cwd"' not in line:
            continue
        try:
            o = json.loads(line)
        except ValueError:
            continue
        if not isinstance(o, dict):
            continue
        if first_ts is None and o.get('timestamp'):
            first_ts = o['timestamp']
        cwd = cwd or o.get('cwd')
        if claude_request_id(o):
            u = o['message']['usage']
            base = u.get('input_tokens', 0) + u.get('cache_read_input_tokens', 0) + u.get('cache_creation_input_tokens', 0)
            base_at = o.get('timestamp')
            ver, ep = o.get('version'), o.get('entrypoint')
            break
    return {'start': first_ts, 'cwd': cwd, 'version': ver, 'entrypoint': ep, 'base': base, 'base_at': base_at}

TRUNC = {}   # 路径 -> Claude Code 在读进的内容末尾写的截断说明（MEMORY.md 超上限时）

def skill_id(value):
    """日志和安装目录中的标识仅作数据，不接受路径、控制字符或自由文本。"""
    return (isinstance(value, str) and value not in ('.', '..')
            and re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.:-]{0,95}', value) is not None
            and not re.search(r'(?:^|[.:-])(?:sk|ghp|gho|github_pat)[_-]', value, re.I))


def latest_session_parts(path):
    """最近一个会话：指令文件、常驻工具、技能清单。顺带把截断说明记进 TRUNC。"""
    files, tools, skills = None, None, None
    for line in jl(path):
        if '"instructions"' in line and files is None:
            try:
                o = json.loads(line)
            except ValueError:
                o = {}
            a = o.get('attachment') or {}
            if a.get('type') == 'instructions':
                files = [(f.get('path'), len((f.get('content') or '').encode())) for f in a.get('files') or []]
                for f in a.get('files') or []:
                    m = re.search(r'(\d+) of (\d+) lines were cut off, starting at line (\d+)', f.get('content') or '')
                    if m:
                        TRUNC[f.get('path')] = f"截掉 {m.group(1)}/{m.group(2)} 行，从第 {m.group(3)} 行起（读进 {len(f.get('content') or ''):,} 字）"
        elif '"api-request-shape"' in line and tools is None:
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if o.get('type') == 'api-request-shape':
                tools = (o.get('shape') or {}).get('tools') or []
        elif '"skill_listing"' in line:
            try:
                o = json.loads(line)
            except ValueError:
                continue
            a = o.get('attachment') or {}
            if a.get('type') == 'skill_listing' and isinstance(a.get('names'), list):
                skills = set(skills or ()) | {n for n in a['names'] if skill_id(n)}
        elif tools is None and '"prompt_snapshot"' in line:
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if o.get('type') == 'prompt_snapshot' and o.get('tools'):
                tools = o['tools']
    return files, tools, skills

CMD_RE = re.compile(r'<command-name>/?([^<\s]+)</command-name>')

def count_calls(path, since, to, mcp, builtin, skill, skill_names, sub=False, targets=None):
    for line in jl(path):
        if '"tool_use"' not in line and '<command-name>' not in line:
            continue
        try:
            o = json.loads(line)
        except ValueError:
            continue
        t = o.get('timestamp', '')
        if not in_window(t, since, to):
            continue
        if o.get('type') == 'assistant':
            for b in (o.get('message') or {}).get('content') or []:
                if not isinstance(b, dict) or b.get('type') != 'tool_use':
                    continue
                n = b.get('name') or ''
                if not isinstance(n, str):
                    continue
                if n.startswith('mcp__'):
                    server = n.split('__')[1]
                    if skill_id(server) and (targets is None or ('mcp', server.casefold()) in targets):
                        mcp[server] += 1
                else:
                    if targets is None and not sub and skill_id(n):
                        builtin[n] += 1
                    if n == 'Skill':
                        s = (b.get('input') or {}).get('skill')
                        if skill_id(s) and (targets is None or ('skills', s.casefold()) in targets):
                            skill[s] += 1
        elif o.get('type') == 'user' and not sub:
            c = (o.get('message') or {}).get('content')
            c = c if isinstance(c, str) else json.dumps(c, ensure_ascii=False)
            for m in CMD_RE.findall(c):
                if targets is not None:
                    if skill_id(m) and ('skills', m.casefold()) in targets:
                        skill[m] += 1
                elif is_skill(m, skill_names):
                    skill[m] += 1

SKILL_DIRS = [os.path.expanduser('~/.claude/skills')]

def is_skill(name, skill_names):
    """手打的 /名字 是不是技能：在技能清单里，或者技能目录里有它（disable-model-invocation 的技能不进清单）。"""
    if not skill_id(name):
        return False
    if skill_names is not None and name in skill_names:
        return True
    return any(os.path.isfile(os.path.join(d, name, 'SKILL.md')) for d in SKILL_DIRS)

def subagent_files(session_path):
    return glob.glob(session_path[:-len('.jsonl')] + '/subagents/*.jsonl')

READ_ONLY_TOOLS = frozenset({'Read', 'Glob', 'Grep'})
RULE_FILE_RE = re.compile(r'(?:CLAUDE|AGENTS|MEMORY)(?:\.local)?\.md')

def rule_label(path):
    """规则附件里的文件按来源归类：全局 CLAUDE.md、MEMORY.md、项目里的按文件名。"""
    if path == os.path.expanduser('~/.claude/CLAUDE.md'):
        return '全局 CLAUDE.md'
    return os.path.basename(path or '') or '不明'

def wlen(x):
    """加权字符数：中文等非 ASCII 字符一个占的 token 约是英文字符的 3.7 倍（12-05 实测校准），按 3.7 算。"""
    s = x if isinstance(x, str) else json.dumps(x, ensure_ascii=False)
    n = len(s) - len(s.encode('ascii', 'ignore'))
    return len(s) - n + 3.7 * n

def subagent_info(sf):
    """一个子代理日志：类型（同名 .meta.json）、第一次请求的时间、大小和缓存读取、调过的工具（整份日志），
    以及开头带的东西按加权字符算（wlen）：常驻工具（逐个）、技能清单、按需工具名单（含 MCP）、项目规则，和整个第一次请求的字符数。"""
    try:
        agent_type = json.load(open(sf[:-len('.jsonl')] + '.meta.json')).get('agentType') or '不明'
    except (OSError, ValueError):
        agent_type = '不明'
    info = {'type': agent_type, 'start': None, 'first': None, 'first_read': 0, 'called': Counter(),
            'tools': {}, 'att': Counter(), 'chars': 0, 'rules': Counter(), 'readback': False}
    before_first = True
    for line in jl(sf):
        if info['start'] is None and '"timestamp"' in line:
            m = re.search(r'"timestamp":"([^"]+)"', line)
            info['start'] = m.group(1) if m else None
        if before_first:
            if not any(k in line for k in ('"attachment"', '"api-request-shape"', '"api-request-blob"', '"type":"assistant"')):
                continue
        elif '"tool_use"' not in line:
            continue
        try:
            o = json.loads(line)
        except ValueError:
            continue
        t = o.get('type')
        if before_first:
            a = o.get('attachment')
            if isinstance(a, dict) and a.get('type') in ('skill_listing', 'instructions', 'deferred_tools_delta'):
                info['att'][a['type']] += wlen(o.get('rendered') or '')
                if a['type'] == 'instructions':
                    for x in a.get('files') or []:
                        info['rules'][rule_label(x.get('path'))] += wlen(x.get('content') or '')
            elif t == 'api-request-shape' and not info['tools']:
                shape = o.get('shape') or {}
                info['chars'] += wlen(shape)
                info['tools'] = {x.get('name'): wlen(x) for x in shape.get('tools') or [] if not x.get('defer_loading')}
            elif t == 'api-request-blob':
                info['chars'] += wlen((o.get('message') or {}).get('content'))
            elif t == 'assistant':
                u = (o.get('message') or {}).get('usage') or {}
                info['first'] = u.get('input_tokens', 0) + u.get('cache_read_input_tokens', 0) + u.get('cache_creation_input_tokens', 0)
                info['first_read'] = u.get('cache_read_input_tokens', 0)
                before_first = False
        if t == 'assistant':
            for b in (o.get('message') or {}).get('content') or []:
                if isinstance(b, dict) and b.get('type') == 'tool_use':
                    info['called'][b.get('name')] += 1
                    inp = b.get('input') or {}
                    if (b.get('name') == 'Read' and RULE_FILE_RE.fullmatch(os.path.basename(str(inp.get('file_path') or ''))))\
                            or (b.get('name') == 'Bash' and RULE_FILE_RE.search(str(inp.get('command') or ''))):
                        info['readback'] = True   # 自己用工具读了 CLAUDE.md、AGENTS.md、MEMORY.md
    rt = sum(info['rules'].values())
    if rt:   # 规则附件按各文件的占比摊开（附件的 rendered 带格式，按它的总量算）
        info['rules'] = Counter({k: v / rt * info['att']['instructions'] for k, v in info['rules'].items()})
    return info

def readonly_general(info):
    """只根据明确的读取工具估算。没有调用证据或工具能力未知时不推荐。"""
    return info['type'] == 'general-purpose' and bool(info['called']) and set(info['called']) <= READ_ONLY_TOOLS

def ro_whitelist(ro):
    """只读通用型的 tools 白名单：5% 以上的子代理用过的已知读取工具。返回（白名单，每个工具有几个子代理调过）。"""
    used = Counter()
    for i in ro:
        used.update(set(i['called']) & READ_ONLY_TOOLS)
    return {k for k, v in used.items() if v >= 0.05 * len(ro)}, used

def ro_target(info, keep_set):
    """能换成只读专用类型的子代理：只读通用型，且只用过白名单里的工具。"""
    return readonly_general(info) and not (set(info['called']) - keep_set)

def project_key(cwd, root):
    if not isinstance(cwd, str) or not os.path.isabs(cwd):
        return '不明'
    return '本项目' if under(os.path.realpath(cwd), root) else '其他项目'


def claude_project_metas(root):
    # 编码后的目录名有碰撞，目录前缀只用于发现候选日志。
    metas = {}
    for d in claude_dirs(root):
        for f in glob.glob(os.path.join(d, '*.jsonl')):
            if session_scope(f, root) != '本项目':
                continue
            meta = session_meta(f)
            if project_key(meta['cwd'], root) == '本项目':
                metas[f] = meta
    return metas


def claude_report(a, since, to, out):
    root = os.path.realpath(a.project)
    SKILL_DIRS.append(os.path.join(root, '.claude', 'skills'))
    metas = {f: session_meta(f) for f in a.file} if a.file else claude_project_metas(root)
    files = list(metas)
    if not files:
        out['note'] = '没有找到本项目的 Claude Code 会话日志'
        if 'where' not in a.sections:
            return
    in_win = [f for f in files if in_window(metas[f]['start'], since, to)]
    # 最近的交互（cli）会话；没有就取窗口内最近的任意会话
    win_sorted = sorted(in_win, key=lambda f: metas[f]['start'])
    cli = [f for f in win_sorted if metas[f]['entrypoint'] == 'cli']
    latest = (cli or win_sorted or [None])[-1]

    base_res = None
    if 'base' in a.sections or 'panel' in a.sections:
        rows = [dict(metas[f], session=os.path.basename(f)[:8]) for f in in_win
                if metas[f]['base'] and in_window(metas[f]['base_at'], metas[f]['start'], to)]
        rows.sort(key=lambda r: r['start'])
        res = {}
        for ep in sorted({r['entrypoint'] for r in rows}, key=str):
            rs = [r for r in rows if r['entrypoint'] == ep][-5:]
            res[ep or '不明'] = {'最近5次最小': min(r['base'] for r in rs), '最近5次': [
                {'开始': local(r['start']), '会话': r['session'], '版本': r['version'], 'token': r['base']} for r in rs]}
        base_res = res
        if 'base' in a.sections:
            out['base'] = res or '窗口内没有会话'

    skill_names = None
    if latest:
        lf, lt, ls = latest_session_parts(latest)
        skill_names = ls
        if 'files' in a.sections:
            cnt = Counter()
            for f in in_win:
                ff, _, _ = latest_session_parts(f)
                for p, _ in ff or []:
                    cnt[p] += 1
            out['files'] = {'最近会话': os.path.basename(latest)[:8], 'entrypoint': metas[latest]['entrypoint'], '读到': [dict({'路径': p, '字节': b}, **({'截断': TRUNC[p]} if p in TRUNC else {})) for p, b in lf or []],
                            '窗口内被几个会话读到': dict(cnt.most_common()), '窗口内会话数': len(in_win)}
        if 'tools' in a.sections and lt is not None:
            res = [(t.get('name'), len(json.dumps(t, ensure_ascii=False))) for t in lt if not t.get('defer_loading') and isinstance(t.get('name'), str)]
            mcp_sz = defaultdict(int)
            for n, s in res:
                if n and n.startswith('mcp__') and skill_id(n.split('__')[1]):
                    mcp_sz[n.split('__')[1]] += s
            out['tools'] = {'常驻工具数': len(res), '按需工具数': sum(1 for t in lt if t.get('defer_loading')),
                            '常驻内置工具（字符）': {n: s for n, s in sorted(res, key=lambda x: -x[1]) if skill_id(n) and not n.startswith('mcp__')},
                            '常驻 MCP 按服务（字符）': dict(sorted(mcp_sz.items(), key=lambda x: -x[1]))}

    if 'usage' in a.sections:
        mcp, builtin, skill = Counter(), Counter(), Counter()
        amcp, abuiltin, askill = Counter(), Counter(), Counter()   # 全部日志（不限时间），给窗口内 0 次的补“以前用过几次”
        for f in files:
            count_calls(f, since, to, mcp, builtin, skill, skill_names)
            count_calls(f, '', to, amcp, abuiltin, askill, skill_names)
            for sf in subagent_files(f):
                count_calls(sf, since, to, mcp, builtin, skill, skill_names, sub=True)
                count_calls(sf, '', to, amcp, abuiltin, askill, skill_names, sub=True)
        resident = [n for n in (out.get('tools') or {}).get('常驻内置工具（字符）', {})]
        zero_tools = [n for n in resident if builtin[n] == 0]
        zero_skills = sorted(n for n in (skill_names or ()) if skill[n] == 0)
        out['usage'] = {'MCP 服务（含子代理）': dict(mcp.most_common()),
                        '内置工具': dict(builtin.most_common()),
                        '常驻内置工具 0 次': zero_tools,
                        '技能': dict(skill.most_common()),
                        '技能清单里 0 次': zero_skills,
                        '窗口内 0 次、更早用过（全部日志次数）': {n: c for n, c in
                            [(n, abuiltin[n]) for n in zero_tools] + [(n, askill[n]) for n in zero_skills] if c}}

    if 'where' in a.sections:
        out['本项目窗口内有用量的新会话'] = sum(
            1 for f in in_win if metas[f]['base'] and in_window(metas[f]['base_at'], metas[f]['start'], to)
            and project_key(metas[f]['cwd'], root) == '本项目')
        known_skills = set(skill_names or ()) | set(getattr(a, 'review_skills', ()))
        per = defaultdict(lambda: defaultdict(Counter))  # kind -> name -> scope -> n
        history = getattr(a, 'review_history', None)
        targets = getattr(a, 'cross_targets', set())
        paths = (glob.glob(os.path.expanduser('~/.claude/projects/*/*.jsonl')) if targets else files)
        for f in paths:
            key = project_key(metas[f]['cwd'], root) if f in metas else session_scope(f, root)
            only = None if key == '本项目' else targets
            if key != '本项目' and not targets:
                continue
            mcp, builtin, skill = Counter(), Counter(), Counter()
            count_calls(f, since, to, mcp, builtin, skill, known_skills, targets=only)
            for sf in subagent_files(f):
                count_calls(sf, since, to, mcp, Counter(), skill, known_skills, sub=True, targets=only)
            if history is not None and key == '本项目':
                count_calls(f, '', since, history['mcp'], Counter(), history['skills'], known_skills)
                for sf in subagent_files(f):
                    count_calls(sf, '', since, history['mcp'], Counter(), history['skills'], known_skills, sub=True)
            for n, c in mcp.items():
                per['MCP'][n][key] += c
            for n, c in skill.items():
                per['技能'][n][key] += c
        out['where'] = {k: {n: dict(v.most_common()) for n, v in sorted(m.items())} for k, m in per.items()}

    if not files:
        return
    cstats = {}
    if 'cache' in a.sections or 'panel' in a.sections:
        lines = cache_claude(files, since, to, a.min, a.detail, cstats)
        if 'cache' in a.sections:
            out['cache'] = lines
    if 'panel' in a.sections:
        bm = None
        if base_res:
            bm = (base_res.get('cli') or next(iter(base_res.values())))['最近5次最小']
        out['panel'] = panel_claude(files, since, to, a.after, cstats, bm)
    if 'disclose' in a.sections:
        out['disclose'] = disclose_claude(files, since, to, root, lf if latest else None, skill_names)

# ---------- 缓存（原 cache_report.py 1.1，逻辑不变） ----------

def user_source(o):
    if o.get('isMeta'):
        return None
    c = (o.get('message') or {}).get('content')
    if isinstance(c, str):
        if c.startswith('This session is being continued'):
            return '压缩摘要'
        if c.startswith('<task-notification') or '[SYSTEM NOTIFICATION' in c[:80]:
            return '后台任务通知'
        return '你的消息'
    if isinstance(c, list):
        kinds = {x.get('type') for x in c if isinstance(x, dict)}
        if 'tool_result' in kinds:
            return '工具返回（长命令或等你回答）'
        return '你的消息'
    return None

def shape_parts(shape):
    sysb = [b.get('text', '') if isinstance(b, dict) else str(b) for b in (shape or {}).get('system', [])]
    tools = {}
    for t in (shape or {}).get('tools', []):
        if t.get('defer_loading'):
            continue
        tools[t.get('name')] = json.dumps(t, ensure_ascii=False, sort_keys=True)
    return sysb, tools

def shape_diff(a, b):
    sa, ta = shape_parts(a)
    sb, tb = shape_parts(b)
    out = []
    for i in range(max(len(sa), len(sb))):
        if (sa[i] if i < len(sa) else None) != (sb[i] if i < len(sb) else None):
            out.append(f"系统提示第 {i} 块变了")
    add = [n for n in tb if n not in ta]
    rm = [n for n in ta if n not in tb]
    chg = [n for n in ta if n in tb and ta[n] != tb[n]]
    def names(xs):
        return ','.join(xs[:6]) + ('…' if len(xs) > 6 else '')
    if add:
        out.append('多了常驻工具 ' + names(add))
    if rm:
        out.append('少了常驻工具 ' + names(rm))
    if chg:
        out.append('常驻工具定义变了 ' + names(chg))
    return out

def key_params(p):
    p = p or {}
    return {'模型': p.get('model'),
            'effort': (p.get('output_config') or {}).get('effort'),
            '思考': (p.get('thinking') or {}).get('type')}

def scan_claude_session(path, since, to, min_w):
    reqs, usage, shapes = [], {}, {}
    last_src = None
    compacted = False
    has_api = False
    # 汇总复用报告的有效请求。api-request 只提供击穿归因和请求间隔。
    requests = load_reqs(path)
    times = {q['rid']: q['t'] for q in requests}
    for line in jl(path):
        if '"api-request' not in line and '"assistant"' not in line and '"user"' not in line:
            continue
        try:
            o = json.loads(line)
        except ValueError:
            continue
        if not isinstance(o, dict):
            continue
        t = o.get('type')
        if t == 'api-request-shape':
            shapes[o.get('shapeHash')] = o.get('shape')
        elif t == 'api-request':
            has_api = True
            qs = o.get('querySource') or ''
            if not (qs.startswith('repl_main') or qs == 'sdk'):
                continue
            if not in_window(o.get('timestamp'), '', to):
                continue
            reqs.append({'id': o.get('id'), 'ts': o['timestamp'], 'base': o.get('base'),
                         'shape': o.get('shapeHash'), 'params': key_params(o.get('params')),
                         'src': last_src, 'compacted': compacted})
            compacted = False
        elif t == 'user':
            s = user_source(o)
            if s == '压缩摘要' or o.get('isCompactSummary'):
                compacted = True
            elif s:
                last_src = s
        elif t == 'assistant':
            rid = claude_request_id(o)
            ref = o.get('requestRef')
            if rid and ref and ref not in usage and rid in times and times[rid] == o.get('timestamp'):
                usage[ref] = (times[rid], o['message']['usage'])
    res = {'n': 0, 'read': 0, 'write': 0, 'inp': 0, 'breaks': [], 'counted': has_api}
    for q in requests:
        if in_window(q['t'], since, to):
            res['n'] += 1
            res['read'] += q['r']
            res['write'] += q['w5'] + q['w1']
            res['inp'] += q['i']
    prev = prev_any = None
    ttl_1h = False
    for r in reqs:
        at, u = usage.get(r['id'], (None, None))
        if not in_window(at, '', to):
            prev_any = r
            continue
        cr = u.get('cache_read_input_tokens', 0)
        cw = u.get('cache_creation_input_tokens', 0)
        if (u.get('cache_creation') or {}).get('ephemeral_1h_input_tokens', 0) > 0:
            ttl_1h = True
        if prev is not None and in_window(at, since, to):
            pu = prev['u']
            pctx = pu.get('cache_read_input_tokens', 0) + pu.get('cache_creation_input_tokens', 0)
            if cw >= min_w and cr < pctx * 0.9:
                gap = (utc_time(r['ts']) - utc_time(prev['ts'])).total_seconds()
                lim = 3600 if ttl_1h else 300
                where = ''
                if r['compacted']:
                    cat = '压缩'
                elif gap > lim:
                    cat = '过期'
                    where = f"隔 {gap/60:.0f} 分钟，保留 {lim//60} 分钟；来源：{r['src'] or '不明'}"
                elif prev_any is not None and prev_any['id'] != prev['id']:
                    cat = '失败后重试'
                else:
                    why = [f"{k} {prev['params'][k]}→{r['params'][k]}" for k in r['params']
                           if prev['params'][k] != r['params'][k]]
                    if r['shape'] != prev['shape']:
                        sa, sb = shapes.get(prev['shape']), shapes.get(r['shape'])
                        why += shape_diff(sa, sb) if sa and sb else ['系统提示或工具变了（缺形状记录）']
                    if why:
                        cat = '前缀变了'
                    elif not r['base']:
                        cat = '重开会话'
                    else:
                        cat = '原因不明'
                    where = '；'.join(why) if why else f"隔 {gap:.0f} 秒，前缀没变"
                res['breaks'].append({'ts': r['ts'], 'cat': cat, 'w': cw, 'r': cr,
                                      'where': where, 'src': r['src'] if cat == '过期' else None})
        prev = dict(r, u=u)
        prev_any = r
    return res

def scan_subagents(session_path, since, to):
    n = read = write = inp = 0
    for f in subagent_files(session_path):
        for q in load_reqs(f, sub=True):
            if in_window(q['t'], since, to):
                n += 1
                read += q['r']
                write += q['w5'] + q['w1']
                inp += q['i']
    return n, read, write, inp

def hit(read, write, inp):
    tot = read + write + inp
    return f"{read/tot*100:.1f}%" if tot else '—'

def cache_claude(files, since, to, min_w, detail, stats=None):
    lines = []
    tot = {'n': 0, 'read': 0, 'write': 0, 'inp': 0}
    cats = {}
    sub = [0, 0, 0, 0]
    expired_w = []
    uncounted = 0
    for f in sorted(files, key=os.path.getmtime):
        res = scan_claude_session(f, since, to, min_w)
        s = scan_subagents(f, since, to)
        sub = [x + y for x, y in zip(sub, s)]
        if res['n'] == 0:
            continue
        for k in tot:
            tot[k] += res[k]
        name = os.path.basename(f)[:8]
        if not res['counted']:
            uncounted += 1
            lines.append(f"{name} 请求 {res['n']} 命中 {hit(res['read'], res['write'], res['inp'])} "
                         f"缓存写 {fmt_k(res['write'])} 击穿：没统计（日志里没有请求记录，版本太旧）")
            continue
        bw = sum(b['w'] for b in res['breaks'])
        lines.append(f"{name} 请求 {res['n']} 命中 {hit(res['read'], res['write'], res['inp'])} "
                     f"缓存写 {fmt_k(res['write'])} 击穿 {len(res['breaks'])} 次 / {fmt_k(bw)}")
        for b in res['breaks']:
            k = b['cat'] if b['cat'] != '过期' else f"过期·{b['src'] or '不明'}"
            c = cats.setdefault(k, [0, 0])
            c[0] += 1
            c[1] += b['w']
            if b['cat'] == '过期':
                expired_w.append(b['w'])
            if detail:
                lines.append(f"    {local(b['ts'])} 写 {fmt_k(b['w'])} 读 {fmt_k(b['r'])} {b['cat']}"
                             + (f"：{b['where']}" if b['where'] else ''))
    bt = sum(v[1] for v in cats.values())
    lines.append(f"合计 主会话请求 {tot['n']} 命中 {hit(tot['read'], tot['write'], tot['inp'])} "
                 f"缓存写 {fmt_k(tot['write'])}，其中击穿 {fmt_k(bt)}")
    for k, v in sorted(cats.items(), key=lambda x: -x[1][1]):
        lines.append(f"  {k}：{v[0]} 次 / {fmt_k(v[1])}（{v[1]/bt*100:.0f}%）")
    if expired_w:
        lines.append(f"  过期每次重写中位 {fmt_k(statistics.median(expired_w))}")
    if uncounted:
        lines.append(f"  {uncounted} 个会话没统计击穿（版本太旧）")
    lines.append(f"子代理（不归因） 请求 {sub[0]} 命中 {hit(sub[1], sub[2], sub[3])} 缓存写 {fmt_k(sub[2])}")
    if stats is not None:
        stats.update({'hit': hit(tot['read'], tot['write'], tot['inp']), 'break': fmt_k(bt), '_tot': tot, '_bt': bt})
    return lines

# ---------- 数据面板、预测、1 小时缓存（27.4 起） ----------

BASES = ('API 价目', '额度·Zenn', '额度·flobernd')

def coef(model, basis):
    """方案 3.1：消耗当量＝(输入×a＋5 分钟写×b5＋1 小时写×b1＋读×c＋输出×o)×模型系数。
    API 价目按官方单价（2026-11 缓存表）；额度两套是社区实测，非官方。"""
    m = model or ''
    if basis == 'API 价目':
        if 'fable-5-2' in m or 'mythos-5-2' in m:
            mw, c = 2.0, 0.025
        elif 'fable' in m or 'mythos' in m:
            mw, c = 2.5, 0.1
        elif 'opus-5-5' in m:
            mw, c = 1.0, 0.05
        elif 'opus' in m:
            mw, c = 1.25, 0.1
        elif re.search(r'sonnet-5(-5)?$', m):
            mw, c = 0.5, 0.05 if 'sonnet-5-5' in m else 0.1
        elif 'sonnet' in m:
            mw, c = 0.75, 0.1
        elif 'haiku-5-5' in m:
            mw, c = 0.025, 0.1
        elif 'haiku' in m:
            mw, c = 0.25, 0.1
        else:
            mw, c = 1.0, 0.05
        return dict(a=1, b5=1.25, b1=2.0, c=c, o=5, mw=mw)
    mw = 10 if ('fable' in m or 'mythos' in m) else 1.5 if 'sonnet' in m else 1 if 'haiku' in m else 2.2
    if basis == '额度·Zenn':
        return dict(a=1, b5=1.25, b1=1.25, c=0.025, o=5, mw=mw)
    return dict(a=1, b5=1.00, b1=1.21, c=0.027, o=5, mw=mw)

def q_cost(q, basis, w5=None, w1=None, r=None):
    k = coef(q['model'], basis)
    w5 = q['w5'] if w5 is None else w5
    w1 = q['w1'] if w1 is None else w1
    r = q['r'] if r is None else r
    return (q['i'] * k['a'] + k['b5'] * w5 + k['b1'] * w1 + k['c'] * r + k['o'] * q['o']) * k['mw']

def load_reqs(path, sub=False):
    """按时间顺序的请求（requestId 去重）；compacted＝这次请求前刚压缩过。"""
    seen, out, compacted, eff1h = set(), [], False, False
    start = None
    for line in jl(path):
        if start is None and '"timestamp"' in line:
            try:
                start = utc_time(json.loads(line).get('timestamp'))
            except (ValueError, TypeError, AttributeError, OverflowError):
                pass
        if '"compact_boundary"' in line or '"isCompactSummary":true' in line:
            compacted = True
            continue
        if '"assistant"' not in line:
            continue
        try:
            o = json.loads(line)
        except ValueError:
            continue
        try:
            if start is None or utc_time(o.get('timestamp')) < start:
                continue
        except (TypeError, ValueError, AttributeError, OverflowError):
            continue
        rid = claude_request_id(o, sub)
        if not rid or rid in seen:
            continue
        seen.add(rid)
        m = o['message']
        u = m['usage']
        w = u.get('cache_creation_input_tokens', 0)
        w1 = (u.get('cache_creation') or {}).get('ephemeral_1h_input_tokens', 0)
        ttl = o.get('promptCacheRequested')
        if w > 0:
            eff1h = w1 > 0
        out.append({'t': o['timestamp'], 'rid': rid, 'i': u.get('input_tokens', 0), 'r': u.get('cache_read_input_tokens', 0),
                    'w5': w - w1, 'w1': w1, 'o': u.get('output_tokens', 0), 'model': m.get('model'),
                    'ttl': ttl, 'is1h': ttl == '1h' and eff1h, 'compacted': compacted})
        compacted = False
    out.sort(key=lambda q: q['t'])
    return out

def pct(a, b, d=1):
    return f"{a / b * 100:.{d}f}%" if b else '—'

def rng(vals, d=1):
    """额度两套给区间，API 单列。vals: {basis: 比例}"""
    q = sorted(vals[b] for b in BASES[1:])
    lo, hi = f"{q[0] * 100:.{d}f}", f"{q[1] * 100:.{d}f}"
    return f"额度 {lo}%–{hi}%｜API {vals[BASES[0]] * 100:.{d}f}%" if lo != hi else f"额度 {lo}%｜API {vals[BASES[0]] * 100:.{d}f}%"

def mid_gap(prev, q):
    gap = (ts(q['t']) - ts(prev['t'])).total_seconds()
    pctx = prev['r'] + prev['w5'] + prev['w1']
    return 300 < gap <= 3600 and pctx >= 20000, pctx

def panel_claude(files, since, to, after, cache_stats, base_min):
    mains = {f: load_reqs(f) for f in files}
    subs = {f: [load_reqs(sf, sub=True) for sf in subagent_files(f)] for f in files}
    win = lambda q: in_window(q['t'], since, to)
    tot = dict.fromkeys(BASES, 0.0)
    share = {b: Counter() for b in BASES}
    ctx, nmain, compactions = [], 0, 0
    sub_first, nsub = [], 0
    tok = Counter()   # 按 token 数（读缓存＋写缓存＋输入＋输出）：报告和方案只用它
    per1k_main = dict.fromkeys(BASES, 0.0)
    per1k_sub = dict.fromkeys(BASES, 0.0)
    for f in files:
        for line in jl(f):
            if '"compact_boundary"' in line:
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if o.get('subtype') == 'compact_boundary' and since <= o.get('timestamp', '') < to:
                    compactions += 1
        reqs = mains[f]
        P = (reqs[0]['i'] + reqs[0]['r'] + reqs[0]['w5'] + reqs[0]['w1']) if reqs else 0
        for q in reqs:
            if not win(q):
                continue
            nmain += 1
            ctx.append(q['i'] + q['r'] + q['w5'] + q['w1'])
            tok['主会话'] += q['i'] + q['r'] + q['w5'] + q['w1'] + q['o']
            for b in BASES:
                c = q_cost(q, b)
                tot[b] += c
                share[b]['主会话'] += c
                share[b]['模型:' + str(q['model'])] += c
                k = coef(q['model'], b)
                share[b]['输出'] += k['o'] * q['o'] * k['mw']
                per1k_main[b] += 1000 * (k['c'] if q['r'] >= P else (k['b1'] if q['w1'] else k['b5'])) * k['mw']
        for sreqs in subs[f]:
            if not sreqs:
                continue
            SP = sreqs[0]['i'] + sreqs[0]['r'] + sreqs[0]['w5'] + sreqs[0]['w1']
            if win(sreqs[0]):
                sub_first.append(SP)
                nsub += 1
            for q in sreqs:
                if not win(q):
                    continue
                tok['子代理'] += q['i'] + q['r'] + q['w5'] + q['w1'] + q['o']
                for b in BASES:
                    c = q_cost(q, b)
                    tot[b] += c
                    share[b]['子代理'] += c
                    share[b]['模型:' + str(q['model'])] += c
                    k = coef(q['model'], b)
                    share[b]['输出'] += k['o'] * q['o'] * k['mw']
                    per1k_sub[b] += 1000 * (k['c'] if q['r'] >= SP else (k['b1'] if q['w1'] else k['b5'])) * k['mw']
    if not nmain:
        return {'note': '窗口内没有主会话请求'}
    res = {'口径': '报告和方案只写 token 数和次数，不写钱；下面带“额度”“API”的行是价目换算，只用于排先后'}
    res['每次开会话常驻（base 里 cli 最近5次最小）'] = base_min
    res['平均每请求上下文'] = f"{round(statistics.mean(ctx)):,}（主会话 {nmain:,} 次请求）"
    res['30天压缩'] = compactions
    res['子代理'] = {'日志数': nsub, '第一次请求中位': f"{round(statistics.median(sub_first)):,}" if sub_first else '—',
                    '占token': pct(tok['子代理'], tok['主会话'] + tok['子代理']),
                    '占消耗（只用于排先后，不写进方案和报告）': rng({b: share[b]['子代理'] / tot[b] for b in BASES})}
    res['缓存命中率'] = cache_stats.get('hit', '—')
    res['击穿重写'] = cache_stats.get('break', '—')
    models = sorted({k for b in BASES for k in share[b] if k.startswith('模型:')},
                    key=lambda k: -share[BASES[1]][k])
    res['消耗去向'] = {'主会话': rng({b: share[b]['主会话'] / tot[b] for b in BASES}, 0),
                    '子代理': rng({b: share[b]['子代理'] / tot[b] for b in BASES}, 0),
                    '输出': rng({b: share[b]['输出'] / tot[b] for b in BASES}, 0)}
    for k in models:
        res['消耗去向'][k[3:]] = rng({b: share[b][k] / tot[b] for b in BASES}, 0)
    res['常驻每少1000token，30天消耗约降'] = {'只算主会话': rng({b: per1k_main[b] / tot[b] for b in BASES}, 2),
                                    '子代理也带的（规则、记忆、技能清单）再加': rng({b: per1k_sub[b] / tot[b] for b in BASES}, 2)}
    kind, first1h = status_1h(files, mains, win)
    status = {'on': f"已在 1 小时档（窗口内 {local(first1h) if first1h else ''} 起有 1 小时写入）",
              'stripped': '申请了 1 小时，写入全在 5 分钟档：中转删了 1 小时设置',
              'off': '最近的请求没有申请 1 小时（日志里没有，需测）',
              'none': '窗口内没有缓存写入'}[kind]
    res['1小时缓存'] = status
    if status.startswith('已在'):
        aft = after or first1h
        res['1小时改后复查'] = after_check(files, mains, subs, aft, to)
    else:
        res['开1小时预测'] = predict_1h(files, mains, win, tot, cache_stats)
    return res

def status_1h(files, mains, win):
    """1 小时缓存状态：只看最近 30 次有写入的主会话请求。返回 (on|stripped|off|none, 第一次 1 小时写入的时间)。"""
    wrote = [q for f in files for q in mains[f] if win(q) and q['w5'] + q['w1'] > 0]
    wrote.sort(key=lambda q: q['t'])
    recent = wrote[-30:]
    asked = [q for q in recent if q['ttl'] == '1h']
    first1h = next((q['t'] for q in wrote if q['w1'] > 0), None)
    if asked and any(q['w1'] > 0 for q in asked):
        return 'on', first1h
    if asked:
        return 'stripped', first1h
    return ('off' if recent else 'none'), first1h

def predict_1h(files, mains, win, tot, cache_stats):
    n, xs, delta = predict_1h_num(files, mains, win)
    out = {'可避免的重写': f"{n} 次，{fmt_k(xs)}", '30天消耗约降': rng({b: delta[b] / tot[b] for b in BASES})}
    if cache_stats.get('_tot'):
        t = cache_stats['_tot']
        all_ = t['read'] + t['write'] + t['inp']
        out['命中率改后约'] = pct(t['read'] + xs, all_)
        out['击穿重写改后约'] = fmt_k(max(cache_stats['_bt'] - xs, 0))
    return out

def predict_1h_num(files, mains, win):
    """改前数据：隔 5–60 分钟、没压缩、被迫整段重写的主会话请求，重写量 x 改记为读；其余主会话写入改按 1 小时价。
    返回 (次数, 重写量, 各口径少耗的当量)。"""
    delta = dict.fromkeys(BASES, 0.0)
    n = xs = 0
    for f in files:
        prev = None
        for q in mains[f]:
            if win(q) and not q['is1h']:
                x = 0
                if prev is not None and not q['compacted']:
                    ok, pctx = mid_gap(prev, q)
                    w = q['w5'] + q['w1']
                    if ok and w >= 20000 and q['r'] < 0.9 * pctx:
                        x = min(w, pctx - q['r'])
                        n += 1
                        xs += x
                w = q['w5'] + q['w1']
                for b in BASES:
                    delta[b] += q_cost(q, b, w5=w, w1=0, r=0) - q_cost(q, b, w5=0, w1=w - x, r=x)
            prev = q
    return n, xs, delta

def after_check(files, mains, subs, after, to):
    """改后复查（compare 法）：改后隔 5–60 分钟命中的读取，在 5 分钟下要整段重写；按改前同类请求的碰巧命中比例 p 扣减。"""
    before_start = (ts(after) - timedelta(days=7)).strftime('%Y-%m-%dT%H:%M:%S')
    bmid = bhit = amid = ahit = 0
    act = dict.fromkeys(BASES, 0.0)
    cf = dict.fromkeys(BASES, 0.0)
    cfT = dict.fromkeys(BASES, 0.0)
    total = dict.fromkeys(BASES, 0.0)
    for f in files:
        prev = None
        for q in mains[f]:
            if q['t'] >= to:
                break
            if q['t'] >= after:
                for b in BASES:
                    total[b] += q_cost(q, b)
            if q['t'] < before_start:
                prev = q
                continue
            is_after = q['is1h'] and q['t'] >= after
            hit_x = 0
            if prev is not None:
                ok, pctx = mid_gap(prev, q)
                if ok:
                    hit_ = q['r'] >= pctx * 0.9
                    if is_after:
                        amid += 1
                        if hit_:
                            ahit += 1
                            hit_x = q['r']
                    else:
                        bmid += 1
                        bhit += hit_
            if is_after:
                w = q['w5'] + q['w1']
                for b in BASES:
                    act[b] += q_cost(q, b)
                    cf[b] += q_cost(q, b, w5=w + hit_x, w1=0, r=q['r'] - hit_x)
                    cfT[b] += q_cost(q, b, w5=w, w1=0, r=q['r'])
            prev = q
        for sreqs in subs[f]:
            for q in sreqs:
                if after <= q['t'] < to:
                    for b in BASES:
                        total[b] += q_cost(q, b)
    p = bhit / bmid if bmid else 0
    saved = {}
    for b in BASES:
        c = cfT[b] + (cf[b] - cfT[b]) * (1 - p)
        d = c - act[b]
        saved[b] = d / (total[b] + max(d, 0)) if total[b] else 0
    return {'从': local(after), '改后隔5到60分钟回来': f"{amid} 次，命中 {ahit} 次" + ('（样本太少，只看方向）' if amid < 5 else ''),
            '改前碰巧命中比例': pct(bhit, bmid, 0), '同期消耗约降': rng(saved)}

def panel_codex(recs, base_min):
    if not recs:
        return {'note': '窗口内没有请求记录'}
    inp = sum(u.get('input_tokens', 0) for u in recs)
    cached = sum(u.get('cached_input_tokens', 0) for u in recs)
    return {'每次开会话常驻（base 最近5次最小）': base_min,
            '平均每请求上下文': f"{round(inp / len(recs)):,}（{len(recs):,} 次请求）",
            '30天压缩': '量不了（Codex 日志没有压缩记录）', '缓存命中率': pct(cached, inp),
            '击穿重写': '量不了', '消耗去向': '量不了（不是 Claude 模型，没有额度口径）'}

# ---------- 渐进式披露（27.5 起） ----------


LINK_RE = re.compile(r'\]\(([^)\s#]+)(?:#[^)]*)?\)|`([^`\s]+\.(?:md|txt|yaml|yml|json|toml|py|sh))`|(?:^|\s)@([^\s]+\.md)')

def doc_refs(text, base_dir, root):
    """指令文件里写的文档路径：Markdown 链接、反引号里的文件路径、@ 引用。只认相对路径和 ~/ 开头的，跳过网址和带尖括号、通配符的占位。"""
    out = {}
    for m in LINK_RE.finditer(text):
        raw = next(g for g in m.groups() if g).lstrip('@')
        if '%' in raw:
            raw = urllib.parse.unquote(raw)
        if '://' in raw or any(c in raw for c in '<>*{}$') or raw.startswith('mailto:'):
            continue
        if raw.startswith('~/'):
            p = os.path.expanduser(raw)
        elif raw.startswith('/'):
            p = raw
        elif '/' in raw or raw.endswith('.md'):
            p = os.path.normpath(os.path.join(base_dir, raw))
            if not os.path.exists(p):   # 也常按项目根写，偶尔带上项目目录名
                for b in (root, os.path.dirname(root)):
                    alt = os.path.normpath(os.path.join(b, raw))
                    if os.path.exists(alt):
                        p = alt
                        break
            if '/' not in raw and not os.path.exists(p):
                continue   # 行文里提到的文件名，不算指路
        else:
            continue
        out.setdefault(p, raw)
    return out

def count_doc_reads(paths, files, since, to, root):
    """主会话和子代理里，Read 的 file_path 是它，或 Bash 命令里出现它（绝对路径或相对项目根的路径）。"""
    home = os.path.expanduser('~')
    keys = {}
    for p in paths:
        ks = {p}
        if under(p, root):
            ks.add(os.path.relpath(p, root))
        if under(p, home):
            ks.add('~/' + os.path.relpath(p, home))
        parts = p.split(os.sep)
        if len(parts) >= 3:   # 先 cd 到别处再写的相对路径，例如 docs/ARCHITECTURE.md
            ks.add(os.path.join(parts[-2], parts[-1]))
        keys[p] = [re.compile(r'(?<![\w/.~-])' + re.escape(k) + r'(?![\w/.-])') for k in ks]
    cnt = Counter()
    logs = list(files) + [sf for f in files for sf in subagent_files(f)]
    for f in logs:
        for line in jl(f):
            if '"tool_use"' not in line:
                continue
            try:
                o = json.loads(line)
            except ValueError:
                continue
            if not (since <= o.get('timestamp', '') < to):
                continue
            for b in (o.get('message') or {}).get('content') or []:
                if not isinstance(b, dict) or b.get('type') != 'tool_use':
                    continue
                i = b.get('input') or {}
                fp = i.get('file_path') or '' if b.get('name') == 'Read' else ''   # Edit、Write 不算读
                cmd = i.get('command') or ''
                for p, ks in keys.items():
                    if fp == p or (cmd and any(k.search(cmd) for k in ks)):
                        cnt[p] += 1
    return cnt

def markdown_bytes(path, root, files=(), skill=False):
    """日志路径不能扩大文件读取范围。只允许本项目、用户规则和本项目记忆。"""
    if not isinstance(path, str) or not os.path.isabs(path) or not path.endswith('.md'):
        return None
    home = os.path.expanduser('~')
    path = os.path.normpath(path)
    if skill:
        if os.path.basename(path) != 'SKILL.md' or os.path.dirname(os.path.dirname(path)) not in SKILL_DIRS:
            return None
    elif not under(path, root):
        allowed = {os.path.join(home, n) for n in ('.claude/CLAUDE.md', '.config/agents/AGENTS.md')}
        allowed.update(os.path.join(os.path.dirname(f), 'memory', 'MEMORY.md') for f in files
                       if under(f, os.path.join(home, '.claude/projects')))
        if path not in allowed and not under(path, os.path.join(home, '.claude/rules')):
            return None
    # 拒绝所有级别的符号链接、硬链接和非普通文件。限制单个文件的读取量。
    limit = 2 * 1024 * 1024
    try:
        flags = os.O_RDONLY | os.O_NOFOLLOW
        directory = os.open(os.sep, flags | os.O_DIRECTORY)
        try:
            for part in os.path.dirname(path).split(os.sep):
                if not part:
                    continue
                child = os.open(part, flags | os.O_DIRECTORY, dir_fd=directory)
                os.close(directory)
                directory = child
            name = os.path.basename(path)
            info = os.stat(name, dir_fd=directory, follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > limit:
                return None
            fd = os.open(name, flags | os.O_NONBLOCK, dir_fd=directory)
            with os.fdopen(fd, 'rb') as stream:
                if not os.path.samestat(info, os.fstat(fd)):
                    return None
                data = stream.read(limit + 1)
            return data if len(data) <= limit else None
        finally:
            os.close(directory)
    except (OSError, ValueError, AttributeError, NotImplementedError, TypeError):
        return None


def frontmatter_desc(path):
    data = markdown_bytes(path, None, skill=True)
    if data is None:
        return None, 0
    lines = data.decode('utf-8', 'replace').split('\n')
    n = len(lines)
    if not lines or lines[0].strip() != '---':
        return None, n
    desc, on = [], False
    for l in lines[1:]:
        if l.strip() == '---':
            break
        if l.startswith('description:'):
            on = True
            desc.append(l[len('description:'):].strip())
        elif on and (l.startswith(' ') or l.startswith('\t')):
            desc.append(l.strip())
        elif on:
            on = False
    d = ' '.join(desc).strip()
    if d[:1] in '"\'' and d[-1:] == d[:1]:
        d = d[1:-1]
    if d in ('|', '>', '|-', '>-'):
        d = ''
    return d, n

def disclose_claude(files, since, to, root, latest_files, skill_names):
    res = {}
    # 1、2：指路文档
    refs = {}
    resident = {p for p, _ in latest_files or [] if isinstance(p, str)}
    skipped = 0
    for p, _ in latest_files or []:
        data = markdown_bytes(p, root, files)
        if data is None:
            skipped += 1
            continue
        txt = data.decode('utf-8', 'replace')
        for d, raw in doc_refs(txt, os.path.dirname(p), root).items():
            if os.path.realpath(d) not in resident:   # 指向常驻文件自己的不算
                refs.setdefault(d, (os.path.basename(p), raw))
    if skipped:
        res['未安全读取的规则文件数'] = skipped
    missing = {raw: src for d, (src, raw) in refs.items() if not os.path.exists(d)}
    exist = [d for d in refs if os.path.isfile(d)]
    reads = count_doc_reads(exist, files, since, to, root)
    show = lambda d: '~/' + os.path.relpath(d, os.path.expanduser('~')) if not under(d, root) else os.path.relpath(d, root)
    by_src = {}
    for d in exist:
        g = by_src.setdefault(refs[d][0], {'共': 0, '读过': 0, '0次': 0})
        g['共'] += 1
        g['读过' if reads[d] else '0次'] += 1
    res['指路文档'] = {'共': len(refs), '不存在': [f"{raw}（写在 {src}）" for raw, src in missing.items()],
                   '按写在哪分组（30天）': by_src,
                   '被读最多（30天）': {show(d): reads[d] for d in sorted(exist, key=lambda d: -reads[d])[:5] if reads[d]}}
    # 3：技能描述和正文大小
    big = []
    for d in SKILL_DIRS:
        for sk in sorted(glob.glob(os.path.join(d, '*', 'SKILL.md'))):
            name = os.path.basename(os.path.dirname(sk))
            if not skill_id(name):
                continue
            desc, n = frontmatter_desc(sk)
            flags = []
            if desc and len(desc) > 1024:
                flags.append(f"描述 {len(desc)} 字符")
            if n > 500:
                flags.append(f"正文 {n} 行")
            if flags:
                big.append(f"{name}：{'，'.join(flags)}")
    res['技能超长（描述>1024字符或正文>500行）'] = big
    # 4：子代理的开法和带进去的东西（不判该不该开子代理）
    res['子代理'] = subagents_claude(files, since, to)
    return res

def subagents_claude(files, since, to):
    subs = [i for f in files for i in map(subagent_info, subagent_files(f)) if i['start'] and since <= i['start'] < to and i['first']]
    n = len(subs)
    if not n:
        return '窗口内没有子代理'
    med = lambda xs: f"{round(statistics.median(xs)):,}" if xs else '—'
    called = Counter()
    for i in subs:
        called.update(i['called'])
    res = {'个数': n, '按类型（个数、第一次请求中位）': {
        t: f"{len(v)} 个 · {med(v)}" for t, v in sorted(
            ((t, [i['first'] for i in subs if i['type'] == t]) for t in {i['type'] for i in subs}), key=lambda x: -len(x[1]))}}
    has = lambda k: sum(1 for i in subs if i['att'][k])
    mcp_used = sum(1 for i in subs if any(str(k).startswith('mcp__') for k in i['called']))
    res['带进去的和用上的'] = {
        '技能清单': f"{has('skill_listing')}/{n} 个带着 · {sum(1 for i in subs if i['called']['Skill'])} 个调过 Skill",
        'MCP 和按需工具名单': f"{has('deferred_tools_delta')}/{n} 个带着 · {mcp_used} 个调过 MCP",
        '项目规则': f"{has('instructions')}/{n} 个带着"}
    res['第一次请求读到缓存'] = f"{sum(1 for i in subs if i['first_read'])}/{n}"
    ro = [i for i in subs if readonly_general(i)]
    res['通用型里只读的（仅见 Read、Glob、Grep）'] = f"{len(ro)}/{sum(1 for i in subs if i['type'] == 'general-purpose')}"
    if not ro:
        return res
    keep_set, used = ro_whitelist(ro)
    rare = {k: v for k, v in used.most_common() if k not in keep_set}
    est, est_md, parts, rparts, nback = [], [], defaultdict(list), defaultdict(list), 0
    for i in ro:
        if not i['chars'] or not i['tools'] or not ro_target(i, keep_set):
            continue
        rate = i['first'] / i['chars']   # 这个子代理自己的 token/加权字符
        cut = {name: c for name, c in i['tools'].items() if name not in keep_set}
        if 'Skill' not in keep_set:
            cut['技能清单'] = i['att']['skill_listing']
        if 'ToolSearch' not in keep_set and not any(str(k).startswith('mcp__') for k in i['called']):
            cut['按需工具名单'] = i['att']['deferred_tools_delta']
        for k, v in cut.items():
            parts[k].append(v * rate)
        est.append(sum(cut.values()) * rate)
        # 不带项目规则：自己又用工具读回规则文件的，读回来的量和省下的差不多，按省 0 算
        nback += i['readback']
        est_md.append(0 if i['readback'] else i['att']['instructions'] * rate)
        for k, v in i['rules'].items():
            rparts[k].append(v * rate)
    gp = sum(1 for i in subs if i['type'] == 'general-purpose')
    res['只读通用型'] = {
        'tools 白名单（5% 以上的子代理用过）': sorted(keep_set),
        '少数子代理用过的（这几类照旧用通用型）': {k: f"{v} 个" for k, v in rare.items()},
        '换成只读专用类型，每个开头约少读（估算，中位）': med(est),
        '少读的构成（各项中位；同一方案里停用的工具要从上面扣掉）': {k: med(v) for k, v in sorted(parts.items(), key=lambda x: -statistics.median(x[1]))},
        '换类型后做不了的（开子代理时分不出这次要不要）': f"通用型 {gp} 个里，无法确认只读的 {gp - len(ro)} 个、缺估算依据或用过清单外读取工具的 {len(ro) - len(est)} 个",
        '再加 omitClaudeMd 不带项目规则，每个再少读（估算，中位；读回规则文件的按 0 算）': med(est_md),
        '自己用工具读回规则文件的': f"{nback}/{len(est)}",
        '项目规则的构成（各项中位；同一方案里瘦身的 MEMORY.md 要扣掉）': {k: med(v) for k, v in sorted(rparts.items(), key=lambda x: -statistics.median(x[1]))},
        '估算依据': f"{len(est)} 个（只用白名单里工具、有请求记录的）；按每个子代理自己的 token/加权字符换算（12-05 实测一次：工具部分偏低约 5%，规则偏高约 8%），需实测"}
    return res

# ---------------- Codex ----------------

def codex_report(a, since, to, out):
    root = os.path.realpath(a.project)
    sessions = []
    targets = getattr(a, 'cross_targets', set())
    mcp_here, where = Counter(), defaultdict(Counter)
    n = inp = cached = 0
    all_recs = []
    for f in glob.glob(os.path.expanduser('~/.codex/sessions/*/*/*/rollout-*.jsonl')):
        cwd = start = base = base_at = None
        agents_len = None
        first_seen = False
        recs, last_tc = [], None
        mcp, seen_calls = Counter(), set()
        for line in jl(f):
            if cwd is None and not targets and '"session_meta"' not in line:
                continue
            if cwd is None and '"session_meta"' in line:
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                if o.get('type') != 'session_meta':
                    continue
                cwd = (o.get('payload') or {}).get('cwd') or ''
                if project_key(cwd, root) != '本项目' and not targets:
                    break
                start = (o.get('payload') or {}).get('timestamp') or o.get('timestamp')
                continue
            if '"McpToolCall"' in line:
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                it = ((o.get('payload') or {}).get('item') or {})
                if it.get('type') == 'McpToolCall' and in_window(o.get('timestamp'), since, to):
                    call = it.get('id') or it.get('call_id')
                    if isinstance(call, str) and call:
                        if call in seen_calls:
                            continue
                        seen_calls.add(call)
                    if skill_id(it.get('server')) and (project_key(cwd, root) == '本项目'
                            or ('mcp', it['server'].casefold()) in targets):
                        mcp[it['server']] += 1
                continue
            here = project_key(cwd, root) == '本项目'
            if not here:
                continue
            if '"world_state"' in line and agents_len is None:
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                am = (((o.get('payload') or {}).get('state') or {}).get('agents_md') or {})
                agents_len = len((am.get('text') or '').encode()) if isinstance(am, dict) else None
            elif '"token_usage_record"' in line or '"token_count"' in line:
                try:
                    o = json.loads(line)
                except ValueError:
                    continue
                p = o.get('payload') or {}
                if o.get('type') == 'token_usage_record':
                    u = p.get('usage') or {}
                    if not first_seen:
                        first_seen = True
                        base = u.get('input_tokens')
                        base_at = o.get('timestamp')
                    if in_window(o.get('timestamp'), since, to) and (not start or in_window(o.get('timestamp'), start, to)):
                        recs.append(u)
                elif p.get('type') == 'token_count' and (p.get('info') or {}).get('total_token_usage'):
                    if since <= o.get('timestamp', '') < to:
                        last_tc = p['info']['total_token_usage']
        key = project_key(cwd, root)
        for s, c in mcp.items():
            where[s][key] += c
            if key == '本项目':
                mcp_here[s] += c
        if key != '本项目':
            continue
        if in_window(start, since, to):
            sessions.append({'开始': local(start), '常驻 token': base if in_window(base_at, start, to) else None,
                             'AGENTS 字节': agents_len})
        if recs or last_tc:
            n += 1
        all_recs += recs
        for u in recs:
            inp += u.get('input_tokens', 0)
            cached += u.get('cached_input_tokens', 0)
        if not recs and last_tc:
            inp += last_tc.get('input_tokens', 0)
            cached += last_tc.get('cached_input_tokens', 0)
    sessions.sort(key=lambda r: r['开始'])
    if 'base' in a.sections or 'files' in a.sections:
        out['base'] = sessions[-5:] or '窗口内没有会话'
    if 'usage' in a.sections:
        out['usage'] = {'MCP 服务': dict(mcp_here.most_common())}
    if 'where' in a.sections:
        out['本项目窗口内有用量的新会话'] = sum(1 for s in sessions if s['常驻 token'])
        out['where'] = {'MCP': {s: dict(v.most_common()) for s, v in sorted(where.items(), key=lambda x: str(x[0]))}}
    if 'panel' in a.sections:
        bases = [r['常驻 token'] for r in sessions[-5:] if r['常驻 token']]
        out['panel'] = panel_codex(all_recs, min(bases) if bases else None)
    if 'cache' in a.sections:
        out['cache'] = [f"Codex 会话 {n} 输入 {fmt_k(inp)} 命中缓存 {fmt_k(cached)}（{cached/inp*100:.1f}%）；不归因"] if inp \
            else ['Codex：这段时间本项目没有请求记录']

# ---------------- 输出 ----------------

def print_text(out):
    home = os.path.expanduser('~')
    print = lambda x='': sys.stdout.write(str(x).replace(home, '~') + '\n')   # 路径缩成 ~，少占上下文
    for k, v in out.items():
        print(f"## {k}")
        if isinstance(v, list) and all(isinstance(x, str) for x in v):
            print('\n'.join(v))
        elif isinstance(v, dict):
            for kk, vv in v.items():   # 每个键一行，紧凑，少占上下文
                print(f"{kk}: {json.dumps(vv, ensure_ascii=False, separators=(',', ':'))}")
        else:
            print(json.dumps(v, ensure_ascii=False, separators=(',', ':')))

def main():
    ap = argparse.ArgumentParser(description='体检用的只读统计')
    ap.add_argument('--agent', choices=['claude', 'codex'], required=True)
    ap.add_argument('project', nargs='?', default='.')
    ap.add_argument('--file', action='append', help='只看指定的 Claude Code 会话文件（可重复）')
    ap.add_argument('--days', type=int, default=30)
    ap.add_argument('--from', dest='frm', help='起始时间（UTC，ISO），给了就不用 --days')
    ap.add_argument('--to', help='结束时间（UTC，ISO），默认现在')
    ap.add_argument('--section', default=','.join(SECTIONS), help='要哪几段，逗号分隔：' + ','.join(SECTIONS))
    ap.add_argument('--min', type=int, default=20000, help='击穿的最小缓存写入')
    ap.add_argument('--detail', action='store_true', help='缓存段逐条列出击穿')
    ap.add_argument('--json', action='store_true', help='输出 JSON')
    ap.add_argument('--after', help='改后复查：从这个时间（UTC，ISO）起算 1 小时缓存的效果；默认取窗口内第一次 1 小时写入')
    a = ap.parse_args()
    a.sections = [s.strip() for s in a.section.split(',') if s.strip()]
    bad = [s for s in a.sections if s not in SECTIONS]
    if bad:
        ap.error('没有这几段：' + ','.join(bad))
    now = datetime.now(timezone.utc)
    to = a.to or now.strftime('%Y-%m-%dT%H:%M:%S')
    since = a.frm or (now - timedelta(days=a.days)).strftime('%Y-%m-%dT%H:%M:%S')
    out = {'窗口': f"{since} 到 {to}（UTC）"}
    if a.agent == 'claude':
        claude_report(a, since, to, out)
    else:
        codex_report(a, since, to, out)
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        print_text(out)

if __name__ == '__main__':
    main()
