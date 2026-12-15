#!/usr/bin/env python3
"""check_egrep_vectors.py -- `check-egrep-vectors`: the native egrep COMPILER and ENGINE against the executable
model (docs/EGREP-B1-DESIGN.md sections 6, 7, 11; gate-writer G2).  It folds scripts/egrep_compiler_dev.py and
scripts/egrep_engine_dev.py into one gate with house structure (the model, scripts/egrep_ref.py, is the oracle;
nothing here hard-codes what the model computes, except the design's own golden numbers, which are asserted
SEPARATELY so a drifting model cannot drag the expectation with it).

  python3 scripts/check_egrep_vectors.py            the FULL set (as the two dev drivers ran it)
  python3 scripts/check_egrep_vectors.py --quick    a few hundred cases per set (preflight-class timing)
  python3 scripts/check_egrep_vectors.py --only comp-run-rules,eng-redo-k   named rows only
  python3 scripts/check_egrep_vectors.py --list     the rows and their case counts, no emulator
  python3 scripts/check_egrep_vectors.py --jobs 3   emulator sessions in parallel (default 1; $EGREP_JOBS)

Run ON THE BOX in a tree built with `sh scripts/box_gate.sh play-image` plus
`make build/egcomp.bin build/egvec.bin` (docs/EGREP-B1-DESIGN.md header).

Every emulator session boots a COPY of build/play.po with the test harness staged as /BIN/EGCOMP (src/test/egcomp.s)
or /BIN/EGVEC (src/test/egvec.s) and a case file in /AWKN; protocol and expected text: scripts/egrep_vec.py.

Rows (PASS name / FAIL name got .. want ..; verdict line `[check-egrep-vectors] PASS|FAIL`):
  vec-model-fresh    scripts/check_egrep_ref.py is GREEN and says `vectors: N (fresh)`: the committed
                     vectors.json / witnesses.json / boundary.json equal what the model generates now
  COMPILER (native output == model text: OK plen nmemo rec L nruns ncls, the program bytes, the classes, or
  the REFUSE message, case by case)
    comp-vectors     every entry of scripts/egrep_data/vectors.json
    comp-syntax      the 125-row accept/refuse table (refusal texts)
    comp-reloc       the relocation/nesting patterns x flags '', i, x, ix          (quick: flags '' only)
    comp-boundary    the four boundary families at the committed edges, the program/class/count limits
    comp-fuzz        the fuzz_gate seeds 1-3 x 500 patterns                          (quick: 150)
    comp-bytes       bytes >= $80 and 7-bit text in patterns, empty patterns, empty classes (spec S6)
    comp-literals    patterns with no repetition operator (the control of the emitter mutants)
    comp-run-rules   (ab)*c (a|b)*c a*b* (a*)*b ...: model text AND the design's RUN table (nruns 0/0/2/1)
    comp-nullable-loops  nullable-group stars (MARK/LOOP ordinals and slots)
    comp-split-offsets   stars and alternations (SPLIT/JMP offsets)
  ENGINE (native == model line by line: result S|N|E1|E2, steps, stack high-water, redo kind, final mode)
    eng-vec eng-reloc eng-wit eng-gold eng-text   the five sets of the engine dev driver (quick: samples;
                     eng-gold only in the full run)
    eng-golden-steps a*a*a*a*b in memo mode at 16/32/64/128/255 a: the model AND the native give the design's
                     85/165/325/645/1280 steps (span rules R1/R2, one map for all starts)
    eng-span-rules   more run patterns in memo mode: step counts depend on R1/R2
    eng-memo-map     loops without runs, no-match lines in memo mode: one visited map for ALL start offsets
    eng-loop-memo    nullable-group loops in memo mode: LOOP is a memo point
    eng-redo-k       the K trip (K=3, K=50 and the default 2,000): REDO kind 1, memo run from start 0
    eng-redo-stackfull  plain stack capacity 4/6/8 records: REDO kind 2, correct answer, no E1
    eng-marks-inert  nullable loops in forced memo mode: MARK is a nop (no UNDO records, same high-water)
    eng-bol-only     ^-anchored programs (one start offset): the control of the map/start rows
Teeth: scripts/teeth_egrep_vectors.py (compiler mutants: SPLIT offset +1, ordinal post-pass skips LOOP, RSTAR over
a two-byte group; engine mutants: span rules off, map reset per start offset, LOOP not a memo point, plain
stack-full exits, K never trips, MARK active in memo mode)."""
import itertools
import json
import os
import random
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.expanduser(os.environ.get('A2TIL', '~/src/a2til')))
import egrep_ref as ref  # noqa: E402
import egrep_vec as V  # noqa: E402
import egrep_syntax_cases as SC  # noqa: E402
import check_egrep_ref as CK  # noqa: E402
from egrep_g2 import Gate  # noqa: E402

