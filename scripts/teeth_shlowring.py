#!/usr/bin/env python3
"""teeth_shlowring.py -- the sabotage runner behind SH-ARGCOPY
(docs/SH-ARGCOPY.md sec 4 and A3-A6; docs/SH-ARGCOPY-NOTES.md), on
scripts/teeth_lib.py. NOT a gate and in no sweep. Each tooth plants one
fault in the production change and requires the named rows to go RED
while the named controls stay GREEN, with sh.bin differing from the good
one.

  T1   the argv-end check removed: history is ALWAYS enabled
  T2   a REAL ring write before ENV_IMPORT (ED_INIT, ED_LEN = 1, a
       known LINEBUF byte, ED_HADD) -- it overwrites E1's string
  T3a  the limit one page too high  (cmp #7)
  T3b  the limit one page too low   (cmp #5)
  T4   ED_HOFF not re-derived on entry (the clearing store removed)
  T5   a GETENV call after the import
  T5b  an INLINE envp reader after the import (no JSR)
  T5c  a NUMERIC envp reader ($200/$201/768), no watched name
  T5d  an ALIASED reader (PRC_LOWFREE, an equate for $0200)
  T5e  a DUPLICATE reference under a rostered label (counts)
  T5f  `lda $100*6`: an EVALUATED operand, no literal in the window
  T5g  a LOCAL-label alias (`:LOW equ $0200`)
  T5h  a LABEL alias (`LOWALIAS equ WINLBL`, WINLBL a label at $0300)
  T5i  an instruction in a put `.equ` file (inc/readdir.equ)
  T5j  an INDEXED base below the window (`lda $01FF,y`)
  T5k  executable bytes in a Data row (hex AD,00,06); T5n split over two rows
  T5l  jmp ($01FF); T5m jmp ($0100,x): the indirect lower bounds
  T5o  jmp into the operand byte of lda #$AD; T5p da $00AD/dfb $06 inline
  T5q  jmp into the low copy of a segment byte (hidden da/dfb)
  T2k  a first write to child $0600 BEFORE ENV_IMPORT in the shape of the
       kernel's copyout (RAMWRT aux, RAMRD main): lr_r6 must see it
  T6   the paired move: TRAPTAB + ALI_NAMES up a page, +256 low bytes

  python3 scripts/teeth_shlowring.py            # all
  python3 scripts/teeth_shlowring.py T1 T4
  python3 scripts/teeth_shlowring.py --dry
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import teeth_lib as T  # noqa: E402

LX = 'src/bin/shlex.s'

CHECK = """\
            lda   ARGC
            beq   :ahok                  ;argc 0: end is $0300
            dec   a
            jsr   GETARG                 ;PTR0 = argv[argc-1]
:ahlp       lda   (PTR0)
            beq   :ahend
            inc   PTR0
            bne   :ahlp
            inc   PTR0+1
            bra   :ahlp
:ahend      lda   PTR0+1                 ;the last NUL's page
            cmp   #>ED_HRING             ;below it: end <= $0600
            bcc   :ahok
            inc   ED_HOFF
:ahok       jsr   ED_INIT                ;SH_EDIT, history
"""
CLEAR = ":notty      stz   ED_HOFF\n"
IMPORT = "            jsr   ENV_IMPORT\n"
PLANT = """\
            stz   ED_HOFF
            jsr   ED_INIT
            lda   #1
            sta   ED_LEN
            sta   LINEBUF
            jsr   ED_HADD
