*---------------------------------------------------------------
* egstk.s -- host-driven STACK harness of egrep's compiler
* (design section 3; gate scripts/check_egrep_stack.py).
* Never in a shipping roster.
*
*   egstk CASEFILE   (an egcomp case file, egrep_vec.py)
*
* For each case the harness fills the process's hardware stack
* page from $0100 up to and including the slot the next JSR
* uses ($0100+S) with a POISON byte, runs EGC_COMPILE, and scans
* the page from $0100 upward for the first byte that is not the
* poison: the lowest address the compile (and any IRQ that hit
* it) touched. Two passes with different poisons ($A5, $5A) so
* a store of the poison value itself cannot hide. Output, one
* line per case (maux text, lines end $8D):
*     ST <S> <low1> <low2> <R>
* S = the stack pointer at the JSR (hex byte), low1/low2 = the
* low byte of the lowest touched address per pass, R = 0
* compiled, 1 refused. The fill is INLINE (no JSR between fill
* and compile) so the harness never pushes below S itself.
*---------------------------------------------------------------
            lst   off
            xc
            put   ../../inc/mm.procbank.equ
            put   ../../inc/sc.proc.equ
            put   ../../inc/sc.file.equ
POISBYTE    equ   $A5                ;stack poison value
HSP         equ   $A0                ;high-bit space
            put   ../../inc/sc.fd.equ
            org   LOAD_BASE
            dsk   ../../build/egstk.bin
            typ   $00

            put   ../../inc/zp.equ
            put   ../../inc/egrep.equ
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
:pb         lda   PLEFT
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
            lda   #POISBYTE
            sta   POIS
            stz   PASSN
*-- fill $0100..$0100+S with POIS, compile, scan: INLINE
:pass       tsx
            stx   SAVS
            ldy   #0
            lda   POIS
:fill       sta   $0100,y
            cpy   SAVS
            beq   :filled
            iny
            bra   :fill
:filled     jsr   EGC_COMPILE
            lda   #0
            rol   a
            sta   REFUSED
            ldy   #0
:scan       lda   $0100,y
            cmp   POIS
            bne   :found
            iny
            cpy   SAVS
            bcc   :scan
:found      ldx   PASSN
            tya
            sta   LOW1,x
            inx
            stx   PASSN
            lda   #$5A
            sta   POIS
            cpx   #2
            bcc   :pass
*-- report
            lda   #<STTXT
            sta   PTR0
            lda   #>STTXT
            sta   PTR0+1
            ldx   #FD_STDOUT
            jsr   PUTS
            lda   SAVS
            jsr   HEXB
            jsr   SPACE
            lda   LOW1
            jsr   HEXB
            jsr   SPACE
            lda   LOW1+1
            jsr   HEXB
            jsr   SPACE
            lda   REFUSED
            ora   #$B0
            jsr   OUT
            jsr   EOL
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

BPOS        dfb   0
BLEN        dfb   0
NLEFT       dfb   0
PLEFT       dfb   0
POIS        dfb   0
PASSN       dfb   0
SAVS        dfb   0
REFUSED     dfb   0
LOW1        dfb   0,0
STTXT       dfb   $D3,$D4,$A0              ;"ST " (high bit)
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