DATA = os.path.join(HERE, 'egrep_data')
PLAY = os.path.join(ROOT, 'build', 'play.po')
ARENA = V.ARENA_MODEL
CHUNK = 450                    # compile cases per case file
ENG_MAXB = 600_000             # engine case-file bytes per session
GOLDEN = {16: 85, 32: 165, 64: 325, 128: 645, 255: 1280}       # docs/EGREP-B1-DESIGN.md 7.5 (EVIDENCE)
RUN_TABLE = {'(ab)*c': 0, '(a|b)*c': 0, 'a*b*': 2, '(a*)*b': 1}  # design 7.5 gate: RUN only where the table says
MODES = ((0, 0, 0), (1, 0, 0), (0, 3, 0), (0, 0, 6))             # (force-memo bit, K, cap)
MODES2 = ((0, 0, 0), (1, 0, 0))
SKIPPED_LONG = []


# ================================================================== compiler case sets
def loop_fam(k):
    return ['(' + '|'.join('w%03d' % i for i in range(k)) + ')+x']


def opt_fam(n):
    return ['(' + '(a*|b)' * n + ')+x']


def runs_fam(n):
    return ['a*' * n + 'b']


def words_fam(k):
    return ['w%03d' % i for i in range(k)]


def grouped_words(k, per=40):
    ws = ['w%03d' % i for i in range(k)]
    return ['|'.join(ws[i:i + per]) for i in range(0, k, per)]


def c_vectors():
    return [(e['patterns'], e['flags']) for e in json.load(open(os.path.join(DATA, 'vectors.json')))]


def c_syntax():
    return [(pats, flags) for pats, flags, _ in SC.CASES]


def c_reloc(quick):
    out = []
    for pats in CK.RELOC:
        for flags in (('',) if quick else ('', 'i', 'x', 'ix')):
            out.append((pats, flags))
    return out


def c_boundary():
    out = []
    b = json.load(open(os.path.join(DATA, 'boundary.json')))
    fam = {'loop_ordinals': loop_fam, 'opt_arena': opt_fam, 'runs_steps': runs_fam, 'words_prog': words_fam}
    for name, f in fam.items():
        ok, bad, _why = b[name]
        for k in (ok[0] - 1, ok[0], bad, bad + 1):
            if name == 'words_prog' and k > 255:
                out.append((grouped_words(k), ''))
            elif max(len(p) for p in f(k)) > 255:
                SKIPPED_LONG.append((name, k))             # over the 255-byte pattern operand: replaced below
            else:
                out.append((f(k), ''))
    for n in (166, 167, 168, 169):
        out.append((['(a*b){%d}' % n], ''))                # step-bound edge
    for n in (124, 125, 126, 127):
        out.append((['(a*b*){%d}' % n], ''))
    for n in (4, 5, 6):
        out.append((['(' + '|'.join(['a'] * 52) + '){%d}' % n], ''))   # ordinal edge
    out.append((['(' + '|'.join(['a'] * 52) + '){5}(a|b)'], ''))
    for j in (63, 64, 65):
        out.append((['((' + '|'.join(['a'] * j) + '){4})+x'], ''))
    out.append((words_fam(255), ''))
    for k in (255, 256, 257, 300):
        out.append((grouped_words(k), ''))
        out.append((grouped_words(k, 17), 'ix'))
    out.append((['(abcdefghij){255}'], ''))
    out.append((['(abcdefghij){204}'], ''))
    out.append((['(abcdefghij){205}'], ''))
    out.append((['[%c]' % chr(97 + i) for i in range(16)], ''))
    out.append((['[%c]' % chr(97 + i) for i in range(17)], ''))
    out.append((['[ab]', '[ba]', '[a-b]', '[[:alpha:]]', '[^a]', '[^[:alpha:]]', '\\w', '\\W', '\\s', '\\S'], ''))
    out.append((['[%c%c]' % (chr(97 + i), chr(65 + i)) for i in range(16)], 'i'))
    out.append((['a{255}'], ''))
    out.append((['a{255,}'], ''))
    out.append((['a{0,255}'], ''))
    out.append((['(ab){100}'], ''))
    out.append((['(a*)*' * 6], ''))
    out.append((['((((((((((((a*)*)*)*)*)*)*)*)*)*)*)*)*'], ''))
    return out


