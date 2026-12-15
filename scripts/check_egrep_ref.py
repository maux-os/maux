#!/usr/bin/env python3
"""EGREP B1 design r2: ref.py (the spec) against the independent oracle.  Any two of
{ref plain, ref memo, oracle position sets, Python re} disagreeing is RED with the derivation printed."""
import itertools
import os
import json
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import egrep_ref as ref
import egrep_oracle as oracle
import egrep_syntax_cases as syntax_cases

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'egrep_data')
RED = []
RESOURCE = []
RECOUNT = {'attempted': 0, 'completed': 0, 'timed_out': 0}


def red(msg):
    RED.append(msg)
    if len(RED) <= 12:
        print('RED:', msg)


def ref_decision(pats, flags):
    try:
        return ref.compile_set(pats, 'i' in flags, 'x' in flags), None
    except ref.Refuse as e:
        return None, str(e)


def oracle_decision(pats, flags):
    try:
        return oracle.parse_set(pats, 'i' in flags, 'x' in flags), None
    except oracle.Bad as e:
        return None, str(e)


def syntax_gate():
    n = 0
    for pats, flags, expect in syntax_cases.CASES:
        n += 1
        rp, rm = ref_decision(pats, flags)
        op, om = oracle_decision(pats, flags)
        if rm != expect:
            red('SYNTAX ref %r %r: want %r got %r' % (pats, flags, expect, rm))
        if om != expect:
            red('SYNTAX oracle %r %r: want %r got %r' % (pats, flags, expect, om))
    return n


def lines_upto(alpha, k):
    for n in range(k + 1):
        for t in itertools.product(alpha, repeat=n):
            yield [ord(c) for c in t]


def bool_gate(pats, flags, lines, label):
    rp, rm = ref_decision(pats, flags)
    op, om = oracle_decision(pats, flags)
    if rm and rm.startswith('pattern too complex') and om is None:
        RESOURCE.append((pats, flags, rm))          # a resource refusal the pure-syntax oracle cannot judge
        return 0
    if (rm is None) != (om is None) or (rm and rm != om):
        red('ACCEPT/REFUSE disagree %r %r: ref=%r oracle=%r' % (pats, flags, rm, om))
        return 0
    if rm:
        return 0
    cnt = 0
    for ln in lines:
        want = oracle.matches(op, ln)
        wre = oracle.re_matches(op, ln)
        RECOUNT['attempted'] += 1
        RECOUNT['timed_out' if wre is None else 'completed'] += 1
        if wre is not None and wre != want:
            red('ORACLE vs re %r %r on %r: sets=%s re=%s (py %s)' % (pats, flags, bytes(ln), want, wre, oracle.PY_VERSION))
        for kw, name in (({}, 'default'), ({'force_memo': True}, 'memo'), ({'K': 3}, 'K=3'), ({'cap': 4}, 'cap=4')):
            try:
                got = ref.run_line(rp, ln, **kw)
            except AssertionError as e:
                red('ASSERT %s %r %r on %r: %s' % (name, pats, flags, bytes(ln), e))
                continue
            if got != want:
                red('BOOL %s %r %r on %r: spec(ref)=%s oracle=%s [%s]' % (name, pats, flags, bytes(ln), got, want, label))
        cnt += 1
    return cnt


RELOC = [['[^[:print:][:cntrl:]]*x'], ['a[^[:print:][:cntrl:]]+x|ax'], ['a[^[:print:][:cntrl:]]{0,2}b'], ['(a|[^[:print:][:cntrl:]])*b'], ['(a|b)?c'], ['((a|b)c)*d'], ['x|y(z)?'], ['(p|q(r)?)s'], ['(a|b){2,3}'], ['((ab){2}c){1,2}'],
         ['(a|b)*c'], ['a(b|c)?d'], ['(a|b)+c'], ['(a|)'], ['((a|b)|c){0,2}d'], ['(x|y(z|w)?)+q'], ['a{2}(b|c){1,2}d'],
         ['(a*|b)*c'], ['((a|b)?c)+'], ['(a(b|c)?){2,}d'], ['a|b|c|d|e'], ['(a|b|c)*(d|e)?f']]


