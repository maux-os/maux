#!/usr/bin/env python3
"""check_egrep_stack.py -- `check-egrep-stack`: the user-stack POISON WATERMARK of the native egrep compiler
(docs/EGREP-B1-DESIGN.md section 3; gate-writer G2).

A process owns its whole aux stack page.  The design budgets <= 94 bytes of it for the deepest legal compile
(12 nested groups x (2-byte return + <= 4 saved) = 72, helper chain 10, deepest liba call 6, syscall/IRQ frame 6).
This gate MEASURES it.  The harness src/test/egstk.s (build/egstk.bin; protocol = scripts/egrep_vec.py's
compile case file) fills the page from $0100 to the slot the next JSR uses with a poison byte, runs EGC_COMPILE,
and scans upward for the lowest byte that is no longer poison -- twice, with $A5 and $5A, so a store of the
poison value itself cannot hide.  An IRQ that hits the compile pushes its 6-byte frame on this same stack, so
the measurement includes it.  USE = S - low + 1, counted from the slot of the JSR's own return address.

Cases: the deepest legal group nest with a bracket expression and a counted repeat at the bottom (12 groups),
the same with a counted repeat of a GROUP at the bottom, a 12-deep alternation chain, nested nullable stars (12 deep; 8 starred),
the nest at every depth 1..12 (the per-level cost), a flat 200-alternative list and the largest program
(iteration, not recursion: constant stack), and the REFUSAL paths (13 nested groups; a refusal at the bottom
of 12) -- a refusal unwinds with TXS and must not need more stack than a success.

Rows (PASS name / FAIL name got .. want ..; verdict `[check-egrep-stack] PASS|FAIL`):
  stack-harness       the harness answered every case, with one consistent S at the JSR
  stack-accepted      the deepest cases COMPILED (a refusal would measure a shallower recursion)
  stack-deep-groups / -deep-group-repeat / -deep-alt / -deep-nullable / -deep-ic / -flat-alt / -big-program
                      USE <= 94
  stack-refuse-13 / -refuse-bottom
                      the refusal paths: refused, USE <= 94
  stack-per-level     USE(12 nested) - USE(1 nested) <= 6 x 11 + 6 (the 6 is one IRQ frame of slack): a recursion
                      that leaks 2 bytes a level is +22 and goes red here even where the 94 absolute still holds
  stack-passes-agree  the two poison passes agree within one IRQ frame (6 bytes)
Teeth: scripts/teeth_egrep_stack.py (a recursion that leaks 2 bytes per level)."""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.expanduser(os.environ.get('A2TIL', '~/src/a2til')))
import egrep_vec as V  # noqa: E402
from egrep_g2 import Gate  # noqa: E402

BUDGET = 94                    # design section 3
PER_LEVEL = 6                  # BRANCHES -> REP -> ATOM -> GROUP -> BRANCHES return addresses
IRQ = 6                        # one syscall/IRQ frame


def nest(d, core='[a-c]x{2,3}'):
    return '(' * d + core + ')' * d


def alt_chain(d):
    s = 'z'
    for i in range(d):
        s = '(%c|%s)' % (chr(97 + i), s)
    return s


def cases():
    """-> ordered list of (key, pats, flags, must_compile)."""
    c = []
    for d in range(1, 13):
        c.append(('nest%d' % d, [nest(d)], '', True))
    c.append(('groups', [nest(12)], '', True))
    c.append(('grouprep', ['(' * 11 + '(ab[c-e]){2,3}' + ')' * 11], '', True))
    c.append(('alt', [alt_chain(12)], '', True))
    c.append(('nullable', ['(' * 12 + 'a*' + ')' * 8 + ')*' * 4], '', True))
    c.append(('nullable8', ['(' * 8 + 'a*' + ')*' * 8], '', True))
    c.append(('ic', [nest(12)], 'ix', True))
    c.append(('flatalt', ['|'.join('w%03d' % i for i in range(40))] * 5, '', True))
    c.append(('bigprog', ['(abcdefghij){204}'], '', True))
    c.append(('refuse13', [nest(13)], '', False))
    c.append(('refusebot', ['(' * 12 + 'a{256}' + ')' * 12], '', False))
    return c


def parse(raw):
    out = []
    for ln in raw.split('\n'):
        f = ln.split()
        if len(f) == 5 and f[0] == 'ST':
            try:
                s, a, b = int(f[1], 16), int(f[2], 16), int(f[3], 16)
                r = int(f[4])
            except ValueError:
                continue
            out.append((s, a, b, r))
    return out