def c_fuzz(quick):
    out = []
    for seed in (1, 2, 3):
        rs = random.Random(seed)
        for _ in range(500):
            pat = CK.rand_pattern(rs) if rs.random() < 0.8 else CK.garbage(rs)
            flags = ''.join(f for f in 'ix' if rs.random() < 0.15)
            for _l in range(30):
                for _c in range(rs.randint(0, 8)):
                    rs.choice('abc')
            out.append(([pat], flags))
    return out[:150] if quick else out


def c_bytes():
    out = [([''], ''), (['', 'a'], ''), (['a', ''], ''), ([''], 'x'), (['', ''], ''), (['', '', 'a'], 'ix')]
    for s in ('caf\xe9', '\xc1\xe2c', 'a\x80b', '[\xe1-\xe3]x', '\xe1*', '(\xe1|\xe2)+', '\\\xe1', '\xe1{2,3}',
              '[[:alpha:]\xe9]'):
        for flags in ('', 'i'):
            out.append(([s], flags))
    e = '[^[:print:][:cntrl:]]'                     # an EMPTY class: spec S6 under every repetition form
    for rep in ('', '*', '+', '?', '{0}', '{0,3}', '{1}', '{2}', '{1,3}', '{2,}', '{0,}', '{3,5}'):
        for pre, post in (('', 'x'), ('a', ''), ('(', ')b'), ('(a|', ')c'), ('(a|', ')*c')):
            out.append(([pre + e + rep + post], ''))
    out.append(([e + '*', 'x'], 'ix'))
    out.append((['(' + e + '*)*x', '(' + e + '+)?y'], ''))
    out.append((['[^[:print:][:cntrl:]]{2,}x', '[^\\x01-\\x7f]+'], 'i'))
    out.append((['\xc1'], 'i'))
    out.append((['\xe1\xe2\xe3'], 'x'))
    return out


def c_literals():
    pats = ['abc', 'a|b|c', '[a-c]x', '^ab$', 'a.b', 'a?b', '(ab)(cd)', 'a{3}', 'x{2,4}y', '\\<ab\\>', 'ab|cd|ef',
            '(a|b)c', '[[:digit:]]x', 'a\\.b']
    return [([p], f) for p in pats for f in ('', 'i', 'x')]


def c_run_rules():
    pats = list(RUN_TABLE) + ['a+b', '(ab)+c', '[ab]*c', '.*x', '(a|b)+c', 'a{2,}b', '(ab){2,}c', '[ab]+x*', 'a*a*',
                              '(a*)+b', '(a+)*b', '(ab|a)*c']
    return [([p], f) for p in pats for f in ('', 'i')]


def c_nullable():
    pats = ['(a*)*b', '(a|b*)*c', '(a*|b)+x', '((a*)*b*)*c', '(x?)*y', '(a?)*b', '(()|a)*b', '(a*b*)*c',
            '((a|b*)c*)*d', '(a*)*(b*)*c', '((a*)*)*b']
    return [([p], f) for p in pats for f in ('', 'i')]


