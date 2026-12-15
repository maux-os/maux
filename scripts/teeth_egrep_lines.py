#!/usr/bin/env python3
"""teeth_egrep_lines.py -- sabotage run for check-egrep-lines (docs/TEETH.md, scripts/teeth_lib.py).

For each planted SEMANTIC defect in src/bin/egrepbody.s (the driver: line reader, options, -f, output, exit status): the
runner rewrites the source, rebuilds build/egrep.bin, asserts the binary DIFFERS from the good one, runs
scripts/check_egrep_lines.py on exactly the rows the defect belongs to plus controls that must NOT move, and requires the
named rows RED and the controls green. Sources are restored from the captured bytes.

  python3 scripts/teeth_egrep_lines.py [name prefix ...]      (ON THE EMULATOR BOX: it runs the gate)
  python3 scripts/teeth_egrep_lines.py --dry                  (static lint, builds nothing)

The gate's rows are named in scripts/check_egrep_lines.py; a stale row name makes the gate itself refuse ("unknown row
names"), so a renamed row is a loud failure of the tooth, not a silent one.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import teeth_lib as T  # noqa: E402

BODY = 'src/bin/egrepbody.s'
ENG = 'src/bin/egrepeng.s'
GATE = 'python3 scripts/check_egrep_lines.py '


def _egrep_reporter(tag_default):
    """rows: `PASS name` / `FAIL name got ...`; verdict: `[check-egrep-lines] PASS: ...` / `FAIL: ...`"""
    def parse(out, rc, tag, cmd):
        rows, noise = T._scan(out, [re.compile(r'^PASS (\S+)$')], [re.compile(r'^FAIL (\S+) got ')])
        return T.Parsed(rows, T._tagged_terminal(out, tag or tag_default), noise, None)
    return T.Reporter(parse, True)


T.REPORTERS['egrep'] = _egrep_reporter('check-egrep-lines')


def tooth(name, old, new, red, controls, edits=None):
    e = edits if edits is not None else [T.Edit(BODY, old, new)]
    rows = list(red) + list(controls)
    return T.Tooth(name, edits=e, checks=[T.Check(GATE + ' '.join(rows), 'egrep', T.Rows(red=red, controls=controls))])


TEETH = [
    tooth('T01 terminator test is $8D only (a $0D-terminated file is one long line)',
          '            cmp   #$0D\n            beq   :end\n            cpy   #LINEMAX\n',
          '            cpy   #LINEMAX\n',
          ['ln.255-selected-0D-original-bytes', 'ln.term-T0D-count', 'ln.term-TMX-count', 'pf.0D-terminators'],
          ['ln.255-selected-8D', 'ln.term-T8D-count', 'pf.8D-terminators']),
    tooth('T02 output is taken from MATCHBUF (the 7-bit copy), not the original bytes',
          '            lda   LINEBUF,y\n            ldx   #FD_STDOUT\n',
          '            lda   MATCHBUF,y\n            ldx   #FD_STDOUT\n',
          ['ln.255-selected-8D', 'rf.0-at-65-len-200', 'rf.two-selected-across-refill', 'rf.direct-refill-255',
           'ln.nul-first-and-last'],
          ['ln.255-selected-0D-original-bytes', 'rf.low-0-lead-254-len-200', 'op.c']),
    tooth('T03 an over-long line is silently TRUNCATED at 255 (the tail is dropped, no abort)',
          None, None,
          ['ln.256-aborts', 'ln.256-aborts-even-if-no-match', 'ln.300-aborts', 'ln.256-stdin-name', 'ex.longline-before-selection'],
          ['ln.255-selected-8D', 'op.c', 'ex.selection-0'],
          edits=[T.Edit(BODY, '            cpy   #LINEMAX\n            bcs   :toolong\n',
                        '            cpy   #LINEMAX\n            bcs   :drop\n'),
                 T.Edit(BODY, ':end        stx   BUFPOS\n            sty   LN_LEN\n            clc\n            rts\n',
                        ':drop       cpx   BUFLEN\n            bcc   :byte\n            sty   LN_LEN\n'
                        '            stx   BUFPOS\n            bra   :loop\n'
                        ':end        stx   BUFPOS\n            sty   LN_LEN\n            clc\n            rts\n')]),
    tooth('T04 the abort never fires (the 8-bit length wraps past 255)',
          '            cpy   #LINEMAX\n            bcs   :toolong\n',
          '            cpy   #LINEMAX\n            nop\n            nop\n',
          ['ln.256-aborts', 'ln.256-stdin-name', 'ln.256-unterminated-aborts', 'ex.longline-after-selection'],
          ['ln.255-selected-8D', 'ln.count-U1-2-lines', 'ex.no-selection-1']),
    tooth('T05 the limit is 254, not 255 (a 255-byte line aborts)',
          '            cpy   #LINEMAX\n            bcs   :toolong\n',
          '            cpy   #LINEMAX-1\n            bcs   :toolong\n',
          ['ln.255-selected-8D', 'ln.255-selected-last-byte', 'ln.whole-255-anchored', 'ln.x-on-255', 'ln.match-at-254-of-255',
           'ln.255-unterminated-selected'],
          ['ln.256-aborts', 'ln.match-at-253-of-254', 'ln.count-U1-2-lines']),
    tooth('T06 an EMPTY -f file contributes the null pattern (selects every line)',
          ':eof        stz   PFMODE\n            ldx   SRCFD\n',
          ':eof        stz   PFMODE\n            lda   EG_NPAT\n            bne   :nz\n            stz   LINEBUF\n'
          '            lda   #<LINEBUF\n            sta   PTR0\n            lda   #>LINEBUF\n            sta   PTR0+1\n'
          '            jsr   ADDPAT\n:nz         ldx   SRCFD\n',
          ['pf.empty-file-selects-nothing', 'pf.empty-file-count-zero', 'pf.empty-file-v-selects-every-line',
           'pf.empty-file-vc', 'pf.empty-file-with-e-uses-e'],
          ['pf.one-terminator-8D-is-one-empty-pattern', 'pf.8D-terminators', 'pf.f-and-e-union']),
    tooth('T07 -q keeps reading after a selection (exit only at the end of the input)',
          '            lda   #0\n            jsr   EXIT\n:notq       lda   WANT_L\n',
          '            rts\n:notq       lda   WANT_L\n',
          ['ex.q-selection-first-skips-longline', 'ex.q-selection-first-skips-longline-2files',
           'ex.q-selection-first-with-v', 'ex.q-selection-then-openerr-never-opened'],
          ['ex.q-no-selection-1', 'ex.q-longline-first', 'ex.q-selection-0']),
    tooth('T08 -l does not abandon the file after the first selected line',
          '            lda   #1\n            sta   LDONE\n            rts\n',
          '            nop\n            nop\n            nop\n            nop\n            rts\n',
          ['ex.l-abandons-file-skipping-longline', 'ex.l-name-once-three-selected'],
          ['ex.l-no-selection', 'ex.l-two-files', 'ex.l-longline-before-selection']),
    tooth('T09 -c prints the partial count of the file that aborted',
          '            lda   #<BYTESMSG\n            sta   PTR0\n            lda   #>BYTESMSG\n            sta   PTR0+1\n'
          '            ldx   #FD_STDERR\n            jsr   PUTS\n            lda   #2\n',
          '            lda   #<BYTESMSG\n            sta   PTR0\n            lda   #>BYTESMSG\n            sta   PTR0+1\n'
          '            ldx   #FD_STDERR\n            jsr   PUTS\n            jsr   PRCOUNT\n            lda   #2\n',
          ['ex.c-abort-keeps-earlier-counts', 'ex.c-abort-in-first-file', 'ex.c-abort-two-earlier', 'ln.256-aborts-under-c'],
          ['ex.longline-before-selection', 'ex.c-no-selection-prints-0-exit-1', 'op.multi-file-count']),
    tooth('T10 -s silences the over-long abort as well as open errors',
          'TOOLONGMSG  lda   #<EGPFX\n',
          'TOOLONGMSG  lda   WANT_S\n            beq   :goon\n            lda   #2\n            jsr   EXIT\n:goon       lda   #<EGPFX\n',
          ['ex.s-does-not-silence-abort', 'ex.s-does-not-silence-abort-after-selection'],
          ['ex.longline-before-selection', 'ex.s-silences-openerr', 'ex.s-silences-openerr-only']),
    tooth('T11 an open error no longer outranks the match/no-match status',
          ':done       lda   ERRFLAG                  ;an error outranks a\n                                           ;match\n            bne   :exit\n            lda   MATCHED\n',
          ':done       lda   ERRFLAG\n            nop\n            nop\n            lda   MATCHED\n',
          ['ex.openerr-then-selection', 'ex.openerr-then-selection-c', 'ex.openerr-then-no-selection',
           'ex.openerr-last', 'ex.error-outranks-match-last', 'ex.openerr-only-file'],
          ['ex.openerr-then-q-selection', 'ex.no-selection-1', 'ex.selection-0', 'ex.longline-after-selection']),
    tooth('T12 an earlier open error turns a -q selection into exit 2',
          '            lda   #0\n            jsr   EXIT\n:notq       lda   WANT_L\n',
          '            lda   ERRFLAG\n            jsr   EXIT\n:notq       lda   WANT_L\n',
          ['ex.openerr-then-q-selection', 'ex.s-with-q-openerr-selection'],
          ['ex.q-selection-0', 'ex.q-longline-first', 'ex.openerr-then-q-no-selection']),
    tooth('T13 NUL ends a line (it is not an ordinary byte)',
          '            cmp   #$0D\n            beq   :end\n            cpy   #LINEMAX\n',
          '            cmp   #$0D\n            beq   :end\n            cmp   #0\n            beq   :end\n            cpy   #LINEMAX\n',
          ['ln.nul-line-selected-intact', 'ln.nul-dot-matches', 'ln.nul-anchored-dot', 'ln.nul-x',
           'ln.nul-class-negated', 'ln.nul-first-and-last'],
          ['ln.80-byte-ordinary', 'ln.255-selected-8D']),
    tooth('T14 a final unterminated line is dropped',
          ':eof        lda   LN_LEN                   ;a final unterminated\n            bne   :ret                     ;line is a line\n',
          ':eof        lda   LN_LEN\n            nop\n            nop\n',
          ['ln.count-U1-2-lines', 'ln.unterminated-printed-with-terminator', 'ln.255-unterminated-selected',
           'pf.final-unterminated-line', 'pf.single-unterminated-line', 'ln.count-U7-1-lines'],
          ['ln.count-U2-1-lines', 'ln.256-aborts', 'pf.8D-terminators']),
    tooth('T15 an empty -f line is skipped instead of being the empty pattern',
          '            ldy   LN_LEN                   ;NUL-terminate the\n                                           ;copy\n',
          '            lda   LN_LEN\n            beq   :line\n            ldy   LN_LEN\n',
          ['pf.empty-line-matches-every-line', 'pf.leading-empty-line', 'pf.trailing-empty-line',
           'pf.one-terminator-8D-is-one-empty-pattern', 'pf.one-terminator-0D-is-one-empty-pattern', 'pf.empty-pattern-count'],
          ['pf.8D-terminators', 'pf.empty-file-selects-nothing', 'pf.mixed-terminators']),
    tooth('T16 the line counter forgets its carry (line 256 on is wrong)',
          '            inc   NLINE\n            bne   :test\n            inc   NLINE+1\n',
          '            inc   NLINE\n            bne   :test\n            nop\n            nop\n',
          ['ln.n-past-255', 'ln.abort-line-257'],
          ['ln.abort-line-3-after-selection', 'ln.abort-line-256', 'ln.count-past-255']),
    tooth('T17 FILE: prefixes need THREE files (two files print none)',
          '            cmp   #2\n            bcc   :nopfx\n',
          '            cmp   #3\n            bcc   :nopfx\n',
          ['op.multi-file-prefix', 'op.multi-file-count', 'ex.openerr-then-selection', 'pf.f-multi-file-prefix'],
          ['op.single-file-no-prefix', 'ex.selection-0']),
    tooth('T18 -E is no longer accepted-and-ignored (it is a usage error)',
          ":n8         cmp   #\"E\"                     ;'E': accepted,\n                                           ;ignored\n            beq   :optlp\n",
          ":n8         cmp   #\"E\"\n            nop\n            nop\n",
          ['op.E-ignored', 'op.E-ignored-cluster-front', 'op.E-ignored-with-i', 'op.E-twice'],
          ['op.plain', 'op.F-conflict', 'op.w-is-usage']),
    tooth('T19 -F is silently ignored (no conflicting-matchers refusal)',
          "            cmp   #\"F\"                     ;'F'\n            beq   :conflict\n",
          "            cmp   #\"F\"\n            beq   :optlp\n",
          ['op.F-conflict', 'op.F-conflict-in-cluster', 'op.EF-conflict', 'op.FE-conflict'],
          ['op.P-conflict', 'op.plain', 'op.E-ignored']),
    tooth('T20 -v is ignored',
          ':decided    lda   WANT_V\n            beq   :useit\n            lda   SELF\n',
          ':decided    lda   WANT_V\n            bra   :useit\n            lda   SELF\n',
          ['op.v', 'op.vn', 'op.cv', 'ex.v-selection-0', 'pf.empty-file-v-selects-every-line'],
          ['op.plain', 'op.x', 'ex.selection-0']),
    tooth('T21 -s does not silence open errors',
          ':openerr    lda   WANT_S                   ;-s: keep the status,\n            bne   :errquiet                ;lose the noise\n',
          ':openerr    lda   WANT_S\n            nop\n            nop\n',
          ['ex.s-silences-openerr', 'ex.s-silences-openerr-only', 'ex.s-with-q-openerr-selection'],
          ['ex.openerr-then-selection', 'ex.s-does-not-silence-abort']),
    tooth('T22 a line that crosses a read-chunk refill loses its first part',
          '            sty   LN_LEN\n            stx   BUFPOS\n            bra   :loop\n',
          '            nop\n            nop\n            stx   BUFPOS\n            bra   :loop\n',
          ['rf.0-at-65-len-200', 'rf.two-selected-across-refill', 'rf.direct-refill-255', 'rf.direct-refill-510'],
          ['ln.term-T8D-count', 'ex.selection-0', 'ln.count-U2-1-lines']),
    tooth('T23 NOTHING masks bit 7: the line copy keeps it AND the class lookup does not (a high-bit byte indexes past its table)',
          None, None,
          ['by.allhi-upper', 'by.allhi-alpha', 'by.allhi-notaz', 'by.allhi-digit', 'ln.polarity-high-file-typed-pattern',
           'ln.e9-equals-69'],
          ['ln.polarity-low-file-typed-pattern', 'by.alllo-upper', 'by.alllo-notaz'],
          edits=[T.Edit(BODY, '            and   #$7F\n            sta   MATCHBUF,y\n', '            sta   MATCHBUF,y\n'),
                 T.Edit(ENG, 'CLSTEST     and   #$7F\n            sta   E_T2\n', 'CLSTEST     sta   E_T2\n')]),
    tooth('T26 the line copy keeps bit 7 (the class lookup still masks, so classes survive; literals do not)',
          '            and   #$7F\n            sta   MATCHBUF,y\n',
          '            sta   MATCHBUF,y\n',
          ['ln.polarity-high-file-typed-pattern', 'ln.e9-equals-69', 'ln.c9-equals-49', 'ln.nul-first-and-last'],
          ['by.allhi-upper', 'by.alllo-upper', 'ln.polarity-low-file-typed-pattern']),
    tooth('T24 -i is ignored',
          '            ldx   WANT_I\n            beq   :fi\n            ora   #EGF_I\n',
          '            ldx   WANT_I\n            bra   :fi\n            ora   #EGF_I\n',
          ['op.i', 'op.ix', 'ln.e9-caseless-all-four', 'ln.c9-equals-49-caseless'],
          ['op.plain', 'op.x', 'ln.e9-equals-69']),
    tooth('T25 -x is ignored',
          ':fi         ldx   WANT_X\n            beq   :fx\n            ora   #EGF_X\n',
          ':fi         ldx   WANT_X\n            bra   :fx\n            ora   #EGF_X\n',
          ['op.x', 'ln.x-count-254-not-on-255', 'pf.f-with-x'],
          ['op.plain', 'op.i', 'ln.whole-255-anchored']),
]

T.main('egrep_lines', TEETH, match=T.PREFIX, prep=T.Make('build/egrep.bin'), artifacts=['build/egrep.bin'])
