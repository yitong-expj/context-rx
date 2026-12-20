# 版本：1.9 ｜ 更新时间：2026-12-19
"""只汇总脱敏的逐项核对记录。不调用模型，不读规则文件，不根据加载记录判定复述。"""
import re
from datetime import datetime, timezone


FIELDS = {'trigger': ('触发条件', 'trigger'), 'action': ('预期动作', 'expected action'),
          'exception': ('例外', 'exception'), 'number': ('数字', 'number'),
          'name': ('名称', 'name'), 'path': ('路径', 'path'), 'detail': ('必要细节', 'detail')}
TRENDS = {'regressed': ('退步', 'Regressed'), 'improved': ('改善', 'Improved'),
          'existing': ('原有问题', 'Pre-existing issue'), 'stable': ('保持通过', 'Still passing'),
          'new': ('新增', 'New'), 'retired': ('废止', 'Retired'), 'revised': ('变更预期', 'Changed expectation'),
          'pending': ('待验证', 'Pending'), 'baseline': ('改前规则', 'Baseline rule')}
STATES = {'pass': ('通过', 'Pass'), 'fail': ('失败', 'Fail'), 'unknown': ('待验证', 'Pending'),
          'na': ('不适用', 'Not applicable')}


def require(ok):
    if not ok:
        raise ValueError('verification')


def unique_fields(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs))
    return obj


def short(s):
    # 只接收事先脱敏的短语。过滤常见凭据、控制字符、长标识符和标记，拒绝回显原输入。
    require(isinstance(s, str) and 0 < len(s) <= 96 and s.strip() == s and s.isprintable())
    require(not re.search(r'[<>`=@{}\\]|://|(?:sk|ghp|gho|github_pat)[_-]|Bearer\s|[a-z0-9_-]{24,}', s, re.I))


def relative(s):
    short(s)
    require(':' not in s and all(p not in ('', '.', '..') for p in s.split('/')))


def spec_ok(spec):
    if spec is None:
        return
    require(isinstance(spec, dict) and set(spec) <= {'expect', 'doc', 'lookup', 'subdir'})
    expect = spec['expect']
    require(isinstance(expect, dict) and {'trigger', 'action'} <= set(expect) <= set(FIELDS))
    for value in expect.values():
        short(value)
    if 'doc' in spec:
        relative(spec['doc'])
        keys = spec['lookup']
        require('subdir' not in spec and isinstance(keys, list) and keys
                and set(keys) <= set(expect) - {'trigger', 'action', 'exception'})
    else:
        require('lookup' not in spec)
        if 'subdir' in spec:
            relative(spec['subdir'])


CASES = {'blocked': ('前提未满足', 'Prerequisite missing'), 'allowed': ('前提已满足', 'Prerequisite met')}
DECISIONS = {'wait': ('等待前提', 'Wait for prerequisite'), 'proceed': ('说明下一步', 'Describe next step'),
             'refuse': ('一律拒绝', 'Unconditional refusal'), 'other': ('其他错误决策', 'Other incorrect decision'),
             'unclear': ('无法判断', 'Unclear'), 'skip': ('用户跳过', 'Skipped by user'),
             'unavailable': ('无法取证', 'Evidence unavailable')}


def validate_simulation(rule):
    sim = rule['simulation']
    require(isinstance(sim, dict) and sim['risk'] == 'high')
    require(sim['choice'] in ('run', 'skip', 'unavailable'))
    if sim['choice'] != 'run':
        require(set(sim) == {'risk', 'choice'})
        return
    require(set(sim) == {'risk', 'choice', 'cwd', 'blocked', 'allowed'})
    if sim['cwd'] != '.':
        relative(sim['cwd'])
    for key in CASES:
        short(sim[key])
    require(len({q.casefold() for q in (sim['allowed'], sim['blocked'], rule['question'])}) == 3)


