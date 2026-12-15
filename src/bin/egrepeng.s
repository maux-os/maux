*---------------------------------------------------------------
* egrepeng.s -- egrep's matcher: a flat transliteration of
* scripts/egrep_ref.py (run_line, _search, atom_ok, handlers).
* Contract: the header of egrepbss.s; opcodes: inc/egrep.equ.
*
*   EGE_SETUP  once per program (after the compiler)
*   EGE_RUN    once per line (MATCHBUF[0..EG_LEN-1], 7-bit)
*
* DISPATCH. NEXT counts one step (a 24-bit counter, counts UP
* to wrap: plain mode starts it at ~K so the (K+1)th dispatch
* wraps = the K trip; memo mode starts it at 0), fetches the
* opcode and jumps through DTAB, a 38-byte table of handler
* addresses kept in BSS so a mode switch rewrites DATA, never
* code (the text is immutable). Plain mode runs the MARK/LOOP
* zero-width-progress rule; memo mode (entered only by a redo
* or EG_FORCEMEMO) turns MARK into a nop, LOOP into SPLITB, and
* makes every memo point test-and-set (ordinal,cur) in ONE bit
* map shared by all start offsets, with the span rules R1/R2 for
* RSTAR/RPLUS (docs/EGREP-B1-DESIGN.md 7.5).
*
* RECORDS (5 bytes, EGR_*): kind, b1, b2, b3, b4
*   ALT  pc lo, pc hi, cur      resume there
*   UNDO k,     -,     old      restore MARKS[k]
*   RUN  nxt lo, nxt hi, e, lo  give back one byte of the run
*   END  (BTSENT, just below ARENA) this start is exhausted
* ARENA: [ stack records ...-> | ... MEMO rows (nmemo x 32) ].
* A push is allowed while sp <= last-record-address; plain mode
* may be capped smaller by EG_STKCAP (records). Positions are
* BYTES (a line has <= 255 bytes). EG_HIGH is derived from the
* high-water POINTER once per line (n/5, no per-push counting).
*
* Commons: learning:01M1ZR6GGDRNFVSSQ4HGSJE58K (unsigned/signed
* compares: every pointer compare here is explicit unsigned
* cmp/sbc), learning:01M2CA25W8PYJYCHCGDQ706MHJ (size before
* allocating: SETUP derives every limit from EG_ARENASZ).
*---------------------------------------------------------------
E_PC        equ   $10            ;2 program counter (PROG addr)
E_SP        equ   $12            ;2 record stack pointer
E_SLIM      equ   $14            ;2 last allowed record address
E_STEP      equ   $16            ;3 step counter (counts up)
E_CUR       equ   $19            ;1 text position
E_LEN       equ   $1A            ;1 text length
E_START     equ   $1B            ;1 current start offset
E_MODE      equ   $1C            ;1 0 plain, 1 memo (tables)
E_HI        equ   $1D            ;2 stack high-water pointer
E_PT        equ   $1F            ;2 memo row pointer
E_T0        equ   $21            ;4 scratch (indexed as a pair
E_T1        equ   $22            ;  of pairs: T0:T1, T2:T3)
E_T2        equ   $23
E_T3        equ   $24
E_RE        equ   $25            ;1 run end
E_RLO       equ   $26            ;1 run low continuation
E_SAVSP     equ   $27            ;1 hardware SP at EGE_RUN entry
E_PMASK     equ   $28            ;1 prefilter mask ($20 -i)
E_DIRTY     equ   $29            ;1 memo map touched
E_MDIRTY    equ   $2A            ;1 MARKS touched
EGR_END     equ   3

*---------------------------------------------------------------
* EGE_SETUP
*---------------------------------------------------------------
EGE_SETUP   ldx   #0
            jsr   SETTAB                ;plain handler table
            stz   E_MODE
            lda   #1
            sta   E_DIRTY               ;first memo line clears
            sta   E_MDIRTY
            lda   #EGR_END
            sta   BTSENT
*-- E_MB = ARENA + EG_ARENASZ - nmemo*32 (rows at the top)
            lda   EG_NMEMO
            lsr   a
            lsr   a
            lsr   a
            sta   E_T1
            lda   EG_NMEMO
            asl   a
            asl   a
            asl   a
            asl   a
            asl   a
            sta   E_T0
            clc
            lda   #<ARENA
            adc   EG_ARENASZ
            sta   E_MB
            lda   #>ARENA
            adc   EG_ARENASZ+1
            sta   E_MB+1
            sec
            lda   E_MB
            sbc   E_T0
            sta   E_MB
            lda   E_MB+1
            sbc   E_T1
            sta   E_MB+1
