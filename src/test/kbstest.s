*---------------------------------------------------------------
* kbstest.s -- check-kbstore's client (docs/KBANK.md sec 11.8):
* a raw SYS_BSTORE driver. Test only: it is NOT in liba and
* does not link it; src/test may name the gate and SYS_*
* (check-userland scans src/bin only).
*
* It sits in a loop on the mailbox at $0A00 and does what the
* gate pokes there, so the gate can aim any parm block at any
* address in the process bank (the refusal rows need that):
*   GO ($0A00)   nonzero starts a command; the client clears it
*   DONE ($0A01) the client sets 1 when the command is finished
*   CMD ($0A02)  0 one call: A/X = PTR ($0A03), Y = SYS_BSTORE;
*                  RA/RX/RY/RP ($0A05-$0A08) take A, X, Y and P
*                  as they came back (X and Y must be unchanged)
*                1 WRITE pages 0..NP-1 ($0A09) of a pattern
*                2 READ them back and compare
*                  MISS ($0A0B) mismatching pages, FIRST ($0A0D)
*                  the first, ERR ($0A0F) a call's error code
* The one `jsr $FF00` is in DOCALL; the gate reads the cycles
* between that instruction and the one after it.
*---------------------------------------------------------------
            lst   off
            xc
            put   ../../inc/mm.procbank.equ
            put   ../../inc/sc.proc.equ
            org   LOAD_BASE
            dsk   ../../build/kbstest.bin
            typ   $00

GO          equ   $0A00
DONE        equ   $0A01
CMD         equ   $0A02
PTR         equ   $0A03
RA          equ   $0A05
RX          equ   $0A06
RY          equ   $0A07
RP          equ   $0A08
NP          equ   $0A09
MISS        equ   $0A0B
FIRST       equ   $0A0D
ERR         equ   $0A0F
PG          equ   $0A10
SALT        equ   $0A12
PARM        equ   $0B20
BUFW        equ   $2000
BUFR        equ   $2100
PW          equ   $F0              ;zp pointer, write buffer
PR          equ   $F2              ;zp pointer, read buffer

START       lda   GO
            beq   START
            stz   GO
            stz   DONE
            lda   CMD
            beq   :single
            cmp   #1
            beq   :wr
            jmp   READALL
:wr         jmp   WRITEALL
:single     lda   PTR
            ldx   PTR+1
            jsr   DOCALL
            jmp   FINISH

DOCALL      ldy   #SYS_BSTORE
            jsr   $FF00
            sta   RA
            stx   RX
            sty   RY
            php
            pla
            sta   RP
            rts

FINISH      lda   #1
            sta   DONE
            jmp   START

* -- parm = (op A, page PG, buffer page X); returns the DOCALL
* -- result with carry set on an error.
CALLP       sta   PARM
            lda   PG
            sta   PARM+1
            lda   PG+1
            sta   PARM+2
            stx   PARM+3
            lda   #<PARM
            ldx   #>PARM
            jsr   DOCALL
            lda   RP
            lsr
            rts

* -- pattern for page PG into the page at PW: byte i is
* -- (i + plo) eor phi eor $A5 eor SALT ($0A12).
FILLPAT     ldy   #0
:lp         tya
            clc
            adc   PG
            eor   PG+1
            eor   #$A5
            eor   SALT
            sta   (PW),y
            iny
            bne   :lp
            rts

WRITEALL    stz   PG
            stz   PG+1
            stz   ERR
            lda   #<BUFW
            sta   PW
            lda   #>BUFW
            sta   PW+1
:next       lda   PG
            cmp   NP
            bne   :go
            lda   PG+1
            cmp   NP+1
            beq   :done
:go         jsr   FILLPAT
            lda   #3
            ldx   #>BUFW
            jsr   CALLP
            bcs   :bad
            inc   PG
            bne   :next
            inc   PG+1
            bra   :next
:bad        lda   RA
            sta   ERR
:done       jmp   FINISH

READALL     stz   PG
            stz   PG+1
            stz   ERR
            stz   MISS
            stz   MISS+1
            lda   #$FF
            sta   FIRST
            sta   FIRST+1
            lda   #<BUFW
            sta   PW
            lda   #>BUFW
            sta   PW+1
            lda   #<BUFR
            sta   PR
            lda   #>BUFR
            sta   PR+1
:next       lda   PG
            cmp   NP
            bne   :go
            lda   PG+1
            cmp   NP+1
            beq   :done
:go         jsr   FILLPAT
            lda   #2
            ldx   #>BUFR
            jsr   CALLP
            bcs   :bad
            ldy   #0
:cmp        lda   (PW),y
            cmp   (PR),y
            bne   :miss
            iny
            bne   :cmp
            bra   :adv
:miss       lda   FIRST+1
            cmp   #$FF
            bne   :cnt
            lda   PG
            sta   FIRST
            lda   PG+1
            sta   FIRST+1
:cnt        inc   MISS
            bne   :adv
            inc   MISS+1
:adv        inc   PG
            bne   :next
            inc   PG+1
            bra   :next
:bad        lda   RA
            sta   ERR
:done       jmp   FINISH
