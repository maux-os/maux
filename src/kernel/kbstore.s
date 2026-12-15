*---------------------------------------------------------------
* kbstore.s -- KBANK: the REAL SYS_BSTORE (docs/KBANK.md),
* PLAY-ONLY. src/test/playtest.s puts this file; every other
* kernel manifest puts kbstores.s, its stub twin (the same
* real/stub module choice as procdev.s / procdevs.s, KSPACE3
* sec 5). Both define PRC_BSTORE, KBS_INIT and KBS_FREEALL, so
* process.s (PRC_INIT), process2.s (PRC_REAP_ONE) and kdisp.s
* link in every image. LZ_HELD is hoisted into inc/mm.annex.equ
* so this file and lazyfree.s name ONE definition (it used to
* be an equ in lazyfree.s, put after the modules that need it).
*---------------------------------------------------------------
*---------------------------------------------------------------
* PRC_BSTORE -- SYS_BSTORE (27, docs/KBANK.md): 256-byte pages
* between a process and RamWorks banks the kernel allocates to
* it. A/X = a 6-byte parm block: +0 op (0 INFO, 1 GROW, 2 READ,
* 3 WRITE, 4 RELEASE), +1/+2 page, +3 bufpage, +4 owned and +5
* avail (OUT, every successful op). The return patches only A
* and carry, so the counts ride in the parm block.
*
* A store page p lives in the owner's k-th bank (k = p div 190)
* at $0200 + (p mod 190) * 256: BankCopy reaches a bank only
* through COPYIN/COPYOUT_ENTRY, which govern $0200-$BFFF.
* KBS_OWNER[b] is the owning pid (0 = not a store bank) and
* KBS_ORD[b] the bank's index in its owner's store, both indexed
* by BANK NUMBER -- valid while banks are 2-15 (PRC_INIT).
* Every check precedes BankCopy, so a refusal writes no bank.
* A store bank is never tagged (it never passes PRC_FREE_BANK),
* so LZ_RECLAIM cannot take it.
*---------------------------------------------------------------
KBS_INVAL   lda   #ERR_INVAL           ;the early checks' exit
            jsr   PRC_FAIL_A
KBS_RTS     rts
PRC_BSTORE
            lda   K_PARMHI             ;the 6-byte span must lie
            cmp   #>$0200              ;in $0200-$BEFF, checked
            bcc   KBS_INVAL            ;on the pointer as passed
            lda   K_PARMLO
            clc
            adc   #5
            lda   K_PARMHI
            adc   #0
            sta   KBS_E                ;high byte of P+5
            cmp   #>$BF00
            bcs   KBS_INVAL
            lda   #6
            jsr   PCPI_CALLPARM
            bcs   KBS_RTS
            jsr   KBS_COUNT
            sta   KBS_N
            stz   KBS_RET
            lda   PRC_PARM
            bne   :notinfo
            jmp   KBS_DONE             ;0 INFO
:notinfo    cmp   #5
            bcs   KBS_INVAL
            cmp   #4
            beq   :release
            cmp   #1
            beq   :grow
            bra   :rw
:release    lda   K_CURPID
            jsr   KBS_FREEALL
            sta   KBS_RET
            stz   KBS_N
            jmp   KBS_DONE
:grow       stz   LZ_WANT              ;never a warm hit
            jsr   PRC_ALLC_BANK
            bcs   KBS_RTS              ;ERR_NOMEM already set
            tax
            lda   KBS_OWNER,x
            bne   :dbl                 ;allocator and table
            lda   K_CURPID             ;disagree: do not
            sta   KBS_OWNER,x          ;double-own
            lda   KBS_N
            sta   KBS_ORD,x
            inc   KBS_N
            lda   KBS_N
            sta   KBS_RET
            jmp   KBS_DONE
:dbl        txa
            jsr   PRC_PUSH_BANK
:iv         bra   KBS_INVAL
:rw         lda   PRC_PARM+3           ;READ/WRITE: bufpage must
            cmp   #>$0200              ;be $02-$BE and miss the
            bcc   :iv            ;pages the parm span is on
            cmp   #>$BF00
            bcs   :iv
            cmp   K_PARMHI
            beq   :iv
            cmp   KBS_E
            beq   :iv
            ldx   #0                   ;X = k, A = p mod 190
            lda   PRC_PARM+1
            ldy   PRC_PARM+2
:div        cpy   #0
            bne   :sub
            cmp   #190
            bcc   :divd
:sub        sec
            sbc   #190
            bcs   :nob
            dey