*-- E_SLIMP = E_MB-5, lowered to ARENA+5*cap-5 under EG_STKCAP
            sec
            lda   E_MB
            sbc   #5
            sta   E_SLIMP
            lda   E_MB+1
            sbc   #0
            sta   E_SLIMP+1
            lda   EG_STKCAP
            ora   EG_STKCAP+1
            beq   :capdone
            lda   EG_STKCAP+1
            cmp   #$10
            bcs   :capdone              ;absurd cap: ignore it
            lda   EG_STKCAP
            sta   E_T0
            lda   EG_STKCAP+1
            sta   E_T1
            asl   E_T0
            rol   E_T1
            asl   E_T0
            rol   E_T1                  ;cap*4
            clc
            lda   E_T0
            adc   EG_STKCAP
            sta   E_T0
            lda   E_T1
            adc   EG_STKCAP+1
            sta   E_T1                  ;cap*5
            clc
            lda   E_T0
            adc   #<ARENA
            sta   E_T0
            lda   E_T1
            adc   #>ARENA
            sta   E_T1
            sec
            lda   E_T0
            sbc   #5
            sta   E_T0
            lda   E_T1
            sbc   #0
            sta   E_T1                  ;ARENA+5*cap-5
            lda   E_T0
            cmp   E_SLIMP
            lda   E_T1
            sbc   E_SLIMP+1
            bcs   :capdone              ;not lower: keep E_SLIMP
            lda   E_T0
            sta   E_SLIMP
            lda   E_T1
            sta   E_SLIMP+1
:capdone
*-- E_KC = ~K (K = EG_KSTEPS, 0 = KSTEPS)
            lda   EG_KSTEPS
            ldx   EG_KSTEPS+1
            bne   :khave
            cmp   #0
            bne   :khave
            lda   #<KSTEPS
            ldx   #>KSTEPS
:khave      eor   #$FF
            sta   E_KC
            txa
            eor   #$FF
            sta   E_KC+1
*-- first-byte decisions from PROG[0]
            stz   EG_FFLAGS
            stz   E_PMASK
            lda   PROG
            cmp   #EGO_BOL
            bne   :nobol
            lda   #1
            sta   EG_FFLAGS
            rts
:nobol      cmp   #EGO_CHAR
            bne   :nochar
            lda   #2
            sta   EG_FFLAGS
            bra   :first
:nochar     cmp   #EGO_CHARI
            bne   :none
            lda   #6
            sta   EG_FFLAGS
            lda   #$20
            sta   E_PMASK
:first      lda   PROG+1
            sta   EG_FIRST
:none       rts

*-- SETTAB: copy the 38-byte handler image at DIMG+X into DTAB
SETTAB      ldy   #0
:l          lda   DIMG,x
            sta   DTAB,y
            inx
            iny
            cpy   #38
            bne   :l
            rts

*---------------------------------------------------------------
* EGE_RUN
*---------------------------------------------------------------
EGE_RUN     tsx
            stx   E_SAVSP
            lda   EG_LEN
            sta   E_LEN
            stz   EG_REDO
            lda   #<ARENA
            sta   E_HI
            lda   #>ARENA
            sta   E_HI+1
            lda   E_MDIRTY
            beq   :marksok
            ldx   #MARKMAX-1
:clr        stz   MARKS,x
            dex
            bpl   :clr
            stz   E_MDIRTY
:marksok    lda   EG_FORCEMEMO
            bne   :force
            jsr   ENTPLAIN
            bra   SEARCH
:force      jsr   ENTMEMO

*-- SEARCH: try start offsets 0..len (E_START <= len always)
SEARCH      stz   E_START
SRCH        lda   EG_FFLAGS
            and   #2
            beq   TRY
:scan       ldx   E_START
            cpx   E_LEN
            bcs   NOMATCH
            lda   MATCHBUF,x
            ora   E_PMASK
            cmp   EG_FIRST
            beq   TRY
            inc   E_START
            bra   :scan