def reloc_gate():
    tot = 0
    for pats in RELOC:
        try:
            tot += bool_gate(pats, '', lines_upto('abcdxyzpqrw', 3) if False else
                             itertools.chain(lines_upto('abcd', 5), lines_upto('xyzqpw', 3)), 'reloc')
        except AssertionError as e:
            red('RELOC INVARIANT %r: %s' % (pats, e))
    return tot


def rand_pattern(rs, d=0):
    r = rs.random()
    if d > 3 or r < 0.28:
        return rs.choice(['a', 'b', 'c', '.', '[ab]', '[^a]', 'a', 'b', '\\w', '()', '^', '$', '\\<', '\\b'])
    if r < 0.48:
        return rand_pattern(rs, d + 1) + rand_pattern(rs, d + 1)
    if r < 0.68:
        return '(' + rand_pattern(rs, d + 1) + '|' + rand_pattern(rs, d + 1) + ')'
    if r < 0.90:
        return '(' + rand_pattern(rs, d + 1) + ')' + rs.choice(['*', '+', '?', '*', '{2}', '{1,2}', '{0,2}', '{2,}'])
    return rand_pattern(rs, d + 1) + rs.choice(['*', '+', '?'])


def garbage(rs):
    return ''.join(rs.choice('ab()|*+?{}[]^$\\.,12-:') for _ in range(rs.randint(1, 9)))


def fuzz_gate(seeds=(1, 2, 3), npat=500, nlines=30):
    tot = acc = ref_ref = 0
    wit = []
    for seed in seeds:
        rs = random.Random(seed)
        for _ in range(npat):
            pat = rand_pattern(rs) if rs.random() < 0.8 else garbage(rs)
            flags = ''.join(f for f in 'ix' if rs.random() < 0.15)
            lines = [[ord(rs.choice('abc')) for _ in range(rs.randint(0, 8))] for _ in range(nlines)]
            tot += 1
            c = bool_gate([pat], flags, lines, 'fuzz%d' % seed)
            if c:
                acc += 1
                prog = ref.compile_set([pat], 'i' in flags, 'x' in flags)
                for ln in lines:
                    st = ref.Stats()
                    ref.run_line(prog, ln, K=10 ** 9, stats=st)
                    if st.witness:
                        wit.append([pat, flags])
                        break
    return tot, acc, wit


def stack_gate(seed=5, npat=300):
    """R4/R5: forced memo mode, adversarial lines; observed stack high-water and steps never exceed the
    compile-time bounds."""
    rs = random.Random(seed)
    worst = {'rec': 0.0, 'steps': 0.0}
    n = 0
    pats = [rand_pattern(rs) for _ in range(npat)] + ['(a|b)*c', 'a*a*a*a*b', '(a*)*b', '((a|b)*c)*d', '(a|b|c)*(d|e)*f',
                                                      '.*.*.*x', '(a*|b*)*c', '[a-z]+ing', 'fox|dog|cat|bird', '(x|y(z)?)*q',
                                                      '(a?){10}b', '((a|b)*(c|d)*)*e']
    for pat in pats:
        try:
            prog = ref.compile_set([pat])
        except ref.Refuse:
            continue
        for ln in [[97] * 255, [97, 98] * 127 + [97], [98] * 200, [97] * 60 + [99] + [98] * 60, [97, 98, 99] * 85, []] + \
                [[ord(rs.choice('abc')) for _ in range(rs.randint(0, 255))] for _ in range(6)]:
            st = ref.Stats()
            try:
                ref.run_line(prog, ln, force_memo=True, stats=st)
            except AssertionError as e:
                red('STACK/STEP assertion %r len %d: %s' % (pat, len(ln), e))
                continue
            n += 1
            if st.high > prog.stack_bound_records():
                red('STACK high-water %d > bound %d for %r len %d' % (st.high, prog.stack_bound_records(), pat, len(ln)))
            if st.steps > prog.steps_bound():
                red('STEPS %d > bound %d for %r' % (st.steps, prog.steps_bound(), pat))
            worst['rec'] = max(worst['rec'], st.high / max(1, prog.stack_bound_records()))
            worst['steps'] = max(worst['steps'], st.steps / max(1, prog.steps_bound()))
    return n, worst


def fresh(text, path, update=False):
    """S1: a committed artifact must equal what the spec generates now, byte for byte."""
    p = os.path.join(DATA, path)
    if update:
        open(p, 'w').write(text)
        return True
    try:
        return open(p).read() == text
    except FileNotFoundError:
        return False


