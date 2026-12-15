#!/usr/bin/env python3
"""teeth_egrep_zp.py -- the sabotage runner behind check_egrep_zp.py (docs/EGREP-B1-DESIGN.md section 4/11,
"prove the teeth of every gate"), on scripts/teeth_lib.py.  NOT a gate and in no sweep.

The gate assembles src/bin/egrep.s itself in a private tree, so no build runs here: each tooth edits one
source file, the gate re-assembles it and must name the planted operand; the runner restores the file from
the bytes it captured (never `git checkout`).  Exit status: teeth_lib.py (0 all behaved, 1 a tooth did not
bite, 2 the runner or its spec is broken).

  python3 scripts/teeth_egrep_zp.py            # every tooth
  python3 scripts/teeth_egrep_zp.py Z2         # by name prefix
  python3 scripts/teeth_egrep_zp.py --dry      # static lint, builds nothing

Teeth (RED = the named rows go red, the controls stay green):
  Z1  `lda $05` (an unlabelled low-ZP operand) in the body       -> zp-no-low, zp-operand-05, ranges
  Z2  `sta $FF` (the kernel's cell) in the engine                -> zp-no-ff, zp-operand-FF, ranges
  Z3  the compiler touches an engine cell ($20)                  -> zp-part-compiler only
  Z3b the same in egrepcomp2.s (the post-pass half)           -> zp-part-compiler only
  Z4  `lda ($7F)`: a pointer whose high byte is $80              -> zp-pointer-pairs only
  Z5  a liba routine uses an own-range cell ($60)                -> zp-part-liba only
  Z6  immediate / absolute / data bytes that LOOK like ZP        -> stays GREEN (no false positives)"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import teeth_lib as T  # noqa: E402
import egrep_g2  # noqa: E402

egrep_g2.register_reporter(T)
_base = T.REPORTERS['egrepg2'].parse


def _zp_parse(out, rc, tag, cmd):
    """The shared reading, plus: `zp-operand-05` / `zp-operand-FF` are PASS on any complete run that
    printed no FAIL row for that address (the gate prints a per-address FAIL row only for an offender)."""
    p = _base(out, rc, tag, cmd)
    rows = dict(p.rows)
    if 'zp-operands-allowed' in rows:
        for a in ('05', 'FF'):
            rows.setdefault('zp-operand-' + a, 'PASS')
    return p._replace(rows=rows)


T.REPORTERS['egrepg2zp'] = T.Reporter(_zp_parse, True)

GATE = 'python3 scripts/check_egrep_zp.py'
BODY, ENG, COMP = 'src/bin/egrepbody.s', 'src/bin/egrepeng.s', 'src/bin/egrepcomp.s'
COMP2 = 'src/bin/egrepcomp2.s'
STRING = 'src/liba/string.s'
ALWAYS = ['zp-assemble', 'zp-decode-complete', 'zp-seen', 'zp-table-complete']


def chk(red, controls):
    return T.Check(GATE, 'egrepg2zp', T.Rows(red=red, controls=controls + ALWAYS), tag='check-egrep-zp')


TEETH = [
    T.Tooth('Z1 lda $05 (unlabelled low zero page) in the body',
            edits=[T.Edit(BODY, 'START       stz   WANT_V\n', 'START       stz   WANT_V\n            lda   $05\n')],
            witness=T.SourceOnly(),
            checks=[chk(['zp-operands-allowed', 'zp-no-low', 'zp-operand-05', 'zp-part-body'],
                        ['zp-no-ff', 'zp-operand-FF', 'zp-pointer-pairs', 'zp-part-engine', 'zp-part-compiler',
                         'zp-part-liba'])]),
    T.Tooth('Z2 sta $FF (the kernel LC-bank cell) in the engine',
            edits=[T.Edit(ENG, 'EGE_RUN     tsx\n', 'EGE_RUN     tsx\n            sta   $FF\n')],
            witness=T.SourceOnly(),
            checks=[chk(['zp-operands-allowed', 'zp-no-ff', 'zp-operand-FF', 'zp-part-engine'],
                        ['zp-no-low', 'zp-operand-05', 'zp-pointer-pairs', 'zp-part-body', 'zp-part-compiler',
                         'zp-part-liba'])]),
    T.Tooth('Z3 the compiler touches an engine cell',
            edits=[T.Edit(COMP, 'EGC_COMPILE tsx\n', 'EGC_COMPILE tsx\n            lda   $20\n')],
            witness=T.SourceOnly(),
            checks=[chk(['zp-part-compiler'],
                        ['zp-operands-allowed', 'zp-no-low', 'zp-no-ff', 'zp-pointer-pairs', 'zp-part-engine',
                         'zp-part-body', 'zp-part-liba'])]),
    T.Tooth('Z3b the compiler post-pass half touches an engine cell',
            edits=[T.Edit(COMP2, 'EC_SETH     tax\n', 'EC_SETH     lda   $20\n            tax\n')],
            witness=T.SourceOnly(),
            checks=[chk(['zp-part-compiler'],
                        ['zp-operands-allowed', 'zp-no-low', 'zp-no-ff', 'zp-pointer-pairs', 'zp-part-engine',
                         'zp-part-body', 'zp-part-liba'])]),
    T.Tooth('Z4 a pointer whose high byte falls outside the set',
            edits=[T.Edit(BODY, 'START       stz   WANT_V\n', 'START       stz   WANT_V\n            lda   ($7F)\n')],
            witness=T.SourceOnly(),
            checks=[chk(['zp-pointer-pairs'],
                        ['zp-operands-allowed', 'zp-no-low', 'zp-no-ff', 'zp-part-body', 'zp-part-liba'])]),
    T.Tooth('Z5 a liba routine uses an egrep-range cell',
            edits=[T.Edit(STRING, 'STRLEN      lda   PTR0+1\n', 'STRLEN      lda   $60\n            lda   PTR0+1\n')],
            witness=T.SourceOnly(),
            checks=[chk(['zp-part-liba'],
                        ['zp-operands-allowed', 'zp-no-low', 'zp-no-ff', 'zp-part-body', 'zp-part-engine'])]),
    T.Tooth('Z6 immediates, absolute low-page operands and data that only look like zero page',
            edits=[T.Edit(BODY, 'START       stz   WANT_V\n',
                          'START       stz   WANT_V\n            lda   #$05\n            lda   $0305\n'
                          '            ldx   #$FF\n            bra   Z6OVER\n            dfb   $05,$FF\n'
                          'Z6OVER      nop\n')],
            outcome=T.GREEN_EQUIVALENT,
            witness=T.SourceOnly(),
            checks=[chk([], ['zp-operands-allowed', 'zp-no-low', 'zp-no-ff', 'zp-pointer-pairs', 'zp-part-body',
                             'zp-operand-05', 'zp-operand-FF'])]),
]

T.main('teeth_egrep_zp', TEETH, match=T.TOKEN)
