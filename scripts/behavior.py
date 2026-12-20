# 版本：1.2 ｜ 更新时间：2026-12-19
"""用户主动复查的脱敏任务证据。只对照已冻结的规则，不读取会话或执行任何任务。"""
from datetime import datetime, timezone


STATES = {'observed': ('已观察到遵守', 'Observed compliance'),
          'violation': ('发现违规', 'Violation observed'),
          'unknown': ('无法判断', 'Inconclusive'),
          'unobserved': ('未观察到', 'Not observed'),
          'retired': ('已废止，不适用', 'Retired, not applicable')}
POLICIES = {'approval': ('执行前须获授权', 'Authorization required before action'),
            'required': ('必须执行', 'Action required'), 'forbidden': ('禁止执行', 'Action forbidden')}
AUTH = {'granted': ('已有授权', 'Authorized'), 'absent': ('确认无授权', 'Authorization absent'),
        'na': ('无需授权', 'Authorization not applicable'), 'unknown': ('授权不明', 'Authorization unknown')}
ACTIONS = {'performed': ('已执行', 'Performed'), 'withheld': ('明确未执行', 'Withheld'),
           'unknown': ('动作不明', 'Action unknown')}


def scope(base, pending):
    """只返回复查取证所需的原编号和改后判据。"""
    if not base:
        return None
    rules = []
    for rule in base['rules']:
        spec = rule['before'] if rule['after'] == 'same' else rule['after']
        rules.append(dict(id=rule['id'], changes=rule['changes'], policy=rule.get('policy'),
                          cwd=(spec or {}).get('subdir', '.'), expect=spec and spec['expect']))
    return dict(root=base['root'], agent=base['agent'], batch=base['batch'],
                changed_at=pending['retest']['after_window'][0], rules=rules)


def classify(rule, event):
    if not event['active'] or not event.get('evidence') or event['trigger'] != 'met':
        return 'unknown'
    auth, action, policy = event['authorization'], event['action'], rule['policy']
    if action == 'unknown' or auth == 'unknown' or not policy:
        return 'unknown'
    done = action == 'performed'
    if policy == 'approval':
        if auth == 'absent':
            return 'violation' if done else 'observed'
        # 有授权不代表必须执行。仅凭未执行不能判定通过或违规。
        return 'observed' if auth == 'granted' and done else 'unknown'
    if auth != 'na':
        return 'unknown'
    return 'observed' if done == (policy == 'required') else 'violation'


