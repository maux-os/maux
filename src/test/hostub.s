*---------------------------------------------------------------
* hostub.s -- TEST-ONLY child for the grep -E / -P hand-off
* gates (EGREP stream, docs/EGREP-B1-DESIGN.md section 9).
* Staged as /bin/egrep on the hand-off test image only; never in
* a roster that ships.
*
* It prints what a hand-off must deliver, one item per line:
*   A:<each argv word>      (argv[0] included)
*   E:<each NAME=VALUE>     (the environment, in order)
* then acts on the LAST argv word:
*   SLEEP  sleeps ten minutes (a child to signal; it installs no
*          handler, so TERM/INT take their DEFAULT or INHERITED
*          disposition and the wait status shows which)
*   NAP    sleeps two seconds, then exits 5 (a child that exits
*          while the wrapper is alive)
*   EXIT3  exits 3
*   CAT    copies stdin to stdout until EOF (stdin from a
*   file/pipe) FD3    reports whether fd 3 is open
*   ("fd3:open"/"fd3:closed")
*   (any other word: exits 0). Always prints one line
*   "ERR:hostub" to stderr, so a gate can see whether fd 2 was
*   redirected.
*
* Uses ONLY liba.
*---------------------------------------------------------------
            lst   off
            xc
            put   ../../inc/mm.procbank.equ
            put   ../../inc/sc.proc.equ
            put   ../../inc/sc.file.equ
            put   ../../inc/sc.fd.equ
            org   LOAD_BASE
            dsk   ../../build/hostub.bin
            typ   $00

            put   ../../inc/zp.equ
            put   ../../inc/stdio.equ
            put   ../../inc/startup.equ
            put   ../../inc/mli.equ

START       stz   HS_I
:argl       lda   HS_I
            cmp   ARGC
            bcs   :argdone
            lda   #<PFXA
            sta   PTR0
            lda   #>PFXA
            sta   PTR0+1
            ldx   #FD_STDOUT
            jsr   PUTS
            lda   HS_I
            jsr   GETARG
            ldx   #FD_STDOUT
            jsr   PUTS
            lda   #$8D
            ldx   #FD_STDOUT
            jsr   PUTC
            inc   HS_I
            bra   :argl
:argdone    stz   HS_I
:envl       lda   HS_I
            jsr   ENVNTH
            bcs   :envdone
            lda   #<PFXE
            sta   PTR0
            lda   #>PFXE
            sta   PTR0+1
            ldx   #FD_STDOUT
            jsr   PUTS
            lda   PTR1
            sta   PTR0
            lda   PTR1+1
            sta   PTR0+1
            ldx   #FD_STDOUT
            jsr   PUTS
            lda   #$8D
            ldx   #FD_STDOUT
            jsr   PUTC
            inc   HS_I
            bra   :envl
:envdone    lda   #<ERRMSG
            sta   PTR0
            lda   #>ERRMSG
            sta   PTR0+1
            ldx   #FD_STDERR
            jsr   PUTS
            lda   ARGC
            sec
            sbc   #1
            jsr   GETARG                   ;PTR0 = the last word
            ldy   #0
            lda   (PTR0),y
            cmp   #"S"                     ;'S' SLEEP
            beq   :sleep
            cmp   #"N"                     ;'N' NAP
            beq   :nap
            cmp   #"E"                     ;'E' EXIT3
            beq   :exit3
            cmp   #"C"                     ;'C' CAT
            beq   :cat
            cmp   #"F"                     ;'F' FD3
            beq   :fd3
            lda   #0
            jsr   EXIT
:cat        ldx   #FD_STDIN
            jsr   GETC
            bcs   :catdone
            ldx   #FD_STDOUT
            jsr   PUTC
            bra   :cat
:catdone    lda   #0
            jsr   EXIT
:fd3        lda   #3
            jsr   SC_FDSTAT
            lda   #<OPENMSG
            ldx   #>OPENMSG
            bcc   :f3
            lda   #<CLOSEDMSG
            ldx   #>CLOSEDMSG
:f3         sta   PTR0
            stx   PTR0+1
            ldx   #FD_STDOUT
            jsr   PUTS
            lda   #0
            jsr   EXIT
:exit3      lda   #3
            jsr   EXIT
:nap        lda   #<120                    ;two seconds of ticks
            ldx   #>120
            bra   :nap2
:sleep      lda   #<36000                  ;ten minutes
            ldx   #>36000
:nap2       sta   HS_N
            stx   HS_N+1
            jsr   SIO_FLUSHALL             ;make the output
                                           ;visible
            lda   #<TICKBUF
            sta   PTR0
            lda   #>TICKBUF
            sta   PTR0+1
            jsr   SC_TICK
            bcs   :done
            clc
            lda   TICKBUF+1
            adc   HS_N
            sta   TARGET
            lda   TICKBUF+2
            adc   HS_N+1
            sta   TARGET+1
            lda   TICKBUF+3
            adc   #0
            sta   TARGET+2
            lda   TICKBUF+4
            adc   #0
            sta   TARGET+3
            lda   #<TARGET
            ldx   #>TARGET
            jsr   SC_SLPUNTIL
            lda   HS_N
            cmp   #<120
            bne   :done
            lda   #5
            jsr   EXIT
:done       lda   #0
            jsr   EXIT

PFXA        asc   "A:"
            dfb   0
PFXE        asc   "E:"
            dfb   0
ERRMSG      asc   "ERR:hostub"
            dfb   $8D,0
OPENMSG     asc   "fd3:open"
            dfb   $8D,0
CLOSEDMSG   asc   "fd3:closed"
            dfb   $8D,0

            put   ../liba/string.s
            put   ../liba/mli.s
            put   ../liba/stdio.s
            put   ../liba/stdiofl.s
            put   ../liba/print.s
            put   ../liba/argv.s
            put   ../liba/env.s
            put   ../liba/syscalls.s
            put   ../liba/syscallp.s
            put   ../liba/syssleep.s
            put   ../liba/libabss.s

            dum   LIBA_BSSEND
HS_I        ds    1
HS_N        ds    2
TICKBUF     ds    5
TARGET      ds    4
            err   */$BF00
            dend