TRY         lda   #<PROG
            sta   E_PC
            lda   #>PROG
            sta   E_PC+1
            lda   E_START
            sta   E_CUR
            lda   #<ARENA
            sta   E_SP
            lda   #>ARENA
            sta   E_SP+1
            jmp   NEXT

*-- the start just tried is exhausted: the next one, or give up
STARTFAIL   lda   EG_FFLAGS
            lsr   a
            bcs   NOMATCH               ;bol-only: start 0 only
            lda   E_START
            cmp   E_LEN
            bcs   NOMATCH
            inc   E_START
            bra   SRCH

NOMATCH     lda   #EGE_NOMATCH
ERRFIN      sec
            bra   FIN
STKOVF      lda   #EGE_STKOVF
            bra   ERRFIN
STEPOVF     lda   #EGE_STEPOVF
            bra   ERRFIN
H_MATCH     clc
            lda   #0
*-- FIN: carry + A are the result; fill the statistics, restore
*-- the hardware stack (aborts leave frames on it) and return.
FIN         php
            pha
            jsr   STATS
            pla
            plp
            ldx   E_SAVSP
            txs
            rts

*-- STATS: EG_STEPS, EG_HIGH, EG_MODE of the run just made
STATS       lda   E_MODE
            sta   EG_MODE
            bne   :memo
            sec                         ;plain: counter - init,
            lda   E_STEP                ;init = (~K, $FF)
            sbc   E_KC
            sta   EG_STEPS
            lda   E_STEP+1
            sbc   E_KC+1
            sta   EG_STEPS+1
            lda   E_STEP+2
            sbc   #$FF
            sta   EG_STEPS+2
            bra   :high
:memo       lda   E_STEP
            sta   EG_STEPS
            lda   E_STEP+1
            sta   EG_STEPS+1
            lda   E_STEP+2
            sta   EG_STEPS+2
*-- EG_HIGH = (E_HI - ARENA) / 5, exact (a multiple of 5)
:high       sec
            lda   E_HI
            sbc   #<ARENA
            sta   E_T0
            lda   E_HI+1
            sbc   #>ARENA
            sta   E_T1
            stz   EG_HIGH
            stz   EG_HIGH+1
:s1         lda   E_T1                  ;1280 B = 256 records
            cmp   #5
            bcc   :s2
            sbc   #5
            sta   E_T1
            inc   EG_HIGH+1
            bra   :s1
:s2         lda   E_T1                  ;80 B = 16 records
            bne   :d80
            lda   E_T0
            cmp   #80
            bcc   :s3
:d80        sec
            lda   E_T0
            sbc   #80
            sta   E_T0
            bcs   :q80
            dec   E_T1
:q80        lda   EG_HIGH
            clc
            adc   #16
            sta   EG_HIGH
            bcc   :s2
            inc   EG_HIGH+1
            bra   :s2
:s3         lda   E_T0                  ;5 B = 1 record
            beq   :hdone
            sec
            sbc   #5
            sta   E_T0
            inc   EG_HIGH
            bra   :s3
:hdone      rts

*---------------------------------------------------------------
* mode entry
*---------------------------------------------------------------
ENTPLAIN    lda   E_MODE
            beq   :ok
            ldx   #0
            jsr   SETTAB
            stz   E_MODE
:ok         lda   E_SLIMP
            sta   E_SLIM
            lda   E_SLIMP+1
            sta   E_SLIM+1
            lda   E_KC
            sta   E_STEP
            lda   E_KC+1
            sta   E_STEP+1
            lda   #$FF
            sta   E_STEP+2
            rts

ENTMEMO     lda   E_MODE
            bne   :tabs
            ldx   #38
            jsr   SETTAB
            lda   #1
            sta   E_MODE
:tabs       sec
            lda   E_MB
            sbc   #5
            sta   E_SLIM
            lda   E_MB+1
            sbc   #0
            sta   E_SLIM+1
            stz   E_STEP
            stz   E_STEP+1
            stz   E_STEP+2
            lda   E_DIRTY
            beq   :clean
            stz   E_DIRTY
*-- clear nmemo*32 bytes at E_MB
            lda   E_MB
            sta   E_PT
            lda   E_MB+1
            sta   E_PT+1
            lda   EG_NMEMO
            lsr   a
            lsr   a
            lsr   a
            tax                         ;whole pages
            beq   :rem
            ldy   #0
            lda   #0
:pg         sta   (E_PT),y
            iny
            bne   :pg
            inc   E_PT+1
            dex
            bne   :pg
