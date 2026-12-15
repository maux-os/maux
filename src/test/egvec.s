*---------------------------------------------------------------
* egvec.s -- host-driven test harness for egrep's matcher.
* Protocol: scripts/egrep_vec.py ("egvec CASEFILE"). Reads the
* case file record by record (0 END, 1 PROGRAM, 2 LINE), runs
* src/bin/egrepeng.s and prints one result line per LINE record:
*     <S|N|E1|E2> <steps> <high> <redo> <M|P>
* Never in a shipping roster.
*---------------------------------------------------------------
            lst   off
            xc
            put   ../../inc/mm.procbank.equ
            put   ../../inc/sc.proc.equ
            put   ../../inc/sc.file.equ
            put   ../../inc/sc.fd.equ
            org   LOAD_BASE
            dsk   ../../build/egvec.bin
            typ   $00

            put   ../../inc/zp.equ
            put   ../../inc/egrep.equ
HSP         equ   $A0                ;high-bit space
            put   ../../inc/stdio.equ
            put   ../../inc/startup.equ
            put   ../../inc/mli.equ

HP          equ   $60              ;2 destination pointer
HN          equ   $62              ;2 byte count
HV          equ   $64              ;3 value being printed
HT          equ   $67              ;3 trial subtraction
HD          equ   $6A              ;1 digit
HZ          equ   $6B              ;1 printed-a-digit flag
HXS         equ   $6C              ;1 saved X
HL          equ   $6D              ;1 line length
HM          equ   $6E              ;1 program mode byte

START       lda   ARGC
            cmp   #2
            bcs   :havearg
            lda   #2
            jsr   EXIT
:havearg    lda   #1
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
            lda   #2
            jsr   EXIT
:opened     lda   OPARM_REF
            sta   RPARM_REF
            stz   HPOS
            stz   HLEN
MAINLP      jsr   GETB
            bcs   FINISH
            cmp   #1
            beq   DOPROG
            cmp   #2
            bne   FINISH
            jmp   DOLINE
FINISH      lda   #0
            jsr   EXIT

*-- PROGRAM record
DOPROG      jsr   GETB
            sta   HM
            jsr   GETB
            sta   EG_KSTEPS
            jsr   GETB
            sta   EG_KSTEPS+1
            jsr   GETB
            sta   EG_STKCAP
            jsr   GETB
            sta   EG_STKCAP+1
            jsr   GETB                  ;classes (<= 16)
            pha
            lsr   a
            lsr   a
            lsr   a
            lsr   a
            sta   HN+1
            pla
            asl   a
            asl   a
            asl   a
            asl   a
            sta   HN                    ;n*16 as 16 bits
            lda   #<CLASSTAB
            sta   HP
            lda   #>CLASSTAB
            sta   HP+1
            jsr   RDN
            jsr   GETB                  ;program length
            sta   HN
            jsr   GETB
            sta   HN+1
            lda   #<PROG
            sta   HP
            lda   #>PROG
            sta   HP+1
            jsr   RDN
            jsr   GETB
            sta   EG_NMEMO
            lda   #0
            sta   EG_ARENASZ
            lda   #$60
            sta   EG_ARENASZ+1          ;24576 = model arena
            lda   HM
            and   #1
            sta   EG_FORCEMEMO
            jsr   EGE_SETUP
            jmp   MAINLP

*-- LINE record
DOLINE      jsr   GETB
            sta   HL
            sta   HN
            jsr   GETB
            sta   HN+1
            lda   #<MATCHBUF
            sta   HP
            lda   #>MATCHBUF
            sta   HP+1
            jsr   RDN
            lda   HL
            sta   EG_LEN
            jsr   EGE_RUN
            bcs   :err
            lda   #"S"                  ;'S'
            jsr   PCH
            bra   :stats
:err        cmp   #EGE_NOMATCH
            bne   :e
            lda   #"N"                  ;'N'
            jsr   PCH
            bra   :stats
:e          pha
            lda   #"E"                  ;'E'
            jsr   PCH
            pla
            ora   #$B0
            jsr   PCH
:stats      lda   #HSP
            jsr   PCH
            lda   EG_STEPS
            sta   HV
            lda   EG_STEPS+1
            sta   HV+1
            lda   EG_STEPS+2
            sta   HV+2
            jsr   PRD24
            lda   #HSP
            jsr   PCH
            lda   EG_HIGH
            sta   U2DEC_VAL
            lda   EG_HIGH+1
            sta   U2DEC_VAL+1
            ldx   #FD_STDOUT
            jsr   PRNUM
            lda   #HSP
            jsr   PCH
            lda   EG_REDO
            ora   #$B0
            jsr   PCH
            lda   #HSP
            jsr   PCH
            lda   EG_MODE
            bne   :m
            lda   #"P"                  ;'P'
            bra   :pm
:m          lda   #"M"                  ;'M'
:pm         jsr   PCH
            lda   #$8D
            jsr   PCH
            jmp   MAINLP

PCH         ldx   #FD_STDOUT
            jmp   PUTC

*-- RDN: read HN bytes into (HP)
RDN         lda   HN
            ora   HN+1
            beq   :done
            jsr   GETB
            bcs   :done
            sta   (HP)
            inc   HP
            bne   :c
            inc   HP+1
:c          lda   HN
            bne   :d
            dec   HN+1
:d          dec   HN
            bra   RDN
:done       rts

*-- PRD24: HV as decimal (leading zeros suppressed)
PRD24       ldx   #0
            stz   HZ
:dig        stz   HD
:sub        sec
            lda   HV
            sbc   P10,x
            sta   HT
            lda   HV+1
            sbc   P10+1,x
            sta   HT+1
            lda   HV+2
            sbc   P10+2,x
            bcc   :done
            sta   HV+2
            lda   HT+1
            sta   HV+1
            lda   HT
            sta   HV
            inc   HD
            bra   :sub
:done       lda   HD
            bne   :emit
            lda   HZ
            bne   :emit
            cpx   #21
            bne   :skip
:emit       lda   #1
            sta   HZ
            lda   HD
            ora   #$B0
            stx   HXS
            jsr   PCH
            ldx   HXS
:skip       inx
            inx
            inx
            cpx   #24
            bne   :dig
            rts
P10         dfb   $80,$96,$98
            dfb   $40,$42,$0F
            dfb   $A0,$86,$01
            dfb   $10,$27,$00
            dfb   $E8,$03,$00
            dfb   $64,$00,$00
            dfb   $0A,$00,$00
            dfb   $01,$00,$00

*-- GETB: next case-file byte. Carry set = EOF.
GETB        ldx   HPOS
            cpx   HLEN
            bcc   :have
            jsr   REFILL
            bcs   :eof
            ldx   HPOS
:have       lda   CBUF,x
            inc   HPOS
            clc
            rts
:eof        sec
            rts

REFILL      lda   #<RPARM
            ldx   #>RPARM
            jsr   SC_READ
            bcs   :eof
            lda   RPARM_TRANS
            ora   RPARM_TRANS+1
            beq   :eof
            lda   RPARM_TRANS
            sta   HLEN
            stz   HPOS
            clc
            rts
:eof        sec
            rts

HPOS        dfb   0
HLEN        dfb   0

OPARM       dfb   OPEN_RO
OPARM_PATH  da    PATHBUF
OPARM_IOBUF da    $0000
OPARM_REF   dfb   0

RPARM       dfb   PCOUNT_READ
RPARM_REF   dfb   0
RPARM_BUF   da    CBUF
RPARM_REQ   da    255
RPARM_TRANS da    0

            put   ../bin/egrepeng.s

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
