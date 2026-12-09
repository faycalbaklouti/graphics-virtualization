#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""
lendtrace - analysis of one nested memory-lending run (an output directory of
scripts/dom0/lend-run.sh).

Inputs in DIR:
  xentrace.bin     xentrace of the TRC_MEM class: the xen lane's lending events
                   TRC_MEM+32..41 (xen/include/public/trace.h at b8c34285628a)
  ftrace-cpuN.txt  ftrace text of the privcmd tracepoints and of lendtest's
                   trace markers, one file per CPU buffer
  versions.txt     "cpu_mhz" from xl info, to turn TSC ticks into time

Correlation uses identifiers only: a window is matched between Xen's OPEN and
privcmd_lend_window by (domain, first gfn, frames); a revoke by (window, epoch);
an invalidate callback by (window, gen) and its task.  Order inside one source
is the record order of one CPU buffer.  Timestamps give durations only.

Usage:
  lendtrace.py report DIR [--expect main|interim|f1|teardown|rofault|any]
  lendtrace.py decode FILE
  lendtrace.py selftest WORKDIR [XEN_TRACE_EVIDENCE_DIR]
Exit status 0 when every check holds, 1 otherwise.
"""
import json
import os
import re
import struct
import sys
from collections import Counter, defaultdict

TRC_LOST_RECORDS = 0x0001f001
TRC_TRACE_CPU_CHANGE = 0x0001f003
TRC_MEM = 0x0010f000
LEND_NAMES = ('OPEN', 'CLOSE', 'MAP', 'REVOKE_BEGIN', 'LEAF_CLEAR', 'FLUSH_DONE',
              'REF_PUT', 'REVOKE_END', 'FAULT', 'FAULT_DONE')
LEND_EVENT = {TRC_MEM + 32 + i: n for i, n in enumerate(LEND_NAMES)}
LEND_FIELDS = {
    'OPEN': ('borrower', 'lease', 'gfn:64', 'frames'),
    'CLOSE': ('lease', 'reason'),
    'MAP': ('lease', 'gfn:64', 'frame:64', 'kindflags', 'epoch_lo'),
    'REVOKE_BEGIN': ('lease', 'epoch:64', 'gfn:64', 'frames'),
    'LEAF_CLEAR': ('lease', 'epoch:64', 'last_gfn:64'),
    'FLUSH_DONE': ('lease', 'epoch:64'),
    'REF_PUT': ('lease', 'epoch:64', 'frames'),
    'REVOKE_END': ('lease', 'epoch:64', 'result'),
    'FAULT': ('lease', 'gfn:64', 'access', 'vcpu', 'request:64'),
    'FAULT_DONE': ('request:64', 'reply'),
}
CHAIN = ('REVOKE_BEGIN', 'LEAF_CLEAR', 'FLUSH_DONE', 'REF_PUT', 'REVOKE_END')
WORD_A_PAGE = 0x13   # reader/lendread.c: lend.a = 0x13018
ESRCH = 3
MIN_REVOKES = 100


class TraceError(Exception):
    pass


def s32(v):
    return v - (1 << 32) if v & 0x80000000 else v


# ---- xentrace ----

def read_xentrace(path):
    """Records of a xentrace file, each with cpu and idx (its position in that
    CPU's buffer), event, tsc and words.  TraceError on a malformed file."""
    with open(path, 'rb') as f:
        data = f.read()
    recs, lost = [], []
    pos, cpu, chunk_end = 0, None, 0
    count = defaultdict(int)
    while pos < len(data):
        if pos + 4 > len(data):
            raise TraceError('truncated header at byte %d' % pos)
        hdr, = struct.unpack_from('<I', data, pos)
        ev, n, cyc = hdr & 0x0fffffff, (hdr >> 28) & 7, hdr >> 31
        size = 4 + (8 if cyc else 0) + 4 * n
        if pos + size > len(data):
            raise TraceError('truncated record at byte %d' % pos)
        off, tsc = pos + 4, None
        if cyc:
            tsc, = struct.unpack_from('<Q', data, off)
            off += 8
        words = list(struct.unpack_from('<%dI' % n, data, off))
        if ev == TRC_TRACE_CPU_CHANGE:
            if n != 2 or cyc:
                raise TraceError('bad CPU_CHANGE record at byte %d' % pos)
            if cpu is not None and pos != chunk_end:
                raise TraceError('CPU %d chunk ends at byte %d, not %d' % (cpu, pos, chunk_end))
            cpu, chunk_end = words[0], pos + size + words[1]
            if chunk_end > len(data):
                raise TraceError('CPU %d chunk at byte %d runs past the end' % (cpu, pos))
        else:
            if cpu is None:
                raise TraceError('record before the first CPU_CHANGE, byte %d' % pos)
            if pos + size > chunk_end:
                raise TraceError('record crosses the end of a CPU %d chunk, byte %d' % (cpu, pos))
            r = {'cpu': cpu, 'idx': count[cpu], 'event': ev, 'tsc': tsc, 'words': words}
            count[cpu] += 1
            recs.append(r)
            if ev == TRC_LOST_RECORDS:
                lost.append(r)
        pos += size
    if cpu is not None and pos != chunk_end:
        raise TraceError('the last CPU %d chunk ends early' % cpu)
    return recs, lost


def decode_lend(r):
    name = LEND_EVENT.get(r['event'])
    if name is None:
        return None
    w, i = r['words'], 0
    d = {'name': name, 'cpu': r['cpu'], 'idx': r['idx'], 'tsc': r['tsc']}
    for f in LEND_FIELDS[name]:
        wide = f.endswith(':64')
        if i + (2 if wide else 1) > len(w):
            raise TraceError('%s record with %d words' % (name, len(w)))
        if wide:
            d[f[:-3]] = w[i] | (w[i + 1] << 32)
            i += 2
        else:
            d[f] = w[i]
            i += 1
    if i != len(w):
        raise TraceError('%s record with %d words, expected %d' % (name, len(w), i))
    return d


def lend_records(path):
    recs, lost = read_xentrace(path)
    return [d for d in (decode_lend(r) for r in recs) if d], lost, len(recs)


# ---- ftrace ----

FT_LINE = re.compile(r'^\s*(?P<comm>.*)-(?P<pid>\d+)\s+(?:\(\s*[\d-]+\)\s+)?\[(?P<cpu>\d+)\]\s+'
                     r'(?:\S+\s+)?(?P<ts>\d+\.\d+):\s+(?P<event>\w+):\s?(?P<rest>.*)$')
KV = re.compile(r'(\w+)=(\S+)')


def value(v):
    if v in ('true', 'false'):
        return v == 'true'
    try:
        return int(v, 0)
    except ValueError:
        return v


def read_ftrace(path):
    evs, lost, unparsed = [], 0, 0
    with open(path, errors='replace') as f:
        for line in f:
            line = line.rstrip('\n')
            if not line.strip() or line.startswith('#'):
                continue
            m = re.search(r'LOST (\d+) EVENTS', line)
            if m:
                lost += int(m.group(1))
                continue
            m = FT_LINE.match(line)
            if not m:
                unparsed += 1
                continue
            # 'tp' holds the tracepoint name: invalidate_start has a field named 'event'.
            e = {'pid': int(m.group('pid')), 'cpu': int(m.group('cpu')), 'ts': float(m.group('ts')),
                 'tp': m.group('event'), 'idx': len(evs)}
            rest = m.group('rest')
            if e['tp'] == 'tracing_mark_write':
                e['text'] = rest.strip()
            else:
                for k, v in KV.findall(rest):
                    e[k] = value(v)
                words = [t for t in rest.split() if '=' not in t]
                if words:
                    e['word'] = words[-1]
            evs.append(e)
    return evs, lost, unparsed


def load(d):
    run = {'dir': d}
    run['x'], run['xlost'], run['xn'] = lend_records(os.path.join(d, 'xentrace.bin'))
    cpus = sorted(int(m.group(1)) for m in (re.match(r'ftrace-cpu(\d+)\.txt$', f) for f in os.listdir(d)) if m)
    run['cpus'], run['ft'], run['ftlost'], run['ftunparsed'] = cpus, {}, 0, 0
    for c in cpus:
        evs, lost, unparsed = read_ftrace(os.path.join(d, 'ftrace-cpu%d.txt' % c))
        run['ft'][c] = evs
        run['ftlost'] += lost
        run['ftunparsed'] += unparsed
    run['tsc_khz'] = None
    vp = os.path.join(d, 'versions.txt')
    if os.path.exists(vp):
        with open(vp) as f:
            m = re.search(r'cpu_mhz\s*:\s*([\d.]+)', f.read())
        if m:
            run['tsc_khz'] = float(m.group(1)) * 1000.0
    return run


def all_events(run):
    return [e for c in run['cpus'] for e in run['ft'][c]]


def marker(evs, name):
    for e in evs:
        if e['tp'] == 'tracing_mark_write' and e.get('text') == 'lendtest: ' + name:
            return e['idx']
    return None


# ---- analysis ----

def windows(run):
    """privcmd window -> Xen OPEN record, matched by (domain, first gfn, frames)."""
    xo = [r for r in run['x'] if r['name'] == 'OPEN']
    used, out = set(), {}
    for e in all_events(run):
        if e['tp'] != 'privcmd_lend_window' or e.get('word') != 'open':
            continue
        for k, r in enumerate(xo):
            if k not in used and (r['borrower'], r['gfn'], r['frames']) == (e['dom'], e['first_gfn'], e['nr']):
                used.add(k)
                out[e['window']] = {'lease': r['lease'], 'dom': e['dom'], 'first_gfn': e['first_gfn'], 'nr': e['nr']}
                break
    return out


def chains(run):
    ch, dup = defaultdict(dict), 0
    for r in run['x']:
        if r['name'] in CHAIN:
            k = (r['lease'], r['epoch'])
            if r['name'] in ch[k]:
                dup += 1
            ch[k][r['name']] = r
    return ch, dup


def classify(e, evs, ch, win):
    """One privcmd_lend_revoke: its Xen chain and its enclosing invalidate."""
    out = {'window': e['window'], 'epoch': e['epoch'], 'gfn': e['first_gfn'], 'nr': e['nr'],
           'rc': e['rc'], 'cpu': e['cpu'], 'idx': e['idx'], 'pid': e['pid'], 'gen': None}
    if e['rc'] == -ESRCH:
        out['class'] = 'esrch'
        return out
    if e['rc'] != 0:
        out['class'] = 'error'
        return out
    probs = []
    lease = win.get(e['window'], {}).get('lease')
    c = ch.get((lease, e['epoch']), {}) if lease is not None else {}
    if lease is None:
        probs.append('window without a matching Xen OPEN')
    for s in CHAIN:
        if s not in c:
            probs.append('no ' + s)
    if not probs:
        b = c['REVOKE_BEGIN']
        if (b['gfn'], b['frames']) != (e['first_gfn'], e['nr']):
            probs.append('Xen range 0x%x+%d' % (b['gfn'], b['frames']))
        if len({c[s]['cpu'] for s in CHAIN}) != 1:
            probs.append('steps on several CPUs')
        elif [c[s]['idx'] for s in CHAIN] != sorted(c[s]['idx'] for s in CHAIN):
            probs.append('order ' + ' '.join(s for s in sorted(CHAIN, key=lambda s: c[s]['idx'])))
        if c['REVOKE_END']['result'] != 0:
            probs.append('result %d' % s32(c['REVOKE_END']['result']))
        if not c['REF_PUT']['frames']:
            probs.append('no reference dropped')
    start = end = None
    for j in range(e['idx'] - 1, -1, -1):
        f = evs[j]
        if f['pid'] != e['pid'] or f.get('window') != e['window']:
            continue
        if f['tp'] == 'privcmd_lend_invalidate_end':
            break
        if f['tp'] == 'privcmd_lend_invalidate_start':
            if f['first_gfn'] <= e['first_gfn'] and e['first_gfn'] + e['nr'] <= f['first_gfn'] + f['nr']:
                start = f
            break
    if start:
        out['gen'] = start['gen']
        for j in range(e['idx'] + 1, len(evs)):
            f = evs[j]
            if f['pid'] != e['pid'] or f.get('window') != e['window']:
                continue
            if f['tp'] == 'privcmd_lend_invalidate_end' and f['gen'] == start['gen']:
                end = f
                break
            if f['tp'] == 'privcmd_lend_invalidate_start':
                break
    if probs:
        out['class'], out['problems'] = 'bad', probs
    elif start and end and end.get('ret') is True:
        out['class'] = 'full'
    elif start:
        out['class'], out['problems'] = 'bad', ['no notifier success after the revoke']
    else:
        out['class'] = 'no-notifier'
    return out


def invalidate_pairs(run):
    pairs, unpaired = [], 0
    for c in run['cpus']:
        opened = {}
        for f in run['ft'][c]:
            k = (f['pid'], f.get('window'), f.get('gen'))
            if f['tp'] == 'privcmd_lend_invalidate_start':
                opened[k] = f
            elif f['tp'] == 'privcmd_lend_invalidate_end':
                s = opened.pop(k, None)
                if s:
                    pairs.append({'cpu': c, 'start_idx': s['idx'], 'end_idx': f['idx'], 'gen': s['gen'],
                                  'nr': s['nr'], 'blockable': s.get('blockable'), 'event': s.get('event'),
                                  'ret': f.get('ret'), 'us': (f['ts'] - s['ts']) * 1e6})
        unpaired += len(opened)
    return pairs, unpaired


def xen_us(run, ch, lease, epochs):
    if not run['tsc_khz']:
        return None
    t = 0
    for ep in epochs:
        c = ch.get((lease, ep), {})
        if 'REVOKE_BEGIN' in c and 'REVOKE_END' in c:
            t += c['REVOKE_END']['tsc'] - c['REVOKE_BEGIN']['tsc']
    return t / run['tsc_khz'] * 1000.0


def xen_steps(run, ch, lease, epochs):
    """Mean time of each revoke step (begin->clear, clear->flush done,
    flush done->ref put, ref put->end) over the given epochs, in us."""
    if not run['tsc_khz']:
        return None
    per_us, acc, n = run['tsc_khz'] / 1000.0, [0.0] * 4, 0
    for ep in epochs:
        c = ch.get((lease, ep), {})
        if all(s in c for s in CHAIN):
            t = [c[s]['tsc'] for s in CHAIN]
            for i in range(4):
                acc[i] += (t[i + 1] - t[i]) / per_us
            n += 1
    return [round(a / n, 1) for a in acc] if n else None


def analyze(d, expect):
    rep = {'dir': d, 'expect': expect, 'checks': []}

    def check(ok, what):
        rep['checks'].append([bool(ok), what])
        return ok

    try:
        run = load(d)
    except (TraceError, OSError) as ex:
        check(False, 'trace files readable: %s' % ex)
        return rep
    x = run['x']
    rep['xen_records'] = run['xn']
    rep['xen_lending'] = dict(Counter(r['name'] for r in x))
    check(not run['xlost'], 'xentrace lost no records (%d lost-records entries)' % len(run['xlost']))
    check(run['ftlost'] == 0, 'ftrace lost no events (%d lost)' % run['ftlost'])
    check(run['ftunparsed'] == 0, 'every ftrace line parsed (%d not)' % run['ftunparsed'])
    evs = all_events(run)
    rep['ftrace'] = dict(Counter(e['tp'] for e in evs))
    win = windows(run)
    rep['windows'] = {str(k): v for k, v in win.items()}
    ch, dup = chains(run)
    check(dup == 0, 'one record per revoke step and epoch (%d duplicates)' % dup)
    revs = [classify(e, run['ft'][e['cpu']], ch, win) for e in evs if e['tp'] == 'privcmd_lend_revoke']
    rep['revokes'] = dict(Counter(r['class'] for r in revs))
    rep['revoke_problems'] = [r for r in revs if r['class'] in ('bad', 'error')][:20]
    matched = {(win[r['window']]['lease'], r['epoch']) for r in revs if r['window'] in win and r['rc'] == 0}
    rep['xen_epochs_without_privcmd_revoke'] = sorted(
        '%d:%d' % k for k, c in ch.items() if 'REVOKE_BEGIN' in c and k not in matched)
    pairs, unpaired = invalidate_pairs(run)
    rep['invalidates'] = {'paired': len(pairs), 'unpaired': unpaired,
                          'returned_false': sum(1 for p in pairs if p['ret'] is False)}
    if pairs:
        top = sorted(pairs, key=lambda p: -p['us'])[:3]
        rep['longest_invalidates_us'] = [{k: p[k] for k in ('us', 'gen', 'nr', 'blockable', 'event', 'ret', 'cpu')}
                                         for p in top]
    if run['tsc_khz']:
        per_us = run['tsc_khz'] / 1000.0
        durs = []
        for (lease, ep), c in ch.items():
            if all(s in c for s in CHAIN):
                t = [c[s]['tsc'] for s in CHAIN]
                durs.append(((t[4] - t[0]) / per_us, lease, ep, [(t[i + 1] - t[i]) / per_us for i in range(4)]))
        if durs:
            durs.sort(key=lambda d: d[0])
            n = len(durs)
            rep['xen_revoke_chunk_us'] = {'chunks': n, 'median': round(durs[n // 2][0], 1),
                                          'p99': round(durs[min(n - 1, int(n * 0.99))][0], 1),
                                          'max': round(durs[-1][0], 1)}
            mx = durs[-1]
            rep['xen_slowest_revoke'] = {'lease': mx[1], 'epoch': mx[2], 'us_total': round(mx[0], 1),
                                         'us_begin_to_leaf_clear': round(mx[3][0], 1),
                                         'us_leaf_clear_to_flush_done': round(mx[3][1], 1),
                                         'us_flush_done_to_ref_put': round(mx[3][2], 1),
                                         'us_ref_put_to_end': round(mx[3][3], 1)}
    faults = [e for e in evs if e['tp'] == 'privcmd_lend_fault']
    resolves = [e for e in evs if e['tp'] == 'privcmd_lend_resolve']
    replies = [e for e in evs if e['tp'] == 'privcmd_lend_reply']
    rep['faults'] = len(faults)
    rep['resolve_rc'] = dict(Counter('%d %s' % (e['rc'], e.get('reason')) for e in resolves))
    rep['replies'] = dict(Counter(e.get('reply') for e in replies))
    rep['xen_fault_done_replies'] = dict(Counter(r['reply'] for r in x if r['name'] == 'FAULT_DONE'))
    rep['xen_close_reasons'] = [r['reason'] for r in x if r['name'] == 'CLOSE']

    c0 = run['ft'].get(0, [])
    sweep = None
    b, e_ = marker(c0, 'order-sweep-begin'), marker(c0, 'order-sweep-end')
    if b is not None and e_ is not None:
        inside = [r for r in revs if r['cpu'] == 0 and b < r['idx'] < e_]
        sweep = {'revokes': len(inside), 'full': sum(1 for r in inside if r['class'] == 'full'),
                 'gens': len({r['gen'] for r in inside if r['class'] == 'full'}),
                 'invalidates': sum(1 for p in pairs if p['cpu'] == 0 and b < p['start_idx'] < e_)}
    rep['order_sweep'] = sweep
    if expect in ('main', 'interim', 'order-only'):
        # The sweep gives every slot exactly one invalidate: each revoke there must
        # sit inside its own notifier call, with the whole order.
        check(sweep is not None and sweep['revokes'] >= MIN_REVOKES and
              sweep['full'] == sweep['revokes'] == sweep['invalidates'] == sweep['gens'],
              'order sweep: every revoke inside its own invalidate with the full order (%s)' % sweep)
    for tag in ('slot64-revoke', 'slot64-delete'):
        b, e_ = marker(c0, tag + '-begin'), marker(c0, tag + '-end')
        if b is None or e_ is None:
            continue
        inside = [r for r in revs if r['cpu'] == 0 and b < r['idx'] < e_ and r['rc'] == 0]
        invs = [p for p in pairs if p['cpu'] == 0 and b < p['start_idx'] < e_]
        lease = win[inside[0]['window']]['lease'] if inside and inside[0]['window'] in win else None
        rep[tag] = {'revokes': len(inside), 'frames': sum(r['nr'] for r in inside),
                    'classes': dict(Counter(r['class'] for r in inside)),
                    'invalidate_us': [round(p['us'], 1) for p in invs],
                    'span_us': round((c0[e_]['ts'] - c0[b]['ts']) * 1e6, 1),
                    'xen_revoke_us': xen_us(run, ch, lease, [r['epoch'] for r in inside]),
                    'xen_steps_mean_us': xen_steps(run, ch, lease, [r['epoch'] for r in inside])}

    mv = {}
    for w, inf in win.items():
        ga = inf['first_gfn'] + WORD_A_PAGE
        maps = sorted((r for r in x if r['name'] == 'MAP' and r['lease'] == inf['lease'] and r['gfn'] == ga),
                      key=lambda r: (r['epoch_lo'], r['cpu'], r['idx']))
        cover = [r for r in revs if r['window'] == w and r['rc'] == 0 and r['gfn'] <= ga < r['gfn'] + r['nr']]
        phases = {}
        for ph in ('pageout', 'compact'):
            b, e_ = marker(c0, ph), marker(c0, ph + '-unpause')
            if b is None or e_ is None:
                continue
            eps = [r['epoch'] for r in cover if r['cpu'] == 0 and b < r['idx'] < e_]
            if not eps:
                phases[ph] = {'revoked': False}
                continue
            ep = min(eps)
            before = [m for m in maps if m['epoch_lo'] < (ep & 0xffffffff)]
            after = [m for m in maps if m['epoch_lo'] >= (ep & 0xffffffff)]
            fb = before[-1]['frame'] if before else None
            fa = after[0]['frame'] if after else None
            phases[ph] = {'revoked': True, 'epoch': ep, 'frame_before': fb, 'frame_after': fa,
                          'changed': fb is not None and fa is not None and fb != fa}
        rf = [e['frame'] for e in resolves if e['window'] == w and e['gfn'] == ga and e['rc'] == 0]
        mv[str(w)] = {'gfn': ga, 'xen_maps': [(m['epoch_lo'], m['frame']) for m in maps],
                      'resolve_frames': sorted(set(rf)), 'phases': phases,
                      'frames_agree': sorted(set(rf)) == sorted({m['frame'] for m in maps})}
    rep['movement'] = mv

    if expect in ('main', 'interim'):
        check(len(win) == 1, 'one window matched between Xen OPEN and privcmd_lend_window (%d)' % len(win))
        full = rep['revokes'].get('full', 0)
        check(full >= MIN_REVOKES, 'revokes with the full order leaf clear < flush done < reference put '
              '< hypercall return < notifier success: %d (need %d)' % (full, MIN_REVOKES))
        check(not rep['revokes'].get('bad') and not rep['revokes'].get('error'),
              'no revoke out of order or failed (bad %d, error %d)' % (rep['revokes'].get('bad', 0),
                                                                     rep['revokes'].get('error', 0)))
        s64 = rep.get('slot64-revoke')
        check(s64 is not None and s64['frames'] == 16384 and len(s64['invalidate_us']) == 1,
              '64 MiB slot revoke: one invalidate covering 16384 frames (%s)' % s64)
        po = [v['phases'].get('pageout') for v in mv.values()]
        check(po and po[0] and po[0].get('changed'),
              'movement: the word-A frame after the pageout differs from the one before (%s)' % po)
        check(all(v['frames_agree'] for v in mv.values()), 'privcmd_lend_resolve frames equal Xen MAP frames')
        if expect == 'main':
            check(rep['replies'].get('fail', 0) == 1, 'exactly one FAIL reply (the FAIL-policy step): %s' % rep['replies'])
        else:
            check(rep['replies'].get('fail', 0) == 0, 'no FAIL reply (interim run, no FAIL step): %s' % rep['replies'])
    elif expect == 'f1':
        check(any(k.startswith('-17 ') for k in rep['resolve_rc']),
              'privcmd_lend_resolve rc -17 (EEXIST from XENMAPSPACE_lend): %s' % rep['resolve_rc'])
        check(rep['xen_lending'].get('MAP', 0) == 0, 'no Xen MAP record (%d)' % rep['xen_lending'].get('MAP', 0))
        check(rep['xen_fault_done_replies'].get(2, 0) >= 1,
              'Xen FAULT_DONE with reply 2 (IOREQ_FAULT_FAIL): %s' % rep['xen_fault_done_replies'])
    elif expect == 'teardown':
        check(rep['revokes'].get('esrch', 0) >= 1, 'revokes after death return -ESRCH: %s' % rep['revokes'])
        check(not rep['revokes'].get('bad') and not rep['revokes'].get('error'),
              'no revoke out of order or failed: %s' % rep['revokes'])
    elif expect == 'rofault':
        check(not rep['revokes'].get('bad') and not rep['revokes'].get('error'),
              'no revoke out of order or failed: %s' % rep['revokes'])
    return rep


def print_report(rep):
    for k in ('xen_records', 'xen_lending', 'ftrace', 'windows', 'revokes', 'order_sweep', 'slot64-revoke',
              'slot64-delete', 'invalidates', 'longest_invalidates_us', 'xen_revoke_chunk_us', 'xen_slowest_revoke', 'faults', 'resolve_rc', 'replies',
              'xen_fault_done_replies', 'xen_close_reasons', 'xen_epochs_without_privcmd_revoke', 'movement',
              'revoke_problems'):
        if k in rep:
            print('%s: %s' % (k, json.dumps(rep[k], sort_keys=True, default=str)))
    for ok, what in rep['checks']:
        print('CHECK %s %s' % (what, 'PASS' if ok else 'FAIL'))
    ok = all(c[0] for c in rep['checks'])
    print('LENDTRACE %s (%d checks)' % ('PASS' if ok else 'FAIL', len(rep['checks'])))
    return ok


# ---- self-test: synthetic traces (test doubles, never hypervisor results) ----

def rec(ev, words, tsc):
    return struct.pack('<I', ev | (len(words) << 28) | (1 << 31)) + struct.pack('<Q', tsc) + \
        struct.pack('<%dI' % len(words), *words)


def write_xentrace(path, per_cpu, extra=b''):
    out = b''
    for cpu, body in sorted(per_cpu.items()):
        out += struct.pack('<III', TRC_TRACE_CPU_CHANGE | (2 << 28), cpu, len(body)) + body
    with open(path, 'wb') as f:
        f.write(out + extra)


def w64(v):
    return [v & 0xffffffff, v >> 32]


def make_fixture(d, n=120, mutate=None):
    os.makedirs(d, exist_ok=True)
    lease, dom, win, first = 3, 7, 9, 0x100000
    per_cpu = defaultdict(bytes)
    per_cpu[1] += rec(TRC_MEM + 32, [dom, lease] + w64(first) + [0x40000], 1000)
    ft = ['# tracer: nop', '#']
    ts = 100.0

    def line(ev, rest, pid=900, comm='lendtest'):
        nonlocal ts
        ts += 0.000010
        return '%16s-%-7d [000] .....  %.6f: %s: %s' % (comm, pid, ts, ev, rest)

    ft.append(line('privcmd_lend_window', 'window=%d dom=%d server=1 first_gfn=0x%x nr=262144 open' % (win, dom, first)))
    ft.append(line('tracing_mark_write', 'lendtest: order-sweep-begin'))
    tsc = 2000
    for k in range(n):
        ep, g, gen = k + 1, first + 0x1000 + k * 128, 100 + k
        cpu = k % 3
        steps = [(TRC_MEM + 35, [lease] + w64(ep) + w64(g) + [128]),
                 (TRC_MEM + 36, [lease] + w64(ep) + w64(g + 127)),
                 (TRC_MEM + 37, [lease] + w64(ep)),
                 (TRC_MEM + 38, [lease] + w64(ep) + [128]),
                 (TRC_MEM + 39, [lease] + w64(ep) + [0])]
        if mutate == 'flush-before-clear' and k == 50:
            steps[1], steps[2] = steps[2], steps[1]
        if mutate == 'no-ref-put' and k == 60:
            del steps[3]
        for i, (ev, words) in enumerate(steps):
            tsc += 10
            on = cpu
            if mutate == 'clear-other-cpu' and k == 90 and ev == TRC_MEM + 36:
                on = (cpu + 1) % 3
            per_cpu[on] += rec(ev, words, tsc)
        rev_ep = ep + 1000 if (mutate == 'wrong-epoch' and k == 70) else ep
        start = line('privcmd_lend_invalidate_start',
                     'window=%d gen=%d first_gfn=0x%x nr=128 blockable=1 seq=%d event=1' % (win, gen, g, 2 * k))
        revoke = line('privcmd_lend_revoke', 'window=%d first_gfn=0x%x nr=128 epoch=%d rc=0' % (win, g, rev_ep))
        end = line('privcmd_lend_invalidate_end', 'window=%d gen=%d ret=true' % (win, gen))
        if mutate == 'end-before-revoke' and k == 80:
            ft += [start, end, revoke]
        else:
            ft += [start, revoke, end]
    ft.append(line('tracing_mark_write', 'lendtest: order-sweep-end'))
    extra = b''
    if mutate == 'lost-records':
        per_cpu[2] += rec(TRC_LOST_RECORDS, [5, 0, 0, 0], tsc + 1)
    write_xentrace(os.path.join(d, 'xentrace.bin'), per_cpu, extra)
    if mutate == 'truncated':
        with open(os.path.join(d, 'xentrace.bin'), 'r+b') as f:
            f.truncate(os.path.getsize(os.path.join(d, 'xentrace.bin')) - 3)
    with open(os.path.join(d, 'ftrace-cpu0.txt'), 'w') as f:
        f.write('\n'.join(ft) + '\n')
    with open(os.path.join(d, 'versions.txt'), 'w') as f:
        f.write('cpu_mhz                : 1000.000\n')


def order_checks(rep):
    want = ('revokes with the full order', 'no revoke out of order', 'xentrace lost no records',
            'trace files readable', 'one record per revoke step', 'order sweep')
    return [c for c in rep['checks'] if c[1].startswith(want)]


def selftest(work, xen_ev=None):
    ok = True
    cases = [('positive', 120, None, True), ('fewer-than-100', 99, None, False)]
    for m in ('flush-before-clear', 'no-ref-put', 'wrong-epoch', 'end-before-revoke', 'clear-other-cpu',
              'lost-records', 'truncated'):
        cases.append((m, 120, m, False))
    for name, n, mutate, want in cases:
        d = os.path.join(work, name)
        make_fixture(d, n, mutate)
        rep = analyze(d, 'order-only')
        full = rep.get('revokes', {}).get('full', 0)
        rep['checks'].append([full >= MIN_REVOKES and not rep.get('revokes', {}).get('bad'),
                              'revokes with the full order: %d' % full])
        got = all(c[0] for c in order_checks(rep))
        good = got == want
        ok &= good
        print('SELFTEST %-20s order verdict %s, expected %s: %s %s' % (
            name, 'PASS' if got else 'FAIL', 'PASS' if want else 'FAIL', 'ok' if good else 'WRONG',
            [c[1] for c in rep['checks'] if not c[0]][:2]))
    if xen_ev:
        # The xen lane's independent writer and decoder (test double data).
        x, lost, n = lend_records(os.path.join(xen_ev, 'lend-synthetic.trace'))
        want = {'OPEN': {'borrower': 5, 'lease': 7, 'gfn': 0x123456789, 'frames': 262144},
                'MAP': {'lease': 7, 'gfn': 0x123456789, 'frame': 0xabcdef012, 'kindflags': 0x100,
                        'epoch_lo': 2},
                'REVOKE_BEGIN': {'lease': 7, 'epoch': 0x100000002, 'gfn': 0x123456789, 'frames': 256},
                'LEAF_CLEAR': {'lease': 7, 'epoch': 0x100000002, 'last_gfn': 0x123456888},
                'FLUSH_DONE': {'lease': 7, 'epoch': 0x100000002},
                'REF_PUT': {'lease': 7, 'epoch': 0x100000002, 'frames': 3},
                'REVOKE_END': {'lease': 7, 'epoch': 0x100000002, 'result': 0},
                'FAULT': {'lease': 7, 'gfn': 0x123456789, 'access': 1, 'vcpu': 2, 'request': 0x200000003},
                'FAULT_DONE': {'request': 0x200000003, 'reply': 1},
                'CLOSE': {'lease': 7, 'reason': 0}}
        got = {r['name']: {k: r[k] for k in want[r['name']]} for r in x}
        good = got == want and not lost and n == 10
        ok &= good
        print('SELFTEST xen-lane lend-synthetic.trace: %d records decode to the generator values: %s' % (
            n, 'ok' if good else 'WRONG %s' % got))
        with open(os.path.join(xen_ev, 'xentrace_format.out')) as f:
            ref = f.read()
        for r in x:
            nm = r['name'].lower()
            if 'lend_' + nm not in ref:
                ok = False
                print('SELFTEST reference decode lacks lend_%s' % nm)
        try:
            lend_records(os.path.join(xen_ev, 'lend-badmap.trace'))
            ok = False
            print('SELFTEST xen-lane lend-badmap.trace decoded without error: WRONG')
        except TraceError as ex:
            print('SELFTEST xen-lane lend-badmap.trace refused: ok (%s)' % ex)
    print('SELFTEST %s' % ('PASS' if ok else 'FAIL'))
    return ok


def main(argv):
    if len(argv) >= 3 and argv[1] == 'report':
        expect = 'any'
        if '--expect' in argv:
            expect = argv[argv.index('--expect') + 1]
        rep = analyze(argv[2], expect)
        ok = print_report(rep)
        with open(os.path.join(argv[2], 'lendtrace.json'), 'w') as f:
            json.dump(rep, f, indent=1, sort_keys=True, default=str)
        return 0 if ok else 1
    if len(argv) == 3 and argv[1] == 'decode':
        x, lost, n = lend_records(argv[2])
        for r in x:
            print(json.dumps(r, sort_keys=True))
        print('%d records, %d lending, %d lost-records entries' % (n, len(x), len(lost)))
        return 0
    if len(argv) >= 3 and argv[1] == 'selftest':
        return 0 if selftest(argv[2], argv[3] if len(argv) > 3 else None) else 1
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv))
