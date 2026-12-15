#!/usr/bin/env python3
"""check_egrep_lines.py -- `make check-egrep-lines`: the native /bin/egrep's LINE MODEL, -f pattern files, option set and
EXIT PRECEDENCE, one exact row per claim (docs/EGREP-B1-DESIGN.md sections 7.1, 8, 10 and 11).

EVERY ROW IS EXACT. A row is a shell command run on the emulator with its stdout and stderr redirected to two files; the
rig records, per row, the STDOUT BYTES, the STDERR BYTES and the EXIT STATUS (`$?`), and the row passes only if all three
equal the row's expectation. Bytes are compared raw (NUL, $0D, bit 7 and all), never through the 40-column screen.
Expected values come from the design tables and from the executable spec (scripts/egrep_ref.py, the match semantics) --
never from a run of the tool. Sections of rows (prefix of the row name):
  ln  the line model: 255 / 256 bytes, no truncation, unterminated final line, NUL, $0D / $8D / mixed, polarity, $E9 == $69
  by  bytes >= $80 never index outside a class table (every byte value as its own line, against classes)
  rf  ORIGINAL BYTES (R1): a selected line mixing high-bit and low-bit bytes that crosses a read-chunk (CBUF) refill
  pf  -f pattern files (R10): terminators, final unterminated line, empty line, one terminator, EMPTY file, 256-byte line
  ex  the exit-precedence table (R11), every row
  op  options: clusters, repeated -e/-f, FILE: prefixes, `--`, -E ignored, -F / -P / -w, stdin
  mx  a generated option matrix (every subset of -c -n -l -v -i -x over fixed files), expected by a model of section 8
HOW IT RUNS: ONE emulator session. Every data file is staged by a2til before boot; a generated script (`sh RUN`) runs
every row and appends markers, the status, the stdout bytes and the stderr bytes to ONE result file R, which is read back
after the session (a2til write-through: only the LAST file written is reliably readable, hence one result file).
TEETH: scripts/teeth_egrep_lines.py (a semantic mutant of src/bin/egrepbody.s per claim).
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import egrep_ref as R  # noqa: E402
sys.path.insert(0, os.path.expanduser(os.environ.get('A2TIL', '~/src/a2til')))
from a2til import convert  # noqa: E402

TAG = 'check-egrep-lines'
FAILS = []


# ------------------------------------------------------------------ byte helpers (maux text conventions)
def H(s):
    """str -> maux text bytes: bit 7 set on every character, '\\n' -> $8D"""
    return convert.text_from_host(s.encode('latin-1'), high_bit=True)


def Lw(s):
    """str -> LOW-ASCII bytes with '\\n' -> $0D (a file from outside, e.g. a host editor)"""
    return bytes((0x0D if ch == '\n' else ord(ch)) for ch in s)


def msg(text):
    """a stderr diagnostic of the tool: "egrep: " + text + $8D"""
    return H('egrep: ' + text + '\n')


USAGE = H('usage: egrep [-cilnqsvx][-e RE][-f F] RE..\n')
CONFL = H('egrep: conflicting matchers specified\n')


def sh_hi(text):
    """maux `sh SCRIPT` reads high-bit ASCII with CR line ends"""
    return convert.text_from_host(text.encode('latin-1'), high_bit=True)


def split_lines(data):
    """the line model of section 8: terminators $8D and $0D, a final unterminated line IS a line, an empty remainder is not"""
    lines, cur = [], bytearray()
    for b in data:
        if b in (0x8D, 0x0D):
            lines.append(bytes(cur))
            cur = bytearray()
        else:
            cur.append(b)
    if cur:
        lines.append(bytes(cur))
    return lines


# ------------------------------------------------------------------ the batch: rows, files, one session
class Batch:
    def __init__(self, max_steps=40000):
        self.max_steps = max_steps       # x 500,000 cycles: the budget before a silent shell is called hung
        self.rows = []           # (name, cmd, out, err, rc)
        self.files = {}
        self.names = set()
        self.prologue = []

    def file(self, name, data):
        assert re.fullmatch(r'[A-Z][A-Z0-9.]{0,14}', name), name
        assert name not in self.files or self.files[name] == data, 'file %s defined twice differently' % name
        self.files[name] = data
        return name

    def row(self, name, cmd, out=b'', err=b'', rc=0):
        assert name not in self.names, 'duplicate row ' + name
        self.names.add(name)
        self.rows.append((name, cmd, out, err, rc))

    def script(self):
        lines = ['echo @@RUN >> R'] + self.prologue
        for i, (name, cmd, _o, _e, _r) in enumerate(self.rows):
            lines.append('%s > O1 2> O2' % cmd)
            lines.append('echo @@%d:rc=$? >> R' % i)
            lines.append('echo @@%d:o >> R' % i)
            lines.append('cat O1 >> R')
            lines.append('echo @@%d:e >> R' % i)
            lines.append('cat O2 >> R')
        lines.append('echo @@END >> R')
        return '\n'.join(lines) + '\n'

    def execute(self):
        from egrep_rig import Rig, hb
        import awknum_session as S
        files = dict(self.files)
        files['RUN'] = sh_hi(self.script())
        rig = Rig(bins={'egrep': hb('egrep')}, files=files, grep=False)
        hung = None
        try:
            rig.run('sh RUN', chunk=500_000, max_steps=self.max_steps)
        except S.DriverHang as e:
            hung = str(e)[:300]
        data = rig.read_back(['R'])['R']
        return data, hung

    def parse(self, data):
        """-> {row index: (rc, out, err)} for the rows whose three sections are all present"""
        res = {}
        if data is None:
            return res
        pat = re.compile(rb'\xc0\xc0([\xb0-\xb9]+)\xba(\xf2\xe3\xbd[\xb0-\xb9]+|\xef|\xe5)\x8d')
        marks = [(m.start(), m.end(), int(bytes(b & 0x7F for b in m.group(1))), m.group(2)) for m in pat.finditer(data)]
        by = {}
        for k, (s, e, idx, kind) in enumerate(marks):
            stop = marks[k + 1][0] if k + 1 < len(marks) else len(data)
            body = data[e:stop]
            if kind == b'\xef':
                by.setdefault(idx, {})['o'] = body
            elif kind == b'\xe5':
                if k + 1 == len(marks):                 # the last row: drop the trailer written after its stderr
                    body = body.rsplit(H('@@END\n'), 1)[0]
                by.setdefault(idx, {})['e'] = body
            else:
                by.setdefault(idx, {})['rc'] = int(bytes(b & 0x7F for b in kind[3:]))
        for idx, d in by.items():
            if 'rc' in d and 'o' in d and 'e' in d:
                res[idx] = (d['rc'], d['o'], d['e'])
        return res

    def check(self):
        for name, _c, out, err, _r in self.rows:
            for blob in (out, err):
                assert not re.search(rb'\xc0\xc0[\xb0-\xb9]+\xba', blob), 'expectation of %s collides with a marker' % name
        data, hung = self.execute()
        res = self.parse(data)
        if hung:
            print('NOTE the shell did not come back (%s); rows that ran are still judged' % hung.replace('\n', ' | '))
        for i, (name, cmd, out, err, rc) in enumerate(self.rows):
            got = res.get(i)
            if got is None:
                row_fail(name, 'NO RESULT', 'the row to run: ' + cmd)
                continue
            g_rc, g_out, g_err = got
            if (g_rc, g_out, g_err) == (rc, out, err):
                print('PASS %s' % name)
                continue
            if g_rc != rc:
                row_fail(name, 'rc=%d' % g_rc, 'rc=%d   [%s]' % (rc, cmd))
            elif g_out != out:
                row_fail(name, 'stdout %r' % short(g_out), 'stdout %r   [%s]' % (short(out), cmd))
            else:
                row_fail(name, 'stderr %r' % short(g_err), 'stderr %r   [%s]' % (short(err), cmd))


def short(b, n=160):
    s = b[:n]
    return s + (b'...(%d bytes)' % len(b) if len(b) > n else b'')


def row_fail(name, got, want):
    FAILS.append(name)
    print('FAIL %s got %s want %s' % (name, got, want))


# ------------------------------------------------------------------ the sections
def sec_ln(b):
    """the line model"""
    A = lambda n, ch='a': ch * n
    # -- 255 selected and printed intact; 256 aborts
    b.file('L255', H(A(255) + '\n'))
    b.row('ln.255-selected-8D', 'egrep a L255', H(A(255) + '\n'))
    b.file('L255X', H(A(254, 'a') + 'X\n'))
    b.row('ln.255-selected-last-byte', 'egrep X L255X', H(A(254) + 'X\n'))
    b.file('L255Z', Lw(A(255) + '\n'))
    b.row('ln.255-selected-0D-original-bytes', 'egrep a L255Z', Lw(A(255)) + b'\x8d')
    b.file('L256', H(A(256) + '\n'))
    ab = lambda f, n: msg('%s: line %d: longer than 255 bytes' % (f, n))
    b.row('ln.256-aborts', 'egrep a L256', b'', ab('L256', 1), 2)
    b.row('ln.256-aborts-even-if-no-match', 'egrep b L256', b'', ab('L256', 1), 2)
    b.row('ln.256-aborts-under-v', 'egrep -v b L256', b'', ab('L256', 1), 2)
    b.row('ln.256-aborts-under-c', 'egrep -c a L256', b'', ab('L256', 1), 2)
    b.row('ln.256-stdin-name', 'egrep a < L256', b'', ab('(standard input)', 1), 2)
    b.file('L256U', H(A(256)))
    b.row('ln.256-unterminated-aborts', 'egrep a L256U', b'', ab('L256U', 1), 2)
    b.file('L256Z', Lw(A(256) + '\n'))
    b.row('ln.256-0D-aborts', 'egrep a L256Z', b'', ab('L256Z', 1), 2)
    b.file('L300', H(A(300) + '\n'))
    b.row('ln.300-aborts', 'egrep a L300', b'', ab('L300', 1), 2)
    b.file('LUNT255', H(A(255)))
    b.row('ln.255-unterminated-selected', 'egrep a LUNT255', H(A(255) + '\n'))
    # -- lines selected BEFORE the over-long one are already printed; N counts from 1
    b.file('LB3', H('a\nb\n' + A(256) + '\n'))
    b.row('ln.abort-line-3-after-selection', 'egrep a LB3', H('a\n'), ab('LB3', 3), 2)
    b.row('ln.abort-line-3-after-two-selected', "egrep -n '[ab]' LB3", H('1:a\n2:b\n'), ab('LB3', 3), 2)
    b.file('L255L256', H(A(255) + '\n' + A(256) + '\n'))
    b.row('ln.255-then-256', 'egrep a L255L256', H(A(255) + '\n'), ab('L255L256', 2), 2)
    # -- the line counter is 16 bits: abort at line 256 and 257 (carry out of the low byte), counts past 255
    b.file('N255', H('x\n' * 255 + A(256) + '\n'))
    b.row('ln.abort-line-256', 'egrep zzz N255', b'', ab('N255', 256), 2)
    b.file('N256', H('x\n' * 256 + A(256) + '\n'))
    b.row('ln.abort-line-257', 'egrep zzz N256', b'', ab('N256', 257), 2)
    b.file('N300', H('x\n' * 299 + 'y\n'))
    b.row('ln.n-past-255', 'egrep -n y N300', H('300:y\n'))
    b.row('ln.count-past-255', 'egrep -c x N300', H('299\n'))
    b.row('ln.count-all-300', "egrep -c '[xy]' N300", H('300\n'))
    # -- a match before AND after byte 255, on lines of <= 255 bytes
    for L, pos in ((255, 0), (255, 1), (255, 127), (255, 128), (255, 253), (255, 254), (254, 253), (254, 0)):
        nm = 'M%d.%d' % (L, pos)
        line = A(pos) + 'X' + A(L - pos - 1)
        b.file(nm, H(line + '\n'))
        b.row('ln.match-at-%d-of-%d' % (pos, L), 'egrep X ' + nm, H(line + '\n'))
        b.row('ln.match-anchored-at-%d-of-%d' % (pos, L), "egrep '^a{%d}X' %s" % (pos, nm) if pos else "egrep '^X' " + nm,
              H(line + '\n'))
    b.row('ln.dollar-on-255', "egrep 'X$' M255.254", H(A(254) + 'X\n'))
    b.row('ln.dollar-not-at-253', "egrep 'X$' M255.253", b'', b'', 1)
    b.row('ln.whole-255-anchored', "egrep '^a{255}$' L255", H(A(255) + '\n'))
    b.row('ln.whole-254-not-on-255', "egrep '^a{254}$' L255", b'', b'', 1)
    b.row('ln.x-on-255', "egrep -x 'a+' L255", H(A(255) + '\n'))
    b.row('ln.x-count-255', "egrep -x 'a{255}' L255", H(A(255) + '\n'))
    b.row('ln.x-count-254-not-on-255', "egrep -x 'a{254}' L255", b'', b'', 1)
    b.row('ln.x-on-255-with-X-last', "egrep -x 'a*X' L255X", H(A(254) + 'X\n'))
    b.row('ln.no-truncation-tail-visible', "egrep 'aaaX$' L255X", H(A(254) + 'X\n'))
    # -- an unterminated final line is a line; an empty remainder at EOF is not
    cnt = lambda f: "egrep -c '.*' " + f
    for nm, data, n in (('U1', 'a\nb', 2), ('U2', 'a\n', 1), ('U3', '', 0), ('U4', '\n', 1), ('U5', '\n\n', 2),
                        ('U6', 'a\n\n', 2), ('U7', 'a', 1)):
        b.file(nm, H(data))
        b.row('ln.count-%s-%d-lines' % (nm, n), cnt(nm), H('%d\n' % n), b'', 0 if n else 1)
    b.row('ln.unterminated-printed-with-terminator', 'egrep b U1', H('b\n'))
    b.row('ln.unterminated-selected-n', 'egrep -n b U1', H('2:b\n'))
    b.row('ln.empty-file-selects-nothing', 'egrep a U3', b'', b'', 1)
    # -- NUL is an ordinary byte
    nul = b'\xe1\xe2\x00\xe3\xe4\x8d'            # ab<NUL>cd
    b.file('NUL1', nul)
    b.row('ln.nul-line-selected-intact', 'egrep cd NUL1', nul)
    b.row('ln.nul-dot-matches', 'egrep ab.cd NUL1', nul)
    b.row('ln.nul-anchored-dot', "egrep '^ab.cd$' NUL1", nul)
    b.row('ln.nul-x', 'egrep -x ab.cd NUL1', nul)
    b.row('ln.nul-between-not-skipped', 'egrep abcd NUL1', b'', b'', 1)
    b.row('ln.nul-not-end-of-line', "egrep 'ab$' NUL1", b'', b'', 1)
    b.row('ln.nul-class-negated', "egrep 'b[^a]c' NUL1", nul)
    b.file('NUL2', b'\x00\xe1\x8d\xe2\x00\x8d')
    b.row('ln.nul-first-and-last', "egrep -n '^.a$|b.$' NUL2", H('1:') + b'\x00\xe1\x8d' + H('2:') + b'\xe2\x00\x8d')
    b.file('NUL3', b'\xe1\xe2\x80\xe3\xe4\x8d')   # $80 masks to NUL: also ordinary
    b.row('ln.80-byte-ordinary', 'egrep ab.cd NUL3', b'\xe1\xe2\x80\xe3\xe4\x8d')
    # -- terminators: $0D only, $8D only and MIXED give the same answers
    words = ['one', 'two', 'three', 'four']
    t_8d = b''.join(H(w) + b'\x8d' for w in words)
    t_0d = b''.join(Lw(w) + b'\x0d' for w in words)
    t_mx = H('one') + b'\x8d' + Lw('two') + b'\x0d' + H('three') + b'\x0d' + Lw('four') + b'\x8d'
    for nm, data, ws in (('T8D', t_8d, [H(w) for w in words]), ('T0D', t_0d, [Lw(w) for w in words]),
                         ('TMX', t_mx, [H('one'), Lw('two'), H('three'), Lw('four')])):
        b.file(nm, data)
        b.row('ln.term-%s-count' % nm, "egrep -c '.*' " + nm, H('4\n'))
        b.row('ln.term-%s-select-n' % nm, 'egrep -n t ' + nm, H('2:') + ws[1] + b'\x8d' + H('3:') + ws[2] + b'\x8d')
        b.row('ln.term-%s-x' % nm, 'egrep -nx four ' + nm, H('4:') + ws[3] + b'\x8d')
        b.row('ln.term-%s-anchors' % nm, "egrep -c '^(one|four)$' " + nm, H('2\n'))
    b.file('TEMP', b'\x0d\x8d\x0d\x8d\x0d')       # five empty lines, every terminator order
    b.row('ln.term-empty-lines-counted', "egrep -c '^$' TEMP", H('5\n'))
    b.file('TLAST', H('x') + b'\x0d')             # a terminator at the very end leaves no phantom line
    b.row('ln.term-no-phantom-line', "egrep -c '.*' TLAST", H('1\n'))
    # -- content polarity: a low-ASCII file against a typed (high-bit) pattern, and the reverse through -f
    b.file('POLLO', Lw('hello world\nsecond\n'))
    b.file('POLHI', H('hello world\nsecond\n'))
    b.file('PLOP', Lw('world\n'))
    b.file('PHIP', H('world\n'))
    b.row('ln.polarity-low-file-typed-pattern', 'egrep world POLLO', Lw('hello world') + b'\x8d')
    b.row('ln.polarity-high-file-typed-pattern', 'egrep world POLHI', H('hello world\n'))
    b.row('ln.polarity-low-file-low-pattern-file', 'egrep -f PLOP POLLO', Lw('hello world') + b'\x8d')
    b.row('ln.polarity-high-file-low-pattern-file', 'egrep -f PLOP POLHI', H('hello world\n'))
    b.row('ln.polarity-low-file-high-pattern-file', 'egrep -f PHIP POLLO', Lw('hello world') + b'\x8d')
    b.row('ln.polarity-low-file-anchors', "egrep -c '^second$' POLLO", H('1\n'))
    b.row('ln.polarity-low-file-x-and-i', 'egrep -ix SECOND POLLO', Lw('second') + b'\x8d')
    # -- byte $E9 == $69 (and $C9 == $49), also under -i
    b.file('E9', b'\xe9\x8d\x69\x0d\xc9\x8d\x49\x0d\xf8\xe9\xf8\x8d')   # i(hi) i(lo) I(hi) I(lo) x i x
    ln = [b'\xe9', b'\x69', b'\xc9', b'\x49', b'\xf8\xe9\xf8']
    def sel(idx):
        return b''.join(H('%d:' % (i + 1)) + ln[i] + b'\x8d' for i in idx)
    b.row('ln.e9-equals-69', 'egrep -n i E9', sel([0, 1, 4]))
    b.row('ln.e9-equals-69-class', "egrep -n '[i]' E9", sel([0, 1, 4]))
    b.row('ln.e9-equals-69-x', 'egrep -nx i E9', sel([0, 1]))
    b.row('ln.e9-caseless-all-four', 'egrep -ni i E9', sel([0, 1, 2, 3, 4]))
    b.row('ln.c9-equals-49-caseless', 'egrep -ni I E9', sel([0, 1, 2, 3, 4]))
    b.row('ln.c9-equals-49', 'egrep -n I E9', sel([2, 3]))
    b.row('ln.e9-caseless-x', 'egrep -nxi I E9', sel([0, 1, 2, 3]))
    b.row('ln.e9-not-other-letter', 'egrep -c h E9', H('0\n'), b'', 1)
    b.row('ln.e9-range-caseless', "egrep -nxi '[h-j]' E9", sel([0, 1, 2, 3]))
    b.row('ln.e9-negated-class', "egrep -nx '[^i]' E9", sel([2, 3]))


def sec_by(b):
    """bytes >= $80 never index outside a class table: every byte value as its own line"""
    hi_vals = [v for v in range(0x80, 0x100) if v != 0x8D]
    lo_vals = [v for v in range(0x00, 0x80) if v != 0x0D]
    b.file('ALLHI', b''.join(bytes([v, 0x8D]) for v in hi_vals))
    b.file('ALLLO', b''.join(bytes([v, 0x0D]) for v in lo_vals))
    pats = [('upper', '[[:upper:]]'), ('digit', '[[:digit:]]'), ('notaz', '[^a-z]'), ('word', '\\w'), ('nonword', '\\W'),
            ('dot', '.'), ('space', '[[:space:]]'), ('cntrl', '[[:cntrl:]]'), ('notprint', '[^[:print:]]'),
            ('punct', '[[:punct:]]'), ('alpha', '[[:alpha:]]'), ('xdigit', '[[:xdigit:]]'), ('az', '[a-z]'),
            ('neg-set', '[^abc ]')]
    for nm, vals in (('ALLHI', hi_vals), ('ALLLO', lo_vals)):
        data = b.files[nm]
        lines = split_lines(data)
        for tag, pat in pats:
            for flags in ('', 'i'):
                prog = R.compile_set([pat], 'i' in flags, False)
                chosen = [i for i, l in enumerate(lines) if R.run_line(prog, [x & 0x7F for x in l])]
                want = b''.join(H('%d:' % (i + 1)) + lines[i] + b'\x8d' for i in chosen)
                cmd = "egrep -n%s '%s' %s" % (flags, pat, nm)
                b.row('by.%s-%s%s' % (nm.lower(), tag, '-i' if flags else ''), cmd, want, b'', 0 if chosen else 1)
        # -x on the dot: every single-byte line is selected, so the count is the file's line count
        b.row('by.%s-x-dot-all' % nm.lower(), 'egrep -cx . ' + nm, H('%d\n' % len(vals)))
        b.row('by.%s-x-dot-dot-none' % nm.lower(), "egrep -c '..' " + nm, H('0\n'), b'', 1)
    # the high half and the low half of one letter class are the SAME 7-bit classes: a byte and byte+$80 agree
    b.file('PAIRS', b''.join(bytes([v, 0x8D]) + convert.text_from_host(bytes([v]), high_bit=True) + b'\x8d'
                                  for v in (0x41, 0x5A, 0x61, 0x7A, 0x30, 0x39, 0x5F, 0x20)))
    for tag, pat in (('alpha', '[[:alpha:]]'), ('word', '\\w'), ('digit', '[0-9]')):
        prog = R.compile_set([pat], False, False)
        lines = split_lines(b.files['PAIRS'])
        want = b''.join(lines[i] + b'\x8d' for i in range(len(lines)) if R.run_line(prog, [x & 0x7F for x in lines[i]]))
        b.row('by.pairs-%s' % tag, "egrep '%s' PAIRS" % pat, want)


def mixed_line(n, start=0):
    """n bytes alternating polarity, no terminator byte, a few distinct letters so it can be selected"""
    out = bytearray()
    for i in range(n):
        c = 0x41 + ((start + i) % 26)
        if (start + i) % 3:
            c |= 0x80
        out.append(c)
    return bytes(out)


def filler_to(offset):
    """lines of 100 bytes (+ terminator), then a short one, totalling exactly `offset` bytes, alternating polarity,
    no letter Q (so the filler can never be selected by `Q`)"""
    k = (offset - 1) // 101 if offset else 0
    out = bytearray()
    for j in range(k):
        out += bytes(0x61 + ((i + j) % 20) | (0x80 if (i + j) % 2 else 0) for i in range(100)) + b'\x8d'
    last = offset - len(out) - 1
    if offset:
        out += bytes(0x61 | (0x80 if i % 2 else 0) for i in range(last)) + b'\x8d'
    assert len(out) == offset, (offset, len(out))
    return bytes(out)


def sec_rf(b):
    """ORIGINAL BYTES (R1): the selected line crosses a read-chunk (CBUF) boundary at 255 / 510 / 765"""
    case = 0
    for boundary in (255, 510, 765):
        for ln in (200, 255):
            leads = [boundary - 190, boundary - ln + 5, boundary - 3, boundary - 1, boundary, boundary + 1,
                     boundary - ln, boundary - ln - 1]
            for lead in leads:
                if lead < 1:
                    continue
                tgt = bytearray(mixed_line(ln, case))
                tgt[ln // 2] = 0x51 if case % 2 else 0xD1             # 'Q' in either polarity
                tgt = bytes(tgt)
                name = 'RF%d' % case
                b.file(name, filler_to(lead) + tgt + b'\x8d' + H('tail\n'))
                b.row('rf.%d-at-%d-len-%d' % (case, lead, ln), 'egrep Q ' + name, tgt + b'\x8d')
                case += 1
    # low-ASCII original bytes through a refill, and a terminator that is the first byte of the next chunk
    for k, (lead, ln) in enumerate(((254, 200), (240, 255), (100, 255))):
        tgt = Lw('x' * (ln // 2) + 'Q' + 'y' * (ln - ln // 2 - 1))
        name = 'RL%d' % k
        b.file(name, filler_to(lead) + tgt + b'\x0d' + Lw('end\n'))
        b.row('rf.low-%d-lead-%d-len-%d' % (k, lead, ln), 'egrep Q ' + name, tgt + b'\x8d')
    # TWO selected lines, the second crossing the refill, both mixed polarity: output is their concatenation
    first = bytes(mixed_line(150, 3)) + b'Q'
    second = bytes(mixed_line(200, 7)) + b'Q'
    b.file('RFTWO', first + b'\x8d' + second + b'\x8d')
    b.row('rf.two-selected-across-refill', 'egrep Q RFTWO', first + b'\x8d' + second + b'\x8d')
    b.row('rf.two-selected-across-refill-n', 'egrep -n Q RFTWO', H('1:') + first + b'\x8d' + H('2:') + second + b'\x8d')


def sec_pf(b):
    """-f pattern files (R10)"""
    data = H('ab\ncd\nef\nxabx\nzz\n')
    b.file('PD', data)
    lines = [H('ab'), H('cd'), H('ef'), H('xabx'), H('zz')]
    def out(idx):
        return b''.join(lines[i] + b'\x8d' for i in idx)
    b.file('PF8D', H('ab\ncd\n'))
    b.file('PF0D', Lw('ab\ncd\n'))
    b.file('PFMX', H('ab') + b'\x8d' + Lw('cd') + b'\x0d')
    b.file('PFMX2', Lw('ab') + b'\x0d' + H('cd') + b'\x8d')
    b.file('PFUNT', H('ab\ncd'))
    b.file('PFUNT1', H('cd'))
    b.file('PFBLNK', H('ab\n\ncd\n'))
    b.file('PFLEAD', H('\nab\n'))
    b.file('PFTRAIL', H('ab\n\n'))
    b.file('PFONE', b'\x8d')
    b.file('PFONE0', b'\x0d')
    b.file('PFEMPTY', b'')
    b.file('PF256', H('a' * 256 + '\n'))
    b.file('PF256U', H('a' * 256))
    b.file('PF2OK', H('ab\n' + 'a' * 256 + '\n'))
    sel3 = out([0, 1, 3])
    b.row('pf.8D-terminators', 'egrep -f PF8D PD', sel3)
    b.row('pf.0D-terminators', 'egrep -f PF0D PD', sel3)
    b.row('pf.mixed-terminators', 'egrep -f PFMX PD', sel3)
    b.row('pf.mixed-terminators-reversed', 'egrep -f PFMX2 PD', sel3)
    b.row('pf.final-unterminated-line', 'egrep -f PFUNT PD', sel3)
    b.row('pf.single-unterminated-line', 'egrep -f PFUNT1 PD', out([1]))
    b.row('pf.empty-line-matches-every-line', 'egrep -f PFBLNK PD', out([0, 1, 2, 3, 4]))
    b.row('pf.leading-empty-line', 'egrep -f PFLEAD PD', out([0, 1, 2, 3, 4]))
    b.row('pf.trailing-empty-line', 'egrep -f PFTRAIL PD', out([0, 1, 2, 3, 4]))
    b.row('pf.one-terminator-8D-is-one-empty-pattern', 'egrep -f PFONE PD', out([0, 1, 2, 3, 4]))
    b.row('pf.one-terminator-0D-is-one-empty-pattern', 'egrep -f PFONE0 PD', out([0, 1, 2, 3, 4]))
    b.row('pf.empty-pattern-count', 'egrep -c -f PFONE PD', H('5\n'))
    b.row('pf.empty-file-selects-nothing', 'egrep -f PFEMPTY PD', b'', b'', 1)
    b.row('pf.empty-file-count-zero', 'egrep -c -f PFEMPTY PD', H('0\n'), b'', 1)
    b.row('pf.empty-file-v-selects-every-line', 'egrep -v -f PFEMPTY PD', out([0, 1, 2, 3, 4]))
    b.row('pf.empty-file-vc', 'egrep -vc -f PFEMPTY PD', H('5\n'))
    b.row('pf.empty-file-x', 'egrep -x -f PFEMPTY PD', b'', b'', 1)
    b.row('pf.empty-file-with-e-uses-e', 'egrep -f PFEMPTY -e ab PD', out([0, 3]))
    b.row('pf.e-then-empty-file-uses-e', 'egrep -e cd -f PFEMPTY PD', out([1]))
    b.row('pf.two-files-union', 'egrep -f PF8D -f PFUNT1 PD', sel3)
    b.row('pf.f-and-e-union', 'egrep -f PF8D -e zz PD', out([0, 1, 3, 4]))
    b.row('pf.pattern-256-bytes-refused', 'egrep -f PF256 PD', b'', msg('pattern too long'), 2)
    b.row('pf.pattern-256-unterminated-refused', 'egrep -f PF256U PD', b'', msg('pattern too long'), 2)
    b.row('pf.pattern-256-second-line-refused', 'egrep -f PF2OK PD', b'', msg('pattern too long'), 2)
    b.row('pf.missing-file', 'egrep -f NOSUCH PD', b'', msg('cannot open pattern file'), 2)
    b.row('pf.missing-file-no-input-read', 'egrep -f NOSUCH L256', b'', msg('cannot open pattern file'), 2)
    b.file('PF255', H('a' * 255 + '\n'))
    b.file('PD220', H('a' * 220 + '\nb\n'))
    b.row('pf.argv-pattern-220-bytes', 'egrep -c %s PD220' % ('a' * 220), H('1\n'))
    b.row('pf.argv-pattern-221-no-match', 'egrep -c %s PD220' % ('a' * 221), H('0\n'), b'', 1)
    b.file('PD255', H('a' * 255 + '\nb\n'))
    b.row('pf.pattern-255-bytes-accepted', 'egrep -f PF255 PD255', H('a' * 255 + '\n'))
    b.row('pf.pattern-255-unterminated-accepted', 'egrep -c -f PF255U PD255', H('1\n'))
    b.file('PF255U', H('a' * 255))
    # a pattern file with a pattern straddling the read chunk
    b.file('PFBIG', H('b' * 100 + '\n' + 'c' * 100 + '\n' + 'd' * 100 + '\nab\n'))
    b.row('pf.pattern-straddles-refill', 'egrep -f PFBIG PD', out([0, 3]))
    # no input is read when the pattern file is refused (the data file would abort)
    b.row('pf.refusal-before-input', 'egrep -f PF256 L256', b'', msg('pattern too long'), 2)
    b.row('pf.stdin-with-f', 'egrep -f PF8D < PD', sel3)
    b.row('pf.f-high-and-low-same-answer', 'egrep -c -f PF0D PD', H('3\n'))
    b.row('pf.f-caseless', 'egrep -ic -f PF8D PD', H('3\n'))
    b.row('pf.f-with-x', 'egrep -x -f PF8D PD', out([0, 1]))
    b.row('pf.f-multi-file-prefix', 'egrep -f PF8D PD PD', b''.join(H('PD:') + lines[i] + b'\x8d' for i in (0, 1, 3)) * 2)


def sec_ex(b):
    """the exit-precedence table, every row (docs/EGREP-B1-DESIGN.md section 8)"""
    ab = lambda f, n: msg('%s: line %d: longer than 255 bytes' % (f, n))
    long_ = 'a' * 256
    b.file('X1', H('a\n'))
    b.file('X2', H('a\nb\n'))
    b.file('XNO', H('b\n'))
    b.file('XLONGFIRST', H(long_ + '\na\n'))
    b.file('XSELLONG', H('a\n' + long_ + '\n'))
    b.file('XSEL2LONG', H('a\na\n' + long_ + '\n'))
    b.file('XLONGSEL', H(long_ + '\n'))
    b.file('XNOLONG', H('b\n' + long_ + '\n'))
    # usage / pattern refusal exit 2 before any input is read
    b.row('ex.usage-no-args', 'egrep', b'', USAGE, 2)
    b.row('ex.usage-no-pattern-only-options', 'egrep -c', b'', USAGE, 2)
    b.row('ex.pattern-refusal-before-input', "egrep 'a(' XLONGFIRST", b'', msg('unmatched ('), 2)
    b.row('ex.pattern-refusal-before-input-two-files', "egrep 'a(' X1 NOSUCH", b'', msg('unmatched ('), 2)
    b.row('ex.pattern-refusal-with-q', "egrep -q 'a(' X1", b'', msg('unmatched ('), 2)
    b.row('ex.pattern-too-long-file-before-input', 'egrep -f PAT256 XLONGFIRST', b'', msg('pattern too long'), 2)
    # over-long line met before any selection: abort, exit 2
    b.row('ex.longline-before-selection', 'egrep a XLONGFIRST', b'', ab('XLONGFIRST', 1), 2)
    b.row('ex.longline-before-selection-c', 'egrep -c a XLONGFIRST', b'', ab('XLONGFIRST', 1), 2)
    # over-long line met after a selection (no -q): printed, then abort, exit 2 (an error outranks a match)
    b.row('ex.longline-after-selection', 'egrep a XSELLONG', H('a\n'), ab('XSELLONG', 2), 2)
    b.row('ex.longline-after-selection-n', 'egrep -n a XSEL2LONG', H('1:a\n2:a\n'), ab('XSEL2LONG', 3), 2)
    b.row('ex.longline-after-selection-v', 'egrep -v b XSELLONG', H('a\n'), ab('XSELLONG', 2), 2)
    # -q, selection first: exit 0 AT ONCE, the later over-long line is never read
    b.row('ex.q-selection-first-skips-longline', 'egrep -q a XSELLONG', b'', b'', 0)
    b.row('ex.q-selection-first-skips-longline-2files', 'egrep -q a X1 XLONGFIRST', b'', b'', 0)
    b.row('ex.q-selection-first-with-v', 'egrep -qv b XSELLONG', b'', b'', 0)
    # -q, over-long line first: exit 2
    b.row('ex.q-longline-first', 'egrep -q a XLONGFIRST', b'', ab('XLONGFIRST', 1), 2)
    b.row('ex.q-longline-before-selection-in-file', 'egrep -q a XNOLONG', b'', ab('XNOLONG', 2), 2)
    # open error on file 1, selection in file 2 (no -q): continue, final exit 2
    cant = msg('cannot open NOSUCH')
    b.row('ex.openerr-then-selection', 'egrep a NOSUCH X1', H('X1:a\n'), cant, 2)
    b.row('ex.openerr-then-selection-c', 'egrep -c a NOSUCH X1', H('X1:1\n'), cant, 2)
    b.row('ex.openerr-then-no-selection', 'egrep a NOSUCH XNO', b'', cant, 2)
    b.row('ex.openerr-last', 'egrep a X1 NOSUCH', H('X1:a\n'), cant, 2)
    b.row('ex.openerr-only-file', 'egrep a NOSUCH', b'', cant, 2)
    b.row('ex.openerr-middle-file', 'egrep a X1 NOSUCH X2', H('X1:a\nX2:a\n'), cant, 2)
    # open error on file 1, then a -q selection: exit 0 (POSIX)
    b.row('ex.openerr-then-q-selection', 'egrep -q a NOSUCH X1', b'', cant, 0)
    b.row('ex.openerr-then-q-no-selection', 'egrep -q a NOSUCH XNO', b'', cant, 2)
    b.row('ex.q-selection-then-openerr-never-opened', 'egrep -q a X1 NOSUCH', b'', b'', 0)
    # -l: the name once, the file abandoned (an over-long line later in it is never read)
    b.row('ex.l-name-once', 'egrep -l a X2', H('X2\n'))
    b.row('ex.l-abandons-file-skipping-longline', 'egrep -l a XSELLONG', H('XSELLONG\n'))
    b.file('X3', H('a\na\na\n'))
    b.row('ex.l-name-once-three-selected', 'egrep -l a X3', H('X3\n'))
    b.row('ex.l-two-files', 'egrep -l a X1 X2 XNO', H('X1\nX2\n'))
    b.row('ex.l-longline-before-selection', 'egrep -l a XLONGFIRST', b'', ab('XLONGFIRST', 1), 2)
    b.row('ex.l-no-selection', 'egrep -l z X1', b'', b'', 1)
    b.row('ex.l-overrides-c', 'egrep -lc a X2', H('X2\n'))
    b.row('ex.l-overrides-n', 'egrep -ln a X2', H('X2\n'))
    b.row('ex.l-stdin-name', 'egrep -l a < X1', H('(standard input)\n'))
    b.row('ex.l-with-openerr', 'egrep -l a NOSUCH X1', H('X1\n'), cant, 2)
    # -c with an abort: counts of earlier files stay printed, the current file's is not
    b.row('ex.c-abort-keeps-earlier-counts', 'egrep -c a X2 XSELLONG', H('X2:1\n'), ab('XSELLONG', 2), 2)
    b.row('ex.c-abort-in-first-file', 'egrep -c a XSELLONG X2', b'', ab('XSELLONG', 2), 2)
    b.row('ex.c-abort-two-earlier', 'egrep -c a X1 X2 XSELLONG', H('X1:1\nX2:1\n'), ab('XSELLONG', 2), 2)
    # -s silences open errors only, never the over-long abort
    b.row('ex.s-silences-openerr', 'egrep -s a NOSUCH X1', H('X1:a\n'), b'', 2)
    b.row('ex.s-silences-openerr-only', 'egrep -s a NOSUCH', b'', b'', 2)
    b.row('ex.s-does-not-silence-abort', 'egrep -s a XLONGFIRST', b'', ab('XLONGFIRST', 1), 2)
    b.row('ex.s-does-not-silence-abort-after-selection', 'egrep -s a XSELLONG', H('a\n'), ab('XSELLONG', 2), 2)
    b.row('ex.s-with-q-openerr-selection', 'egrep -sq a NOSUCH X1', b'', b'', 0)
    # no selection, no error: 1; selection, no error: 0
    b.row('ex.no-selection-1', 'egrep z X1', b'', b'', 1)
    b.row('ex.no-selection-1-two-files', 'egrep z X1 X2', b'', b'', 1)
    b.row('ex.selection-0', 'egrep a X1', H('a\n'))
    b.row('ex.v-selection-0', 'egrep -v z X1', H('a\n'))
    b.row('ex.v-no-selection-1', 'egrep -v a X1', b'', b'', 1)
    b.row('ex.q-no-selection-1', 'egrep -q z X1', b'', b'', 1)
    b.row('ex.q-selection-0', 'egrep -q a X1', b'', b'', 0)
    b.row('ex.c-no-selection-prints-0-exit-1', 'egrep -c z X1', H('0\n'), b'', 1)
    b.row('ex.c-selection-0', 'egrep -c a X1', H('1\n'))
    b.row('ex.error-outranks-match-last', 'egrep a X1 X2 NOSUCH', H('X1:a\nX2:a\n'), cant, 2)
    b.row('ex.stdin-longline', 'egrep a < XLONGFIRST', b'', ab('(standard input)', 1), 2)
    b.row('ex.stdin-q-selection-first', 'egrep -q a < XSELLONG', b'', b'', 0)
    b.row('ex.pipe-stdin-selection', 'cat X2 | egrep -n b', H('2:b\n'))


def sec_op(b):
    """options"""
    D = H('apple\nBanana\ncab\nxyz\n-a\nab\n')
    b.file('OD', D)
    l = split_lines(D)
    o = lambda *ix: b''.join(l[i] + b'\x8d' for i in ix)
    b.row('op.plain', 'egrep ab OD', o(2, 5))
    b.row('op.c', 'egrep -c ab OD', H('2\n'))
    b.row('op.n', 'egrep -n ab OD', H('3:') + l[2] + b'\x8d' + H('6:') + l[5] + b'\x8d')
    b.row('op.l', 'egrep -l ab OD', H('OD\n'))
    b.row('op.q', 'egrep -q ab OD', b'', b'', 0)
    b.row('op.s-quiet-ok', 'egrep -s ab OD', o(2, 5))
    b.row('op.v', 'egrep -v ab OD', o(0, 1, 3, 4))
    b.row('op.x', 'egrep -x ab OD', o(5))
    b.row('op.i', 'egrep -i banana OD', o(1))
    b.row('op.cn-c-wins', 'egrep -cn ab OD', H('2\n'))
    b.row('op.nc-c-wins', 'egrep -nc ab OD', H('2\n'))
    b.row('op.cv', 'egrep -cv ab OD', H('4\n'))
    b.row('op.vn', 'egrep -vn ab OD', b''.join(H('%d:' % (i + 1)) + l[i] + b'\x8d' for i in (0, 1, 3, 4)))
    b.row('op.ix', 'egrep -ix BANANA OD', o(1))
    b.row('op.nix', 'egrep -nix AB OD', H('6:') + l[5] + b'\x8d')
    b.row('op.cluster-ivx', 'egrep -ivx AB OD', o(0, 1, 2, 3, 4))
    b.row('op.repeated-e', 'egrep -e apple -e xyz OD', o(0, 3))
    b.row('op.repeated-e-cluster', 'egrep -ie BANANA -e CAB OD', o(1, 2))
    b.row('op.e-attached', 'egrep -eapple OD', o(0))
    b.row('op.e-dash-pattern', 'egrep -e -a OD', o(4))
    b.row('op.double-dash', 'egrep -- -a OD', o(4))
    b.row('op.double-dash-after-options', 'egrep -n -- -a OD', H('5:') + l[4] + b'\x8d')
    b.row('op.E-ignored', 'egrep -E ab OD', o(2, 5))
    b.row('op.E-ignored-cluster-front', 'egrep -Ec ab OD', H('2\n'))
    b.row('op.E-ignored-cluster-back', 'egrep -cE ab OD', H('2\n'))
    b.row('op.E-ignored-with-i', 'egrep -iE BANANA OD', o(1))
    b.row('op.E-twice', 'egrep -E -E ab OD', o(2, 5))
    b.row('op.F-conflict', 'egrep -F ab OD', b'', CONFL, 2)
    b.row('op.P-conflict', 'egrep -P ab OD', b'', CONFL, 2)
    b.row('op.F-conflict-in-cluster', 'egrep -cF ab OD', b'', CONFL, 2)
    b.row('op.EF-conflict', 'egrep -E -F ab OD', b'', CONFL, 2)
    b.row('op.FE-conflict', 'egrep -F -E ab OD', b'', CONFL, 2)
    b.row('op.P-conflict-no-input-read', 'egrep -P a XLONG0', b'', CONFL, 2)
    b.file('XLONG0', H('a' * 256 + '\n'))
    b.row('op.w-is-usage', 'egrep -w ab OD', b'', USAGE, 2)
    b.row('op.unknown-option-usage', 'egrep -z ab OD', b'', USAGE, 2)
    b.row('op.e-needs-argument-usage', 'egrep -e', b'', USAGE, 2)
    b.row('op.multi-file-prefix', 'egrep ab OD OD', b''.join(H('OD:') + l[i] + b'\x8d' for i in (2, 5, 2, 5)))
    b.row('op.multi-file-prefix-n', 'egrep -n ab OD OD',
          b''.join(H('OD:%d:' % (i + 1)) + l[i] + b'\x8d' for i in (2, 5, 2, 5)))
    b.row('op.multi-file-count', 'egrep -c ab OD OD', H('OD:2\nOD:2\n'))
    b.row('op.multi-file-l', 'egrep -l ab OD OD', H('OD\nOD\n'))
    b.row('op.single-file-no-prefix', 'egrep ab OD', o(2, 5))
    b.row('op.stdin-count', 'egrep -c ab < OD', H('2\n'))
    b.row('op.stdin-lines', 'egrep -n ab < OD', H('3:') + l[2] + b'\x8d' + H('6:') + l[5] + b'\x8d')
    b.row('op.stdin-pipe', 'cat OD | egrep -c ab', H('2\n'))
    b.row('op.pattern-then-two-files', 'egrep apple OD AB', H('OD:') + l[0] + b'\x8d', msg('cannot open AB'), 2)
    b.row('op.q-and-c', 'egrep -qc ab OD', b'', b'', 0)
    b.row('op.alternation-in-e', "egrep -e 'apple|xyz' OD", o(0, 3))
    b.row('op.interval', "egrep -x 'a{1}b' OD", o(5))
    b.row('op.group', "egrep -x '(c|a)b?' OD", o(5))
    b.row('op.empty-pattern-via-e', "egrep -c -e '' OD", H('6\n'))



def model(flags, pats, targets):
    """section 8 for NON-abort inputs. flags: set of letters; targets: [(name, bytes|None|'stdin:bytes')]
    -> (stdout, stderr, rc)"""
    prog = R.compile_set(pats, 'i' in flags, 'x' in flags)
    out, err = bytearray(), bytearray()
    matched = errflag = False
    pfx = len(targets) >= 2
    for name, data in targets:
        stdin = isinstance(data, tuple)
        if stdin:
            data = data[1]
        if data is None:
            if 's' not in flags:
                err += msg('cannot open ' + name)
            errflag = True
            continue
        disp = '(standard input)' if stdin else name
        count = 0
        for n, line in enumerate(split_lines(data), 1):
            sel = R.run_line(prog, [x & 0x7F for x in line])
            if 'v' in flags:
                sel = not sel
            if not sel:
                continue
            matched = True
            if 'q' in flags:
                return bytes(out), bytes(err), 0
            if 'l' in flags:
                out += H(disp + '\n')
                break
            count += 1
            if 'c' in flags:
                continue
            if pfx:
                out += H(disp + ':')
            if 'n' in flags:
                out += H('%d:' % n)
            out += line + b'\x8d'
        if 'c' in flags and 'q' not in flags and 'l' not in flags:
            out += (H(disp + ':') if pfx else b'') + H('%d\n' % count)
    return bytes(out), bytes(err), 2 if errflag else (0 if matched else 1)


def sec_mx(b):
    """every subset of -c -n -l -v -i -x (plus -q alone and -s), over fixed files and pattern sets, expected by `model`"""
    f1 = H('apple\nBanana\ncab\n\nxyz\nA\nab\nb\nAB c\n')
    f2 = H('zzz\nabc\nAbc\na\nxxabxx\n')
    b.file('MXA', f1)
    b.file('MXB', f2)
    flagsets = []
    letters = 'cnlvix'
    for m in range(1 << len(letters)):
        flagsets.append(''.join(ch for k, ch in enumerate(letters) if m >> k & 1))
    patsets = [(['ab'], '-e ab'), (['a', 'b$'], "-e a -e 'b$'"), (['^(a|A)'], "-e '^(a|A)'")]
    layouts = [('1', [('MXA', f1)], 'MXA'), ('2', [('MXA', f1), ('MXB', f2)], 'MXA MXB'),
               ('E', [('NOSUCH', None), ('MXB', f2)], 'NOSUCH MXB'), ('S', [('MXA', ('stdin', f1))], '< MXA')]
    n = 0
    for fl in flagsets:
        for pi, (pats, pargs) in enumerate(patsets):
            if pi and (len(fl) % 2):                 # thin the matrix: the pattern sets alternate across flag sets
                continue
            for lt, targets, fargs in layouts:
                if lt in 'ES' and (len(fl) > 2 or pi):
                    continue
                if lt == '2' and pi == 2:
                    continue
                o_, e_, rc = model(set(fl), pats, targets)
                opt = ('-' + fl + ' ') if fl else ''
                b.row('mx.%s.%s.p%d.%s' % (lt, fl or 'plain', pi, str(n)), 'egrep %s%s %s' % (opt, pargs, fargs), o_, e_, rc)
                n += 1
    for lt, targets, fargs in layouts:
        for fl in ('q', 'qv', 'qx', 'qi', 'sq', 'sc', 's'):
            o_, e_, rc = model(set(fl), ['ab'], targets)
            b.row('mx.%s.%s.q%d' % (lt, fl, n), 'egrep -%s -e ab %s' % (fl, fargs), o_, e_, rc)
            n += 1


# ------------------------------------------------------------------ R1 read back from the image, byte for byte
#: (row name, file name, offset of the target line, length) -- one emulator session each: a2til write-through makes
#: only the LAST file written in a session reliably readable, and here that file is egrep's own output
DIRECT = [('rf.direct-refill-255', 'RFD1', 200, 255), ('rf.direct-refill-510', 'RFD2', 450, 255),
          ('rf.direct-terminator-at-chunk-start', 'RFD3', 55, 200)]


def direct_rows(b, only):
    from egrep_rig import Rig, hb
    for name, fname, lead, ln in DIRECT:
        if only and name not in only:
            continue
        tgt = bytearray(mixed_line(ln, lead))
        tgt[ln // 2] = 0xD1
        tgt = bytes(tgt)
        rig = Rig(bins={'egrep': hb('egrep')}, files={fname: filler_to(lead) + tgt + b'\x8d' + H('tail\n')}, grep=False)
        rig.run('egrep Q %s > OUT' % fname, chunk=500_000, max_steps=20000)
        rig.run('ls', chunk=500_000, max_steps=20000)           # the flush nudge
        got = rig.read_back(['OUT'])['OUT']
        want = tgt + b'\x8d'
        if got == want:
            print('PASS %s' % name)
        else:
            row_fail(name, 'file OUT %r' % (short(got) if got is not None else None), 'bytes %r' % short(want))


# ------------------------------------------------------------------ main
def main():
    only = [a for a in sys.argv[1:] if not a.startswith('-')]
    b = Batch()
    # a 256-byte pattern for the exit-table row that must be refused before any input is read
    b.file('PAT256', H('a' * 256 + '\n'))
    for sec in (sec_ln, sec_by, sec_rf, sec_pf, sec_ex, sec_op, sec_mx):
        sec(b)
    if only:                                    # exact row names: the teeth runner judges a handful of rows
        keep = set(only)
        unknown = keep - {r[0] for r in b.rows} - {n for n, *_ in DIRECT}
        if unknown:
            print('[%s] FAIL: unknown row names: %s' % (TAG, sorted(unknown)), file=sys.stderr)
            return 2
        b.rows = [r for r in b.rows if r[0] in keep]
    if '--dry' in sys.argv:
        print('[%s] %d rows, %d files (dry)' % (TAG, len(b.rows), len(b.files)))
        return 0
    b.check()
    direct_rows(b, only)
    total = len(b.rows) + len([d for d in DIRECT if not only or d[0] in only])
    if FAILS:
        print('[%s] FAIL: %d of %d rows: %s' % (TAG, len(FAILS), total, ' '.join(FAILS[:12])), file=sys.stderr)
        return 1
    print('[%s] PASS: %d rows' % (TAG, total))
    return 0


if __name__ == '__main__':
    sys.exit(main())