"""

SPECS = [
 ('T1 the argv-end check removed (history always enabled)', LX,
  [(CHECK, ":ahok       jsr   ED_INIT                ;SH_EDIT, history\n")],
  [('lr', ['lr_r2', 'lr_r2b', 'lr_r3', 'lr_r3r'], ['lr_r1', 'lr_r1b'])]),
 ('T2 a real ring write BEFORE ENV_IMPORT (A3: ED_INIT, ED_LEN=1, a '
  'LINEBUF byte, ED_HADD)', LX, [(IMPORT, PLANT + IMPORT)],
  [('lr', ['lr_r5', 'lr_r6'], ['lr_r1'])]),
 ('T3a the limit one page too HIGH (cmp #7): R2/R2b boundary', LX,
  [("            cmp   #>ED_HRING             ;below it: end <= $0600\n",
    "            cmp   #7                     ;below it: end <= $0600\n")],
  [('lr', ['lr_r2', 'lr_r2b'], ['lr_r1', 'lr_r1b'])]),
 ('T3b the limit one page too LOW (cmp #5): R1/R1b boundary', LX,
  [("            cmp   #>ED_HRING             ;below it: end <= $0600\n",
    "            cmp   #5                     ;below it: end <= $0600\n")],
  [('lr', ['lr_r1', 'lr_r1b'], ['lr_r2', 'lr_r2b'])]),
 ('T4 ED_HOFF not re-derived on entry (the clearing store removed)', LX,
  [(CLEAR, ":notty\n")],
  [('lr', ['lr_r3r'], ['lr_r1'])]),
 ('T5 a GETENV call after ENV_IMPORT (the census, R7)', LX,
  [(":ahok       jsr   ED_INIT                ;SH_EDIT, history\n",
    ":ahok       jsr   GETENV\n"
    "            jsr   ED_INIT                ;SH_EDIT, history\n")],
  [('modules', 'NEW reference(s) to GETENV')]),
 ('T5b an INLINE envp reader after ENV_IMPORT (no JSR; the census, R7)',
  LX,
  [(":ahok       jsr   ED_INIT                ;SH_EDIT, history\n",
    ":ahok       ldy   ARGC\n"
    "            lda   ARGV,y\n"
    "            jsr   ED_INIT                ;SH_EDIT, history\n")],
  [('modules', 'NEW reference(s) to $0201 (lda abs,y) under START')]),
 # review 1, finding 1: a reader that names NO watched symbol
 ('T5c a NUMERIC envp reader after ENV_IMPORT: $200, $201 and 768 by value, '
  'no watched name (R7)', LX,
  [(":ahok       jsr   ED_INIT                ;SH_EDIT, history\n",
    ":ahok       ldy   $200\n"
    "            lda   $201,y\n"
    "            lda   768,y\n"
    "            jsr   ED_INIT                ;SH_EDIT, history\n")],
  [('modules', 'NEW reference(s) to $0201 (lda abs,y) under START'),
   ('modules', 'NEW reference(s) to $0300 (lda abs,y) under START')]),
 ('T5d an ALIASED envp reader: PRC_LOWFREE (an equate for $0200, not '
  'in the named list) after ENV_IMPORT (R7)', LX,
  [(":ahok       jsr   ED_INIT                ;SH_EDIT, history\n",
    ":ahok       ldy   PRC_LOWFREE\n"
    "            jsr   ED_INIT                ;SH_EDIT, history\n")],
  [('modules', 'NEW reference(s) to $0200 (ldy abs) under START')]),
 ('T5e a DUPLICATE reference under an already-rostered label (the '
  'census counts occurrences, R7)', LX,
  [(":ahok       jsr   ED_INIT                ;SH_EDIT, history\n",
    ":ahok       lda   ARGC\n"
    "            jsr   ED_INIT                ;SH_EDIT, history\n")],
  [('modules', 'NEW reference(s) to $0200 (lda abs) under START '
              '(pinned 3, found 4)')]),
 # review 2, finding 1: the census reads ASSEMBLED operands, so a value
 # that is not spelled as an address in the window is still seen
 ('T5f an EVALUATED operand after ENV_IMPORT: lda $100*6 (no literal '
  'in the window; R7)', LX,
  [(":ahok       jsr   ED_INIT                ;SH_EDIT, history\n",
    ":ahok       lda   $100*6\n"
    "            jsr   ED_INIT                ;SH_EDIT, history\n")],
  [('modules', 'NEW reference(s) to $0600 (lda abs) under START')]),
 ('T5g a LOCAL-label alias (:LOW equ $0200) read after ENV_IMPORT (R7)',
  LX,
  [(":ahok       jsr   ED_INIT                ;SH_EDIT, history\n",
    ":LOW        equ   $0200\n"
    ":ahok       ldy   :LOW\n"
    "            jsr   ED_INIT                ;SH_EDIT, history\n")],
  [('modules', 'NEW reference(s) to $0200 (ldy abs) under START')]),
 ('T5h a LABEL alias: LOWALIAS equ WINLBL, a label at $0300 (R7)', LX,
  [(":ahok       jsr   ED_INIT                ;SH_EDIT, history\n",
    "            dum   $0300\n"
    "WINLBL      ds    1\n"
    "            dend\n"
    "LOWALIAS    equ   WINLBL\n"
    ":ahok       ldy   LOWALIAS\n"
    "            jsr   ED_INIT                ;SH_EDIT, history\n")],
  [('modules', 'NEW reference(s) to $0300 (ldy abs) under START')]),
 ('T5i an instruction in a put .equ file (inc/readdir.equ; R7)', LX,
  [('inc/readdir.equ',
    "RD_STYPE_BLK equ  $0B       ;a block device (/dev/sNdM)\n",
    "RD_STYPE_BLK equ  $0B       ;a block device (/dev/sNdM)\n"
    "            lda   $0200\n")],
  [('modules', 'NEW reference(s) to $0200 (lda abs) under <top>')]),
 ('T5j an INDEXED base below the window: lda $01FF,y (R7)', LX,
  [(":ahok       jsr   ED_INIT                ;SH_EDIT, history\n",
    ":ahok       lda   $01FF,y\n"
    "            jsr   ED_INIT                ;SH_EDIT, history\n")],
  [('modules', 'NEW reference(s) to $01FF (lda abs,y) under START')]),
 # review 3, finding 1 and 4: executable bytes in DATA rows, and the
 # indirect-jmp lower bounds
 ('T5k a Data row that executes: hex AD,00,06 (= lda $0600) after ENV_IMPORT (R7)', LX,
  [(":ahok       jsr   ED_INIT                ;SH_EDIT, history\n",
    ":ahok       hex   AD,00,06\n"
    "            jsr   ED_INIT                ;SH_EDIT, history\n")],
  [('modules', 'NEW reference(s) to $0600 (data lda abs) under START')]),
 ('T5n the same bytes split across two Data rows (dfb $AD / dfb 0,6; R7)', LX,
  [(":ahok       jsr   ED_INIT                ;SH_EDIT, history\n",
    ":ahok       dfb   $AD\n"
    "            dfb   0,6\n"
    "            jsr   ED_INIT                ;SH_EDIT, history\n")],
  [('modules', 'NEW reference(s) to $0600 (data lda abs) under START')]),
 ('T5l jmp ($01FF): the pointer fetch reads $01FF/$0200 (R7)', LX,
  [(":ahok       jsr   ED_INIT                ;SH_EDIT, history\n",
    ":ahok       jmp   ($01FF)\n"
    "            jsr   ED_INIT                ;SH_EDIT, history\n")],
  [('modules', 'NEW reference(s) to $01FF (jmp (abs)) under START')]),
 ('T5m jmp ($0100,x): x=$FF reaches $0200 (R7)', LX,
  [(":ahok       jsr   ED_INIT                ;SH_EDIT, history\n",
    ":ahok       jmp   ($0100,x)\n"
    "            jsr   ED_INIT                ;SH_EDIT, history\n")],
  [('modules', 'NEW reference(s) to $0100 (jmp (abs,x)) under START')]),
 # review 4: opcodes hidden where the decoder does not look
 ('T5o a direct jmp into the operand byte of lda #$AD, then dfb 0,6 '
  '(mid-instruction entry; R7)', LX,
  [(":ahok       jsr   ED_INIT                ;SH_EDIT, history\n",
    ":ahok       jmp   :x+1\n"
    ":x          lda   #$AD\n"
    "            dfb   0,6\n"
    "            jsr   ED_INIT                ;SH_EDIT, history\n")],
  [('modules', '(enters mid-instruction/data) under START')]),
 ('T5p da $00AD / dfb $06 inline (an opcode in a word directive, entered '
  'by fallthrough; R7)', LX,
  [(":ahok       jsr   ED_INIT                ;SH_EDIT, history\n",
    ":ahok       da    $00AD\n"
    "            dfb   $06\n"
    "            jsr   ED_INIT                ;SH_EDIT, history\n")],
  [('modules', '(falls into da) under START')]),
 # review 5: a direct jump into the LOW (dead) copy of a segment byte
 ('T5q a jmp into the low copy of a da $00AD / dfb $06 hidden in segment 1 '
  '(review 5; R7)', LX,
  [(":ahok       jsr   ED_INIT                ;SH_EDIT, history\n",
    ":ahok       jsr   GOQ\n"
    "            jsr   ED_INIT                ;SH_EDIT, history\n"),
   ('src/bin/sh.s', "SH_SEG_BEG\n            put   shsgtrp.s\n",
    "SH_SEG_BEG\n"
    "            rts\n"
    "HIDDENQ     da    $00AD\n"
    "            dfb   $06\n"
    "GOQ         jmp   SH_SEG_LOW+HIDDENQ-SH_SEG_BEG\n"
    "            put   shsgtrp.s\n")],
  [('modules', '(enters mid-instruction/data) under GOQ')]),
 # review 2, finding 2: lr_r6 accepts the write by its EFFECTIVE routing
 # (RAMWRT with STORE80 off), not by RAMRD. The plant is a routine in
 # the process LC's first segment (fetched from LC RAM, so RAMRD does not
 # move the fetch; segment 2 has no 12 spare bytes) that clears RAMRD, writes $0600 with RAMWRT still aux and sets
 # RAMRD again: the shape of src/kernel/bankcopy.s copyout.
 ('T2k a first write to child $0600 BEFORE ENV_IMPORT with RAMWRT aux and '
  'RAMRD main (the kernel copyout shape; review 2 finding 2)', LX,
  [(IMPORT, "            jsr   KCOPYTOOTH\n" + IMPORT),
   ('src/bin/sh.s', "SH_SEG_BEG\n            put   shsgtrp.s\n",
    "SH_SEG_BEG\n"
    "KCOPYTOOTH  sta   $C002                  ;RAMRD main\n"
    "            lda   #$A5\n"
    "            sta   $0600                  ;RAMWRT still aux\n"
    "            sta   $C003                  ;RAMRD aux\n"
    "            rts\n"
    "            put   shsgtrp.s\n")],
  [('lr', ['lr_r5', 'lr_r6'], ['lr_r1'])]),
 # review 1, finding 2: the ratchet may not rise with the dead-copy
 # bases. TRAPTAB and ALI_NAMES up a page, and 256 low bytes added:
 # containment, high water and a derived budget would all move
 # together; the fixed ratchet plus the ALI_NAMES registration do not.
 ('T6 the paired move: TRAPTAB and ALI_NAMES up one page, plus 256 low '
  'bytes (the ratchet must not rise with them)', 'src/bin/sh.s',
  [("            dum   $7000\nTRAPTAB",
    "            dum   $7100\nTRAPTAB"),
   ("            dum   $6E78\n", "            dum   $6F78\n"),
   ("            put   ../../inc/mm.hw.equ\n            put   shsegi.s\n",
    "            ds    256\n            put   ../../inc/mm.hw.equ\n"
    "            put   shsegi.s\n")],
  [('modules', 'ALI_NAMES is $6F78')]),
]


def fail(tag, needle=None):
    return r'^\[%s\] FAIL: ' % tag + (
        '.*' + re.escape(needle) if needle else '')


def check(spec):
    kind = spec[0]
    if kind == 'modules':
        return T.Check(
            T.Invocation('python3 scripts/check_modules.py',
                         setup=('rm -f build/sh.bin',)),
            'aggregate',
            T.Aggregate(fail('check-modules', spec[1]),
                        'the gate prints one FAIL line per problem'))
    _, red, ctl = spec
    cases = red + ctl
    return T.Check(
        'python3 scripts/check_shedit.py text40 ' + ' '.join(cases),
        'namerows',
        T.Rows(red=['%s [text40]' % c for c in red],
               controls=['%s [text40]' % c for c in ctl]))


def tooth(name, fn, edits, specs):
    return T.Tooth(name, edits=[T.Edit(*(e if len(e) == 3 else (fn,) + tuple(e)))  # noqa
                                for e in edits],
                   checks=[check(s) for s in specs])


T.main('shlowring', [tooth(n, f, e, c) for n, f, e, c in SPECS],
       prep=T.Make('play-image'), artifacts=['build/sh.bin'])
