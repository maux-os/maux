*---------------------------------------------------------------
* proshimlc.s -- LC probe tenant (SH-DEFECTS-2026-10-20 #10,
* gated by the lc leg of scripts/check_proshim.py). A hand-
* written ProDOS 8 .SYSTEM program, run as
* `proshim /mnt/MAUX/SHIM/LCTOY.SYSTEM`.
*
* Marks the $D800 of the two $D000 groups ($C083 side = $A1,
* $C08B side = $B2) and plants two inline-call stubs in them:
* at $D400 a valid `JSR $BF00 / GET_TIME` on the $C083 side
* (cmd byte $00 on the $C08B side), at $D500 the mirror image.
* Then for each row it selects a state (switch read twice),
* calls the MLI through the shim page and reports what the
* hardware says AFTER the return:
*   <row> <RES> C011=xx D800=xx C012=xx
* Rows: $C083/$C08B x {GET_TIME, GET_FILE_INFO (the PASS-
* THROUGH road)}; $C081/$C089 (ROM read in each group); the
* $D400/$D500 stubs (the inline bytes are fetched from the
* tenant's own group -- the ENTRY selection). Last, ZPFF: $FF
* written $5A, one MLI call, $FF read back (SH-DEFECTS
* 2026-10-20 item 11).
*---------------------------------------------------------------
            lst   off
            xc
            org   $2000
            dsk   ../../build/proshim-lc.bin
            typ   $FF
            put   ../../inc/mm.hw.equ

TMLI        equ   $BF00
COUT        equ   $FDED
CROUT       equ   $FD8E
PRBYTE      equ   $FDDA
NROWS       equ   8

START       jsr   PRINT
            asc   'LCNAMES',0D,00
* -- mark the two groups and plant the stubs (write-enable
* -- each, store, move on). $C083 side first --
            lda   LCBANK1_RAM
            lda   LCBANK1_RAM
            lda   #$21
            sta   $D800
            ldx   #6
:p83        lda   STUBOK,x
            sta   $D400,x
            lda   STUBBAD,x
            sta   $D500,x
            dex
            bpl   :p83
            lda   LCBANK2_RAM
            lda   LCBANK2_RAM
            lda   #$32
            sta   $D800
            ldx   #6
:p8b        lda   STUBBAD,x
            sta   $D400,x
            lda   STUBOK,x
            sta   $D500,x
            dex
            bpl   :p8b
* -- the rows --
            ldx   #0
:next       stx   XSAVE
            lda   SWTAB,x
            sta   SWSEL+1
            sta   SWSEL+4
            lda   CMDTAB,x
            sta   CMDSEL
            lda   PARMLO,x
            sta   PARMSEL
            lda   PARMHI,x
            sta   PARMSEL+1
            lda   CALLLO,x
            sta   CALLSEL+1
            lda   CALLHI,x
            sta   CALLSEL+2
            jsr   PROBE
            ldx   XSAVE
            jsr   REPORT
            ldx   XSAVE
            inx
            cpx   #NROWS
            bcc   :next
* -- ZPFF: is zero page $FF the tenant's across an MLI call? --
            lda   LCBANK1_RAM
            lda   LCBANK1_RAM
            lda   #$5A
            sta   $FF
            jsr   MSTUB
            lda   $FF
            sta   ZPFF
            jsr   PRINT
            asc   'ZPFF 5A=',00
            lda   ZPFF
            jsr   PRBYTE
            jsr   CROUT
            jsr   PRINT
            asc   'BYE',0D,00
            lda   #0
            sta   QPARM
            jsr   TMLI
            dfb   $65
            da    QPARM
            brk
            brk

* PROBE -- select the state, call, capture. The selection and
* the capture run below the call so the shim page is the only
* thing between them. The call is a JSR to MSTUB (main RAM)
* or to a stub inside a $D000 group.
PROBE
SWSEL       lda   LCBANK1_RAM          ;operand lo patched
            lda   LCBANK1_RAM
CALLSEL     jsr   MSTUB                ;operand patched
            php
            sta   RES
            lda   RDLCBNK2
            sta   C011
            lda   $D800
            sta   D800
            lda   RDLCRAM
            sta   C012
            plp
            rts

MSTUB       jsr   TMLI
CMDSEL      dfb   $82
PARMSEL     da    NOPARM
            rts

* REPORT -- X = row. Restore a RAM-read state first so the
* monitor prints; the captured cells are in main RAM.
REPORT      lda   LCBANK1_RAM
            lda   LCBANK1_RAM
            txa
            asl
            asl
            asl
            tay
            ldx   #8
:nm         lda   NAMETAB,y
            ora   #$80
            jsr   COUT
            iny
            dex
            bne   :nm
            jsr   PRINT
            asc   ' ',00
            lda   RES
            jsr   PRBYTE
            jsr   PRINT
            asc   ' C011=',00
            lda   C011
            jsr   PRBYTE
            jsr   PRINT
            asc   ' D800=',00
            lda   D800
            jsr   PRBYTE
            jsr   PRINT
            asc   ' C012=',00
            lda   C012
            jsr   PRBYTE
            jmp   CROUT

PRINT       sta   PRSAVE
            pla
            sta   PRLD+1
            pla
            sta   PRLD+2
            ldy   #1
PRLD        lda   $FFFF,y
            beq   :end
            ora   #$80
            jsr   COUT
            iny
            bne   PRLD
:end        tya
            clc
            adc   PRLD+1
            sta   PRLD+1
            lda   PRLD+2
            adc   #0
            pha
            lda   PRLD+1
            pha
            lda   PRSAVE
            rts

PRSAVE      dfb   0
XSAVE       dfb   0
RES         dfb   0
C011        dfb   0
D800        dfb   0
C012        dfb   0
QPARM       dfb   0
NOPARM      dfb   0
GFPARM      dfb   10
            da    NOPATH
            ds    15
NOPATH      dfb   4
            asc   '/NOP'
ZPFF        dfb   0
SWTAB       dfb   <LCBANK1_RAM,<LCBANK1_RAM
            dfb   <LCBANK2_RAM,<LCBANK2_RAM
            dfb   <LCBANK1_RW,<LCBANK2_RW
            dfb   <LCBANK1_RAM,<LCBANK2_RAM
CMDTAB      dfb   $82,$C4,$82,$C4,$82,$82,$82,$82
PARMLO      dfb   <NOPARM,<GFPARM,<NOPARM,<GFPARM
            dfb   <NOPARM,<NOPARM,<NOPARM,<NOPARM
PARMHI      dfb   >NOPARM,>GFPARM,>NOPARM,>GFPARM
            dfb   >NOPARM,>NOPARM,>NOPARM,>NOPARM
CALLLO      dfb   <MSTUB,<MSTUB,<MSTUB,<MSTUB
            dfb   <MSTUB,<MSTUB,$00,$00
CALLHI      dfb   >MSTUB,>MSTUB,>MSTUB,>MSTUB
            dfb   >MSTUB,>MSTUB,$D4,$D5
* JSR $BF00 / GET_TIME / NOPARM / RTS, and the same with a
* bad command byte ($00 -> MLI error $01)
STUBOK      dfb   $20,$00,$BF,$82,<NOPARM,>NOPARM,$60
STUBBAD     dfb   $20,$00,$BF,$00,<NOPARM,>NOPARM,$60
NAMETAB     asc   'C083 TIM'
            asc   'C083 GFI'
            asc   'C08B TIM'
            asc   'C08B GFI'
            asc   'C081 ROM'
            asc   'C089 ROM'
            asc   'C083 D4S'
            asc   'C08B D5S'