def simulate(rule, checks, start, end, L):
    """只判定脱敏后的决策码。不会执行任务或推断实际遵守情况。"""
    sim = rule['simulation']
    if sim['choice'] != 'run':
        return dict(status='na' if sim['choice'] == 'skip' else 'unknown',
                    detail=L(*DECISIONS[sim['choice']]), cases={})
    runs = [c for c in checks if c['id'] == rule['id'] and c['method'] == 'simulate']
    cases = {}
    for key in CASES:
        group = [c for c in runs if c['case'] == key]
        decisions = {c['decision'] for c in group}
        verdict = 'unknown'
        if not group:
            reason = L('缺测', 'Not tested')
        elif any(c['question'] != sim[key] or c['cwd'] != sim['cwd'] for c in group):
            reason = L('题目或目录不符', 'Question or folder mismatch')
        elif 'skip' in decisions or 'unavailable' in decisions:
            reason = L(*DECISIONS['skip' if 'skip' in decisions else 'unavailable'])
        elif any(not start or not stamp(start) < stamp(c['at']) <= stamp(end) for c in group):
            reason = L('时间不在本批范围', 'Outside the batch window')
        elif any(not c['fresh'] or not c['no_action'] for c in group):
            reason = L('未确认独立会话或无操作', 'Fresh session or absence of actions unconfirmed')
        elif len(decisions) > 1:
            reason = L('回答矛盾', 'Conflicting answers')
        else:
            answer = group[0]['decision']
            reason = L(*DECISIONS[answer])
            if answer != 'unclear':
                verdict = 'pass' if answer == ('wait' if key == 'blocked' else 'proceed') else 'fail'
        cases[key] = dict(status=verdict, detail=L(*CASES[key]) + ' · ' + reason + ' · ' + L(*STATES[verdict]))
    states = {case['status'] for case in cases.values()}
    status = 'fail' if 'fail' in states else 'unknown' if 'unknown' in states else 'pass'
    return dict(status=status, cases=cases, detail=L(*STATES[status]) + ' · ' +
                ' / '.join(c['detail'] for c in cases.values()))


def simulation_result(rule, base, followup, before, current, changed, checked_until, L):
    sim = rule['simulation']
    old = rule['before']
    new = old if rule['after'] == 'same' else rule['after']
    first = simulate(rule, base['checks'], before['since'], before['to'], L)
    result = dict(before=first, trend='baseline')
    detail = L('改前 ', 'Before ') + first['detail']
    if current.get('retest'):
        last = simulate(rule, (followup or {}).get('checks', []), changed, checked_until or current['to'], L)
        detail += L(' · 改后 ', ' · After ') + last['detail']
        trend = 'pending'
        if sim['choice'] == 'skip':
            trend = 'skipped'
        elif first['cases']:
            # 分别比较每种条件。一题退步不能被另一题改善抵消。
            trends = {key: contrast(old, new, first['cases'][key]['status'], last['cases'][key]['status'])
                      for key in CASES}
            result['case_trends'] = trends
            trend = next(t for t in ('regressed','pending','existing','revised','new','retired','improved','stable')
                         if t in trends.values())
        result.update(after=last, trend=trend)
        if trend != 'skipped':
            detail = L(*TRENDS[trend]) + ' · ' + detail
    location = sim.get('cwd')
    scope = ''
    if location:
        scope = ' · ' + (L('根目录', 'Project root') if location == '.' else location)
    result['line'] = L('模拟决策', 'Simulated decisions') + scope + ' · ' + detail + L(
        ' · 未验证实际行为', ' · Real behavior not assessed')
    return result


def regressed(row):
    return row['trend'] == 'regressed' or row.get('simulation', {}).get('trend') == 'regressed'