def c_split():
    pats = ['a*b', '(ab)*c', '(a|b)*c', 'x*y*z*', 'a|b*', '(a|b)*c|d', 'a*|b*', '(a*b)*c', '(a|b)+c|(d|e)*f',
            'a*b*c*d*e', '^a*$', '(ab*)*c']
    return [([p], f) for p in pats for f in ('', 'i', 'x')]


# ================================================================== engine case sets
def strings(alpha, k):
    for n in range(k + 1):
        for t in itertools.product(alpha, repeat=n):
            yield [ord(c) for c in t]


def prog(pats, flags=''):
    try:
        return ref.compile_set(pats, 'i' in flags, 'x' in flags, arena=ARENA)
    except ref.Refuse:
        return None


def with_modes(pr, lines, modes=MODES):
    items = []
    for mode, K, cap in modes:
        items.append(('prog', pr, mode, K, cap))
        items.extend(('line', ln) for ln in lines)
    return items


def pattern_alpha(pats):
    return ''.join(sorted({c for p in pats for c in p if c.isalnum()})) + 'abxz'


def A(n):
    return [97] * n


def e_vec(quick):
    vectors = json.load(open(os.path.join(DATA, 'vectors.json')))
    rs = random.Random(20261108)
    if quick:
        base = list(strings('abcxyz', 2))
    else:
        base = list(strings('abcxyz', 4))
        base += [[ord(rs.choice('abcxyz')) for _ in range(5)] for _ in range(700)]
    items = []
    for e in vectors:
        pr = prog(e['patterns'], e['flags'])
        if pr is None:
            continue
        alpha = pattern_alpha(e['patterns'])
        lines = list(base)
        if quick:
            lines += [[ord(rs.choice(alpha)) for _ in range(rs.randint(0, 40))] for _ in range(10)]
        else:
            lines += [[ord(rs.choice(alpha)) for _ in range(rs.randint(0, 255))] for _ in range(60)]
            lines += [[97] * 255, [97, 98] * 127 + [97], [97] * 60 + [99] + [98] * 60 + [97] * 134]
        items.extend(with_modes(pr, lines))
    return items


def e_reloc(quick):
    lines = list(strings('abcd', 3 if quick else 5)) + list(strings('xyzqpw', 2 if quick else 3))
    items = []
    for pats in CK.RELOC:
        pr = prog(pats)
        if pr is not None:
            items.extend(with_modes(pr, lines, MODES2 if quick else MODES))
    return items


def e_wit(quick):
    wit = json.load(open(os.path.join(DATA, 'witnesses.json')))
    lines = list(strings('ab', 3 if quick else 5))
    items = []
    for pat, flags in (wit[:20] if quick else wit):
        pr = prog([pat], flags)
        if pr is not None:
            items.extend(with_modes(pr, lines, MODES2))
    return items


