#!/usr/bin/env python3
"""egrep_vec.py -- the byte-level test protocols between the host and the native egrep's two test harnesses
(src/test/egcomp.s, src/test/egvec.s), and the EXPECTED output of each, generated from scripts/egrep_ref.py (the spec).

egcomp CASEFILE   compile cases.  Case file (binary, bytes as in maux text: pattern bytes high-bit as typed):
    repeated:  byte flags (bit0 -i, bit1 -x), byte npatterns, then per pattern: byte length, bytes ;  terminated by byte $FF
  output, per case, lines terminated by $8D (maux text, shown here with \\n):
    OK <plen> <nmemo> <rec> <L> <nruns> <ncls>\\nP <hex program>\\nC <32 hex>  (one C line per class, byte 0 first)\\n.\\n
    REFUSE <message>\\n.\\n
  The harness sets the arena size to ARENA_MODEL (24576) so the stack-bound verdicts equal the model's.

egvec CASEFILE    engine cases.  Case file: repeated records, first byte = kind:
    1 PROGRAM: byte mode (bit0 force memo), word K (0 = default 2000), word cap (plain-mode stack records, 0 = default),
               byte nclasses, 16*nclasses class bytes, word plen, program bytes, byte nmemo
    2 LINE:    word len (0..255), len bytes (7-bit text)
    0 END
  output: one line per LINE record:  <S|N|E1|E2> <steps> <high> <redo> <mode>\\n
    S selected / N not selected / E1 memo-mode stack overflow / E2 step assertion; steps = dispatches of the FINAL run
    (the memo run after a redo); high = stack high-water in records over both runs; redo 0 none, 1 K trip, 2 stack-full;
    mode P (plain finished) or M (memo finished).
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import egrep_ref as ref  # noqa: E402
sys.path.insert(0, os.path.expanduser(os.environ.get('A2TIL', '~/src/a2til')))
from a2til import convert  # noqa: E402

ARENA_MODEL = ref.ARENA


def hi(b):
    """maux text for the guest: bit 7 set, a newline becomes $8D. The
    conversion is a2til's (convert.text_from_host), the house answer
    check-encoding holds the scripts to, not a hand OR."""
    return convert.text_from_host(bytes(b), high_bit=True)


def compile_case_file(cases):
    """cases: list of (patterns[list of str], flags str 'i'/'x'/'ix')."""
    out = bytearray()
    for pats, flags in cases:
        out.append((1 if 'i' in flags else 0) | (2 if 'x' in flags else 0))
        out.append(len(pats))
        for p in pats:
            b = p.encode('latin-1')
            out.append(len(b))
            out += hi(b)
    out.append(0xFF)
    return bytes(out)


def compile_expect(cases):
    lines = []
    for pats, flags in cases:
        try:
            pr = ref.compile_set(pats, 'i' in flags, 'x' in flags, arena=ARENA_MODEL)
        except ref.Refuse as e:
            lines.append('REFUSE %s' % e)
            lines.append('.')
            continue
        lines.append('OK %d %d %d %d %d %d' % (len(pr.code), pr.nmemo, pr.rec, pr.L, pr.nruns, len(pr.classes)))
        lines.append('P ' + pr.code.hex())
        for cl in pr.classes:
            lines.append('C ' + sum(1 << c for c in cl).to_bytes(16, 'little').hex())
        lines.append('.')
    return '\n'.join(lines) + '\n'


def class_bytes(cl):
    return sum(1 << c for c in cl).to_bytes(16, 'little')


def engine_case_file(items):
    """items: list of ('prog', Program, mode, K, cap) | ('line', list-of-ints)"""
    out = bytearray()
    for it in items:
        if it[0] == 'prog':
            _, pr, mode, K, cap = it
            out.append(1)
            out.append(mode)
            out += struct.pack('<HH', K, cap)
            out.append(len(pr.classes))
            for cl in pr.classes:
                out += class_bytes(cl)
            out += struct.pack('<H', len(pr.code)) + pr.code
            out.append(pr.nmemo)
        else:
            out.append(2)
            out += struct.pack('<H', len(it[1])) + bytes(it[1])
    out.append(0)
    return bytes(out)


def engine_expect(items):
    lines = []
    pr = mode = K = cap = None
    for it in items:
        if it[0] == 'prog':
            _, pr, mode, K, cap = it
            continue
        st = ref.Stats()
        kw = {}
        if K:
            kw['K'] = K
        if cap:
            kw['cap'] = cap
        try:
            got = ref.run_line(pr, list(it[1]), force_memo=bool(mode & 1), stats=st, **kw)
            r = 'S' if got else 'N'
        except ref.Overflow:
            r = 'E1'
        except AssertionError:
            r = 'E2'
        redo = {None: 0, 'K': 1, 'stack': 2}[st.redo]
        lines.append('%s %d %d %d %s' % (r, st.steps, st.high, redo, 'M' if st.mode == 'memo' else 'P'))
    return '\n'.join(lines) + '\n'
