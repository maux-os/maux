#!/usr/bin/env python3
"""teeth_egrep_vectors.py -- the sabotage runner behind check_egrep_vectors.py (docs/EGREP-B1-DESIGN.md section 11,
"prove the teeth of every gate"), on scripts/teeth_lib.py.  NOT a gate and in no sweep.

Run it ON THE BOX in the branch tree (it rebuilds build/egcomp.bin and build/egvec.bin, the harnesses the gate
stages; the gate runs in --quick mode, which carries every named row):
  export PATH=$HOME/bin:$PATH MAUX_SUPERVISOR=/opt/verilogapple/src/sim/mcp/obj_dir/mcp_supervisor \\
         VERILOGAPPLE=/opt/verilogapple/src PLASMA=$HOME/src/PLASMA
  python3 scripts/teeth_egrep_vectors.py [--dry|--list|--observe] [C1 E2 ...]

Each tooth edits ONE source (src/bin/egrepcomp.s, egrepcomp2.s or egrepeng.s), rebuilds the harnesses (at least one must
DIFFER from the good build), runs the gate and requires the NAMED rows red and the controls green; the source is
restored from the bytes captured and the final rebuild must reproduce the good harnesses byte for byte.

  compiler (the emitter / post-pass of the native compiler)
  C1  the SPLIT out-offset of a star is one too far              (EC_STAR)
  C2  the ordinal post-pass skips LOOP                           (EC_HINIT, egrepcomp2.s)
  C3  RSTAR is emitted over a two-byte group                     (EC_STAR)
  engine
  E1  span rules R1/R2 off (a run marks no span, never 'covered')    (MEMOSPAN)
  E1b R2 only off (a covered span is not recognised)
  E2  the visited map is reset for every start offset            (STARTFAIL)
  E3  LOOP is not a memo point                                   (M_LOOP)
  E4  plain stack-full exits (E1) instead of redoing in memo mode (PUSHFULL)
  E5  K never trips: the wrapped plain counter just continues    (STEPC1)
  E6  MARK is active in memo mode                                (handler image)"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import teeth_lib as T  # noqa: E402
import egrep_g2  # noqa: E402

egrep_g2.register_reporter(T)

GATE = 'python3 -I scripts/check_egrep_vectors.py --quick'
COMP, COMP2, ENG = 'src/bin/egrepcomp.s', 'src/bin/egrepcomp2.s', 'src/bin/egrepeng.s'
BASE = ['vec-model-fresh']


def chk(red, controls, rule=T.ALL):
    return T.Check(GATE, 'egrepg2', T.Rows(red=red, controls=controls + BASE, rule=rule), tag='check-egrep-vectors')


TEETH = [
    T.Tooth('C1 SPLIT out-offset +1 (a star jumps one byte too far)',
            edits=[T.Edit(COMP, '            sta   CZ_B+1\n            ldy   #1\n            jmp   EC_PUTOFF\n\n* EC_OPT',
                          '            sta   CZ_B+1\n            inc   CZ_B\n            ldy   #1\n            jmp   EC_PUTOFF\n\n* EC_OPT')],
            checks=[chk(['comp-vectors', 'comp-split-offsets', 'comp-run-rules'], ['comp-literals'])]),
    T.Tooth('C2 the ordinal post-pass skips LOOP',
            edits=[T.Edit(COMP2, '            ldx   PZ_OP\n            lda   EC_CAT,x\n            cmp   #4\n            bcc   :nm\n',
                          '            ldx   PZ_OP\n            cpx   #EGO_LOOP\n            beq   :nm\n'
                          '            lda   EC_CAT,x\n            cmp   #4\n            bcc   :nm\n')],
            checks=[chk(['comp-vectors', 'comp-nullable-loops'], ['comp-literals', 'comp-split-offsets'])]),
    T.Tooth('C3 RSTAR emitted over a two-byte group',
            edits=[T.Edit(COMP, 'EC_STAR     lda   CZ_KIND\n            bne   :grp\n',
                          'EC_STAR     lda   CZ_KIND\n            nop\n            nop\n')],
            checks=[chk(['comp-vectors', 'comp-run-rules'], ['comp-literals'])]),
    T.Tooth('E1 span rules R1 and R2 off',
            edits=[T.Edit(ENG, 'MEMOSPAN    jsr   ROWPTR\n', 'MEMOSPAN    clc\n            rts\n            jsr   ROWPTR\n')],
            checks=[chk(['eng-golden-steps', 'eng-span-rules'], ['eng-memo-map', 'eng-redo-stackfull'])]),
    T.Tooth('E1b span rule R2 off (a covered span is not recognised)',
            edits=[T.Edit(ENG, '            and   (E_PT),y\n            bne   :cov\n:mark',
                          '            and   (E_PT),y\n            nop\n            nop\n:mark')],
            checks=[chk(['eng-golden-steps', 'eng-span-rules'], ['eng-memo-map', 'eng-redo-stackfull'])]),
    T.Tooth('E2 the visited map is reset for every start offset',
            edits=[T.Edit(ENG, '            bcs   NOMATCH\n            inc   E_START\n            bra   SRCH\n',
                          '            bcs   NOMATCH\n            inc   E_START\n            lda   E_MODE\n            beq   SRCH\n'
                          '            lda   #1\n            sta   E_DIRTY\n            jsr   ENTMEMO\n            bra   SRCH\n')],
            checks=[chk(['eng-memo-map', 'eng-golden-steps'], ['eng-bol-only'])]),
    T.Tooth('E3 LOOP is not a memo point',
            edits=[T.Edit(ENG, 'M_LOOP      ldy   #4\n            lda   (E_PC),y\n            jsr   MEMOTS\n'
                               '            bcs   MFAIL\n            jmp   LOOPB',
                          'M_LOOP      jmp   LOOPB')],
            checks=[chk(['eng-loop-memo'], ['eng-golden-steps', 'eng-span-rules', 'eng-bol-only'])]),
    T.Tooth('E4 plain stack-full exits instead of redoing',
            edits=[T.Edit(ENG, 'PUSHFULL    lda   E_MODE\n            bne   :memo\n',
                          'PUSHFULL    lda   E_MODE\n            bra   :memo\n')],
            checks=[chk(['eng-redo-stackfull'], ['eng-golden-steps', 'eng-span-rules', 'eng-loop-memo'])]),
    T.Tooth('E5 K never trips',
            edits=[T.Edit(ENG, '            lda   E_MODE                ;the counter wrapped\n            beq   :k\n',
                          '            lda   E_MODE                ;the counter wrapped\n            beq   NEXT2\n')],
            checks=[chk(['eng-redo-k'], ['eng-golden-steps', 'eng-span-rules'])]),
    T.Tooth('E6 MARK is active in memo mode',
            edits=[T.Edit(ENG, '            da    M_MARK,M_LOOP,M_RSTAR,M_RPLUS,FAIL',
                          '            da    H_MARK,M_LOOP,M_RSTAR,M_RPLUS,FAIL')],
            checks=[chk(['eng-marks-inert'], ['eng-golden-steps', 'eng-span-rules'])]),
]

T.main('teeth_egrep_vectors', TEETH, prep=T.Make('build/egcomp.bin', 'build/egvec.bin'),
       artifacts=['build/egcomp.bin', 'build/egvec.bin'], match=T.TOKEN)