def run_harness(case_bytes):
    import awknum_session as S
    img = os.path.join(ROOT, 'build', 'play.po')
    stk = open(os.path.join(ROOT, 'build', 'egstk.bin'), 'rb').read()

    def prep(prodos):
        prodos.write('/mnt/MAUX/BIN/EGSTK', stk, file_type=0x06, aux_type=0x0800, overwrite=True)
        try:
            prodos.mkdir('/mnt/MAUX/AWKN')
        except Exception:                      # noqa: BLE001 -- exists
            pass
        prodos.write('/mnt/MAUX/AWKN/STKC', case_bytes, file_type=0x04, aux_type=0, overwrite=True)

    scr, cyc, got = S.session(['egstk STKC > STKO'], {}, ['STKO'], img=img, chunk=500_000, max_steps=8000, prep=prep)
    raw = got.get('STKO')
    text = ''.join('\n' if (b & 0x7F) == 0x0D else chr(b & 0x7F) for b in raw) if raw is not None else None
    return text, cyc[0], scr


def main():
    g = Gate('check-egrep-stack')
    cs = cases()
    text, cyc, scr = run_harness(V.compile_case_file([(p, f) for _, p, f, _ in cs]))
    res = parse(text) if text is not None else []
    use = {}
    ok = text is not None and len(res) == len(cs) and len({r[0] for r in res}) == 1
    g.row('stack-harness', ok, got=('no output file; screen %r' % (scr,)) if text is None else
          '%d lines for %d cases; S values %s' % (len(res), len(cs), sorted({r[0] for r in res})),
          want='one line per case, one S')
    if not ok:
        return g.finish()
    rec = {}
    for (key, pats, flags, must), (s, a, b, r) in zip(cs, res):
        low = max(a, b)                    # the pass the fewest IRQ frames reached: the nearest to true use
        rec[key] = {'S': s, 'low1': a, 'low2': b, 'R': r, 'use': s - low + 1, 'use_max': s - min(a, b) + 1, 'must': must}
    acc_bad = [k for k, v in rec.items() if (v['R'] == 0) != v['must']]
    g.row('stack-accepted', not acc_bad, got='verdict differs for %s' % acc_bad, want='compiled / refused as designed')
    names = {'groups': 'stack-deep-groups', 'grouprep': 'stack-deep-group-repeat', 'alt': 'stack-deep-alt',
             'nullable': 'stack-deep-nullable', 'nullable8': 'stack-deep-nullable-8', 'ic': 'stack-deep-ic', 'flatalt': 'stack-flat-alt',
             'bigprog': 'stack-big-program', 'refuse13': 'stack-refuse-13', 'refusebot': 'stack-refuse-bottom'}
    for key, row in names.items():
        v = rec[key]
        g.row(row, v['use_max'] <= BUDGET, got='use %d (nearest pass %d), low $01%02X/$01%02X, S $%02X'
              % (v['use_max'], v['use'], v['low1'], v['low2'], v['S']), want='<= %d bytes' % BUDGET)
    slope = rec['nest12']['use_max'] - rec['nest1']['use_max']
    g.row('stack-per-level', slope <= PER_LEVEL * 11 + IRQ, got='USE(12)-USE(1) = %d over 11 levels (use by depth: %s)'
          % (slope, [rec['nest%d' % d]['use_max'] for d in range(1, 13)]),
          want='<= %d (%d a level + one IRQ frame)' % (PER_LEVEL * 11 + IRQ, PER_LEVEL))
    dis = [k for k, v in rec.items() if abs(v['low1'] - v['low2']) > IRQ]
    g.row('stack-passes-agree', not dis, got='passes differ by more than %d for %s' % (IRQ, dis),
          want='poison $A5 and $5A agree within one IRQ frame')
    worst = max(rec.items(), key=lambda kv: kv[1]['use_max'])
    g.note('use by nesting depth 1..12: %s; low pass / high pass differ by %s'
           % ([rec['nest%d' % d]['use_max'] for d in range(1, 13)],
              sorted({rec[k]['use_max'] - rec[k]['use'] for k in rec})))
    g.note('high-water: worst case %s uses %d of %d bytes (S at the JSR $%02X); nest(12) %d, nest(1) %d; %d cycles'
           % (worst[0], worst[1]['use_max'], BUDGET, worst[1]['S'], rec['nest12']['use_max'], rec['nest1']['use_max'], cyc))
    return g.finish()


if __name__ == '__main__':
    sys.exit(main())