def e_gold():
    items = []
    gold = (('a*a*a*a*b', A(255)), ('(a|b)*c', A(255)), ('(a*)*b', A(30)), ('a*a*a*a*b', A(16)),
            ('a*a*a*a*b', A(128)), ('(a*)*b', A(255)))
    for pat, ln in gold:
        items.extend(with_modes(prog([pat]), [ln, ln[:-1], ln[:-1] + [98], ln[:-1] + [99]], MODES2))
    pr = prog(['(a|b)*c'])
    items += [('prog', pr, 0, 0, 4), ('line', A(100)), ('line', A(100) + [99]),
              ('prog', pr, 0, 3, 0), ('line', A(100)), ('line', A(100) + [99])]
    b = json.load(open(os.path.join(DATA, 'boundary.json')))
    fams = {'loop_ordinals': loop_fam, 'opt_arena': opt_fam, 'runs_steps': runs_fam, 'words_prog': words_fam}
    for fam, mk in fams.items():
        k = b[fam][0][0]
        pr = prog(mk(k))
        if pr is None:
            continue
        lines = [A(255), [97, 98] * 127 + [97], [98] * 255, A(100) + [99] + A(100), []]
        lines += [list(('w%03d' % (k - 1)).encode()) * 63 + [120], list(b'w000w001') * 31 + [120],
                  list(('w%03d' % (k // 2)).encode()) * 63]
        items.extend(with_modes(pr, lines, MODES2))
    return items


def e_text(quick):
    items = []
    alpha = [0, 0x7F, 97, 98, 32, 95, 48, 65, 90]
    lines = [[]] + [list(t) for n in range(1, 4) for t in itertools.product(alpha, repeat=n)]
    rs = random.Random(7)
    lines += [[rs.choice(alpha) for _ in range(rs.randint(4, 40))] for _ in range(300)]
    pats = [['\\bab\\b'], ['\\w+'], ['[^a]'], ['.'], ['a.b'], ['\\<a'], ['b\\>'], ['\\Bb'], ['[[:alpha:]]+_'],
            ['[[:space:]]'], ['^$'], ['b*$'], ['a\\b_'], ['\\W\\w'], ['A', 'Z'], ['[[:cntrl:]]'], ['[[:digit:]]a'],
            ['(a|b)_?'], ['^a', 'b$']]
    if quick:
        lines, pats = lines[:120], pats[:8]
    for p in pats:
        for flags in ('', 'i', 'x'):
            pr = prog(p, flags)
            if pr is not None:
                items.extend(with_modes(pr, lines, MODES2))
    return items


def e_golden():
    items = []
    pr = prog(['a*a*a*a*b'])
    for n in GOLDEN:
        items += [('prog', pr, 1, 0, 0), ('line', A(n))]
    return items


def e_span():
    items = []
    lines = [A(n) for n in (12, 20, 33)] + [[97] * 20 + [98], [97, 98] * 10, [97] * 7 + [99] + [97] * 7]
    for pat in ('a*a*a*b', 'a+a+a+b', '[ab]*[ab]*c', '.*.*x', 'a*b*a*c', 'a*a*', '[ab]+[ab]+c'):
        items.extend(with_modes(prog([pat]), lines, ((1, 0, 0),)))
    return items


def e_memo_map():
    items = []
    lines = [A(n) for n in (6, 30, 60)] + [[97, 98] * 15, [98] * 20, [97, 98] * 8 + [100]]
    for pat in ('(a|b)*c', '(ab|a)*c', '(a|ab)(b|c)*d', '(a|b)(a|b)(a|b)c', '((a|b)(a|b))*c'):
        items.extend(with_modes(prog([pat]), lines, ((1, 0, 0),)))
    return items


def e_loop():
    items = []
    lines = [A(n) for n in (3, 6, 9)] + [[97, 98] * 4, [97, 98, 97, 98, 97, 99], [98] * 8]
    for pat in ('(a*)*b', '(a|b*)*c', '((a*)*)*b', '(a*b*)*c', '(a?)*b', '(a*|b)+x', '(x?)*y'):
        items.extend(with_modes(prog([pat]), lines, ((1, 0, 0),)))
    return items


def e_redo_k():
    items = []
    pr = prog(['(a|b)*c'])
    for K in (3, 50):
        items += [('prog', pr, 0, K, 0), ('line', A(100)), ('line', A(100) + [99]), ('line', [97, 98] * 20)]
    # exponential in PLAIN mode (marks active): the lines stay short so that a build whose K never trips still
    # FINISHES (and answers with redo 0 and plain steps) instead of hanging the session
    pr = prog(['(a*)*b'])
    items += [('prog', pr, 0, 3, 0), ('line', A(12)), ('line', A(12) + [98])]
    items += [('prog', pr, 0, 0, 0)] + [('line', A(n)) for n in (8, 10, 12)] + [('line', A(12) + [98])]
    pr = prog(['a*a*a*a*b'])
    items += [('prog', pr, 0, 0, 0)] + [('line', A(n)) for n in (16, 24)]
    return items


def e_redo_stack():
    items = []
    pr = prog(['(a|b)*c'])
    for cap in (4, 6, 8):
        items += [('prog', pr, 0, 0, cap), ('line', A(100)), ('line', A(100) + [99]), ('line', [97, 98] * 40),
                  ('line', [97, 98] * 40 + [99])]
    pr = prog(['(a|b)*c|d'])
    items += [('prog', pr, 0, 0, 4), ('line', A(60) + [100]), ('line', A(60))]
    pr = prog(['(a|b)+c'])
    items += [('prog', pr, 0, 0, 6), ('line', A(50)), ('line', A(50) + [99])]
    return items


def e_marks():
    items = []
    lines = [A(n) for n in (2, 5, 8)] + [[97, 98] * 4, [97, 98, 98, 97, 99], [98, 98, 99], []]
    for pat in ('(a*)*b', '(a|b*)*c', '(a*b*)*c', '((a*)*)*b', '(x?)*y', '(a?)*b', '(()|a)*b', '((a|b*)c*)*d'):
        items.extend(with_modes(prog([pat]), lines, ((1, 0, 0),)))
    return items


def e_bol():
    items = []
    lines = [A(n) for n in (5, 20)] + [[97, 98] * 10, [98] * 6, A(10) + [99]]
    for pat in ('^(a|b)*c', '^a*a*a*b', '^(a*)*b', '^(ab|a)*c'):
        items.extend(with_modes(prog([pat]), lines, ((1, 0, 0), (0, 0, 0))))
    return items


# ================================================================== the harness sessions
def stage_compile(prodos, name, data):
    prodos.write('/mnt/MAUX/BIN/EGCOMP', open(os.path.join(ROOT, 'build', 'egcomp.bin'), 'rb').read(),
                 file_type=0x06, aux_type=0x0800, overwrite=True)
    _stage_case(prodos, name, data, 0x04)


def stage_engine(prodos, name, data):
    prodos.write('/mnt/MAUX/BIN/EGVEC', open(os.path.join(ROOT, 'build', 'egvec.bin'), 'rb').read(),
                 file_type=0x06, aux_type=0x0800, overwrite=True)
    _stage_case(prodos, name, data, 0x06)


def _stage_case(prodos, name, data, ftype):
    try:
        prodos.mkdir('/mnt/MAUX/AWKN')
    except Exception:                                  # noqa: BLE001 -- exists
        pass
    prodos.write('/mnt/MAUX/AWKN/' + name, data, file_type=ftype, aux_type=0 if ftype == 0x04 else 0x0800,
                 overwrite=True)


def decode(raw):
    return ''.join('\n' if (b & 0x7F) == 0x0D else chr(b & 0x7F) for b in raw)


def work(job):
    """One emulator session. job = (kind, case file bytes, max_steps). -> (text|None, cycles, error|None)."""
    kind, data, max_steps = job
    try:
        import awknum_session as S
        if kind == 'comp':
            cmds, prep, ck = ['egcomp CASE > OUT'], (lambda p: stage_compile(p, 'CASE', data)), 1_000_000
        else:
            cmds, prep, ck = ['egvec CASE > OUT', 'echo rc=$?'], (lambda p: stage_engine(p, 'CASE', data)), 2_000_000
        scr, cyc, got = S.session(cmds, {}, ['OUT'], img=PLAY, chunk=ck, max_steps=max_steps, prep=prep)
        raw = got.get('OUT')
        return (decode(raw) if raw is not None else None), cyc[0], (None if raw is not None else 'no output file; screen %r' % (scr,))
    except Exception as e:                             # noqa: BLE001 -- a hang or a rig failure is a red row
        return None, 0, '%s: %s' % (type(e).__name__, str(e)[:200])


# ================================================================== rows
class Row:
    def __init__(self, name, kind, chunks, check=None, steps=4000):
        self.name, self.kind, self.chunks, self.check, self.steps = name, kind, chunks, check, steps
        self.ncases = sum(c['n'] for c in chunks)


def comp_chunks(cases):
    out = []
    for i in range(0, len(cases), CHUNK):
        part = cases[i:i + CHUNK]
        out.append({'data': V.compile_case_file(part), 'want': V.compile_expect(part), 'n': len(part), 'items': part})
    return out


def raw_comp_chunk(cases):
    """Cases whose pattern bytes are SEVEN-BIT (the compiler masks bit 7; the model masks both)."""
    out = bytearray()
    for pats, flags in cases:
        out.append((1 if 'i' in flags else 0) | (2 if 'x' in flags else 0))
        out.append(len(pats))
        for p in pats:
            b = p.encode('latin-1')
            out.append(len(b))
            out += bytes(c & 0x7F for c in b)
    out.append(0xFF)
    return {'data': bytes(out), 'want': V.compile_expect(cases), 'n': len(cases), 'items': cases}


def eng_chunks(items, maxb=ENG_MAXB):
    """Cut at PROGRAM records, never inside a (program, lines) group (egrep_engine_dev.chunks)."""
    parts, cur, size, curprog = [], [], 0, None
    for it in items:
        if it[0] == 'prog':
            curprog = it
            sz = 1 + 1 + 4 + 1 + 16 * len(it[1].classes) + 2 + len(it[1].code) + 1
            if cur and size + sz > maxb:
                parts.append(cur)
                cur, size = [], 0
        else:
            sz = 3 + len(it[1])
            if cur and size + sz > maxb:
                parts.append(cur)
                cur, size = [curprog], 0
        cur.append(it)
        size += sz
    if cur:
        parts.append(cur)
    return [{'data': V.engine_case_file(p), 'want': V.engine_expect(p), 'n': sum(1 for i in p if i[0] == 'line'),
             'items': p} for p in parts]


def model_golden_ok():
    """The model's own steps on the golden family equal the design's numbers (a drifting model must not drag
    the expectation with it)."""
    pr = prog(['a*a*a*a*b'])
    got = {}
    for n in GOLDEN:
        st = ref.Stats()
        ref.run_line(pr, A(n), force_memo=True, stats=st)
        got[n] = st.steps
    return got == GOLDEN, got


def check_run_rules(text, chunk):
    """The design's RUN table, read off the NATIVE output: the OK line of each table pattern says nruns."""
    lines = text.split('\n')
    bad = []
    cases = chunk['items']
    li = 0
    for pats, flags in cases:
        j = li
        while j < len(lines) and lines[j] != '.':
            j += 1
        block = lines[li:j]
        li = j + 1
        if flags == '' and len(pats) == 1 and pats[0] in RUN_TABLE:
            f = block[0].split() if block else []
            if len(f) != 7 or f[0] != 'OK' or int(f[5]) != RUN_TABLE[pats[0]]:
                bad.append((pats[0], block[:1], RUN_TABLE[pats[0]]))
    return bad


def build_rows(quick):
    R = []
    R.append(Row('comp-vectors', 'comp', comp_chunks(c_vectors())))
    R.append(Row('comp-syntax', 'comp', comp_chunks(c_syntax())))
    R.append(Row('comp-reloc', 'comp', comp_chunks(c_reloc(quick))))
    R.append(Row('comp-boundary', 'comp', comp_chunks(c_boundary())))
    R.append(Row('comp-fuzz', 'comp', comp_chunks(c_fuzz(quick))))
    b = c_bytes()
    b7 = [c for c in b if all(ord(ch) & 0x7F for p in c[0] for ch in p)]
    R.append(Row('comp-bytes', 'comp', comp_chunks(b) + [raw_comp_chunk(b7)]))
    R.append(Row('comp-literals', 'comp', comp_chunks(c_literals())))
    R.append(Row('comp-run-rules', 'comp', comp_chunks(c_run_rules()), check=check_run_rules))
    R.append(Row('comp-nullable-loops', 'comp', comp_chunks(c_nullable())))
    R.append(Row('comp-split-offsets', 'comp', comp_chunks(c_split())))
    R.append(Row('eng-vec', 'eng', eng_chunks(e_vec(quick))))
    R.append(Row('eng-reloc', 'eng', eng_chunks(e_reloc(quick))))
    R.append(Row('eng-wit', 'eng', eng_chunks(e_wit(quick))))
    if not quick:
        R.append(Row('eng-gold', 'eng', eng_chunks(e_gold())))
    R.append(Row('eng-text', 'eng', eng_chunks(e_text(quick))))
    for name, items, steps in (('eng-golden-steps', e_golden(), 600), ('eng-span-rules', e_span(), 600),
                               ('eng-memo-map', e_memo_map(), 600), ('eng-loop-memo', e_loop(), 600),
                               ('eng-redo-k', e_redo_k(), 600), ('eng-redo-stackfull', e_redo_stack(), 600),
                               ('eng-marks-inert', e_marks(), 600), ('eng-bol-only', e_bol(), 600)):
        R.append(Row(name, 'eng', eng_chunks(items), steps=steps))
    return R


def first_diff(want, got, chunk, kind):
    a, b = want.split('\n'), got.split('\n')
    for i in range(max(len(a), len(b))):
        x = a[i] if i < len(a) else '<eof>'
        y = b[i] if i < len(b) else '<eof>'
        if x != y:
            what = ''
            if kind == 'eng':
                lines_only = [it for it in chunk['items'] if it[0] == 'line']
                if i < len(lines_only):
                    what = ' line %r' % (bytes(lines_only[i][1])[:24],)
            return 'line %d%s: want %s | got %s' % (i + 1, what, x[:120], y[:120])
    return 'identical?'


def main(argv):
    quick = '--quick' in argv
    jobs = int(argv[argv.index('--jobs') + 1]) if '--jobs' in argv else int(os.environ.get('EGREP_JOBS', '1'))
    only = set(argv[argv.index('--only') + 1].split(',')) if '--only' in argv else None
    rows = build_rows(quick)
    if only:
        unknown = only - {r.name for r in rows} - {'vec-model-fresh'}
        if unknown:
            print('check_egrep_vectors: unknown row(s) %s' % sorted(unknown), file=sys.stderr)
            return 2
        rows = [r for r in rows if r.name in only]
    if SKIPPED_LONG and not only:
        print('note: %d committed boundary patterns exceed 255 bytes and are replaced by shorter equivalents: %s'
              % (len(SKIPPED_LONG), SKIPPED_LONG))
    if '--list' in argv:
        for r in rows:
            print('%-22s %-4s %7d cases in %d session(s)' % (r.name, r.kind, r.ncases, len(r.chunks)))
        return 0
    g = Gate('check-egrep-vectors')
    fresh = None
    if only is None or 'vec-model-fresh' in only:
        fresh = subprocess.Popen([sys.executable, '-I', os.path.join(HERE, 'check_egrep_ref.py')],
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    ok_gold, got_gold = model_golden_ok()
    futs = []
    with ProcessPoolExecutor(max_workers=max(1, jobs)) as ex:
        for r in rows:
            futs.append([ex.submit(work, (r.kind, c['data'], r.steps)) for c in r.chunks])
        if fresh is not None:
            out, _ = fresh.communicate()
            tail = [x for x in out.splitlines() if x.strip()]
            okf = fresh.returncode == 0 and any(x.startswith('vectors: ') and x.endswith('(fresh)') for x in tail)
            g.row('vec-model-fresh', okf, got='rc %s: %s' % (fresh.returncode, ' / '.join(tail[-3:])),
                  want='check_egrep_ref.py GREEN and vectors fresh')
        cycles = 0
        ncases = 0
        for r, fs in zip(rows, futs):
            bad = []
            for c, f in zip(r.chunks, fs):
                text, cyc, err = f.result()
                cycles += cyc
                ncases += c['n']
                if text is None:
                    bad.append('harness: %s' % err)
                    continue
                if text != c['want']:
                    bad.append(first_diff(c['want'], text, c, r.kind))
                elif r.check:
                    extra = r.check(text, c)
                    if extra:
                        bad.append('design table: %s' % extra[:3])
            if r.name == 'eng-golden-steps':
                if not ok_gold:
                    bad.append('the MODEL no longer gives the design golden steps %s: %s' % (GOLDEN, got_gold))
            g.row(r.name, not bad, got='%d of %d session(s) differ: %s' % (len(bad), len(r.chunks), ' || '.join(bad[:2])),
                  want='native == model (%d cases)' % r.ncases)
    g.note('%d cases in %d sessions, %d emulated cycles (%s mode, %d job(s))'
           % (ncases, sum(len(r.chunks) for r in rows), cycles, 'quick' if quick else 'full', jobs))
    return g.finish()


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
