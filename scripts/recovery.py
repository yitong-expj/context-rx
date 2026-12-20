#!/usr/bin/env python3
# 版本：1.6 ｜ 更新时间：2026-12-19
"""按单个改动恢复。只处理已备份的独立规则文件，不执行报告或用户提供的命令。"""
import argparse
from datetime import datetime, timezone
import hashlib
import html
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

sys.dont_write_bytecode = True
_spec = importlib.util.spec_from_file_location('verification', Path(__file__).with_name('verification.py'))
rules = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rules)

MESSAGES = {
    'scope': ('项目、助手、批次或文件范围不符。请核对原方案。', 'Check the original project, agent, batch and file scope.'),
    'backup': ('备份缺失、已变化或不可用。请核对原备份。', 'Missing or changed backup. Check the original backup.'),
    'edited': ('文件在写入后有变化。请先核对差异。', 'File changed since writing. Review the differences first.'),
    'shared': ('无法单独恢复。请按改动编号核对共享文件。', 'Cannot isolate this item. Review the shared files.'),
    'manual': ('包含需单独核对的改动。请核对新建文件、目录或配置。', 'Review new files, directories or settings separately.'),
    'approval': ('恢复授权缺失或预览已变。请核对授权范围。', 'Missing approval or changed preview. Review the approved scope.'),
    'report': ('未找到匹配的即时退步证据。请核对报告和编号。', 'No matching immediate regression. Check report and item.'),
    'attempt': ('已有处理记录。请核对各文件状态，勿重复覆盖。', 'An attempt exists. Review each file before proceeding.'),
    'invalid': ('记录不完整或无法安全操作。请核对证据和文件状态。', 'Incomplete record or unsafe operation. Check evidence and files.'),
    'partial': ('恢复中断。请核对已处理文件和同目录 .context-rx-*/prior。不要重试覆盖。', 'Interrupted. Inspect completed files and adjacent .context-rx-*/prior.'),
    'prepared': ('备份已核对。只执行原方案获准项。', 'Backups checked. Apply only approved changes.'),
    'sealed': ('写入结果已核对。请保留完成时间。', 'Written content checked. Keep the change time.'),
    'ready': ('请核对恢复范围。尚未写入。', 'Review recovery scope. No changes made.'),
    'restored': ('文件已恢复。另行核对受影响规则。', 'Files restored. Check affected rules separately.'),
    'pending': ('文件已恢复。规则待验证。', 'Files restored. Verification pending.'),
    'failed': ('文件已恢复。规则复测失败。请检查对应限制。', 'Files restored. Rule retest failed. Review the affected rules.'),
    'passed': ('文件已恢复。本次规则复测通过。', 'Files restored. Rules passed this retest.'),
    'na': ('文件已恢复。没有适用的改前规则。', 'Files restored. No applicable baseline rules.')
}


class Stop(Exception):
    pass


def check(value, reason='invalid'):
    if not value:
        raise Stop(reason)


def now():
    return datetime.now(timezone.utc).isoformat()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=False).encode('utf-8')


def parse(data):
    return json.loads(data, object_pairs_hook=rules.unique_fields)


def regular(path):
    check(path.is_absolute() and path.resolve(strict=True) == path)
    st = path.lstat()
    check(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_uid == os.getuid())
    check(not (st.st_mode & 0o7000))
    return st


def identity(st):
    return [st.st_dev, st.st_ino, st.st_mode, st.st_gid, st.st_size, st.st_mtime_ns, st.st_ctime_ns]


def snapshot(path, reason='invalid'):
    try:
        before = identity(regular(path))
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
            check(identity(os.fstat(stream.fileno())) == before)
            data = stream.read()
        check(identity(regular(path)) == before)
        return data, dict(identity=before, sha256=sha(data))
    except (OSError, RuntimeError, Stop):
        raise Stop(reason) from None