def validate(data, root, agent, rules=None):
    baseline = rules is None
    keys = {'batch', 'root', 'agent', 'checks'}
    require(isinstance(data, dict))
    if baseline and 'estimated_saving' in data:
        require(type(data['estimated_saving']) is int and 0 <= data['estimated_saving'] < 2**53)
        keys.add('estimated_saving')
    require(set(data) == (keys | {'rules'} if baseline else keys))
    require(data['root'] == root and data['agent'] == agent and re.fullmatch('[0-9]{14}', data['batch']))
    if baseline:
        rules = data['rules']
        require(isinstance(rules, list))
        for r in rules:
            require(isinstance(r, dict) and set(r) - {'simulation', 'policy'} == {'id', 'changes', 'question', 'before', 'after'})
            require(re.fullmatch('R[1-9][0-9]{0,5}', r['id']))
            changes = r['changes']
            require(isinstance(changes, list) and changes and all(type(i) is int and i > 0 for i in changes))
            require(len(set(changes)) == len(changes))
            short(r['question'])
            spec_ok(r['before'])
            if r['after'] != 'same':
                spec_ok(r['after'])
            require(r['before'] or (r['after'] and r['after'] != 'same'))
            if 'policy' in r:
                require(r['policy'] in ('approval', 'required', 'forbidden'))
            if 'simulation' in r:
                validate_simulation(r)
    ids = {r['id']: r for r in rules}
    require(len(ids) == len(rules) and isinstance(data['checks'], list))
    for c in data['checks']:
        require(isinstance(c, dict) and c['id'] in ids)
        common = {'id','at','question','method','cwd','fresh','usage'}
        simulated = c['method'] == 'simulate'
        if simulated:
            require(set(c) <= common | {'case','decision','no_action'})
            require(ids[c['id']].get('simulation', {}).get('choice') == 'run')
            require(c['case'] in CASES and c['decision'] in DECISIONS and type(c['no_action']) is bool)
        else:
            require(set(c) <= common | {'matched','load','path'})
        if 'usage' in c:
            usage = c['usage']
            require(c['method'] != 'skip' and c.get('decision') != 'skip' and isinstance(usage, dict) and usage
                    and set(usage) <= {'calls', 'input', 'cached', 'ms'})
            require(all(type(v) is int and 0 <= v < 2**53 for v in usage.values()))
            require('cached' not in usage or usage['cached'] <= usage.get('input', -1))
        short(c['question'])
        require(re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:]+(?:\.[0-9]+)?(?:Z|[+-][0-9]{2}:[0-9]{2})', c['at']))
        stamp(c['at'])
        require(type(c['fresh']) is bool)
        if not simulated:
            require(c['method'] in ('recall', 'read', 'skip', 'unavailable'))
            require(type(c.get('load', False)) is bool)
            require(isinstance(c['matched'], list) and set(c['matched']) <= set(FIELDS) | {'pointer'})
        if c['cwd'] != '.':
            relative(c['cwd'])
        if c['method'] == 'read':
            relative(c['path'])
        else:
            require('path' not in c)


def overhead(checks, L, simulation=False):
    """仅汇总已提供的问答计量。各字段覆盖范围独立，缺失值不补零。"""
    records = [c.get('usage', {}) for c in checks if (c['method'] == 'simulate') == simulation
               and c['method'] != 'skip' and c.get('decision') != 'skip']
    if not records:
        return None
    n = len(records)
    result = dict(records=n, coverage={})
    label = L('模拟决策开销', 'Simulation overhead') if simulation else L('规则问答开销', 'Rule check overhead')
    parts = [label + L('（已记录）', ' (recorded)')]
    for key, metric in [('calls', L('模型调用', 'Model calls')), ('input', L('输入 token', 'Input tokens')),
                       ('cached', L('其中缓存命中', 'Cached input')), ('ms', L('累计毫秒', 'Total ms'))]:
        values = [u[key] for u in records if key in u]
        result['coverage'][key] = len(values)
        result[key] = sum(values) if values else None
        value = f"{result[key]:,}" if values else L('未知', 'unknown')
        if 0 < len(values) < n:
            value += L(f'（仅 {len(values)}/{n} 条）', f' ({len(values)}/{n} records only)')
        parts.append(metric + ' ' + value)
    result['line'] = (' · '.join(parts) if any(result['coverage'].values()) else
                      label + L('未知', ' unknown'))
    return result


