#!/usr/bin/env python3
"""check_egrep_limits.py -- `make check-egrep-limits`: every LIMIT of the native /bin/egrep, at the limit and at limit+1,
with the exact diagnostic and exit status (docs/EGREP-B1-DESIGN.md section 10).

A row is exact in the sense of check_egrep_lines.py (stdout bytes, stderr bytes, `$?`). The limits:
  pattern text 255 B ok / 256 B "pattern too long";   pattern text total 2,560 B (PATAREASZ) ok / one byte more
  "too many patterns";   255 patterns ok / 256 refused;   PROG: 255 one-word alternatives ok, 300 words "pattern too
  complex (program full)";   bracket classes 16 ok / 17 "too many bracket classes" (and equal classes DEDUP: 17 equal
  ones are one class);   group nesting 12 ok / 13 "groups nested too deeply" (and a SEQUENCE of 13 groups is fine);
  counted repeat a{255} ok / a{256} "repeat count too large (max 255)";   mark slots: the 12-deep nullable nesting is
  fine and so are 20 SEQUENTIAL nullable loops (slot = nesting depth, not loop count);
  the compile-time bound families of scripts/egrep_data/boundary.json (stack bound vs the REAL arena, step bound, memo
  ordinals, program size), each at its largest accepted and first refused size, DERIVED by asking the model
  (egrep_ref.compile_set with arena = ARENA_END - ARENA of the BUILT binary) -- the verdicts and the exact refusal text at
  those edges must be the tool's;   pathological patterns ANSWER (`(a*)*b` on 30 a, `a*a*a*a*b` on 255 a, `(a|b)*c` on
  255 a, `(a*|b*)*c`, ...): an accepted pattern never exits 2 and never hangs; golden answers from the model.
A one-line note on the arena edge: a pattern whose need EQUALS the arena cannot be built -- looped programs need
1280*E + 10 + 32*m bytes and the real arena (27,846 on the 2026-11-08 build) is not of that form, loop-free ones top out
near 8 KB -- so the edge rows sit at the nearest sizes on either side and the arena compare is witnessed by its
direction, not by equality.
Patterns longer than the shell's 255-byte logical line reach the tool through `-f` files (a pattern text is limited to 255
bytes in any case); -e is exercised up to what one command line holds.
TEETH: scripts/teeth_egrep_limits.py.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import egrep_ref as R  # noqa: E402
import check_egrep_lines as C  # noqa: E402
from check_egrep_lines import H, msg, split_lines  # noqa: E402

TAG = 'check-egrep-limits'


def real_arena():
    """ARENA_END - ARENA of the BUILT binary (a private -v1 assembly of src/bin/egrep.s)"""
    env = os.environ.get('EGREP_ARENA')
    if env:
        return int(env)
    import arena as A
    syms = A._symbol_table(A._assemble('egrep'))
    return syms['ARENA_END'] - syms['ARENA']


class Rows:
    """accept/refuse rows over -f pattern files, expected by the model"""
    def __init__(self, b, arena):
        self.b, self.arena, self.n = b, arena, 0
        self.pfiles = {}

    def pfile(self, pats):
        key = tuple(pats)
        if key not in self.pfiles:
            self.n += 1
            self.pfiles[key] = self.b.file('QP%d' % self.n, b''.join(H(p) + b'\x8d' for p in pats))
        return self.pfiles[key]

    def dfile(self, lines):
        key = tuple(lines)
        self.n += 1
        return self.b.file('QD%d' % self.n, b''.join(H(l) + b'\x8d' for l in lines))

    def accept(self, name, pats, lines, flags=''):
        """the tool ACCEPTS the pattern set and ANSWERS as the model does (stdout + exit 0/1)"""
        prog = R.compile_set(pats, 'i' in flags, 'x' in flags, arena=self.arena)      # raises if the model refuses
        sel = [i for i, l in enumerate(lines) if R.run_line(prog, [ord(c) & 0x7F for c in l])]
        out = b''.join(H('%d:' % (i + 1) + lines[i]) + b'\x8d' for i in sel)
        self.b.row(name, 'egrep -n%s -f %s %s' % (flags, self.pfile(pats), self.dfile(lines)), out, b'', 0 if sel else 1)

    def refuse(self, name, pats, text, flags='', driver=False):
        """the tool REFUSES with exactly `text`, exit 2, nothing on stdout. A compile-time refusal (driver=False) is the
        model's message and the model must agree; a driver refusal (too many patterns) is the design's"""
        if not driver:
            try:
                R.compile_set(pats, 'i' in flags, 'x' in flags, arena=self.arena)
            except R.Refuse as e:
                assert str(e) == text, (name, str(e), text)
            else:
                raise AssertionError('%s: the model ACCEPTS this pattern set' % name)
        self.b.row(name, 'egrep -c%s -f %s %s' % (flags, self.pfile(pats), self.dfile(['a'])), b'', msg(text), 2)

    def either(self, name, pats, lines):
        """the model decides: accepted -> answer, refused -> its text; returns True if accepted"""
        try:
            R.compile_set(pats, False, False, arena=self.arena)
        except R.Refuse as e:
            self.refuse(name, pats, str(e))
            return False
        self.accept(name, pats, lines)
        return True


def grouped_words(k, per=40):
    ws = ['w%03d' % i for i in range(k)]
    return ['|'.join(ws[i:i + per]) for i in range(0, k, per)]


def scan(fam, lo, hi, arena):
    """(largest accepted k, first refused k, its text) of a monotone family under the model"""
    ok = None
    for k in range(lo, hi + 1):
        try:
            R.compile_set(fam(k), arena=arena)
            ok = k
        except R.Refuse as e:
            return ok, k, str(e)
    return ok, None, None


#: name -> (family: k -> pattern list, scan range, data lines). The first two are boundary.json's families VERBATIM (modulo
#: packing words into patterns of 40); the others are the substitutes whose edge patterns fit a 255-byte pattern text.
FAMILIES = {
    'opt_arena': (lambda n: ['(' + '(a*|b)' * n + ')+x'], 1, 60, ['x', 'ax', 'bbx', 'abababx', 'zz']),
    'words_prog': (lambda k: grouped_words(k), 2, 400, ['w000', 'w255', 'xw1', 'w999', 'ww']),
    'runs_steps': (lambda n: ['(a*b){%d}' % n], 1, 400, ['b' * 5, 'a' * 7, 'ab' * 3]),
    'loop_ordinals': (lambda n: ['((' + '|'.join(['a'] * 62) + '){%d})+x' % n], 1, 40, ['ax', 'aax', 'b', 'x']),
    'ord_copies': (lambda n: ['(' + '|'.join(['a'] * 52) + '){%d}' % n], 1, 40, ['aaaaa', 'aaaa', 'ab']),
    'prog_copies': (lambda n: ['(abcdefghij){%d}' % n], 1, 400, ['abcdefghij' * 3, 'abcdefghij', 'x']),
    'stack_zy': (lambda j: ['((a*|b)(a*|b)(a*|b)(a*|b))+x(zy?){%d}' % j], 0, 40, ['xzzz', 'axzz', 'bbxzyzyzy', 'q']),
}


def sec_text(b, rows):
    """pattern text, total, count"""
    a255 = 'a' * 255
    # -- one pattern text: 255 ok / 256 refused (through -f: the shell's logical line cannot carry 256 bytes)
    rows.accept('lim.pat-255-bytes-ok', [a255], [a255, 'a' * 254, 'b'])
    b.row('lim.pat-256-bytes-refused', 'egrep -c -f QP256 QD256', b'', msg('pattern too long'), 2)
    b.file('QP256', H('a' * 256 + '\n'))
    b.file('QD256', H('a\n'))
    b.row('lim.pat-256-bytes-refused-second-line', 'egrep -c -f QP256B QD256', b'', msg('pattern too long'), 2)
    b.file('QP256B', H('a\n' + 'b' * 256 + '\n'))
    b.row('lim.pat-256-bytes-refused-before-input', 'egrep -c -f QP256 QDLONG', b'', msg('pattern too long'), 2)
    b.file('QDLONG', H('a' * 256 + '\n'))
    # -- the same limit through -e and the positional operand, as far as a command line reaches (the shell's logical line
    # is 255 bytes, and this row's own redirections ride on it)
    p215 = 'a' * 215
    b.file('QD215', H(p215 + '\nb\n'))
    b.row('lim.pat-215-argv-ok', 'egrep -c %s QD215' % p215, H('1\n'))
    b.row('lim.pat-215-e-ok', 'egrep -c -e %s QD215' % p215, H('1\n'))
    # -- pattern text TOTAL (PATAREASZ = 2,560 bytes, each pattern + its NUL): ten 255-byte patterns fill it exactly. Each
    # pattern is 85 one-element classes (255 bytes of text, 170 bytes of program, ONE bracket class), so the program stays small.
    cls85 = '[a]' * 85
    fill10 = [cls85] * 10
    rows.accept('lim.area-2560-ten-255-byte-patterns-ok', fill10, ['a' * 85, 'a' * 84, 'b'])
    rows.refuse('lim.area-2816-eleven-patterns-refused', fill10 + ['x'], 'too many patterns', driver=True)
    # exactly 2,560 with an empty pattern last, then ONE byte over (a second empty pattern)
    cls84a = '[a]' * 84 + 'aa'                                          # 254 bytes
    nine = [cls85] * 9
    rows.accept('lim.area-2560-exact-with-empty-pattern-ok', nine + [cls84a, ''], ['x', 'a' * 85])
    rows.refuse('lim.area-2561-one-byte-over-refused', nine + [cls84a, 'x'], 'too many patterns', driver=True)
    rows.accept('lim.area-2559-ok', nine + [cls84a], ['a' * 86, 'q'])
    # -- pattern COUNT: 255 patterns ok, the 256th refused (text stays far below the area)
    p255 = ['w%03d' % i for i in range(255)]
    rows.accept('lim.count-255-patterns-ok', p255, ['w000', 'w254', 'xw100x', 'w255', 'w'])
    rows.refuse('lim.count-256-patterns-refused', p255 + ['w255'], 'too many patterns', driver=True)
    p256_short = ['q%02d' % (i % 100) for i in range(256)]
    rows.refuse('lim.count-256-patterns-refused-duplicates', p256_short, 'too many patterns', driver=True)
    rows.accept('lim.count-254-patterns-ok', p255[:254], ['w253', 'w254'])
    # -- -e on a command line, as many as fit: the shell passes at most 32 words (argv[0] included) and silently drops the
    # rest, so 14 -e (1 + 1 + 28 + 1 = 31 words) is the most a row can say
    es = ' '.join('-e w%03d' % i for i in range(14))
    b.file('QDW', H('w000\nw013\nw014\nxw7\n'))
    b.row('lim.e-14-patterns-ok', 'egrep -c %s QDW' % es, H('2\n'))


def sec_prog(b, rows):
    """PROG 4,096 bytes, memo ordinals, classes, nesting, repeats, marks"""
    # -- 255 one-word alternatives (one per -f line) fit; 300 words (packed 50 to a pattern) do not
    words = ['w%03d' % i for i in range(255)]
    rows.accept('lim.prog-255-words-ok', words, ['w000', 'w254', 'w255', 'x'])
    w300 = ['|'.join('w%03d' % i for i in range(j, j + 50)) for j in range(0, 300, 50)]
    rows.refuse('lim.prog-300-words-refused', w300, 'pattern too complex (program full)')
    w256 = grouped_words(256)
    rows.either('lim.prog-256-words-grouped', w256, ['w000', 'w255', 'w256'])
    # -- bracket classes: 16 distinct ok / 17 refused; equal classes are ONE class (dedup)
    c16 = ['[%c]' % chr(97 + i) for i in range(16)]
    c17 = ['[%c]' % chr(97 + i) for i in range(17)]
    rows.accept('lim.classes-16-ok', c16, ['a', 'p', 'q', 'z'])
    rows.refuse('lim.classes-17-refused', c17, 'too many bracket classes')
    rows.accept('lim.classes-17-equal-dedup-ok', ['[ab]' * 17], ['ab' * 17, 'ab' * 16, 'zz'])
    rows.accept('lim.classes-equal-spellings-are-one-class', ['[ab]', '[ba]', '[a-b]', '[aab]', '[[:alpha:]]x'] * 8 + ['[ab]'],
                ['a', 'b', 'c', 'cx', 'x'])
    sixteen_ab = ['[%c%c]' % (chr(97 + i), chr(110 + i)) for i in range(16)]
    rows.accept('lim.classes-16-two-element-ok', sixteen_ab, ['a', 'n', 'p', 'q', 'z'])
    rows.accept('lim.classes-16-then-repeats-of-the-first', c16 + ['[a]'] * 3 + ['[b][a][b]'], ['a', 'bab', 'z'])
    rows.refuse('lim.classes-16-plus-one-distinct-after-repeats', c16 + ['[a][b][a]', '[q]'], 'too many bracket classes')
    rows.accept('lim.classes-caseless-16-ok', ['[%c%c]' % (chr(97 + i), chr(65 + i)) for i in range(16)], ['A', 'p', 'Q'], 'i')
    # -- group nesting: 12 ok / 13 refused; 13 and 40 SEQUENTIAL groups are fine (the depth counter comes back down)
    d = lambda n, core='a': '(' * n + core + ')' * n
    rows.accept('lim.nest-12-ok', [d(12)], ['a', 'b', 'aa'])
    rows.refuse('lim.nest-13-refused', [d(13)], 'groups nested too deeply')
    rows.accept('lim.nest-12-with-bracket-and-repeat-ok', [d(12, 'a[bc]{3}')], ['abcb', 'abc', 'abcbc'])
    rows.refuse('lim.nest-13-with-bracket-and-repeat-refused', [d(13, 'a[bc]{3}')], 'groups nested too deeply')
    rows.accept('lim.nest-sequence-of-13-groups-ok', ['(a)' * 13], ['a' * 13, 'a' * 12])
    rows.accept('lim.nest-sequence-of-40-groups-ok', ['(a)' * 40], ['a' * 40, 'a' * 39])
    rows.accept('lim.nest-12-then-sequence-ok', [d(12) + d(12)], ['aa', 'a'])
    rows.accept('lim.nest-alternation-groups-12-ok', ['(' * 12 + 'a|b' + ')' * 12], ['a', 'b', 'c'])
    rows.refuse('lim.nest-alternation-groups-13-refused', ['(' * 13 + 'a|b' + ')' * 13], 'groups nested too deeply')
    rows.accept('lim.nest-12-in-second-pattern-ok', ['x', d(12)], ['a', 'x', 'y'])
    rows.refuse('lim.nest-13-in-second-pattern-refused', ['x', d(13)], 'groups nested too deeply')
    rows.accept('lim.nest-12-empty-group-ok', ['(' * 11 + '()' + ')' * 11 + 'a'], ['a', 'b'])
    # -- counted repeats: a{255} ok / a{256} refused (every spelling that names 256)
    a = lambda n: 'a' * n
    rows.accept('lim.repeat-255-ok', ['a{255}'], [a(255), a(254), a(100)])
    rows.accept('lim.repeat-255-anchored-ok', ['^a{255}$'], [a(255), a(254)])
    rows.accept('lim.repeat-0-255-ok', ['^a{0,255}$'], ['', a(255), a(100), 'b'])
    rows.accept('lim.repeat-1-255-ok', ['^a{1,255}$'], ['', a(255), a(1)])
    rows.accept('lim.repeat-255-open-ok', ['^a{255,}$'], [a(255), a(254), a(300)[:255]])
    rows.refuse('lim.repeat-256-refused', ['a{256}'], 'repeat count too large (max 255)')
    rows.refuse('lim.repeat-256-open-refused', ['a{256,}'], 'repeat count too large (max 255)')
    rows.refuse('lim.repeat-1-256-refused', ['a{1,256}'], 'repeat count too large (max 255)')
    rows.refuse('lim.repeat-0-256-refused', ['a{0,256}'], 'repeat count too large (max 255)')
    rows.refuse('lim.repeat-256-group-refused', ['(ab){256}'], 'repeat count too large (max 255)')
    rows.refuse('lim.repeat-1000-refused', ['a{1000}'], 'repeat count too large (max 255)')
    rows.refuse('lim.repeat-65536-refused', ['a{65536}'], 'repeat count too large (max 255)')
    rows.accept('lim.repeat-group-100-ok', ['^(ab){100}$'], ['ab' * 100, 'ab' * 99])
    # -- mark slots (bss, 16): a nullable loop nested 12 deep, and 20 SEQUENTIAL nullable loops (slot = depth, not count)
    # (the design's 12-deep `((((((((((((a*)*)*)*)*)*)*)*)*)*)*)*)*` is NOT reachable: the stack bound refuses it first; the
    # deepest nullable nesting the arena admits is derived from the model below and both sides of it are rows)
    nest = lambda n: ['^' + '(' * n + 'a*' + ')*' * n + '$']
    dok, dbad, dwhy = scan(lambda n: nest(n), 1, 12, rows.arena)
    rows.accept('lim.marks-nullable-nesting-%d-ok' % dok, nest(dok), ['', 'a', 'aaa', 'b'])
    rows.refuse('lim.marks-nullable-nesting-%d-refused' % dbad, nest(dbad), dwhy)
    EDGES.append(('nullable_nest', dok, dbad, dwhy))
    sep = lambda n, body: ['^' + (body + 'x') * n + '$']
    sok, sbad, swhy = scan(lambda n: sep(n, '(a?)*'), 1, 40, rows.arena)
    assert sok >= 17, 'the arena admits only %d sequential nullable loops: the 16 mark slots are not exercised' % sok
    rows.accept('lim.marks-%d-sequential-nullable-loops-ok' % sok, sep(sok, '(a?)*'), ['x' * sok, 'ax' * sok, 'x' * (sok - 1)])
    rows.accept('lim.marks-17-sequential-nullable-loops-ok', sep(17, '(a?)*'), ['x' * 17, 'ax' * 17, 'bx' * 17])
    rows.accept('lim.marks-17-sequential-plus-loops-ok', ['^' + '(a?b?)+x' * 17 + '$'], ['x' * 17, 'abx' * 17])
    rows.refuse('lim.marks-%d-sequential-nullable-loops-refused-by-the-arena' % sbad, sep(sbad, '(a?)*'), swhy)
    EDGES.append(('seq_nullable', sok, sbad, swhy))
    # -- the memo ordinals / program / arena / step families of boundary.json: edges derived from the model and the REAL arena
    for name, (fam, lo, hi, lines) in FAMILIES.items():
        ok, bad, why = scan(fam, lo, hi, rows.arena)
        assert ok is not None and bad is not None, '%s: no accepted/refused edge in range under arena %d' % (name, rows.arena)
        for k in (ok, bad):
            for p in fam(k):
                assert len(p) <= 255, '%s k=%d: pattern text %d bytes > 255' % (name, k, len(p))
        rows.accept('lim.%s-%d-accepted' % (name, ok), fam(ok), lines)
        rows.refuse('lim.%s-%d-refused' % (name, bad), fam(bad), why)
        if ok - 1 >= lo:
            rows.accept('lim.%s-%d-accepted-below' % (name, ok - 1), fam(ok - 1), lines)
        EDGES.append((name, ok, bad, why))


EDGES = []

#: pathological patterns that must ANSWER: (pattern, subject lines). Each runs in its own emulator session so that one
#: that hangs (a mutant that never redoes) is a red for that row alone
PATHO = [
    ('(a*)*b', ['a' * 30], 'patho.nested-star-30a'),
    ('(a*)*b', ['a' * 30 + 'b', 'b', 'a' * 29 + 'c'], 'patho.nested-star-30a-with-b'),
    ('a*a*a*a*b', ['a' * 255], 'patho.four-stars-255a'),
    ('a*a*a*a*b', ['a' * 254 + 'b', 'a' * 100], 'patho.four-stars-with-b'),
    ('(a|b)*c', ['a' * 255], 'patho.alt-star-255a'),
    ('(a|b)*c', ['ab' * 127 + 'c', 'ab' * 100], 'patho.alt-star-with-c'),
    ('(a*|b*)*c', ['a' * 40], 'patho.nullable-alt-star-40a'),
    ('(a*|b*)*c', ['ab' * 20 + 'c', 'ab' * 30], 'patho.nullable-alt-star-with-c'),
    ('(a*)*(b*)*(c*)*d', ['a' * 30], 'patho.three-nested-30a'),
    ('(x+x+)+y', ['x' * 30], 'patho.classic-x-30'),
]


BJ_FAMILIES = ('loop_ordinals', 'opt_arena', 'runs_steps', 'words_prog')


def bj_row(name):
    return 'lim.boundary-json-%s-same-verdicts-under-the-real-arena' % name


def boundary_json_rows(arena, only):
    """the four committed boundary families (scripts/egrep_data/boundary.json, computed with the model's 24,576-byte arena)
    re-asked of the model under the REAL arena: the same verdicts at the same edges, or the row is red with both"""
    import json
    committed = json.load(open(os.path.join(HERE, 'egrep_data', 'boundary.json')))
    fams = {'loop_ordinals': (lambda k: ['(' + '|'.join('w%03d' % i for i in range(k)) + ')+x'], 2, 200),
            'opt_arena': (lambda n: ['(' + '(a*|b)' * n + ')+x'], 1, 60),
            'runs_steps': (lambda n: ['a*' * n + 'b'], 1, 400),
            'words_prog': (lambda k: ['w%03d' % i for i in range(k)], 2, 400)}
    for name in BJ_FAMILIES:
        fam, lo, hi = fams[name]
        if only and bj_row(name) not in only:
            continue
        got = scan(fam, lo, hi, arena)
        want = (committed[name][0][0], committed[name][1], committed[name][2])
        if got == want:
            print('PASS %s' % bj_row(name))
        else:
            C.row_fail(bj_row(name), repr(got), repr(want) + ' (committed, model arena %d; real arena %d)' % (R.ARENA, arena))


def patho_rows(only):
    for pat, lines, name in PATHO:
        if only and name not in only:
            continue
        b = C.Batch(max_steps=6000)               # 3G cycles: seconds on the fast backend, enough for any honest redo
        rows = Rows(b, ARENA)
        rows.accept(name, [pat], lines)
        b.check()


def main():
    only = [a for a in sys.argv[1:] if not a.startswith('-')]
    global ARENA
    ARENA = real_arena()
    b = C.Batch(max_steps=12000)         # 6G cycles: the whole batch needs about a third of that
    rows = Rows(b, ARENA)
    print('[%s] arena of the built binary: %d bytes (the model default is %d)' % (TAG, ARENA, R.ARENA))
    sec_text(b, rows)
    sec_prog(b, rows)
    for name, ok, bad, why in EDGES:
        print('   edge %-14s largest accepted %-4d first refused %-4d (%s)' % (name, ok, bad, why))
    names = {r[0] for r in b.rows} | {n for _p, _l, n in PATHO} | {bj_row(f) for f in BJ_FAMILIES}
    if only:
        unknown = set(only) - names
        if unknown:
            print('[%s] FAIL: unknown row names: %s' % (TAG, sorted(unknown)), file=sys.stderr)
            return 2
        b.rows = [r for r in b.rows if r[0] in only]
    if '--dry' in sys.argv:
        print('[%s] %d rows + %d pathological, %d files (dry)' % (TAG, len(b.rows), len(PATHO), len(b.files)))
        return 0
    if b.rows:
        b.check()
    boundary_json_rows(ARENA, only)
    patho_rows(only)
    total = (len(b.rows) + len([1 for f in BJ_FAMILIES if not only or bj_row(f) in only])
             + len([1 for _p, _l, n in PATHO if not only or n in only]))
    if C.FAILS:
        print('[%s] FAIL: %d of %d rows: %s' % (TAG, len(C.FAILS), total, ' '.join(C.FAILS[:12])), file=sys.stderr)
        return 1
    print('[%s] PASS: %d rows' % (TAG, total))
    return 0


ARENA = R.ARENA

if __name__ == '__main__':
    sys.exit(main())