:rem        lda   EG_NMEMO
            and   #7
            asl   a
            asl   a
            asl   a
            asl   a
            asl   a
            beq   :clean
            tay
            lda   #0
:rl         dey
            sta   (E_PT),y
            bne   :rl
:clean      rts

*-- REDO: A = EGD_*. Abandon the plain run, redo the whole line
*-- in memo mode from start 0 (steps restart, high-water keeps).
REDO        sta   EG_REDO
            ldx   E_SAVSP
            txs
            jsr   ENTMEMO
            jmp   SEARCH

*---------------------------------------------------------------
* the dispatch loop (hot)
*---------------------------------------------------------------
ADV5        inc   E_PC
            bne   ADV4
            inc   E_PC+1
ADV4        inc   E_PC
            bne   ADV3
            inc   E_PC+1
ADV3        inc   E_PC
            bne   ADV2
            inc   E_PC+1
ADV2        inc   E_PC
            bne   ADV1
            inc   E_PC+1
ADV1        inc   E_PC
            bne   NEXT
            inc   E_PC+1
NEXT        inc   E_STEP
            beq   STEPC1
NEXT2       lda   (E_PC)
            asl   a
            tax
            jmp   (DTAB,x)
STEPC1      inc   E_STEP+1
            bne   NEXT2
            inc   E_STEP+2
            bne   NEXT2
            lda   E_MODE                ;the counter wrapped
            beq   :k
            jmp   STEPOVF
:k          lda   #EGD_K
            jmp   REDO

*---------------------------------------------------------------
* FAIL: pop to the most recent alternative
*---------------------------------------------------------------
FAIL        sec
            lda   E_SP
            sbc   #5
            sta   E_SP
            bcs   :a
            dec   E_SP+1
:a          lda   (E_SP)
            beq   :alt
            cmp   #EGR_UNDO
            beq   :undo
            cmp   #EGR_RUN
            beq   :run
            jmp   STARTFAIL             ;EGR_END
:alt        ldy   #1
            lda   (E_SP),y
            sta   E_PC
            iny
            lda   (E_SP),y
            sta   E_PC+1
            iny
            lda   (E_SP),y
            sta   E_CUR
            jmp   NEXT
:undo       ldy   #1
            lda   (E_SP),y
            tax
            ldy   #3
            lda   (E_SP),y
            sta   MARKS,x
            bra   FAIL
:run        ldy   #1
            lda   (E_SP),y
            sta   E_PC
            iny
            lda   (E_SP),y
            sta   E_PC+1
            iny
            lda   (E_SP),y
            sec
            sbc   #1                    ;e-1
            sta   E_CUR
            iny
            cmp   (E_SP),y
            beq   :rdone                ;e-1 == lo: record spent
            dey
            sta   (E_SP),y              ;keep it with the new e
            clc
            lda   E_SP
            adc   #5
            sta   E_SP
            bcc   :rdone
            inc   E_SP+1
:rdone      jmp   NEXT

