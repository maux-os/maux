#!/usr/bin/env python3
"""teeth_egrep_corpus.py -- the sabotage runner behind check_egrep.py (docs/EGREP-B1-DESIGN.md section 11,
"prove the teeth of every gate"), on scripts/teeth_lib.py.  NOT a gate and in no sweep.

Run it ON THE BOX in the branch tree (it rebuilds build/egrep.bin, the program the gate stages):
  export PATH=$HOME/bin:$PATH MAUX_SUPERVISOR=/opt/verilogapple/src/sim/mcp/obj_dir/mcp_supervisor \\
         VERILOGAPPLE=/opt/verilogapple/src PLASMA=$HOME/src/PLASMA
  python3 scripts/teeth_egrep_corpus.py [--dry|--list] [T1 T2 ...]

Each tooth edits ONE source (src/bin/egrepcomp.s or src/bin/egrepeng.s), rebuilds egrep (the binary must DIFFER
from the good build), runs `check_egrep.py` and requires the NAMED categories red and the control categories green;
the source is restored from the captured bytes and the final rebuild must reproduce the good binary.  The gate's
categories (check_egrep.CATEGORIES): corpus-under (a row that should select does not), corpus-over and
negatives-over (a row that must NOT select does -- an OVER-MATCH), syntax-accept, syntax-refuse, ledger, rig.

  over-matchers (the dangerous direction: a tool that says yes too often passes a lazy corpus)
  T1  BOL always succeeds                          (H_BOL)
  T2  EOL always succeeds                          (H_EOL)
  T3  a negated bracket is not negated             (EC_BRACKET)
  T4  an empty alternative is accepted             (EC_BRANCHES)
  T5  {n,m} with m < n is accepted                 (EC_INTERVAL)
  T6  -i does not fold the subject (CHARI)         (H_CHARI)  -- under-matching, the control direction"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import teeth_lib as T  # noqa: E402

_PASS = re.compile(r'^PASS (\S+)')
_FAIL = re.compile(r'^FAIL (\S+)')


def _parse(out, rc, tag, cmd):
    rows, noise = T._scan(out, [_PASS], [_FAIL])
    return T.Parsed(rows, T._tagged_terminal(out, tag), noise, None)


T.REPORTERS['egrepcorpus'] = T.Reporter(_parse, True)

GATE = 'python3 -I scripts/check_egrep.py'
COMP, ENG = 'src/bin/egrepcomp.s', 'src/bin/egrepeng.s'
ALLC = ('corpus-under', 'corpus-over', 'negatives-over', 'syntax-accept', 'syntax-refuse', 'ledger', 'rig')


def chk(red):
    ctl = [c for c in ALLC if c not in red]
    return T.Check(GATE, 'egrepcorpus', T.Rows(red=red, controls=ctl, rule=T.ANY), tag='check-egrep')


TEETH = [
    T.Tooth('T1 BOL always succeeds',
            edits=[T.Edit(ENG, 'H_BOL       lda   E_CUR\n            bne   FAILB\n            jmp   ADV1',
                          'H_BOL       jmp   ADV1')],
            checks=[chk(['corpus-over', 'negatives-over'])]),
    T.Tooth('T2 EOL always succeeds',
            edits=[T.Edit(ENG, 'H_EOL       lda   E_CUR\n            cmp   E_LEN\n            bne   FAILB\n            jmp   ADV1',
                          'H_EOL       jmp   ADV1')],
            checks=[chk(['corpus-over', 'negatives-over'])]),
    T.Tooth('T3 a negated bracket is not negated',
            edits=[T.Edit(COMP, '            bne   :nn\n            inc   CZ_T5\n            jsr   EC_SKIP\n:nn',
                          '            bne   :nn\n            nop\n            nop\n            jsr   EC_SKIP\n:nn')],
            checks=[chk(['corpus-over', 'corpus-under', 'negatives-over'])]),
    T.Tooth('T4 an empty alternative is accepted',
            edits=[T.Edit(COMP, '            lda   #M_EMPTYALT\n            jmp   EC_REFUSE\n:cok',
                          '            nop\n            nop\n            nop\n            nop\n            nop\n:cok')],
            checks=[chk(['syntax-refuse'])]),
    T.Tooth('T5 {n,m} with m < n is accepted',
            edits=[T.Edit(COMP, '            cmp   CZ_LO\n            bcs   :ok\n            lda   #M_INVINT',
                          '            cmp   CZ_LO\n            bra   :ok\n            lda   #M_INVINT')],
            checks=[chk(['syntax-refuse'])]),
    T.Tooth('T6 -i does not fold the subject byte',
            edits=[T.Edit(ENG, 'H_CHARI     ldx   E_CUR\n            cpx   E_LEN\n            bcs   FAILA\n'
                               '            lda   MATCHBUF,x\n            ora   #$20\n',
                          'H_CHARI     ldx   E_CUR\n            cpx   E_LEN\n            bcs   FAILA\n'
                          '            lda   MATCHBUF,x\n            ora   #$00\n')],
            checks=[chk(['corpus-under'])]),
]

T.main('teeth_egrep_corpus', TEETH, prep=T.Make('build/egrep.bin'), artifacts=['build/egrep.bin'], match=T.TOKEN)