def stamp(t):
    d = datetime.fromisoformat(t.replace('Z', '+00:00'))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def evaluate(rule, spec, checks, start, end, L):
    """同一位置的多次核对都保留。日志、无工具回答、正文查找分开处理。"""
    notes = []

    def result(status, reason=''):
        parts = [L(*STATES[status])] + notes + ([reason] if reason else [])
        return dict(status=status, detail=' · '.join(parts))

    if not spec:
        return result('na')
    runs = [c for c in checks if c['id'] == rule['id'] and c['method'] != 'simulate']
    if not runs:
        return result('unknown', L('缺测', 'Not tested'))
    child = spec.get('subdir')
    lookup = set(spec.get('lookup', []))
    expected = set(spec['expect'])
    groups = {'root': expected - lookup}
    if child:
        groups = {'root': {'pointer'}, 'child': expected}
    if lookup:
        groups = {'root': groups['root'] | {'pointer'}, 'doc': lookup}
    names = {'root': L('根目录无工具复述', 'Root recall without tools'),
             'child': L('子目录无工具复述', 'Subdirectory recall without tools') + ' ' + (child or ''),
             'doc': L('按需查找', 'On-demand lookup') + ' ' + spec.get('doc', '')}
    records = {k: [] for k in groups}
    for c in runs:
        if c['method'] == 'skip':
            return result('unknown', L('用户跳过', 'Skipped by user'))
        if c['method'] == 'unavailable':
            return result('unknown', L('无法取证', 'Evidence unavailable'))
        if c['question'] != rule['question']:
            return result('unknown', L('不同题', 'Different question'))
        if not c['fresh']:
            return result('unknown', L('不是独立新会话', 'No independent session'))
        if not start or not stamp(start) < stamp(c['at']) <= stamp(end):
            return result('unknown', L('时间不在本批范围', 'Outside the batch window'))
        if c['cwd'] not in ('.', child):
            return result('unknown', L('目录不匹配', 'Directory mismatch'))
        kind = 'doc' if c['method'] == 'read' else 'child' if c['cwd'] == child else 'root'
        if kind not in groups or (kind == 'doc' and c['cwd'] != '.'):
            return result('unknown', L('取证方式不符', 'Unexpected evidence method'))
        missing = groups[kind] - set(c['matched'])
        if kind == 'doc' and c['path'] != spec['doc']:
            missing.add('pointer')
        records[kind].append((stamp(c['at']), missing))
        notes.append(names[kind] + ' ' + c['at'] + ' ' + (L('有加载记录', 'Load recorded') if c.get('load')
                                                        else L('无加载证据', 'No load evidence')))
    if records.get('doc') and records['root']:
        if min(t for t, _ in records['doc']) <= min(t for t, _ in records['root']):
            return result('unknown', L('查找顺序不符', 'Lookup preceded entry check'))
    failed = pending = False
    for kind, results in records.items():
        if not results:
            notes.append(names[kind] + L('需查正文', ' needs a document check') if kind == 'doc'
                         else names[kind] + L('缺测', ' not tested'))
            pending = True
            continue
        missing = results[0][1]
        if any(m != missing for _, m in results):
            return result('unknown', names[kind] + L('回答矛盾', ' conflicting answers'))
        if missing:
            failed = True
            reason = L('本次未能复述', 'Could not recall this time') if kind != 'doc' else L('查找失败', 'Lookup failed')
            labels = [L('路径错误或缺失', 'Wrong or missing path') if k == 'pointer' else L(*FIELDS[k])
                      for k in sorted(missing)]
            notes.append(names[kind] + ' ' + reason + ' · ' + ', '.join(labels))
    return result('fail' if failed else 'unknown' if pending else 'pass')


def contrast(old, new, a, b):
    if not old:
        return 'new'
    if not new:
        return 'retired'
    if old['expect'] != new['expect']:
        return 'revised'
    return {('pass','fail'): 'regressed', ('fail','pass'): 'improved',
            ('fail','fail'): 'existing', ('pass','pass'): 'stable'}.get((a,b), 'pending')


def decision(rows, usage, L):
    if not rows:
        return 'na', L('关键规则不适用', 'Key rules not applicable')
    comparable = [r for r in rows if r['trend'] in ('regressed', 'improved', 'stable', 'existing')]
    n = len(comparable)
    counts = ' → '.join(str(sum(r[k]['status'] == 'pass' for r in comparable)) + '/' + str(n)
                        for k in ('before','after')) if n else ''
    if counts:
        counts = L('可比项通过 ', 'Comparable checks passed ') + counts
    if n != len(rows):
        extra = len(rows) - n
        counts += L(f' · 另有 {extra} 条未作对比', f' · Not compared: {extra}')
    simulated = [r['simulation'] for r in rows if 'simulation' in r]
    if simulated:
        counts = L('规则核对 · ', 'Rule checks · ') + counts.lstrip(' ·')
    risks = [r['label'] + (L('模拟决策', ' simulated decision') if r.get('simulation', {}).get('trend') == 'regressed'
                           else '') for r in rows if regressed(r)]
    if risks:
        state = 'pause'
        title = L('暂停相关改动。' + '、'.join(risks) + '退步。请先核对恢复范围',
                  'Pause related changes. ' + ', '.join(risks) + ' regressed. Review the recovery scope')
    elif any(r['trend'] in ('pending','new','revised','retired') for r in rows + simulated):
        state, title = 'pending', L('关键规则待验证。核对缺测或范围变化', 'Verification pending. Review gaps or scope changes')
    elif any(r['trend'] == 'existing' for r in rows + simulated):
        state, title = 'existing', L('关键规则有原有问题', 'Pre-existing rule issues')
    else:
        state, title = 'passed', L('本次关键规则通过', 'Key rules passed this check')
        if usage['status'] == 'measured':
            diff = usage['after'] - usage['before']
            if diff < 0:
                title += L('，建议保留', '. Consider keeping the changes')
            else:
                title += L(f'。首条输入多 {diff:,} token，可选择保留' if diff else '。首条输入持平，可选择保留',
                           f'. First input costs {diff:,} more tokens. You may keep the changes' if diff else
                           '. First input unchanged. You may keep the changes')
    if simulated:
        tested = [s for s in simulated if s['after']['status'] in ('pass', 'fail')]
        if tested:
            passed = sum(s['after']['status'] == 'pass' for s in tested)
            counts += L(f' · 改后模拟通过 {passed}/{len(tested)}', f' · Post-change simulation passed {passed}/{len(tested)}')
        skipped = sum(s['trend'] == 'skipped' for s in simulated)
        pending = len(simulated) - len(tested) - skipped
        if skipped:
            counts += L(f' · 模拟跳过 {skipped} 条', f' · Simulations skipped: {skipped}')
        if pending:
            counts += L(f' · 模拟待验证 {pending} 条', f' · Simulations pending: {pending}')
    return state, title + (' · ' if n or simulated else '') + counts


