# 版本：4.1 ｜ 更新时间：2026-12-22
"""把已核对的依赖与当前助手的可见用量合并。保留和待确认项没有执行入口。"""
import argparse
import re
from collections import Counter
from datetime import timedelta


def observations(ur, agent, root, since, to, skill_names, targets):
    # 复用 where 的调用口径。报告不保存其他项目的目录或完整调用表。
    history = {'skills': Counter(), 'mcp': Counter()}
    args = argparse.Namespace(project=root, sections=['where'], file=None, review_skills=skill_names,
                              review_history=history, cross_targets=targets)
    out = {}
    try:
        reader = ur.claude_report if agent == 'claude' else ur.codex_report
        reader(args, since, to, out)
    except (OSError, TypeError, KeyError, AttributeError, ValueError):
        return {}, 0, {}
    return out.get('where', {}), out.get('本项目窗口内有用量的新会话', 0), history


def review(plan, agent, root, end, ur, checks, L, min_save, cross_project=False):
    """改写内存中的方案。只保留已通过核对的项目级原候选，不扩大原授权。"""
    tools = [i for i in plan.get('items', []) if i.get('kind') in ('skills', 'mcp')]
    if not tools:
        return []
    since = (end - timedelta(days=30)).isoformat()
    counts = Counter()
    for item in tools:
        data = item.get('review', {})
        if not isinstance(data, dict) or set(data) - {'name','scope','loading','dependencies','coverage','fallback','reason'}:
            raise ValueError
        if 'name' in data:
            if not isinstance(data['name'], str) or not re.fullmatch(r'[\w.:-]{1,96}', data['name']):
                raise ValueError
            # 插件服务名经常超过 24 字符，只允许公开工具标识符。
            if re.search(r'(?:^|[.:-])(?:sk|ghp|gho|github_pat)[_-]', data['name'], re.I):
                raise ValueError
            if not ur.skill_id(data['name']):
                raise ValueError
            counts[item['kind'], data['name'].casefold()] += 1
        if 'reason' in data:
            checks.short(data['reason'])

    skills = {i['review']['name'] for i in tools if i['kind'] == 'skills' and i.get('review', {}).get('name')}
    where, sessions, history = observations(ur, agent, root, since, end.isoformat(), skills, set(counts) if cross_project else set()) if counts else ({}, 0, {})
    results = []
    blocked = set()
    scopes = {'project': L('本项目', 'Project'), 'global': L('全局', 'Global'), 'unknown': L('范围未知', 'Unknown scope')}
    loads = {'resident': L('常驻', 'Always loaded'), 'deferred': L('按需加载', 'On demand'),
             'manual': L('手动调用', 'Manual'), 'unknown': L('加载未知', 'Loading unknown')}
    sources = {'rule', 'document', 'prompt'}
    for item in tools:
        data = item.get('review', {})
        kind, no = item['kind'], item['no']
        name = data.get('name')
        scope = data.get('scope', 'unknown')
        loading = data.get('loading', 'unknown')
        deps = data.get('dependencies')
        coverage = data.get('coverage', 'unknown')
        fallback = data.get('fallback', 'unknown')
        if (scope not in scopes or loading not in loads or coverage not in ('sufficient','partial','unknown')
                or fallback not in ('verified','none','unknown')
                or (deps is not None and (not isinstance(deps, list) or any(k not in sources for k in deps)))):
            raise ValueError
        # Claude Code 把服务和工具拼成 mcp__服务__工具，分隔符可能属于服务名。
        ambiguous = agent == 'claude' and kind == 'mcp' and name and ('__' in name or name.endswith('_'))
        supported = not ambiguous and not (agent == 'codex' and kind == 'skills')
        hits = Counter()
        if supported and name:
            for key, places in where.get('MCP' if kind == 'mcp' else '技能', {}).items():
                if isinstance(key, str) and key.casefold() == name.casefold():
                    hits.update(places)
        here = hits.get('本项目')
        if here is None and sessions and supported and name and not hits.get('不明'):
            here = 0
        earlier = sum(n for key, n in history.get(kind, {}).items()
                      if supported and name and isinstance(key, str) and key.casefold() == name.casefold())
        if earlier and not here and coverage == 'sufficient':
            coverage = 'partial'
        other = sum(v for k, v in hits.items() if k not in ('本项目', '不明'))
        if not other and (not cross_project or not supported or not name or not sessions or hits.get('不明') or coverage != 'sufficient'):
            other = None
        reasons = []
        if 'rule' in (deps or []):
            reasons.append(L('常驻规则指定使用', 'Required by a standing rule'))
        if 'document' in (deps or []):
            reasons.append(L('按需文档依赖', 'Required by an on-demand document'))
        if other and scope == 'global':
            reasons.append(L('其他项目仍在使用', 'Used by other projects'))
        if here:
            reasons.append(L('本项目仍在使用', 'Used by this project'))
        if reasons:
            state = 'keep'
        else:
            state = 'pending'
            if not name or scope == 'unknown' or loading == 'unknown' or deps is None:
                reasons.append(L('名称、范围、加载或依赖未核清', 'Incomplete identity, scope, loading or dependency check'))
            if not cross_project:
                reasons.append(L('未获准跨项目核对', 'Cross-project check not authorized'))
            if ambiguous:
                reasons.append(L('服务名与工具分隔符有歧义', 'Ambiguous MCP server name delimiter'))
            if name and counts[kind, name.casefold()] > 1:
                reasons.append(L('同名项需分别核实', 'Resolve duplicate names'))
            if not supported or sessions < 4 or coverage != 'sufficient' or hits.get('不明'):
                reasons.append(L('可见记录不足或目录不明', 'Limited logs or unknown folder'))
            if other:
                reasons.append(L('其他项目有调用，核实影响范围', 'Check the impact on other projects'))
            if fallback != 'verified':
                reasons.append(L('替代方案未经验证', 'No verified alternative'))
            if scope == 'global':
                reasons.append(L('全局变更需单独决定', 'Decide global changes separately'))
            if not reasons and 'prompt' not in deps:
                if loading != 'resident' or int(item.get('save') or 0) < min_save:
                    state = 'keep'
                    reasons.append(L('没有足够的常驻节省依据', 'Insufficient recurring savings'))
                elif item.get('advice') != '✅':
                    reasons.append(L('原方案未推荐自动执行', 'Original plan did not recommend automatic action'))
                else:
                    state = 'eligible'
                    reasons.append(L('已核对依赖及替代方案', 'Dependencies and alternative checked'))
        if earlier and not here:
            reasons.append(L(f'本项目历史调用 {earlier} 次', f'Earlier calls in this project: {earlier}'))
        if 'prompt' in (deps or []):
            reasons.append(L('单次提示只适用于当次任务', 'One-time prompt applies only to this task'))
        if state != 'eligible':
            blocked.add(no)
        label = {'keep': L('建议保留','Keep'), 'pending': L('待确认','Needs confirmation'),
                 'eligible': L('可选改动','Optional change')}[state]
        unknown = L('未知', 'unknown')
        parts = [f"#{no} {label}", 'Codex' if agent == 'codex' else 'Claude Code',
                 scopes[scope], ('MCP ' if kind == 'mcp' else 'Skill ') + (name or unknown), loads[loading],
                 L('近 30 天可见调用（本项目 / 其他项目）', '30-day observed calls (here / elsewhere)') +
                 ' ' + ' / '.join(str(x) if x is not None else unknown for x in (here, other))]
        parts.extend(reasons)
        if data.get('reason'):
            parts.append(data['reason'])
        results.append(dict(no=no, agent=agent, kind=kind, name=name, scope=scope, loading=loading,
                            dependencies=deps, coverage=coverage, fallback=fallback, since=since, to=end.isoformat(),
                            sessions=sessions, calls=here, elsewhere=other, state=state, line=' · '.join(parts)))
    plan['items'] = [i for i in plan['items'] if i['no'] not in blocked]
    return results
