#!/usr/bin/env python3
"""teeth_egrep_limits.py -- sabotage run for check-egrep-limits (docs/TEETH.md, scripts/teeth_lib.py).

For each LIMIT of docs/EGREP-B1-DESIGN.md section 10 a planted SEMANTIC defect in src/bin/egrepbody.s (the driver's pattern
area), src/bin/egrepcomp.s (the compiler's bounds), src/bin/egrepeng.s (the engine's redo) or inc/egrep.equ: the runner
rewrites the source, rebuilds build/egrep.bin, asserts the binary DIFFERS from the good one, runs
scripts/check_egrep_limits.py on exactly the rows the defect belongs to plus controls that must NOT move, and requires the
named rows RED and the controls green. Sources are restored from the captured bytes.

  python3 scripts/teeth_egrep_limits.py [name prefix ...]     (ON THE EMULATOR BOX: it runs the gate)
  python3 scripts/teeth_egrep_limits.py --dry                 (static lint, builds nothing)

One limit has NO tooth, and says why: "the arena compare is strict at need == arena". No pattern can be built whose need is
exactly the arena (looped programs need 1280*E + 10 + 32*m bytes; the arena is not of that form; loop-free ones top out
near 8 KB), so the compare is witnessed by its DIRECTION (T20 inverts it), not by equality.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import teeth_lib as T  # noqa: E402
import re  # noqa: E402

BODY = 'src/bin/egrepbody.s'


def _egrep_reporter(tag_default):
    """rows: `PASS name` / `FAIL name got ...`; verdict: `[check-egrep-limits] PASS: ...` / `FAIL: ...`"""
    def parse(out, rc, tag, cmd):
        rows, noise = T._scan(out, [re.compile(r'^PASS (\S+)$')], [re.compile(r'^FAIL (\S+) got ')])
        return T.Parsed(rows, T._tagged_terminal(out, tag or tag_default), noise, None)
    return T.Reporter(parse, True)


T.REPORTERS['egrep'] = _egrep_reporter('check-egrep-limits')
COMP = 'src/bin/egrepcomp.s'
COMP2 = 'src/bin/egrepcomp2.s'     # the post-pass half (ordinals, marks, bounds); split for the source buffer
ENG = 'src/bin/egrepeng.s'
EQU = 'inc/egrep.equ'
GATE = 'python3 scripts/check_egrep_limits.py '


def tooth(name, edits, red, controls):
    es = [T.Edit(f, o, n) for f, o, n in edits]
    rows = list(red) + list(controls)
    return T.Tooth(name, edits=es, checks=[T.Check(GATE + ' '.join(rows), 'egrep', T.Rows(red=red, controls=controls))])


TEETH = [
    tooth('T01 a 256-byte pattern LINE in a -f file is reported as an over-long INPUT line (wrong diagnostic, wrong class)',
          [(BODY, ':toolong    lda   PFMODE\n            beq   :lineabort\n', ':toolong    lda   PFMODE\n            bra   :lineabort\n')],
          ['lim.pat-256-bytes-refused', 'lim.pat-256-bytes-refused-second-line', 'lim.pat-256-bytes-refused-before-input'],
          ['lim.pat-255-bytes-ok', 'lim.pat-215-argv-ok', 'lim.count-256-patterns-refused']),
    tooth('T02 the pattern limit is 254 (a 255-byte pattern is refused)',
          [(BODY, '            iny\n            bne   :len\n            bra   :long\n',
            '            iny\n            cpy   #255\n            beq   :long\n            bne   :len\n            bra   :long\n')],
          ['lim.pat-255-bytes-ok', 'lim.area-2560-ten-255-byte-patterns-ok'],
          ['lim.pat-256-bytes-refused', 'lim.pat-215-argv-ok', 'lim.count-255-patterns-ok']),
    tooth('T03 the pattern-area check is off by one (2,560 refused, 2,561 accepted)',
          [(BODY, '            lda   PTR1\n            bne   :many\n:room\n',
            '            lda   PTR1\n            beq   :many\n:room\n')],
          ['lim.area-2560-ten-255-byte-patterns-ok', 'lim.area-2560-exact-with-empty-pattern-ok',
           'lim.area-2561-one-byte-over-refused'],
          ['lim.area-2559-ok', 'lim.area-2816-eleven-patterns-refused', 'lim.count-255-patterns-ok']),
    tooth('T04 the pattern COUNT limit is 254 (the 255th pattern is refused)',
          [(BODY, '            cmp   #255\n            bcs   :many\n', '            cmp   #254\n            bcs   :many\n')],
          ['lim.count-255-patterns-ok'],
          ['lim.count-256-patterns-refused', 'lim.count-254-patterns-ok', 'lim.area-2560-ten-255-byte-patterns-ok']),
    tooth('T05 the pattern COUNT is never checked (the 256th pattern wraps the counter)',
          [(BODY, '            cmp   #255\n            bcs   :many\n', '            cmp   #255\n            nop\n            nop\n')],
          ['lim.count-256-patterns-refused', 'lim.count-256-patterns-refused-duplicates'],
          ['lim.count-255-patterns-ok', 'lim.area-2816-eleven-patterns-refused']),
    tooth('T06 PROG is 2,048 bytes (255 one-word alternatives no longer fit)',
          [(EQU, 'PROGMAX     equ   4096', 'PROGMAX     equ   2048')],
          ['lim.prog-255-words-ok', 'lim.prog_copies-204-accepted', 'lim.words_prog-256-accepted'],
          ['lim.prog-300-words-refused', 'lim.pat-255-bytes-ok', 'lim.classes-16-ok']),
    tooth('T07 PROG overflow is not checked (the program runs on past its end)',
          [(COMP, '            lda   #M_FULL\n            jmp   EC_REFUSE\n:ok         pla\n',
            '            nop\n            nop\n            nop\n            nop\n            nop\n:ok         pla\n'),
           (COMP, ':bad        lda   #M_FULL\n            jmp   EC_REFUSE\n:ok         rts\n',
            ':bad        nop\n            nop\n            nop\n            nop\n            nop\n:ok         rts\n')],
          # a program that runs past PROG WEDGES the guest shell, and every row batched after the wedge reports NO RESULT.
          # So the controls are the rows the gate runs BEFORE lim.prog-300-words-refused (sec_text, then
          # lim.prog-255-words-ok first in sec_prog); prog_copies-204-accepted and classes-17-refused follow it and went
          # red as collateral once the arena layout moved (box, 2026-11-10: "the shell did not come back").
          ['lim.prog-300-words-refused', 'lim.prog_copies-205-refused'],
          ['lim.pat-255-bytes-ok', 'lim.prog-255-words-ok']),
    tooth('T08 the memo ordinal wraps at 256 instead of refusing (silent aliasing of memo rows)',
          [(COMP2, '            cmp   #ORDMAX\n            bcc   :o\n', '            cmp   #ORDMAX\n            bra   :o\n')],
          ['lim.words_prog-257-refused', 'lim.ord_copies-6-refused', 'lim.loop_ordinals-3-refused'],
          ['lim.words_prog-256-accepted', 'lim.ord_copies-5-accepted', 'lim.loop_ordinals-2-accepted']),
    tooth('T09 the bracket-class limit is 15 (the 16th distinct class is refused)',
          [(COMP, ':new        cpx   #CLASSMAX\n', ':new        cpx   #CLASSMAX-1\n')],
          ['lim.classes-16-ok', 'lim.classes-16-two-element-ok', 'lim.classes-caseless-16-ok'],
          ['lim.classes-17-refused', 'lim.classes-17-equal-dedup-ok', 'lim.nest-12-ok']),
    tooth('T10 the bracket-class limit is never checked (the 17th class is stored past the table)',
          [(COMP, ':new        cpx   #CLASSMAX\n            bcc   :add\n', ':new        cpx   #CLASSMAX\n            bra   :add\n')],
          ['lim.classes-17-refused', 'lim.classes-16-plus-one-distinct-after-repeats'],
          ['lim.classes-16-ok', 'lim.nest-13-refused', 'lim.repeat-256-refused']),
    tooth('T11 bracket-class DEDUP is off (17 equal classes are 17 classes and are refused)',
          [(COMP, ':cmp        lda   (CZ_B),y\n            cmp   CLSTMP,y\n            bne   :nomatch\n',
            ':cmp        lda   (CZ_B),y\n            cmp   CLSTMP,y\n            bra   :nomatch\n')],
          ['lim.classes-17-equal-dedup-ok', 'lim.classes-equal-spellings-are-one-class'],
          ['lim.classes-16-ok', 'lim.classes-17-refused', 'lim.nest-12-ok']),
    tooth('T12 the group nesting limit is 11 (twelve nested groups are refused)',
          [(COMP, 'EC_GROUP    ldx   CZ_DEP\n            cpx   #NESTMAX\n', 'EC_GROUP    ldx   CZ_DEP\n            cpx   #NESTMAX-1\n')],
          ['lim.nest-12-ok', 'lim.nest-12-with-bracket-and-repeat-ok', 'lim.nest-alternation-groups-12-ok'],
          ['lim.nest-13-refused', 'lim.nest-sequence-of-13-groups-ok', 'lim.classes-16-ok']),
    tooth('T13 the group nesting limit is 13 (thirteen nested groups are accepted)',
          [(COMP, 'EC_GROUP    ldx   CZ_DEP\n            cpx   #NESTMAX\n', 'EC_GROUP    ldx   CZ_DEP\n            cpx   #NESTMAX+1\n')],
          ['lim.nest-13-refused', 'lim.nest-13-with-bracket-and-repeat-refused', 'lim.nest-alternation-groups-13-refused'],
          ['lim.nest-12-ok', 'lim.nest-sequence-of-13-groups-ok', 'lim.classes-17-refused']),
    tooth('T14 the nesting counter is not decremented at `)` (a SEQUENCE of 13 groups is refused)',
          [(COMP, '            sta   CZ_KIND\n            dec   CZ_DEP\n            rts\n',
            '            sta   CZ_KIND\n            nop\n            nop\n            rts\n')],
          ['lim.nest-sequence-of-13-groups-ok', 'lim.nest-sequence-of-40-groups-ok', 'lim.nest-12-then-sequence-ok'],
          ['lim.nest-13-refused', 'lim.classes-16-ok']),
    tooth('T15 a{256} is accepted (the interval ignores the high bytes of both counts)',
          [(COMP, '            lda   CZ_LO+1\n            bne   :big\n            lda   CZ_HIF\n',
            '            nop\n            nop\n            nop\n            nop\n            lda   CZ_HIF\n'),
           (COMP, '            lda   CZ_HI+1\n            bne   :big\n            lda   CZ_HI\n',
            '            nop\n            nop\n            nop\n            nop\n            lda   CZ_HI\n')],
          ['lim.repeat-256-refused', 'lim.repeat-256-open-refused', 'lim.repeat-256-group-refused',
           'lim.repeat-1-256-refused'],
          ['lim.repeat-255-ok', 'lim.repeat-0-255-ok', 'lim.nest-13-refused']),
    tooth('T16 the counted-repeat bound is off by one (a{255} is refused)',
          [(COMP, '            lda   CZ_LO+1\n            bne   :big\n            lda   CZ_HIF\n',
            '            lda   CZ_LO+1\n            bne   :big\n            lda   CZ_LO\n            cmp   #255\n'
            '            beq   :big\n            lda   CZ_HIF\n')],
          ['lim.repeat-255-ok', 'lim.repeat-255-anchored-ok', 'lim.repeat-255-open-ok'],
          ['lim.repeat-256-refused', 'lim.repeat-0-255-ok', 'lim.repeat-group-100-ok']),
    tooth('T17 the mark slot is the loop COUNT, not the nesting depth (17 sequential loops overflow the 16 slots)',
          [(COMP2, ':nmk        cpx   #EGO_LOOP\n            bne   :r\n            dec   PZ_DEPM\n',
            ':nmk        cpx   #EGO_LOOP\n            bne   :r\n            nop\n            nop\n')],
          ['lim.marks-17-sequential-nullable-loops-ok', 'lim.marks-18-sequential-nullable-loops-ok',
           'lim.marks-17-sequential-plus-loops-ok'],
          ['lim.classes-16-ok', 'lim.nest-12-ok', 'lim.repeat-255-ok']),
    tooth('T18 the mark-slot limit is 8 (a 10-deep nullable nesting is refused)',
          [(COMP, '            cmp   #MARKMAX+1\n', '            cmp   #9\n')],
          ['lim.marks-nullable-nesting-10-ok'],
          ['lim.marks-17-sequential-nullable-loops-ok', 'lim.nest-12-ok', 'lim.repeat-255-ok']),
    tooth('T19 the step-bound overflow is ignored (a bound past 2^24 wraps and the pattern is accepted)',
          [(COMP2, '            rol   EGC_ACC+2\n            bcs   :over\n', '            rol   EGC_ACC+2\n            nop\n            nop\n'),
           (COMP2, '            sta   EGC_ACC+2\n            bcs   :over\n', '            sta   EGC_ACC+2\n            nop\n            nop\n')],
          ['lim.runs_steps-168-refused'],
          ['lim.runs_steps-167-accepted', 'lim.runs_steps-166-accepted-below', 'lim.opt_arena-5-refused']),
    tooth('T20 the arena compare is inverted (big programs accepted, small refused)',
          [(COMP2, '            sbc   PZ_V+1\n            bcs   :s1\n', '            sbc   PZ_V+1\n            bcc   :s1\n')],
          ['lim.opt_arena-4-accepted', 'lim.opt_arena-5-refused', 'lim.stack_zy-3-accepted', 'lim.stack_zy-4-refused',
           'lim.pat-255-bytes-ok'],
          ['lim.pat-256-bytes-refused', 'lim.count-256-patterns-refused', 'lim.words_prog-257-refused']),
    tooth('T21 the plain-mode step budget never trips (a pathological pattern runs on instead of redoing in memo mode)',
          [(ENG, ':k          lda   #EGD_K\n            jmp   REDO\n', ':k          lda   #EGD_K\n            jmp   NEXT2\n')],
          ['patho.nested-star-30a', 'patho.four-stars-255a', 'patho.three-nested-30a', 'patho.classic-x-30'],
          ['patho.alt-star-with-c', 'patho.alt-star-255a', 'lim.pat-255-bytes-ok']),
]

T.main('egrep_limits', TEETH, match=T.PREFIX, prep=T.Make('build/egrep.bin'), artifacts=['build/egrep.bin'])