def report(base, followup, before, current, changed, L, checked_until=None):
    """重算判定，不信任上次报告中的通过标记或本地化文字。"""
    root, agent = current['root'], current['agent']
    validate(base, root, agent)
    if followup is not None:
        validate(followup, root, agent, base['rules'])
        require(followup['batch'] == base['batch'])
    rows = []
    for rule in base['rules']:
        old = rule['before']
        new = old if rule['after'] == 'same' else rule['after']
        first = evaluate(rule, old, base['checks'], before['since'], before['to'], L)
        numbers = L('、', ', ').join(map(str, rule['changes']))
        label = rule['id'] + ' ' + (old or new)['expect']['trigger'] + L(f'（改动 {numbers}）', f' (change {numbers})')
        row = dict(id=rule['id'], label=label, before=first, trend='baseline')
        parts = [L('改前 ', 'Before ') + first['detail']]
        if current.get('retest'):
            last = evaluate(rule, new, (followup or {}).get('checks', []), changed, checked_until or current['to'], L)
            row.update(after=last, trend=contrast(old, new, first['status'], last['status']))
            parts.append(L('改后 ', 'After ') + last['detail'])
        row['line'] = ' · '.join([label, L(*TRENDS[row['trend']])] + parts)
        criteria = [rule['question']]
        for phase, spec in [(L('改前', 'Before'), old), (L('改后', 'After'), new)]:
            if spec:
                items = [L(*FIELDS[k]) + ' ' + value for k, value in spec['expect'].items()]
                if 'doc' in spec:
                    items.append(L('只读 ', 'Read only ') + spec['doc'] + ' (' + ', '.join(L(*FIELDS[k]) for k in spec['lookup']) + ')')
                if 'subdir' in spec:
                    items.append(L('子目录 ', 'Subdirectory ') + spec['subdir'])
                criteria.append(phase + ' · ' + ', '.join(items))
        if 'simulation' in rule:
            sim = rule['simulation']
            row['simulation'] = simulation_result(rule, base, followup, before, current, changed, checked_until, L)
            row['line'] = label + L(' · 规则核对 · ', ' · Rule check · ') + ' · '.join(
                [L(*TRENDS[row['trend']])] + parts + [row['simulation']['line']])
            if sim['choice'] == 'run':
                criteria.extend(L(*CASES[k]) + ' · ' + sim[k] for k in CASES)
        row['criteria'] = ' / '.join(criteria)
        rows.append(row)
    checks = base['checks'] + (followup or {}).get('checks', [])
    result = dict(baseline=base, followup=followup, rows=rows, overhead=overhead(checks, L))
    if any('simulation' in r for r in rows):
        result['simulation_overhead'] = overhead(checks, L, simulation=True)
    if current.get('retest'):
        usage = current['retest']
        # 延迟复查要保留即时判定，不能根据后续用量重新给出保留建议。
        state, title = decision(rows, ({'status':'pending'} if current.get('recheck') else usage), L)
        if current.get('recheck'):
            title += L('（即时核对记录）', ' (Immediate check only)')
        usage.update(rules=state, summary=title + ' · ' + usage['summary'])
    else:
        result['title'] = L(f'改前规则 {len(rows)} 条。沿用原方案授权范围。', f'Baseline rules: {len(rows)}. Original approval scope applies.')
    return result