def save(path, data):
    check(path.parent.resolve(strict=True) == path.parent)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def place(path, data, expected):
    """先暂存新内容。移开现场后再核对，目标重现时绝不覆盖。"""
    staging = Path(tempfile.mkdtemp(prefix='.context-rx-', dir=str(path.parent)))
    prior, candidate = staging / 'prior', staging / 'candidate'
    try:
        save(candidate, data)
        candidate.chmod(stat.S_IMODE(expected['identity'][2]))
        # 不支持独占建立硬链接时，必须在移开目标前退出。
        probe = staging / 'probe'
        os.link(candidate, probe)
        probe.unlink()
        check(candidate.stat().st_gid == expected['identity'][3])
        check(snapshot(path, 'edited')[1] == expected, 'edited')
        os.rename(path, prior)
        try:
            # rename 会改变 ctime。文件身份、权限、修改时间和内容必须不变。
            moved = snapshot(prior, 'edited')[1]
            check(moved['identity'][:-1] == expected['identity'][:-1] and
                  moved['sha256'] == expected['sha256'], 'edited')
            os.link(candidate, path)
        except (OSError, Stop):
            if not os.path.lexists(path):
                os.link(prior, path, follow_symlinks=False)
                prior.unlink()
            raise
        candidate.unlink()
        actual = snapshot(path)[1]
        check(actual['sha256'] == sha(data))
        check(snapshot(prior)[1] == moved, 'edited')
        prior.unlink()
        return actual
    finally:
        if candidate.exists():
            candidate.unlink()
        if not os.path.lexists(prior):
            staging.rmdir()


