#!/usr/bin/env python3
"""egrep_engine_dev.py -- EGREP B1 ENGINE acceptance driver (docs/EGREP-B1-DESIGN.md section 7).

Builds the engine case sets from scripts/egrep_ref.py (the spec) with scripts/egrep_vec.py, runs each on the
verilogapple fast backend through the native harness src/test/egvec.s, and diffs the harness's output against
engine_expect() EXACTLY (result, steps, high, redo, mode).  Exit 0 only when every line of every set is identical.

Run ON THE BOX from the branch tree (build/play.po and build/egvec.bin must exist there):
    sh scripts/box_gate.sh play-image build/egvec.bin       # from the laptop: rsync + build
    export PATH=$HOME/bin:$PATH MAUX_SUPERVISOR=/opt/verilogapple/src/sim/mcp/obj_dir/mcp_supervisor \\
           VERILOGAPPLE=/opt/verilogapple/src PLASMA=$HOME/src/PLASMA
    python3 -I scripts/egrep_engine_dev.py [--only SUBSTR] [--list] [--expect-only] [--max-chunk BYTES]

The sets (the acceptance list of the ENGINE brief):
  vec     every compile case of egrep_data/vectors.json x {all strings <= 4 over abcxyz, 700 seeded length-5
          strings, 60 seeded random lines of 0-255 bytes, three 255-byte adversarial lines}
          x modes {default, force-memo, K=3, cap=6}
  reloc   the RELOC patterns of check_egrep_ref.py x all strings <= 5 over abcd (+ <= 3 over xyzqpw), same modes
  wit     egrep_data/witnesses.json x all strings <= 5 over ab, default + force-memo
  gold    golden step rows, the boundary witnesses (egrep_data/boundary.json families), stack-full REDO, K trip
  text    mixed 7-bit text (bytes 0x00 and 0x7F included) and the empty line
A set is cut into chunks (one emulator session each) at PROGRAM-record boundaries."""
import itertools
import json
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import egrep_ref as ref  # noqa: E402
import egrep_vec as vec  # noqa: E402

DATA = os.path.join(HERE, 'egrep_data')
MODES = ((0, 0, 0), (1, 0, 0), (0, 3, 0), (0, 0, 6))       # (mode bit0 = force memo, K, cap)
ARENA = vec.ARENA_MODEL


def strings(alpha, k):
    for n in range(k + 1):
        for t in itertools.product(alpha, repeat=n):
            yield [ord(c) for c in t]


def prog(pats, flags=''):
    """Program for the engine, or None when the model refuses (the native compiler would refuse it too)."""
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
    chars = sorted({c for p in pats for c in p if c.isalnum()})
    return ''.join(chars) + 'abxz'


def set_vec():
    vectors = json.load(open(os.path.join(DATA, 'vectors.json')))
    base = list(strings('abcxyz', 4))
    rs = random.Random(20261108)
    base += [[ord(rs.choice('abcxyz')) for _ in range(5)] for _ in range(700)]
    items = []
    for e in vectors:
        pr = prog(e['patterns'], e['flags'])
        if pr is None:
            continue
        alpha = pattern_alpha(e['patterns'])
        lines = list(base)
        lines += [[ord(rs.choice(alpha)) for _ in range(rs.randint(0, 255))] for _ in range(60)]
        lines += [[97] * 255, [97, 98] * 127 + [97], [97] * 60 + [99] + [98] * 60 + [97] * 134]
        items.extend(with_modes(pr, lines))
    return items


def set_reloc():
    import check_egrep_ref as chk
    lines = list(strings('abcd', 5)) + list(strings('xyzqpw', 3))
    items = []
    for pats in chk.RELOC:
        pr = prog(pats)
        if pr is not None:
            items.extend(with_modes(pr, lines))
    return items


def set_wit():
    wit = json.load(open(os.path.join(DATA, 'witnesses.json')))
    lines = list(strings('ab', 5))
    items = []
    for pat, flags in wit:
        pr = prog([pat], flags)
        if pr is not None:
            items.extend(with_modes(pr, lines, modes=((0, 0, 0), (1, 0, 0))))
    return items