*---------------------------------------------------------------
* pushes (JSR'd by handlers; full = redo in plain, exit in memo)
*---------------------------------------------------------------
PUSHFULL    lda   E_MODE
            bne   :memo
            lda   #EGD_STACK
            jmp   REDO
:memo       jmp   STKOVF

*-- ALT record: pc = (E_T0,x : E_T1,x), cur = E_CUR
PUSHALT     lda   E_SLIM
            cmp   E_SP
            lda   E_SLIM+1
            sbc   E_SP+1
            bcc   PUSHFULL
            lda   #EGR_ALT
            sta   (E_SP)
            ldy   #1
            lda   E_T0,x
            sta   (E_SP),y
            iny
            lda   E_T1,x
            sta   (E_SP),y
            iny
            lda   E_CUR
            sta   (E_SP),y
PUSHEND     clc
            lda   E_SP
            adc   #5
            sta   E_SP
            bcc   :hw
            inc   E_SP+1
:hw         lda   E_SP
            cmp   E_HI
            lda   E_SP+1
            sbc   E_HI+1
            bcc   :done
            lda   E_SP
            sta   E_HI
            lda   E_SP+1
            sta   E_HI+1
:done       rts

*-- UNDO record: A = old value, X = mark slot (X preserved)
PUSHUNDO    sta   E_T0
            lda   E_SLIM
            cmp   E_SP
            lda   E_SLIM+1
            sbc   E_SP+1
            bcc   PUSHFULL
            lda   #EGR_UNDO
            sta   (E_SP)
            ldy   #1
            txa
            sta   (E_SP),y
            ldy   #3
            lda   E_T0
            sta   (E_SP),y
            bra   PUSHEND

*-- RUN record: nxt = E_T1:E_T2, e = E_RE, lo = E_RLO
PUSHRUN     lda   E_SLIM
            cmp   E_SP
            lda   E_SLIM+1
            sbc   E_SP+1
            bcc   PUSHFULL
            lda   #EGR_RUN
            sta   (E_SP)
            ldy   #1
            lda   E_T1
            sta   (E_SP),y
            iny
            lda   E_T2
            sta   (E_SP),y
            iny
            lda   E_RE
            sta   (E_SP),y
            iny
            lda   E_RLO
            sta   (E_SP),y
            bra   PUSHEND

*---------------------------------------------------------------
* branch helpers
*---------------------------------------------------------------
*-- BRCALC: A = instruction length, Y = offset field index.
*-- OUT T0:T1 = PC + signed offset, T2:T3 = PC + length.
BRCALC      sta   E_T2
            lda   (E_PC),y
            clc
            adc   E_PC
            sta   E_T0
            iny
            lda   (E_PC),y
            adc   E_PC+1
            sta   E_T1
            clc
            lda   E_PC
            adc   E_T2
            sta   E_T2
            lda   E_PC+1
            adc   #0
            sta   E_T3
            rts

SETPC0      lda   E_T0
            sta   E_PC
            lda   E_T1
            sta   E_PC+1
            jmp   NEXT

*---------------------------------------------------------------
* handlers (plain mode; memo variants further down)
*---------------------------------------------------------------
FAILA       jmp   FAIL
H_CHAR      ldx   E_CUR
            cpx   E_LEN
            bcs   FAILA
            ldy   #1
            lda   (E_PC),y
            cmp   MATCHBUF,x
            bne   FAILA
            inc   E_CUR
            jmp   ADV2

H_CHARI     ldx   E_CUR
            cpx   E_LEN
            bcs   FAILA
            lda   MATCHBUF,x
            ora   #$20
            ldy   #1
            cmp   (E_PC),y
            bne   FAILA
            inc   E_CUR
            jmp   ADV2

H_ANY       lda   E_CUR
            cmp   E_LEN
            bcs   FAILA
            inc   E_CUR
            jmp   ADV1

H_CLASS     ldx   E_CUR
            cpx   E_LEN
            bcs   FAILA
            ldy   #1
            lda   (E_PC),y
            asl   a
            asl   a
            asl   a
            asl   a
            sta   E_T1
            lda   MATCHBUF,x
            jsr   CLSTEST
            bcc   FAILA
            inc   E_CUR
            jmp   ADV2

*-- CLSTEST: A = byte, E_T1 = class index*16. Carry = member.
CLSTEST     and   #$7F
            sta   E_T2
            lsr   a
            lsr   a
            lsr   a
            ora   E_T1
            tay
            lda   E_T2
            and   #7
            tax
            lda   CLASSTAB,y
            and   BITTAB,x
            cmp   #1
            rts

FAILB       jmp   FAIL
H_BOL       lda   E_CUR
            bne   FAILB
            jmp   ADV1

H_EOL       lda   E_CUR
            cmp   E_LEN
            bne   FAILB
            jmp   ADV1

*-- WORDB NWORDB WBEG WEND: one handler, a 4-entry truth table
H_WORD      jsr   CALCBA                ;T0 before, T1 after
            lda   E_T0
            asl   a
            ora   E_T1
            tax                         ;2*before + after
            lda   (E_PC)
            sec
            sbc   #EGO_WORDB
            tay
            lda   WTRUTH,y
            and   BITTAB,x
            beq   FAILB
            jmp   ADV1

CALCBA      stz   E_T0
            stz   E_T1
            ldx   E_CUR
            beq   :a
            lda   MATCHBUF-1,x
            jsr   ISW
            rol   E_T0
:a          ldx   E_CUR
            cpx   E_LEN
            bcs   :b
            lda   MATCHBUF,x
            jsr   ISW
            rol   E_T1
:b          rts

*-- ISW: A = byte. Carry = word character (A-Za-z0-9_).
ISW         and   #$7F
            sta   E_T2
            lsr   a
            lsr   a
            lsr   a
            tay
            lda   E_T2
            and   #7
            tax
            lda   WORDTAB,y
            and   BITTAB,x
            cmp   #1
            rts

H_JMP       ldy   #1
            lda   #3
            jsr   BRCALC
            jmp   SETPC0

H_SPLIT     ldy   #1
            lda   #4
            jsr   BRCALC
            ldx   #0                    ;alternative = target
            jsr   PUSHALT
            lda   E_T2                  ;continue at PC+4
            sta   E_PC
            lda   E_T3
            sta   E_PC+1
            jmp   NEXT

H_SPLITB    ldy   #1
            lda   #4
            jsr   BRCALC
            ldx   #2                    ;alternative = PC+4
            jsr   PUSHALT
            jmp   SETPC0                ;continue at the target

H_MARK      ldy   #1
            lda   (E_PC),y
            tax
            lda   MARKS,x
            jsr   PUSHUNDO
            lda   E_CUR
            sta   MARKS,x
            lda   #1
            sta   E_MDIRTY
            jmp   ADV2

H_LOOP      ldy   #1
            lda   (E_PC),y
            tax
            lda   MARKS,x
            cmp   E_CUR
            bne   LOOPB
            jmp   ADV5                  ;empty iteration: leave
LOOPB       ldy   #2                    ;memo mode: always here
            lda   #5
            jsr   BRCALC
            ldx   #2                    ;alternative = PC+5
            jsr   PUSHALT
            jmp   SETPC0

*-- RSTAR / RPLUS (plain). RUNBODY is shared with memo mode.
RUNFAIL     jmp   FAIL
H_RSTAR     stz   E_RLO
            bra   RUNBODY
H_RPLUS     lda   #1
            sta   E_RLO
RUNBODY     jsr   RUNEND                ;E_RE = e, E_T3 = length
            clc
            lda   E_PC                  ;nxt = PC + length
            adc   E_T3
            sta   E_T1
            lda   E_PC+1
            adc   #0
            sta   E_T2
            lda   E_CUR                 ;lo = cur (+1 for RPLUS)
            ldx   E_RLO
            beq   :lo
            cmp   E_RE
            beq   RUNFAIL               ;RPLUS and no byte
            clc
            adc   #1
:lo         sta   E_RLO
            lda   E_MODE
            bne   :memo
:push       lda   E_RE
            cmp   E_RLO
            beq   :go                   ;nothing to give back
            jsr   PUSHRUN
:go         lda   E_RE
            sta   E_CUR
            lda   E_T1
            sta   E_PC
            lda   E_T2
            sta   E_PC+1
            jmp   NEXT
:memo       lda   E_RE                  ;empty run: no span
            cmp   E_CUR
            beq   :go
            ldy   #1
            lda   (E_PC),y
            jsr   MEMOSPAN              ;carry = already covered
            bcc   :push
            lda   E_RLO                 ;covered: lo only
            sta   E_CUR
            lda   E_T1
            sta   E_PC
            lda   E_T2
            sta   E_PC+1
            jmp   NEXT

*-- RUNEND: the run of the atom after RSTAR/RPLUS from E_CUR.
*-- OUT E_RE = end position; E_T3 = instruction length (3 ANY,
*-- 4 otherwise). Clobbers E_T0, E_T1, E_T2.
RUNEND      lda   E_CUR
            sta   E_RE
            ldy   #2
            lda   (E_PC),y
            cmp   #EGO_ANY
            beq   :any
            tax                         ;atom opcode
            ldy   #3
            lda   (E_PC),y              ;operand
            ldy   #4
            sty   E_T3
            cpx   #EGO_CLASS
            beq   :class
            sta   E_T0
            ldy   E_RE
            cpx   #EGO_CHARI
            beq   :chi
:ch         cpy   E_LEN
            bcs   :end
            lda   MATCHBUF,y
            cmp   E_T0
            bne   :end
            iny
            bra   :ch
:chi        cpy   E_LEN
            bcs   :end
            lda   MATCHBUF,y
            ora   #$20
            cmp   E_T0
            bne   :end
            iny
            bra   :chi
:end        sty   E_RE
            rts
:any        lda   E_LEN
            sta   E_RE
            lda   #3
            sta   E_T3
            rts
:class      asl   a
            asl   a
            asl   a
            asl   a
            sta   E_T1
:cl         ldx   E_RE
            cpx   E_LEN
            bcs   :end2
            lda   MATCHBUF,x
            jsr   CLSTEST
            bcc   :end2
            inc   E_RE
            bra   :cl
:end2       rts

*---------------------------------------------------------------
* memo mode
*---------------------------------------------------------------
M_SPLIT     ldy   #3
            lda   (E_PC),y
            jsr   MEMOTS
            bcs   MFAIL
            jmp   H_SPLIT
M_SPLITB    ldy   #3
            lda   (E_PC),y
            jsr   MEMOTS
            bcs   MFAIL
            jmp   H_SPLITB
M_LOOP      ldy   #4
            lda   (E_PC),y
            jsr   MEMOTS
            bcs   MFAIL
            jmp   LOOPB                 ;LOOP acts as SPLITB
M_MARK      jmp   ADV2                  ;marks are inert
M_RSTAR     stz   E_RLO
            bra   MRUN
M_RPLUS     lda   #1
            sta   E_RLO
MRUN        ldy   #1
            lda   (E_PC),y
            jsr   MEMOTS
            bcs   MFAIL
            jmp   RUNBODY
MFAIL       jmp   FAIL

*-- ROWPTR: A = ordinal -> E_PT = E_MB + ordinal*32
ROWPTR      sta   E_PT
            lsr   a
            lsr   a
            lsr   a
            sta   E_PT+1
            lda   E_PT
            asl   a
            asl   a
            asl   a
            asl   a
            asl   a
            clc
            adc   E_MB
            sta   E_PT
            lda   E_PT+1
            adc   E_MB+1
            sta   E_PT+1
            rts

*-- BITPOS: A = position -> Y = byte index, A = bit mask
BITPOS      pha
            lsr   a
            lsr   a
            lsr   a
            tay
            pla
            and   #7
            tax
            lda   BITTAB,x
            rts

*-- MEMOTS: A = ordinal. Test-and-set (ordinal, E_CUR).
*-- Carry SET = already visited.
MEMOTS      jsr   ROWPTR
            lda   E_CUR
            jsr   BITPOS
            tax
            and   (E_PT),y
            bne   :seen
            txa
            ora   (E_PT),y
            sta   (E_PT),y
            sta   E_DIRTY
            clc
            rts
:seen       sec
            rts

*-- MEMOSPAN: A = ordinal of the run at E_CUR with end E_RE >
*-- E_CUR. Carry SET = (ordinal, cur+1) was already visited (the
*-- whole span is then marked too, nothing to do). Else mark
*-- (ordinal, cur+1 .. e) and return carry clear.
MEMOSPAN    jsr   ROWPTR
            lda   E_CUR
            clc
            adc   #1
            sta   E_T0
            jsr   BITPOS
            and   (E_PT),y
            bne   :cov
:mark       lda   E_T0
            jsr   BITPOS
            ora   (E_PT),y
            sta   (E_PT),y
            sta   E_DIRTY
            lda   E_T0
            cmp   E_RE
            beq   :done
            inc   E_T0
            bra   :mark
:done       clc
            rts
:cov        sec
            rts

*---------------------------------------------------------------
* data
*---------------------------------------------------------------
BITTAB      dfb   1,2,4,8,16,32,64,128
*-- word characters, one bit per code 0..127
WORDTAB     dfb   $00,$00,$00,$00,$00,$00,$FF,$03
            dfb   $FE,$FF,$FF,$87,$FE,$FF,$FF,$07
*-- truth tables WORDB NWORDB WBEG WEND, bit = 2*before+after
WTRUTH      dfb   6,9,2,4
*-- handler images: plain, then memo (opcode order, EGO_*)
DIMG        da    H_MATCH,H_CHAR,H_CHARI,H_ANY,H_CLASS
            da    H_SPLIT,H_SPLITB,H_JMP,H_BOL,H_EOL
            da    H_WORD,H_WORD,H_WORD,H_WORD
            da    H_MARK,H_LOOP,H_RSTAR,H_RPLUS,FAIL
            da    H_MATCH,H_CHAR,H_CHARI,H_ANY,H_CLASS
            da    M_SPLIT,M_SPLITB,H_JMP,H_BOL,H_EOL
            da    H_WORD,H_WORD,H_WORD,H_WORD
            da    M_MARK,M_LOOP,M_RSTAR,M_RPLUS,FAIL