:nob        inx
            cpx   KBS_N                ;8-bit quotient: stop at
            bcs   :inv                 ;owned, before it wraps
            bra   :div                 ;(<= 14 passes)
:divd       sta   KBS_REM
            cpx   KBS_N                ;owned = 0, or k >= owned
            bcs   :inv
            stx   KBS_K
            ldx   #15
:find       lda   KBS_OWNER,x
            cmp   K_CURPID
            bne   :nx
            lda   KBS_ORD,x
            cmp   KBS_K
            beq   :found
:nx         dex
            bpl   :find
            bra   :inv                 ;tables disagree
:found      lda   #BC_KIND_BANK
            sta   K_BC_SRCKIND
            sta   K_BC_DSTKIND
            stz   K_BC_SRCADDR
            stz   K_BC_DSTADDR
            stz   K_BC_LEN
            lda   #1
            sta   K_BC_LEN+1
            lda   KBS_REM
            clc
            adc   #2
            sta   K_BC_SRCADDR+1       ;READ: store -> caller
            stx   K_BC_SRCBANK
            lda   PRC_PARM+3
            sta   K_BC_DSTADDR+1
            lda   K_CURBANK
            sta   K_BC_DSTBANK
            lda   PRC_PARM
            cmp   #3
            bne   :go
            ldx   K_BC_SRCBANK         ;WRITE: swap the two ends
            ldy   K_BC_DSTBANK
            stx   K_BC_DSTBANK
            sty   K_BC_SRCBANK
            ldx   K_BC_SRCADDR+1
            ldy   K_BC_DSTADDR+1
            stx   K_BC_DSTADDR+1
            sty   K_BC_SRCADDR+1
:go         jsr   BankCopy
            lda   K_BC_ERR
            bne   :inv
            jmp   KBS_DONE
:inv        jmp   KBS_INVAL

* KBS_DONE -- the success tail: avail = PRC_FREE_CNT plus the
* lazily retained banks LZ_RECLAIM could take; copy owned and
* avail out at +4/+5 and return KBS_RET in A.
KBS_DONE    lda   PRC_FREE_CNT
            ldx   #LZ_SLOT_CNT-1
:lz         ldy   LZ_STATE,x
            cpy   #LZ_HELD
            bne   :nx
            inc   a
:nx         dex
            bpl   :lz
            sta   PRC_PARM+5
            lda   KBS_N
            sta   PRC_PARM+4
            lda   #6
            jsr   PCPO_PARM_LEN
            lda   K_RESULT_ERR
            bne   :out
            lda   KBS_RET
            jsr   PRC_RET_OK_A
:out        rts

* KBS_COUNT -- A = the banks the calling pid owns.
KBS_COUNT   ldx   #15
            ldy   #0
:lp         lda   KBS_OWNER,x
            cmp   K_CURPID
            bne   :nx
            iny
:nx         dex
            bpl   :lp
            tya
            rts

* KBS_FREEALL -- A = pid: give back every bank it owns, return
* the count in A. Clears each table entry BEFORE the raw push
* (PRC_PUSH_BANK, never PRC_FREE_BANK: LZ_RETAIN must not tag a
* store bank), so a repeat call finds nothing -- shared by
* RELEASE and PRC_REAP_ONE, idempotent.
KBS_FREEALL sta   KBS_PID
            stz   KBS_CNT
            lda   KBS_PID
            beq   :out                 ;0 = "not a store bank"
            ldx   #15
:lp         lda   KBS_OWNER,x
            cmp   KBS_PID
            bne   :nx
            stz   KBS_OWNER,x
            stz   KBS_ORD,x
            phx
            txa
            jsr   PRC_PUSH_BANK
            plx
            inc   KBS_CNT
:nx         dex
            bpl   :lp
:out        lda   KBS_CNT
            rts

* KBS_INIT -- PRC_INIT, once at boot: kernel ds is not presumed
* zero, and a power-on owner would invent a store.
KBS_INIT    ldx   #15
:lp         stz   KBS_OWNER,x
            stz   KBS_ORD,x
            dex
            bpl   :lp
            rts

KBS_OWNER   ds    16
KBS_ORD     ds    16
KBS_N       ds    1                    ;banks the caller owns
KBS_RET     ds    1                    ;A on success
KBS_E       ds    1                    ;high byte of parm P+5
KBS_REM     ds    1                    ;p mod 190
KBS_K       ds    1                    ;p div 190
KBS_PID     ds    1
KBS_CNT     ds    1