def set_gold():
    items = []
    a = lambda n: [97] * n                                         # noqa: E731
    gold = (('a*a*a*a*b', a(255)), ('(a|b)*c', a(255)), ('(a*)*b', a(30)), ('a*a*a*a*b', a(16)),
            ('a*a*a*a*b', a(128)), ('(a*)*b', a(255)))
    for pat, ln in gold:
        pr = prog([pat])
        items.extend(with_modes(pr, [ln, ln[:-1], ln[:-1] + [98], ln[:-1] + [99]], modes=((0, 0, 0), (1, 0, 0))))
    # stack-full REDO (cap=4, 100 a) and the K trip (K=3)
    pr = prog(['(a|b)*c'])
    items.append(('prog', pr, 0, 0, 4))
    items.append(('line', a(100)))
    items.append(('line', a(100) + [99]))
    items.append(('prog', pr, 0, 3, 0))
    items.append(('line', a(100)))
    items.append(('line', a(100) + [99]))
    # the boundary witnesses: patterns at the largest accepted edge of each limit family
    b = json.load(open(os.path.join(DATA, 'boundary.json')))
    fams = {
        'loop_ordinals': lambda k: ['(' + '|'.join('w%03d' % i for i in range(k)) + ')+x'],
        'opt_arena': lambda n: ['(' + '(a*|b)' * n + ')+x'],
        'runs_steps': lambda n: ['a*' * n + 'b'],
        'words_prog': lambda k: ['w%03d' % i for i in range(k)],
    }
    for fam, mk in fams.items():
        k = b[fam][0][0]
        pr = prog(mk(k))
        if pr is None:
            continue                                               # the model refuses it: skipped by design
        lines = [a(255), [97, 98] * 127 + [97], [98] * 255, a(100) + [99] + a(100), []]
        lines += [list(('w%03d' % (k - 1)).encode()) * 63 + [120], list(b'w000w001') * 31 + [120],
                  list(('w%03d' % (k // 2)).encode()) * 63]
        items.extend(with_modes(pr, lines, modes=((0, 0, 0), (1, 0, 0))))
    return items


def set_text():
    items = []
    alpha = [0, 0x7F, 97, 98, 32, 95, 48, 65, 90]
    lines = [[]] + [list(t) for n in range(1, 4) for t in itertools.product(alpha, repeat=n)]
    rs = random.Random(7)
    lines += [[rs.choice(alpha) for _ in range(rs.randint(4, 40))] for _ in range(300)]
    pats = [['\\bab\\b'], ['\\w+'], ['[^a]'], ['.'], ['a.b'], ['\\<a'], ['b\\>'], ['\\Bb'], ['[[:alpha:]]+_'],
            ['[[:space:]]'], ['^$'], ['b*$'], ['a\\b_'], ['\\W\\w'], ['A', 'Z'], ['[[:cntrl:]]'], ['[[:digit:]]a'],
            ['(a|b)_?'], ['^a', 'b$']]
    for p in pats:
        for flags in ('', 'i', 'x'):
            pr = prog(p, flags)
            if pr is not None:
                items.extend(with_modes(pr, lines, modes=((0, 0, 0), (1, 0, 0))))
    return items


SETS = (('vec', set_vec), ('reloc', set_reloc), ('wit', set_wit), ('gold', set_gold), ('text', set_text))


def chunks(items, max_bytes):
    """Cut at PROGRAM records, never inside a (program, lines) group, repeating the program in a follow-on chunk
    if one group alone is too big (cut between lines then)."""
    out, cur, size, curprog = [], [], 0, None
    for it in items:
        if it[0] == 'prog':
            curprog = it
            sz = 1 + 1 + 4 + 1 + 16 * len(it[1].classes) + 2 + len(it[1].code) + 1
            if cur and size + sz > max_bytes:
                out.append(cur)
                cur, size = [], 0
        else:
            sz = 3 + len(it[1])
            if cur and size + sz > max_bytes:
                out.append(cur)
                cur, size = [curprog], 0
        cur.append(it)
        size += sz
    if cur:
        out.append(cur)
    return out


def decode(raw):
    """harness output (high-bit ASCII, $8D line ends) -> text"""
    return ''.join('\n' if (b & 0x7F) == 0x0D else chr(b & 0x7F) for b in raw)


def run_chunk(items, label, img, tmpdir=None):
    import awknum_session as S
    casefile = vec.engine_case_file(items)
    egvec = open(os.path.join(ROOT, 'build', 'egvec.bin'), 'rb').read()

    def prep(prodos):
        prodos.write('/mnt/MAUX/BIN/EGVEC', egvec, file_type=0x06, aux_type=0x0800, overwrite=True)
        try:
            prodos.mkdir('/mnt/MAUX/AWKN')
        except Exception:
            pass
        prodos.write('/mnt/MAUX/AWKN/CASES', casefile, file_type=0x06, aux_type=0x0800, overwrite=True)

    nlines = sum(1 for it in items if it[0] == 'line')
    scr, cyc, out = S.session(['egvec CASES > OUT', 'echo rc=$?'], {}, ['OUT'], img=img, chunk=2_000_000,
                              max_steps=4000, prep=prep)
    return decode(out['OUT'] or b''), scr, cyc, nlines


def main(argv):
    only = None
    maxb = 600_000
    img = os.path.join(ROOT, 'build', 'play.po')
    expect_only = '--expect-only' in argv
    if '--only' in argv:
        only = argv[argv.index('--only') + 1]
    if '--max-chunk' in argv:
        maxb = int(argv[argv.index('--max-chunk') + 1])
    bad = total = 0
    for name, mk in SETS:
        if only and only not in name:
            continue
        items = mk()
        parts = chunks(items, maxb)
        print('set %-6s %6d lines in %d chunk(s)' % (name, sum(1 for i in items if i[0] == 'line'), len(parts)), flush=True)
        if '--list' in argv:
            continue
        for n, part in enumerate(parts):
            want = vec.engine_expect(part)
            if expect_only:
                total += want.count('\n')
                continue
            got, scr, cyc, nlines = run_chunk(part, '%s.%d' % (name, n), img)
            gl, wl = got.split('\n'), want.split('\n')
            total += nlines
            diffs = [(i, g, w) for i, (g, w) in enumerate(zip(gl, wl)) if g != w]
            if len(gl) != len(wl) or diffs:
                bad += max(len(diffs), 1)
                print('  chunk %s.%d: RED  (%d output lines, %d expected, %d differ)' % (name, n, len(gl) - 1, len(wl) - 1, len(diffs)))
                lines_only = [it for it in part if it[0] == 'line']
                for i, g, w in diffs[:8]:
                    print('    line #%d %r\n      want %s\n      got  %s' % (i, bytes(lines_only[i][1])[:40] if i < len(lines_only) else '?', w, g))
                if not diffs:
                    print('    screen tail:', scr[-1][-4:] if scr else scr)
            else:
                print('  chunk %s.%d: identical (%d lines, %d cycles for the run)' % (name, n, nlines, cyc[0]), flush=True)
    print('%d lines compared, %d differ' % (total, bad))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