def teeth_gate():
    """Each MUTANT of the spec must go red on a named witness row (R14); the unmutated spec is green there."""
    n = 0
    # (1) the relocation invariant checker itself: a resolved branch that crosses an insertion point is caught
    em = ref.Em()
    em.p.extend(bytes([ref.JMP, 0, 0, ref.CHAR, 97, ref.CHAR, 98]))
    em.put_off(0, 5)                              # JMP lands inside the 'tail' we are about to insert before
    try:
        em.insert(3, bytes([ref.SPLIT, 0, 0, 0]))
        red('TOOTH relocation: crossing branch NOT detected')
    except AssertionError:
        n += 1
    # (2) engine mutants: (name, kwargs, pattern, line, what must go red)
    long_a = [97] * 255
    GOLD = {('a*a*a*a*b', 255): 1280, ('(a|b)*c', 255): 2300, ('(a*)*b', 30): 248}
    muts = [
        ('span rules off', dict(span_rules=False), 'a*a*a*a*b', long_a, 'golden steps'),
        ('map reset per start offset', dict(shared_map=False), '(a|b)*c', long_a, 'golden steps'),
        ('LOOP not a memo point', dict(loop_memo=False), '(^)*b', [97], 'nontermination'),
    ]
    for name, kw, pat, ln, what in muts:
        prog = ref.compile_set([pat])
        st = ref.Stats()
        key = (pat, len(ln))
        try:
            ref.run_line(prog, ln, force_memo=True, stats=st, **kw)
            if key in GOLD and st.steps != GOLD[key]:
                n += 1
            else:
                red('TOOTH %s: mutant stayed GREEN on %r (steps %d)' % (name, pat, st.steps))
        except AssertionError:
            n += 1
    # the unmutated spec reproduces the golden step counts exactly (these are also the native engine's vectors)
    for (pat, ln), want in GOLD.items():
        st = ref.Stats()
        ref.run_line(ref.compile_set([pat]), [97] * ln, force_memo=True, stats=st)
        if st.steps != want:
            red('GOLDEN steps %r/%d: want %d got %d' % (pat, ln, want, st.steps))
        else:
            n += 1
    # (1b) S1: a corrupted artifact is caught
    vt, _ = vectors_text()
    bad = vt[:100] + ('1' if vt[100] != '1' else '2') + vt[101:]
    if fresh(bad, 'vectors.json'):
        red('TOOTH artifact freshness: corrupted vectors.json compared equal')
    else:
        n += 1
    # (3) plain-mode stack-full must REDO in memo mode, not exit: tiny capacity, answer still right
    prog = ref.compile_set(['(a|b)*c'])
    st = ref.Stats()
    got = ref.run_line(prog, [97] * 100, cap=8, stats=st)
    if got or st.redo != 'stack' or st.mode != 'memo':
        red('TOOTH plain stack-full did not redo in memo mode: %r %r %r' % (got, st.redo, st.mode))
    else:
        n += 1
    st = ref.Stats()
    got = ref.run_line(ref.compile_set(['(a*)*b']), [97] * 30, stats=st)
    if got or st.redo != 'K' or st.mode != 'memo':
        red('TOOTH K trip did not redo in memo mode: %r %r' % (got, st.redo))
    else:
        n += 1
    return n


def vectors_text():
    pats = [['a'], ['a|b'], ['(a|b)?c'], ['((a|b)c)*d'], ['x|y(z)?'], ['(p|q(r)?)s'], ['a{2,3}'], ['(a*)*b'], ['ab+c'], ['a', 'b'], [''],
            ['abc'], ['[a-c]x*'], ['\\<foo\\>'], ['(ab){2,3}c'], ['fox|dog|cat|bird'], ['[a-z]+ing'], ['^The'], ['a.c$']]
    out = []
    for p in pats:
        for flags in ('', 'i', 'x'):
            try:
                prog = ref.compile_set(p, 'i' in flags, 'x' in flags)
            except ref.Refuse:
                continue
            out.append({'patterns': p, 'flags': flags, 'code': prog.code.hex(),
                        'classes': [sum(1 << c for c in cl).to_bytes(16, 'little').hex() for cl in prog.classes],
                        'nmemo': prog.nmemo, 'rec': prog.rec, 'L': prog.L})
    return json.dumps(out, indent=1) + '\n', len(out)