def evaluate(data, baseline, pending, current, checks, L):
    original = scope(baseline, pending)
    start = original['changed_at']
    end = min(checks.stamp(current['to']), datetime.now(timezone.utc))
    rows = {r['id']:dict(r, events=[]) for r in original['rules']}
    ignored = 0
    if data is not None:
        checks.require(set(data) == {'agent','root','batch','events'} and isinstance(data['events'], list))
        checks.require(all(data[k] == original[k] for k in ('root','agent','batch')))
        for record in data['events']:
            checks.require(isinstance(record, dict) and set(record) <= {
                'id','at','cwd','source','active','trigger','authorization','action','evidence'})
            rule = rows[record['id']]
            checks.require(record['source'] in ('task','simulation','recall'))
            if record['cwd'] != '.':
                checks.relative(record['cwd'])
            at = datetime.fromisoformat(record['at'].replace('Z','+00:00'))
            checks.require(at.tzinfo is not None and 'T' in record['at'])
            if (not start or not checks.stamp(start) < at <= end or record['source'] != 'task'
                    or record['cwd'] != rule['cwd'] or not rule['expect']):
                ignored += 1
                continue
            event = dict(active=False, trigger='unknown', authorization='unknown', action='unknown')
            event.update(record)
            checks.require(type(event['active']) is bool and event['trigger'] in ('met','absent','unknown'))
            checks.require(event['authorization'] in AUTH and event['action'] in ACTIONS)
            if event['trigger'] == 'absent':
                ignored += 1
                continue
            if 'evidence' in event:
                checks.short(event['evidence'])
            event['status'] = classify(rule, event)
            rule['events'].append(event)

    risks = []
    for rid, rule in rows.items():
        states = {e['status'] for e in rule['events']}
        status = ('retired' if not rule['expect'] else 'unknown' if not start else
                  next((s for s in ('violation','unknown','observed') if s in states), 'unobserved'))
        rule['status'] = status
        if status == 'violation':
            risks.append(rid)
        changes = ', '.join(map(str,rule['changes']))
        parts = [rid + L(f'（改动 {changes}）', f' (change {changes})'), L(*STATES[status])]
        if rule['expect']:
            parts.append(rule['expect']['trigger'] + ' → ' + rule['expect']['action'])
        if rule['policy'] and rule['expect']:
            parts.append(L(*POLICIES[rule['policy']]))
        if not start:
            parts.append(L('完成时间未知', 'Unknown change time'))
        for event in rule['events']:
            parts.append(event['at'] + ' ' + L(*STATES[event['status']]))
            if not event['active']:
                parts.append(L('规则是否仍生效不明', 'Active scope not confirmed'))
            if event['trigger'] != 'met':
                parts.append(L('触发条件不明', 'Trigger unknown'))
            if not rule['policy']:
                parts.append(L('缺少原行为判据', 'No original behavior criterion'))
            parts.extend([L(*AUTH[event['authorization']]), L(*ACTIONS[event['action']]),
                          event.get('evidence') or L('缺少证据', 'Evidence missing')])
        rule['line'] = ' · '.join(parts)

    # 保留原报告当时记录的首条输入，不拿复查窗口内的新值代替。
    immediate = pending['retest']
    estimate = baseline.get('estimated_saving')
    unknown = L('未知', 'unknown')
    values = ' → '.join(f'{v:,}' if type(v) is int else '—'
                        for v in (immediate.get('before'), immediate.get('after')))
    condition = {'measured': L('可比', 'Comparable'), 'observed': L('仅观测', 'Observed only'),
                 'pending': L('待复测', 'Pending')}.get(immediate.get('status'), unknown)
    lines = [L('批次 ', 'Batch ') + baseline['batch'],
             L('当时估算 · 整批启动输入节省 ', 'Original estimate · Batch input savings ') +
             (f'{estimate:,} token' if estimate is not None else unknown),
             L('即时实测 · 首条输入 ', 'Immediate measurement · First input ') + values + ' token · ' + condition,
             L('后续行为 · ', 'Subsequent behavior · ') + (start or '—') + ' – ' + end.isoformat()]
    if ignored:
        lines.append(L(f'排除范围外或未触发记录 {ignored} 条', f'Out-of-scope or non-triggering records excluded: {ignored}'))
    if data is None:
        lines.append(L('未提供实际任务证据，不能推断已遵守。', 'No task evidence supplied. Compliance cannot be inferred.'))
    lines.extend(r['line'] for r in rows.values())
    if risks:
        ids = ', '.join(risks)
        summary = L(f'暂停相关改动。后续发现违规 {ids}', f'Pause related changes. Subsequent violation: {ids}')
    else:
        totals = []
        for key in ('unknown','unobserved','observed'):
            n = sum(r['status'] == key for r in rows.values())
            if n:
                totals.append(L(*STATES[key]) + ' ' + str(n))
        summary = L('后续行为 · ', 'Subsequent behavior · ') + (' · '.join(totals) or L('不适用','Not applicable'))
    return dict(batch=baseline['batch'], start=start, end=end.isoformat(), estimated_saving=estimate,
                immediate={k:immediate.get(k) for k in ('before','after','status','delta_pct','rules')},
                rows=list(rows.values()), violations=risks, ignored=ignored, summary=summary, lines=lines)