class Batch:
    def __init__(self, args):
        self.a = args
        self.root = Path.cwd()
        self.home = Path.home().resolve(strict=True)
        self.state = self.home / '.local/state/context-rx'
        batch = args.batch
        check(re.fullmatch(r'[0-9]{14}', batch) and os.name == 'posix', 'scope')
        self.dir = self.state / 'backups' / (batch[:8] + '-' + batch[8:])
        self.meta = self.dir / '.recovery'
        self.scope = dict(root=str(self.root), agent=args.agent, batch=batch)
        self.result = dict(self.scope, item=args.item, files=[], restored=[], rules=[])

    def L(self, zh, en):
        return en if self.a.lang == 'en' else zh

    def target(self, name):
        check(isinstance(name, str) and name.isprintable() and name, 'scope')
        path = Path(name)
        p = path if path.is_absolute() else self.root / path
        check('..' not in p.parts and p.suffix.lower() in ('.md', '.mdc'), 'scope')
        check('.git' not in p.parts and self.state not in p.parents and p.resolve() == p, 'scope')
        home_roots = ('.config/agents', '.agents/skills', '.claude', '.codex/skills')
        check(self.root in p.parents or p == self.home / '.codex/AGENTS.md' or
              any(self.home / r in p.parents for r in home_roots), 'scope')
        rel = p.relative_to(self.home) if self.home in p.parents else Path('abs') / p.relative_to('/')
        check(rel.parts[0] != '.recovery', 'scope')
        return p, self.dir / rel

    def baseline(self, path):
        raw = snapshot(path)[0]
        b = parse(raw)
        check(all(b[k] == self.scope[k] for k in ('agent','root')) and not b.get('retest'), 'scope')
        v = b['verification']['baseline']
        rules.validate(v, str(self.root), self.a.agent)
        check(v['batch'] == self.a.batch, 'scope')
        return b, sha(raw)

    def prepare(self):
        check(self.a.baseline and self.dir.resolve() == self.dir, 'scope')
        baseline = Path(self.a.baseline).absolute()
        _, checksum = self.baseline(baseline)
        plan = parse(sys.stdin.read())
        check(set(plan) == {'files','manual'} and isinstance(plan['files'],list) and plan['files'])
        check(isinstance(plan['manual'],list) and all(type(i) is int and i > 0 for i in plan['manual']))
        entries, paths = {}, set()
        for entry in plan['files']:
            check(set(entry) == {'path','changes'})
            name, ids = entry['path'], entry['changes']
            check(isinstance(ids,list) and ids and all(type(i) is int and i > 0 for i in ids))
            path, backup = self.target(name)
            _, snap = snapshot(path)
            key = tuple(snap['identity'][:2])
            check(key not in paths and backup not in paths, 'shared')
            paths.update((key,backup))
            entries[name] = dict(changes=ids, before=snap)
        self.result['files'] = list(entries)
        self.dir.mkdir(mode=0o700, parents=True, exist_ok=False)
        self.meta.mkdir(mode=0o700)
        for name, entry in entries.items():
            path, backup = self.target(name)
            data, snap = snapshot(path)
            check(entry['before'] == snap, 'edited')
            backup.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
            save(backup, data)
            check(snapshot(backup)[1]['sha256'] == snap['sha256'], 'backup')
        record = dict(self.scope, files=entries, manual=plan['manual'], baseline=str(baseline), checksum=checksum)
        save(self.meta / 'plan.json', encode(record))
        self.result.update(backup=str(self.dir))
        return 'prepared'

    def load(self):
        check(self.dir.resolve(strict=True) == self.dir and self.meta.resolve(strict=True) == self.meta, 'scope')
        raw = snapshot(self.meta / 'plan.json')[0]
        self.plan = parse(raw)
        check(all(self.plan[k] == v for k,v in self.scope.items()), 'scope')
        self.before, checksum = self.baseline(Path(self.plan['baseline']))
        check(checksum == self.plan['checksum'], 'scope')
        self.base = self.before['verification']['baseline']
        self.plan_sha = sha(raw)

    def original(self, name):
        path, backup = self.target(name)
        content, info = snapshot(backup, 'backup')
        check(info['sha256'] == self.plan['files'][name]['before']['sha256'], 'backup')
        return path, content

    def seal(self):
        expected = parse(sys.stdin.read())
        check(isinstance(expected,dict) and set(expected) == set(self.plan['files']), 'scope')
        files = {}
        for name, digest in expected.items():
            self.result['files'].append(name)
            path, _ = self.original(name)
            info = snapshot(path, 'edited')[1]
            check(info['sha256'] == digest, 'edited')
            check(info['identity'][2:4] == self.plan['files'][name]['before']['identity'][2:4], 'edited')
            files[name] = info
        at = now()
        save(self.meta / 'seal.json', encode(dict(plan=self.plan_sha, files=files, changed_at=at)))
        self.result['changed_at'] = at
        return 'sealed'

    def select(self):
        item = self.a.item
        check(item and item > 0, 'scope')
        self.receipt = self.meta / ('restored-%s.json' % item)
        self.attempt = self.meta / ('attempt-%s.json' % item)
        self.seal = parse(snapshot(self.meta / 'seal.json')[0])
        check(self.seal['plan'] == self.plan_sha and set(self.seal['files']) == set(self.plan['files']), 'scope')
        entries = self.plan['files']
        files = [name for name, e in entries.items() if item in e['changes']]
        self.affected = [r for r in self.base['rules'] if item in r['changes']]
        self.result.update(files=files, rules=[r['id'] for r in self.affected])
        check(item not in self.plan['manual'], 'manual')
        check(files, 'scope')
        check(all(entries[name]['changes'] == [item] for name in files), 'shared')

    def regressions(self):
        raw = snapshot(Path(self.a.report).absolute(), 'report')[0]
        d = parse(raw)
        check(d.get('root') == str(self.root) and d.get('agent') == self.a.agent and not d.get('recheck'), 'report')
        check(d['verification']['baseline'] == self.base, 'report')
        check(d['before_path'] == self.plan['baseline'], 'report')
        changed = self.seal['changed_at']
        check(rules.stamp(d['retest']['after_window'][0]) == rules.stamp(changed), 'report')
        v = rules.report(self.base, d['verification']['followup'], self.before, d, changed, self.L)
        ids = [r['id'] for r in v['rows'] if rules.regressed(r) and r['id'] in self.result['rules']]
        check(ids, 'report')
        self.result['regressions'] = ids
        return sha(raw)

    def preview(self):
        check(not os.path.lexists(self.attempt) and not os.path.lexists(self.receipt), 'attempt')
        check(bool(self.a.report) != self.a.undo, 'scope')
        evidence = self.regressions() if self.a.report else 'undo'
        for name in self.result['files']:
            path, _ = self.original(name)
            check(snapshot(path, 'edited')[1] == self.seal['files'][name], 'edited')
        self.result['digest'] = sha(encode([self.seal, self.a.item, evidence]))
        return 'ready'

    def restore(self):
        self.preview()
        check(self.a.approve and self.a.approve == self.result['digest'], 'approval')
        save(self.attempt, encode(dict(self.result, started_at=now())))
        restored = {}
        try:
            for name in self.result['files']:
                path, original = self.original(name)
                restored[name] = place(path, original, self.seal['files'][name])
                self.result['restored'].append(name)
                save(self.meta / ('step-%d-%d.json' % (self.a.item, len(restored))), encode({name:restored[name]}))
            self.result.update(restored_at=now(), verification='pending')
            save(self.receipt, encode(dict(self.result, targets=restored, seal=sha(encode(self.seal)))))
        except (OSError, Stop, RuntimeError):
            raise Stop('partial') from None
        return 'restored'

    def history(self, start):
        # 仅合并当时确有回答的记录，不能把上回缺测、过期或未来的记录补成有效证据。
        prior = []
        for path in sorted(self.meta.glob('checks-%d-*.json' % self.a.item)):
            record = parse(snapshot(path)[0])
            evidence = record['evidence']
            rules.validate(evidence, str(self.root), self.a.agent, self.affected)
            check(record['restored_at'] == start and evidence['batch'] == self.a.batch, 'scope')
            for c in evidence['checks']:
                answered = (c['method'] in ('recall', 'read') or
                            (c['method'] == 'simulate' and c['decision'] not in ('skip', 'unavailable')))
                if (answered and c['fresh'] and
                        rules.stamp(start) < rules.stamp(c['at']) <= rules.stamp(record['checked_at'])):
                    prior.append(c)
        return prior

    def verify(self):
        receipt = parse(snapshot(self.receipt)[0])
        check(receipt['seal'] == sha(encode(self.seal)) and receipt['item'] == self.a.item, 'scope')
        check(set(receipt['targets']) == set(self.result['files']), 'scope')
        self.result.update(restored=receipt['restored'], restored_at=receipt['restored_at'],
                           verification='pending', regressions=receipt.get('regressions', []))
        for name, info in receipt['targets'].items():
            path = self.target(name)[0]
            check(snapshot(path, 'edited')[1] == info, 'edited')
        start, end = receipt['restored_at'], now()
        evidence = parse(sys.stdin.read())
        rules.validate(evidence, str(self.root), self.a.agent, self.affected)
        check(evidence['batch'] == self.a.batch, 'scope')
        attempts = self.history(start) + evidence['checks']
        results = {r['id']:rules.evaluate(r, r['before'], attempts, start, end, self.L)
                   for r in self.affected}
        simulations = {r['id']:rules.simulate(r, attempts, start, end, self.L)
                       for r in self.affected if 'simulation' in r and r['before']}
        if simulations:
            self.result.update(simulations=simulations,
                               simulation_overhead=rules.overhead(evidence['checks'], self.L, simulation=True))
        states = {r['status'] for r in list(results.values()) + list(simulations.values())}
        verdict = ('failed' if 'fail' in states else 'pending' if 'unknown' in states
                   else 'passed' if 'pass' in states else 'na')
        self.result.update(verification=verdict, checked_at=end, checks=results,
                           overhead=rules.overhead(evidence['checks'], self.L))
        save(self.meta / ('checks-%s-%s.json' % (self.a.item, end.replace(':',''))),
             encode(dict(self.result, evidence=evidence)))
        return verdict

    def run(self):
        verb = self.a.verb
        if verb == 'prepare':
            return self.prepare()
        self.load()
        if verb == 'seal':
            return self.seal()
        self.select()
        if verb == 'preview':
            return self.preview()
        if verb == 'restore':
            return self.restore()
        return self.verify()

    def output(self, status, reason):
        self.result.update(status=status, reason=reason, message=self.L(*MESSAGES[reason or status]))
        if self.a.verb in ('restore','verify','preview'):
            self.result['unprocessed'] = [n for n in self.result['files'] if n not in self.result['restored']]
        if self.a.verb in ('restore','verify') and hasattr(self, 'affected'):
            # 历史只追加。脱敏的判据仍在原报告，恢复记录不改原报告。
            name = 'result-%s-%s' % (self.a.item, now().replace(':',''))
            try:
                target = self.meta / (name + '.html')
                self.result['report'] = str(target)
                save(self.meta / (name + '.json'), encode(self.result))
                page = '<!doctype html><meta charset="utf-8"><title>Context Rx</title>'
                page += '<meta name="viewport" content="width=device-width,initial-scale=1">'
                page += '<style>body{font:16px/1.65 system-ui;max-width:46rem;margin:3rem auto;padding:0 1rem;overflow-wrap:anywhere}h1{font-size:1.5rem}</style>'
                page += '<h1>' + html.escape(self.result['message']) + '</h1>'
                for label, key in [(self.L('批次','Batch'),'batch'), (self.L('助手','Agent'),'agent'),
                                   (self.L('改动','Change'),'item'), (self.L('已恢复','Restored'),'restored'),
                                   (self.L('未处理','Unprocessed'),'unprocessed'), (self.L('原退步规则','Regressions'),'regressions'),
                                   (self.L('核对范围','Rules'),'rules'), (self.L('恢复时间','Restored at'),'restored_at'),
                                   (self.L('规则复测','Verification'),'verification')]:
                    value = self.result.get(key)
                    if key == 'verification' and value:
                        value = self.L(*{'pending':('待验证','Pending'), 'passed':('本次通过','Passed this time'),
                                         'failed':('失败','Failed'), 'na':('不适用','Not applicable')}[value])
                    if value:
                        page += '<p><b>' + label + '</b> ' + html.escape(', '.join(value) if isinstance(value,list) else str(value)) + '</p>'
                for field in ('overhead','simulation_overhead'):
                    if self.result.get(field):
                        page += '<p>' + html.escape(self.result[field]['line']) + '</p>'
                for rid, result in self.result.get('simulations',{}).items():
                    page += '<p>' + html.escape(rid + self.L(' · 模拟决策 · ', ' · Simulated decisions · ') + result['detail']) + '</p>'
                for rid, result in self.result.get('checks',{}).items():
                    page += '<p>' + html.escape(rid + ' · ' + result['detail']) + '</p>'
                save(target, page.encode('utf-8'))
            except (OSError, RuntimeError, Stop):
                self.result.pop('report', None)
                self.result['report_error'] = True
        print(encode(self.result).decode('utf-8'))


def main():
    ap = argparse.ArgumentParser(description='Context Rx · 备份、核对与按编号恢复', allow_abbrev=False)
    ap.add_argument('verb', choices=['prepare','seal','preview','restore','verify'])
    ap.add_argument('--agent', required=True, choices=['claude','codex'])
    ap.add_argument('--batch', required=True)
    ap.add_argument('--lang', choices=['zh','en'], default='zh')
    ap.add_argument('--baseline')
    ap.add_argument('--item',type=int)
    ap.add_argument('--report')
    ap.add_argument('--undo', action='store_true')
    ap.add_argument('--approve')
    a = ap.parse_args()
    batch = None
    reason = None
    try:
        batch = Batch(a)
        status = batch.run()
    except Stop as error:
        reason = str(error)
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError, OverflowError, IndexError):
        reason = 'invalid'
    if batch:
        batch.output('blocked' if reason else status, reason)
    else:
        print(json.dumps(dict(status='blocked', reason=reason, message=MESSAGES[reason][a.lang == 'en']), ensure_ascii=False))
    return 2 if reason else 0


if __name__ == '__main__':
    sys.exit(main())