def boundary_witnesses():
    """S2: deterministic patterns at the edges of the compile-time limits. The native gate reuses them.
    Families: LOOP(k) = '(w000|...|w(k-1))+x' (stack bound, looped); RUNS(n) = 'a*' x n (step bound);
    WORDS(k) = k one-word alternatives (program size / ordinals). Verdict + exact numbers are asserted."""
    def loop(k):
        return ['(' + '|'.join('w%03d' % i for i in range(k)) + ')+x']

    def opt(n):                                   # n nullable-first alternatives in a row: epsilon pendings add up
        return ['(' + '(a*|b)' * n + ')+x']

    def runs(n):
        return ['a*' * n + 'b']

    def words(k):
        return ['w%03d' % i for i in range(k)]

    def scan(fam, lo, hi):
        """largest k accepted and first refused in [lo, hi] (monotone families)"""
        last_ok, first_bad, why = None, None, None
        for k in range(lo, hi + 1):
            try:
                pr = ref.compile_set(fam(k))
                last_ok = (k, pr.need_bytes(), pr.steps_bound(), len(pr.code), pr.nmemo, pr.rec)
            except ref.Refuse as e:
                first_bad, why = k, str(e)
                break
        return last_ok, first_bad, why
    out = {}
    out['loop_ordinals'] = scan(loop, 2, 200)
    out['opt_arena'] = scan(opt, 1, 60)
    out['runs_steps'] = scan(runs, 1, 400)
    out['words_prog'] = scan(words, 2, 400)
    return out


# the committed expectations (S2): [largest accepted k, need_bytes, steps_bound, prog bytes, nmemo, rec], first refused k, why
BOUNDARY = None   # filled in by --update from boundary.json


def boundary_gate(update=False):
    got = boundary_witnesses()
    text = json.dumps(got, indent=1, sort_keys=True) + '\n'
    if update:
        open(os.path.join(DATA, 'boundary.json'), 'w').write(text)
        return got
    if not fresh(text, 'boundary.json'):
        red('BOUNDARY witnesses differ from the committed boundary.json (verdict or exact bound moved); '
            'review, then --update')
    # the verdict structure itself is asserted, not just compared
    for fam, (ok, bad, why) in got.items():
        if ok is None or bad is None:
            red('BOUNDARY %s: no accepted/refused edge found in range' % fam)
    return got


if __name__ == '__main__':
    UPDATE = '--update' in sys.argv
    print('python', oracle.PY_VERSION)
    print('syntax table cases:', syntax_gate())
    print('relocation/nesting rows (bool cases):', reloc_gate())
    tot, acc, wit = fuzz_gate()
    print('fuzz patterns %d (accepted %d); patterns with a (ordinal,pos)/different-marks witness: %d' % (tot, acc, len(wit)))
    wtext = json.dumps(wit) + '\n'
    if not fresh(wtext, 'witnesses.json', UPDATE):
        red('witnesses.json is stale (the fuzz now produces different witnesses); review, then --update')
    n, worst = stack_gate()
    print('memo-mode runs checked against compile-time bounds: %d; worst observed/bound: records %.3f steps %.4f' % (n, worst['rec'], worst['steps']))
    print('teeth (mutants that must go red / checks that must hold): %d' % teeth_gate())
    b = boundary_gate(UPDATE)
    for fam, (ok, bad, why) in sorted(b.items()):
        print('boundary %-13s largest accepted k=%s need=%s steps<=%s prog=%s nmemo=%s rec=%s | first refused k=%s (%s)' %
              ((fam,) + tuple(ok) + (bad, why)))
    vtext, nv = vectors_text()
    if not fresh(vtext, 'vectors.json', UPDATE):
        red('vectors.json is stale (the spec now compiles differently); review, then --update')
    print('vectors: %d (fresh)' % nv)
    print('resource refusals (ref only, by design): %d of %d accepted-by-oracle fuzz patterns' % (len(RESOURCE), acc + len(RESOURCE)))
    print('python re cross-check: attempted %(attempted)d, completed %(completed)d, timed out (SKIPPED, never counted as agreement) %(timed_out)d' % RECOUNT)
    print('RED' if RED else 'GREEN', len(RED))
    sys.exit(1 if RED else 0)
