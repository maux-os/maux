*---------------------------------------------------------------
* egcomp.s -- host-driven test harness of egrep's COMPILER
* (src/bin/egrepcomp.s). Protocol: scripts/egrep_vec.py. Never
* in a shipping roster.
*
*   egcomp CASEFILE      (the file is read from the cwd/prefix)
*
* The case file is egrep_vec.compile_case_file()'s byte stream:
*   flags (bit0 -i, bit1 -x), npatterns, then per pattern
*   length + bytes ; a flags byte $FF ends the file.
* For each case the harness sets EG_ARENASZ = 24576 (the model's
* arena, so the stack-bound verdicts equal the model's), runs
* EGC_COMPILE and prints exactly egrep_vec.compile_expect():
*   OK plen nmemo rec L nruns ncls / P hex / C hex32.. / .
*   REFUSE message / .
* Lines end with $8D (maux text); hex is lowercase.
*
* The pattern text goes to PATAREA (PATAREASZ = 2560 bytes: the
* 255-word witness fits) -- NUL separated, as the driver does.
* The case file is read through a 255-byte buffer at RBUF, high
* in the arena, which the compiler's scratch (ARENA+13 KB)
* never reaches.
*---------------------------------------------------------------
            lst   off
            xc
            put   ../../inc/mm.procbank.equ
            put   ../../inc/sc.proc.equ
            put   ../../inc/sc.file.equ
            put   ../../inc/sc.fd.equ
            org   LOAD_BASE
            dsk   ../../build/egcomp.bin
            typ   $00

            put   ../../inc/zp.equ
            put   ../../inc/egrep.equ
HSP         equ   $A0                ;high-bit space
            put   ../../inc/stdio.equ
            put   ../../inc/startup.equ
            put   ../../inc/mli.equ

RBUF        equ   $BA00            ;case-file read buffer
ARENAMODEL  equ   24576            ;egrep_vec.ARENA_MODEL

START       lda   ARGC
            cmp   #2
            bcs   :have
            lda   #2
            jsr   EXIT
:have       lda   #1
            jsr   GETARG
            lda   #<PATHBUF
            sta   PTR1
            lda   #>PATHBUF
            sta   PTR1+1
            jsr   MKPATH
            lda   #<OPARM
            ldx   #>OPARM
            jsr   SC_OPEN
            bcc   :opened
            lda   #3
            jsr   EXIT
:opened     lda   OPARM_REF
            sta   RPARM_REF
            stz   BPOS
            stz   BLEN
*-- one case per iteration
:case       jsr   GETB
            bcs   :dj
            cmp   #$FF
            bne   :go
:dj         jmp   :done
:go         and   #3
            sta   EG_FLAGS
            jsr   GETB
            sta   EG_NPAT
            sta   NLEFT
            lda   #<PATAREA
            sta   PTR1
            lda   #>PATAREA
            sta   PTR1+1
:pat        lda   NLEFT
            beq   :compile
            dec   NLEFT
            jsr   GETB
            sta   PLEFT
:pb        lda   PLEFT
            beq   :pend
            dec   PLEFT
            jsr   GETB
            sta   (PTR1)
            jsr   INCP1
            bra   :pb
:pend       lda   #0
            sta   (PTR1)
            jsr   INCP1
            bra   :pat
:compile    lda   #<ARENAMODEL
            sta   EG_ARENASZ
            lda   #>ARENAMODEL
            sta   EG_ARENASZ+1
            jsr   EGC_COMPILE
            bcs   :refused
            jsr   REPORT
            jmp   :case
:refused    lda   PTR0             ;PTR0 -> the message
            sta   MSGP
            lda   PTR0+1
            sta   MSGP+1
            lda   #<REFTXT
            sta   PTR0
            lda   #>REFTXT
            sta   PTR0+1
            ldx   #FD_STDOUT
            jsr   PUTS
            lda   MSGP
            sta   PTR0
            lda   MSGP+1
            sta   PTR0+1
            ldx   #FD_STDOUT
            jsr   PUTS
            jsr   EOL
            jsr   DOT
            jmp   :case
:done       lda   OPARM_REF
            sta   CPARM_REF
            lda   #<CPARM
            ldx   #>CPARM
            jsr   SC_CLOSE
            lda   #0
            jsr   EXIT

INCP1       inc   PTR1
            bne   :r
            inc   PTR1+1
:r          rts

*-- GETB -- next byte of the case file; carry SET at EOF
GETB        ldx   BPOS
            cpx   BLEN
            bcc   :have
            lda   #<RPARM
            ldx   #>RPARM
            jsr   SC_READ
            bcs   :eof
            lda   RPARM_TRANS
            ora   RPARM_TRANS+1
            beq   :eof
            lda   RPARM_TRANS
            sta   BLEN
            stz   BPOS
            ldx   #0
:have       lda   RBUF,x
            inc   BPOS
            clc
            rts
:eof        sec
            rts

*-- output helpers (all to stdout)
EOL         lda   #$8D
            bra   OUT
DOT         lda   #"."
            jsr   OUT
            lda   #$8D
OUT         ldx   #FD_STDOUT
            jmp   PUTC
SPACE       lda   #HSP
            bra   OUT
HEXB        pha
            lsr   a
            lsr   a
            lsr   a
            lsr   a
            jsr   :nib
            pla
            and   #$0F
:nib        cmp   #10
            bcc   :dig
            adc   #$D6             ;carry set: 10 -> $E1 ('a')
            bra   OUT
:dig        ora   #$B0
            bra   OUT
NUM16       sta   U2DEC_VAL        ;A = lo, X = hi
            stx   U2DEC_VAL+1
            ldx   #FD_STDOUT
            jmp   PRNUM
NUM8        ldx   #0
            bra   NUM16

*-- REPORT -- the OK block
REPORT      lda   #<OKTXT
            sta   PTR0
            lda   #>OKTXT
            sta   PTR0+1
            ldx   #FD_STDOUT
            jsr   PUTS
            lda   EG_PLEN
            ldx   EG_PLEN+1
            jsr   NUM16
            jsr   SPACE
            lda   EG_NMEMO
            jsr   NUM8
            jsr   SPACE
            lda   EG_REC
            ldx   EG_REC+1
            jsr   NUM16
            jsr   SPACE
            lda   EG_L
            ldx   EG_L+1
            jsr   NUM16
            jsr   SPACE
            lda   EG_NRUNS
            jsr   NUM8
            jsr   SPACE
            lda   EG_NCLS
            jsr   NUM8
            jsr   EOL
            lda   #"P"             ;"P "
            jsr   OUT
            jsr   SPACE
            lda   #<PROG
            sta   PTR1
            lda   #>PROG
            sta   PTR1+1
            lda   EG_PLEN
            sta   CNT
            lda   EG_PLEN+1
            sta   CNT+1
:pl         lda   CNT
            ora   CNT+1
            beq   :pdone
            lda   (PTR1)
            jsr   HEXB
            jsr   INCP1
            lda   CNT
            bne   :c0
            dec   CNT+1
:c0         dec   CNT
            bra   :pl
:pdone      jsr   EOL
            lda   #<CLASSTAB
            sta   PTR1
            lda   #>CLASSTAB
            sta   PTR1+1
            lda   EG_NCLS
            sta   CNT
:cl         lda   CNT
            beq   :cdone
            dec   CNT
            lda   #"C"             ;"C "
            jsr   OUT
            jsr   SPACE
            ldy   #0
:cb         sty   YSAVE
            lda   (PTR1),y
            jsr   HEXB
            ldy   YSAVE
            iny
            cpy   #16
            bcc   :cb
            clc
            lda   PTR1
            adc   #16
            sta   PTR1
            bcc   :c1
            inc   PTR1+1
:c1         jsr   EOL
            bra   :cl
:cdone      jmp   DOT

BPOS        dfb   0
BLEN        dfb   0
NLEFT       dfb   0
PLEFT       dfb   0
YSAVE       dfb   0
CNT         dfb   0,0
MSGP        dfb   0,0
OKTXT      asc   "OK "
            dfb   0
REFTXT      asc   "REFUSE "
            dfb   0

OPARM       dfb   OPEN_RO
            da    PATHBUF
            da    $0000
OPARM_REF   dfb   0
RPARM       dfb   PCOUNT_READ
RPARM_REF   dfb   0
            da    RBUF
            da    255
RPARM_TRANS da    0
CPARM       dfb   PCOUNT_CLOSE
CPARM_REF   dfb   0

            put   ../bin/egrepcomp.s
            put   ../bin/egrepcomp2.s

            put   ../liba/string.s
            put   ../liba/mli.s
            put   ../liba/stdio.s
            put   ../liba/stdiofl.s
            put   ../liba/print.s
            put   ../liba/num.s
            put   ../liba/argv.s
            put   ../liba/getopt.s
            put   ../liba/syscalls.s
            put   ../liba/libabss.s

            put   ../bin/egrepbss.s
