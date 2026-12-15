*---------------------------------------------------------------
* egrepcomp.s -- the ERE compiler: EGC_COMPILE. PUT by egrep.s
* (and by the test harnesses). Contract: egrepbss.s header.
*
* A TRANSLITERATION of scripts/egrep_ref.py (Comp, Em, post,
* Program bounds, compile_set); its OUTPUT is byte-identical to
* the model (check: scripts/egrep_compiler_dev.py). Where the
* model keeps Python containers this module keeps:
*   - the PENDING fixup set: nothing. The relocation invariant
*     (design 5.1: every pending fixup lies BEFORE any insertion
*     point) means a pending address never moves, so the open
*     alternation JMPs of a frame are a CHAIN threaded through
*     their own (still unresolved) offset fields, head in
*     CF_JHL/CF_JHH, resolved by EC_FINISH. 0 ends the chain.
*   - frames/atoms: per-NESTING-LEVEL arrays CF_* in the arena
*     scratch (egrepbss.s), indexed by CZ_DEP. The hardware
*     stack holds return addresses only (BRANCHES -> REP ->
*     ATOM -> GROUP -> BRANCHES = 6 bytes per level).
*   - optional copies: SPLIT addresses are first + i*(BL+4), no
*     list. Counted copies duplicate the body bytes (offsets
*     are relative, a copy is correct as it stands).
*   - dict g/f/ftot: byte/word arrays PARALLEL to PROG, indexed
*     by program offset, on 16 page-aligned pages each at
*     ARENA+512 (design 7.4). GH doubles as the instruction-
*     start map ($FF = not an instruction start).
* Any refusal: A = message index, jmp EC_REFUSE, which restores
* SP from EGC_SSP and returns carry SET, PTR0 -> the text.
*
* ZERO PAGE $40-$5F is this module's. The PARSE names (CZ_) and
* the POST names (PZ_) overlay each other: the parse is over
* before the post starts, and only EGC_SSP crosses.
*
* Commons: learning:01M1ZR6GGDRNFVSSQ4HGSJE58K (signed compares:
* every offset here is compared UNSIGNED as a 16-bit value, the
* signed s16 only ever ADDED); and
* learning:01M2CA25W8PYJYCHCGDQ706MHJ (size before storing:
* GROWCK refuses before any byte moves).
*---------------------------------------------------------------
* ---- parse-phase zero page
CZ_SRC      equ   $40              ;2 pattern read pointer
CZ_PP       equ   $42              ;2 program write pointer
CZ_DEP      equ   $44              ;nesting depth
CZ_KIND     equ   $45              ;0 byte 1 group 2 anchor
CZ_NULL     equ   $46              ;atom/rep nullable 0/1
CZ_WE       equ   $47              ;whole pattern text empty
CZ_LO       equ   $48              ;2 interval lo (capped 256)
CZ_HI       equ   $4A              ;2 interval hi
CZ_HIF      equ   $4C              ;hi is None (infinite)
CZ_NV       equ   $4D              ;2 number being read
CZ_AT       equ   $4F              ;2 atom / insertion address
CZ_BL       equ   $51              ;2 body length
CZ_CS       equ   $53              ;2 copy source
CZ_A        equ   $55              ;2 scratch pointer
CZ_B        equ   $57              ;2 scratch pointer
CZ_T0       equ   $59
CZ_T1       equ   $5A
CZ_T2       equ   $5B
CZ_T3       equ   $5C
CZ_T4       equ   $5D
CZ_T5       equ   $5E
CZ_T6       equ   $5F
* ---- post-phase zero page (same bytes, parse is over)
PZ_Q        equ   $40              ;2 current program offset
PZ_I        equ   $42              ;2 array index for EC_QSET
PZ_PA       equ   $44              ;2 PROG + Q
PZ_FP       equ   $46              ;2 -> F array page (lo = 0)
PZ_GL       equ   $48              ;2 -> G lo page
PZ_GH       equ   $4A              ;2 -> G hi page / start map
PZ_NX       equ   $4C              ;2 offset after the insn
PZ_TG       equ   $4E              ;2 branch target offset
PZ_HND      equ   $50              ;2 sweep handler
PZ_OP       equ   $52
PZ_LEN      equ   $53
PZ_V        equ   $54              ;3 value / accumulator
PZ_FT       equ   $57              ;1 = ftot mode
PZ_CHG      equ   $58              ;f changed this sweep
PZ_BF       equ   $59              ;page of the F/ftot array
PZ_BGL      equ   $5A              ;page of G lo
PZ_BGH      equ   $5B              ;page of G hi
PZ_N        equ   $5C              ;ordinals handed out
PZ_NB       equ   $5D              ;back-edge instructions
PZ_DEPM     equ   $5E              ;mark nesting
PZ_MAXD     equ   $5F              ;deepest mark nesting
* offsets from PZ_Q of the three 16-bit offsets EC_SETI is given
* (so no instruction names a bare low zero-page operand)
PO_Q        equ   0
PO_NX       equ   PZ_NX-PZ_Q
PO_TG       equ   PZ_TG-PZ_Q

* ---- refusal message indexes (order of EC_MSGS)
M_EMPTYALT  equ   0
M_OPERAND   equ   1
M_NESTED    equ   2
M_INTNOTERM equ   3
M_INVINT    equ   4
M_TOOBIG    equ   5
M_UNMATCHED equ   6
M_TRAILBS   equ   7
M_UNTERMBR  equ   8
M_BADRANGE  equ   9
M_BADCLASS  equ   10
M_BADCOLL   equ   11
M_BADESC    equ   12
M_BACKREF   equ   13
M_DEEP      equ   14
M_MANYCLS   equ   15
M_MANYNULL  equ   16
M_FULL      equ   17
M_ALTS      equ   18
M_ARENA     equ   19
M_STEPS     equ   20

*---------------------------------------------------------------
* EGC_COMPILE -- see egrepbss.s. All patterns are branches of
* ONE alternation chain (egrep_ref.Comp.compile).
*---------------------------------------------------------------
EGC_COMPILE tsx
            stx   EGC_SSP
            stz   EG_NCLS
            stz   EG_NRUNS
            stz   CZ_DEP
            lda   #<PROG
            sta   CZ_PP
            sta   EGC_PEND
            lda   #>PROG
            sta   CZ_PP+1
            clc
            adc   #>PROGMAX        ;PROGMAX: whole pages
            sta   EGC_PEND+1
            lda   #<PATAREA
            sta   CZ_SRC
            lda   #>PATAREA
            sta   CZ_SRC+1
            lda   EG_FLAGS
            and   #EGF_X
            beq   :nox
            lda   #EGO_BOL
            jsr   EC_EMIT
:nox        ldx   #0
            jsr   EC_INITFR
            lda   EG_NPAT
            beq   :nopat
            sta   EGC_NP
:plp        lda   (CZ_SRC)
            cmp   #1               ;carry = pattern not empty
            lda   #0
            rol   a
            eor   #1
            sta   CZ_WE
            jsr   EC_BRANCHES
            jsr   EC_SKIP          ;past the NUL
            dec   EGC_NP
            beq   :pdone
            jsr   EC_CLOSEBR
            bra   :plp
:pdone      jsr   EC_FINISH
:nopat      lda   EG_FLAGS
            and   #EGF_X
            beq   :noeol
            lda   #EGO_EOL
            jsr   EC_EMIT
:noeol      lda   #EGO_MATCH
            jsr   EC_EMIT
            sec
            lda   CZ_PP
            sbc   #<PROG
            sta   EG_PLEN
            lda   CZ_PP+1
            sbc   #>PROG
            sta   EG_PLEN+1
            jsr   EC_POST
            jsr   EC_BOUNDS
            clc
            rts

*---------------------------------------------------------------
* EC_REFUSE -- A = message index. Unwinds to the caller.
*---------------------------------------------------------------
EC_REFUSE   sta   CZ_T0
            lda   #<EC_MSGS
            sta   PTR0
            lda   #>EC_MSGS
            sta   PTR0+1
:next       lda   CZ_T0
            beq   :done
            dec   CZ_T0
:skip       lda   (PTR0)
            inc   PTR0
            bne   :c
            inc   PTR0+1
:c          cmp   #0
            bne   :skip
            bra   :next
:done       ldx   EGC_SSP
            txs
            sec
            rts

*---------------------------------------------------------------
* pattern text: bytes are masked to 7 bits on read; raw $00 ends
* the pattern (PEEK returns $FF = None).
*---------------------------------------------------------------
EC_PEEK1    ldy   #1
            bra   EC_PEEKY
EC_PEEK     ldy   #0
EC_PEEKY    lda   (CZ_SRC),y
            beq   :none
            and   #$7F
            rts
:none       lda   #$FF
            rts
EC_NXT      jsr   EC_PEEK
EC_SKIP     inc   CZ_SRC
            bne   :r
            inc   CZ_SRC+1
:r          rts

*---------------------------------------------------------------
* emitters. EC_EMIT: A = byte, refuses at PROG full. EC_EMITZ:
* A = opcode, X = number of zero operand bytes after it.
*---------------------------------------------------------------
EC_EMIT     pha
            lda   CZ_PP+1
            cmp   EGC_PEND+1       ;PROG end (PROG+PROGMAX)
            bne   :ok
            lda   CZ_PP
            cmp   EGC_PEND
            bne   :ok
            lda   #M_FULL
            jmp   EC_REFUSE
:ok         pla
            sta   (CZ_PP)
            inc   CZ_PP
            bne   :r
            inc   CZ_PP+1
:r          rts
EC_EMITZ    jsr   EC_EMIT
:z          dex
            bmi   :r
            lda   #0
            jsr   EC_EMIT
            bra   :z
:r          rts

* EC_GROWCK -- A = n lo, X = n hi: refuse unless PP+n <= PEND
EC_GROWCK   clc
            adc   CZ_PP
            pha
            txa
            adc   CZ_PP+1
            tax
            pla
            cpx   EGC_PEND+1
            bcc   :ok
            bne   :bad
            cmp   EGC_PEND
            beq   :ok
            bcc   :ok
:bad        lda   #M_FULL
            jmp   EC_REFUSE
:ok         rts

* EC_INSERT -- CZ_AT = insertion address, A = n (2..6), X = op.
* Moves [AT,PP) up n bytes, PP += n, hole = op,0,0...
EC_INSERT   stx   CZ_T0
            sta   CZ_T1
            ldx   #0
            jsr   EC_GROWCK
            lda   CZ_PP
            sta   CZ_A
            lda   CZ_PP+1
            sta   CZ_A+1
:lp         lda   CZ_A
            cmp   CZ_AT
            bne   :go
            lda   CZ_A+1
            cmp   CZ_AT+1
            beq   :done
:go         lda   CZ_A
            bne   :d0
            dec   CZ_A+1
:d0         dec   CZ_A
            lda   (CZ_A)
            ldy   CZ_T1
            sta   (CZ_A),y
            bra   :lp
:done       clc
            lda   CZ_PP
            adc   CZ_T1
            sta   CZ_PP
            bcc   :f
            inc   CZ_PP+1
:f          ldy   #0
            lda   CZ_T0
            sta   (CZ_AT),y
            lda   #0
:z          iny
            cpy   CZ_T1
            bcs   :r
            sta   (CZ_AT),y
            bra   :z
:r          rts

* EC_COPYB -- append BL bytes copied from CZ_CS (CZ_CS kept)
EC_COPYB    lda   CZ_BL
            ldx   CZ_BL+1
            jsr   EC_GROWCK
            lda   CZ_CS
            sta   CZ_A
            lda   CZ_CS+1
            sta   CZ_A+1
            lda   CZ_BL
            sta   CZ_B
            lda   CZ_BL+1
            sta   CZ_B+1
:lp         lda   CZ_B
            ora   CZ_B+1
            beq   :r
            lda   (CZ_A)
            sta   (CZ_PP)
            inc   CZ_A
            bne   :a
            inc   CZ_A+1
:a          inc   CZ_PP
            bne   :b
            inc   CZ_PP+1
:b          lda   CZ_B
            bne   :c
            dec   CZ_B+1
:c          dec   CZ_B
            bra   :lp
:r          rts

* EC_PUTOFF -- store (CZ_B - CZ_A) at (CZ_A)+Y, Y+1
EC_PUTOFF   sec
            lda   CZ_B
            sbc   CZ_A
            sta   (CZ_A),y
            iny
            lda   CZ_B+1
            sbc   CZ_A+1
            sta   (CZ_A),y
            rts

*---------------------------------------------------------------
* alternation frames, indexed by nesting depth
*---------------------------------------------------------------
* EC_INITFR -- X = depth: bstart = PP, no pending JMPs, null = 0
EC_INITFR   lda   CZ_PP
            sta   CF_BSL,x
            lda   CZ_PP+1
            sta   CF_BSH,x
            lda   #0
            sta   CF_JHL,x
            sta   CF_JHH,x
            sta   CF_FN,x
            rts

* EC_CLOSEBR -- between two branches of frame CZ_DEP: insert
* SPLIT before this branch, append JMP (pending), chain it.
EC_CLOSEBR  ldx   CZ_DEP
            lda   CF_BSL,x
            sta   CZ_AT
            lda   CF_BSH,x
            sta   CZ_AT+1
            lda   #4
            ldx   #EGO_SPLIT
            jsr   EC_INSERT
            ldx   CZ_DEP
            lda   CZ_PP            ;the JMP's address
            sta   CZ_T2
            lda   CZ_PP+1
            sta   CZ_T3
            lda   #EGO_JMP
            jsr   EC_EMIT
            lda   CF_JHL,x         ;link to the older JMP
            jsr   EC_EMIT
            lda   CF_JHH,x
            jsr   EC_EMIT
            lda   CZ_T2
            sta   CF_JHL,x
            lda   CZ_T3
            sta   CF_JHH,x
            lda   CZ_AT            ;SPLIT -> next branch
            sta   CZ_A
            lda   CZ_AT+1
            sta   CZ_A+1
            lda   CZ_PP
            sta   CZ_B
            sta   CF_BSL,x
            lda   CZ_PP+1
            sta   CZ_B+1
            sta   CF_BSH,x
            ldy   #1
            jmp   EC_PUTOFF

* EC_FINISH -- resolve frame CZ_DEP's JMP chain to PP
EC_FINISH   ldx   CZ_DEP
            lda   CF_JHL,x
            sta   CZ_A
            lda   CF_JHH,x
            sta   CZ_A+1
            lda   CZ_PP
            sta   CZ_B
            lda   CZ_PP+1
            sta   CZ_B+1
:lp         lda   CZ_A
            ora   CZ_A+1
            beq   :r
            ldy   #1
            lda   (CZ_A),y
            sta   CZ_T0
            iny
            lda   (CZ_A),y
            sta   CZ_T1
            ldy   #1
            jsr   EC_PUTOFF
            lda   CZ_T0
            sta   CZ_A
            lda   CZ_T1
            sta   CZ_A+1
            bra   :lp
:r          rts

*---------------------------------------------------------------
* EC_BRANCHES -- `seq ( '|' seq )*` for frame CZ_DEP (the
* model's Comp.branches with Comp.seq inlined). Recursion:
* BRANCHES -> REP -> ATOM -> GROUP -> BRANCHES.
*---------------------------------------------------------------
EC_BRANCHES ldx   CZ_DEP
            lda   #1
            sta   CF_SN,x
            lda   #0
            sta   CF_SC,x
:seq        jsr   EC_PEEK
            bmi   :sdone
            cmp   #$7C             ;|
            beq   :sdone
            cmp   #$29             ;)
            bne   :item
            ldx   CZ_DEP
            bne   :sdone           ;ends a group; literal at 0
:item       jsr   EC_REP
            ldx   CZ_DEP
            lda   CF_SN,x
            and   CZ_NULL
            sta   CF_SN,x
            inc   CF_SC,x
            bra   :seq
:sdone      ldx   CZ_DEP
            beq   :nu
            jsr   EC_PEEK
            bpl   :nu
            lda   #M_UNMATCHED
            jmp   EC_REFUSE
:nu         lda   CF_SC,x
            bne   :cok
            lda   CZ_WE
            bne   :cok
            lda   #M_EMPTYALT
            jmp   EC_REFUSE
:cok        lda   CF_FN,x
            ora   CF_SN,x
            sta   CF_FN,x
            jsr   EC_PEEK
            cmp   #$7C
            bne   :ret
            jsr   EC_SKIP
            jsr   EC_CLOSEBR
            jmp   EC_BRANCHES
:ret        rts

*---------------------------------------------------------------
* repetition operators
*---------------------------------------------------------------
* EC_ISREP -- carry SET if the next char starts a repetition
EC_ISREP    jsr   EC_PEEK
            cmp   #$2A             ;*
            beq   :yes
            cmp   #$2B             ;+
            beq   :yes
            cmp   #$3F             ;?
            beq   :yes
            cmp   #$7B             ;{
            bne   :no
            jsr   EC_PEEK1
            cmp   #$2C             ;,
            beq   :yes
            cmp   #$30
            bcc   :no
            cmp   #$3A
            bcc   :yes
:no         clc
            rts
:yes        sec
            rts

* EC_REPCHK -- X = message: if a repetition operator is next,
* a lexical error inside an interval wins, else refuse with X.
EC_REPCHK   jsr   EC_ISREP
            bcc   :ok
            txa
            pha
            jsr   EC_PEEK
            cmp   #$7B
            bne   :bad
            jsr   EC_INTERVAL
:bad        pla
            jmp   EC_REFUSE
:ok         rts

* EC_NUM -- read decimal digits into CZ_NV, capped at 256.
* carry SET if at least one digit was read.
EC_NUM      stz   CZ_NV
            stz   CZ_NV+1
            ldx   #0
:lp         jsr   EC_PEEK
            sec
            sbc   #$30
            cmp   #10
            bcs   :end
            sta   CZ_T0
            inx
            jsr   EC_SKIP
            lda   CZ_NV+1
            bne   :lp              ;already 256
            lda   CZ_NV
            sta   CZ_T1
            asl   CZ_NV
            rol   CZ_NV+1
            asl   CZ_NV
            rol   CZ_NV+1
            clc
            lda   CZ_NV
            adc   CZ_T1
            sta   CZ_NV
            bcc   :a
            inc   CZ_NV+1
:a          asl   CZ_NV
            rol   CZ_NV+1
            clc
            lda   CZ_NV
            adc   CZ_T0
            sta   CZ_NV
            bcc   :b
            inc   CZ_NV+1
:b          lda   CZ_NV+1
            beq   :lp
            stz   CZ_NV            ;cap: 256
            lda   #1
            sta   CZ_NV+1
            bra   :lp
:end        cpx   #1               ;carry set if X = 0
            rts

* EC_INTERVAL -- at '{'. Sets CZ_LO, CZ_HI, CZ_HIF (egrep_ref
* Comp.interval, same refusal order).
EC_INTERVAL jsr   EC_SKIP
            jsr   EC_NUM
            bcs   :l1
            lda   #M_INVINT
            jmp   EC_REFUSE
:l1         lda   CZ_NV
            sta   CZ_LO
            sta   CZ_HI
            lda   CZ_NV+1
            sta   CZ_LO+1
            sta   CZ_HI+1
            stz   CZ_HIF
            jsr   EC_PEEK
            cmp   #$2C
            bne   :close
            jsr   EC_SKIP
            jsr   EC_PEEK
            cmp   #$7D
            bne   :hinum
            lda   #1
            sta   CZ_HIF
            bra   :close
:hinum      jsr   EC_NUM
            bcs   :h1
            jsr   EC_PEEK
            bmi   :nt
            lda   #M_INVINT
            jmp   EC_REFUSE
:nt         lda   #M_INTNOTERM
            jmp   EC_REFUSE
:h1         lda   CZ_NV
            sta   CZ_HI
            lda   CZ_NV+1
            sta   CZ_HI+1
:close      jsr   EC_PEEK
            bpl   :c1
            lda   #M_INTNOTERM
            jmp   EC_REFUSE
:c1         cmp   #$7D
            beq   :c2
            lda   #M_INVINT
            jmp   EC_REFUSE
:c2         jsr   EC_SKIP
            lda   CZ_LO+1
            bne   :big
            lda   CZ_HIF
            bne   :ok
            lda   CZ_HI+1
            bne   :big
            lda   CZ_HI
            cmp   CZ_LO
            bcs   :ok
            lda   #M_INVINT
            jmp   EC_REFUSE
:ok         rts
:big        lda   #M_TOOBIG
            jmp   EC_REFUSE

* EC_SPEC -- A = lo, X = hi, Y = hi-is-None
EC_SPEC     sta   CZ_LO
            stx   CZ_HI
            sty   CZ_HIF
            stz   CZ_LO+1
            stz   CZ_HI+1
            rts

*---------------------------------------------------------------
* EC_REP -- Comp.rep: one atom with its repetition
*---------------------------------------------------------------
EC_REP      ldx   #M_OPERAND
            jsr   EC_REPCHK
            ldx   CZ_DEP
            lda   CZ_PP
            sta   CF_ATL,x
            lda   CZ_PP+1
            sta   CF_ATH,x
            jsr   EC_ATOM
            jsr   EC_ISREP
            bcs   :isrep
            rts
:isrep      ldx   CZ_DEP
            lda   CF_ATL,x
            sta   CZ_AT
            lda   CF_ATH,x
            sta   CZ_AT+1
            jsr   EC_PEEK
            ldx   CZ_KIND
            cpx   #2
            bne   :ok
            cmp   #$7B
            bne   :bad
            jsr   EC_INTERVAL
:bad        lda   #M_OPERAND
            jmp   EC_REFUSE
:ok         cmp   #$7B
            beq   :iv
            jsr   EC_SKIP
            ldx   #0
            ldy   #1
            cmp   #$2A             ;*  -> (0,inf)
            bne   :n1
            lda   #0
            bra   :sp
:n1         cmp   #$2B             ;+  -> (1,inf)
            bne   :n2
            lda   #1
            bra   :sp
:n2         lda   #0               ;?  -> (0,1)
            ldx   #1
            ldy   #0
:sp         jsr   EC_SPEC
            bra   :chk
:iv         jsr   EC_INTERVAL
:chk        ldx   #M_NESTED
            jsr   EC_REPCHK
            jmp   EC_APPLY

*---------------------------------------------------------------
* EC_APPLY -- Comp.apply_rep. IN CZ_AT = atom start, CZ_KIND,
* CZ_NULL, CZ_LO/CZ_HI/CZ_HIF. OUT CZ_NULL = nullable of x{..}.
*---------------------------------------------------------------
EC_APPLY    lda   CZ_KIND
            cmp   #3
            bne   :nf
            lda   CZ_AT            ;spec S6: empty class
            sta   CZ_PP            ;{0,..} = empty match,
            lda   CZ_AT+1          ;atom deleted, nullable;
            sta   CZ_PP+1          ;{n>=1,..} stays ONE FAIL
            lda   CZ_LO
            bne   :one
            lda   #1
            sta   CZ_NULL
            rts
:one        lda   #EGO_FAIL
            jsr   EC_EMIT
            stz   CZ_NULL
            rts
:nf         sec
            lda   CZ_PP
            sbc   CZ_AT
            sta   CZ_BL
            lda   CZ_PP+1
            sbc   CZ_AT+1
            sta   CZ_BL+1
            lda   CZ_HIF
            bne   :inf
            lda   CZ_LO
            bne   :bnd
            lda   CZ_HI
            bne   :bnd
            lda   CZ_AT            ;{0}: drop the atom's code
            sta   CZ_PP
            lda   CZ_AT+1
            sta   CZ_PP+1
            bra   :null1
:bnd        lda   CZ_LO
            bne   :bpos
            lda   CZ_HI            ;{0,m}: m optional copies
            jsr   EC_OPT
            bra   :null1
:bpos       sec
            sbc   #1
            jsr   EC_COPIES        ;lo-1 more mandatory copies
            lda   CZ_HI
            cmp   CZ_LO
            beq   :ret
            jsr   EC_LASTCOPY      ;one more, its start in AT
            lda   CZ_HI
            sec
            sbc   CZ_LO
            jmp   EC_OPT
:ret        rts
:null1      lda   #1
            sta   CZ_NULL
            rts
:inf        lda   CZ_LO
            bne   :l1
            jsr   EC_STAR          ;x*
            bra   :null1
:l1         cmp   #1
            bne   :lm
            lda   CZ_KIND
            bne   :lm
            lda   #2               ;x+ on a single byte: RPLUS
            ldx   #EGO_RPLUS
            jmp   EC_INSERT
:lm         lda   CZ_LO            ;x{lo,} = x^lo x*
            sec
            sbc   #1
            jsr   EC_COPIES
            jsr   EC_LASTCOPY
            jmp   EC_STAR

* EC_EXTEND -- append a copy of the body at CZ_AT
EC_EXTEND   lda   CZ_AT
            sta   CZ_CS
            lda   CZ_AT+1
            sta   CZ_CS+1
            jmp   EC_COPYB
* EC_COPIES -- A = n copies
EC_COPIES   sta   CZ_T2
:c          lda   CZ_T2
            beq   :r
            dec   CZ_T2
            jsr   EC_EXTEND
            bra   :c
:r          rts
* EC_LASTCOPY -- one more copy; CZ_AT := its start
EC_LASTCOPY lda   CZ_PP
            sta   CZ_T4
            lda   CZ_PP+1
            sta   CZ_T5
            jsr   EC_EXTEND
            lda   CZ_T4
            sta   CZ_AT
            lda   CZ_T5
            sta   CZ_AT+1
            rts

* EC_STAR -- Comp.star_copy at CZ_AT
EC_STAR     lda   CZ_KIND
            bne   :grp
            lda   #2
            ldx   #EGO_RSTAR
            jmp   EC_INSERT
:grp        lda   CZ_NULL
            beq   :plain
            lda   #6               ;SPLIT out; MARK; x; LOOP
            ldx   #EGO_SPLIT
            jsr   EC_INSERT
            ldy   #4
            lda   #EGO_MARK
            sta   (CZ_AT),y
            lda   CZ_PP
            sta   CZ_A
            lda   CZ_PP+1
            sta   CZ_A+1
            lda   #EGO_LOOP
            ldx   #4
            jsr   EC_EMITZ
            ldy   #2               ;LOOP's offset field
            bra   :tgt
:plain      lda   #4               ;SPLIT out; x; SPLITB back
            ldx   #EGO_SPLIT
            jsr   EC_INSERT
            lda   CZ_PP
            sta   CZ_A
            lda   CZ_PP+1
            sta   CZ_A+1
            lda   #EGO_SPLITB
            ldx   #3
            jsr   EC_EMITZ
            ldy   #1
:tgt        clc                    ;the back branch -> AT+4
            lda   CZ_AT
            adc   #4
            sta   CZ_B
            lda   CZ_AT+1
            adc   #0
            sta   CZ_B+1
            jsr   EC_PUTOFF
            lda   CZ_AT            ;SPLIT out -> PP (the end)
            sta   CZ_A
            lda   CZ_AT+1
            sta   CZ_A+1
            lda   CZ_PP
            sta   CZ_B
            lda   CZ_PP+1
            sta   CZ_B+1
            ldy   #1
            jmp   EC_PUTOFF

* EC_OPT -- Comp.optional_chain: A = count of optional copies,
* CZ_AT = the first. [SPLIT end; x] repeated, inserted FIRST to
* LAST (here: built left to right, same bytes).
EC_OPT      sta   CZ_T2
            lda   #4
            ldx   #EGO_SPLIT
            jsr   EC_INSERT
            clc
            lda   CZ_AT
            adc   #4
            sta   CZ_CS
            lda   CZ_AT+1
            adc   #0
            sta   CZ_CS+1
            lda   CZ_T2
            sta   CZ_T3
:ap         dec   CZ_T3
            beq   :res
            lda   #EGO_SPLIT
            ldx   #3
            jsr   EC_EMITZ
            jsr   EC_COPYB
            bra   :ap
:res        lda   CZ_AT
            sta   CZ_A
            lda   CZ_AT+1
            sta   CZ_A+1
            lda   CZ_PP
            sta   CZ_B
            lda   CZ_PP+1
            sta   CZ_B+1
:rl         ldy   #1
            jsr   EC_PUTOFF
            clc
            lda   CZ_A
            adc   CZ_BL
            sta   CZ_A
            lda   CZ_A+1
            adc   CZ_BL+1
            sta   CZ_A+1
            clc
            lda   CZ_A
            adc   #4
            sta   CZ_A
            bcc   :n
            inc   CZ_A+1
:n          dec   CZ_T2
            bne   :rl
            rts

*---------------------------------------------------------------
* atoms (Comp.atom). Each exit sets CZ_KIND/CZ_NULL.
*---------------------------------------------------------------
EC_RETBYTE  stz   CZ_KIND
            stz   CZ_NULL
            rts
EC_RETANCH  lda   #2
            sta   CZ_KIND
            lda   #1
            sta   CZ_NULL
            rts

EC_ATOM     jsr   EC_NXT
            cmp   #$28             ;(
            bne   :a1
            jmp   EC_GROUP
:a1         cmp   #$2E             ;.
            bne   :a2
            lda   #EGO_ANY
            jsr   EC_EMIT
            bra   EC_RETBYTE
:a2         cmp   #$5E             ;^
            bne   :a3
            lda   #EGO_BOL
            bra   :anch
:a3         cmp   #$24             ;$
            bne   :a4
            lda   #EGO_EOL
:anch       jsr   EC_EMIT
            bra   EC_RETANCH
:a4         cmp   #$5B             ;[
            bne   :a5
            jsr   EC_BRACKET
            jmp   EC_EMITCLS
:a5         cmp   #$5C             ;\
            beq   EC_ESCAPE
            jmp   EC_EMITCH

EC_GROUP    ldx   CZ_DEP
            cpx   #NESTMAX
            bcc   :ok
            lda   #M_DEEP
            jmp   EC_REFUSE
:ok         jsr   EC_PEEK
            cmp   #$29
            bne   :real
            jsr   EC_SKIP          ;'()': one empty branch
            lda   #1
            sta   CZ_KIND
            sta   CZ_NULL
            rts
:real       inc   CZ_DEP
            ldx   CZ_DEP
            jsr   EC_INITFR
            jsr   EC_BRANCHES
            jsr   EC_PEEK
            cmp   #$29
            beq   :cl
            lda   #M_UNMATCHED
            jmp   EC_REFUSE
:cl         jsr   EC_SKIP
            jsr   EC_FINISH
            ldx   CZ_DEP
            lda   CF_FN,x
            sta   CZ_NULL
            lda   #1
            sta   CZ_KIND
            dec   CZ_DEP
            rts

* EC_ESCAPE -- after '\'
EC_ESCAPE   jsr   EC_PEEK
            bpl   :e1
            lda   #M_TRAILBS
            jmp   EC_REFUSE
:e1         jsr   EC_SKIP
            ldx   #3
:look       cmp   EC_ANCHC,x
            beq   :anch
            dex
            bpl   :look
            ldx   #3
:lk2        cmp   EC_CESC,x
            beq   :cls
            dex
            bpl   :lk2
            cmp   #$30
            bcc   :lit
            cmp   #$3A
            bcs   :nd
            lda   #M_BACKREF
            jmp   EC_REFUSE
:nd         sta   CZ_T0
            ora   #$20
            sec
            sbc   #$61
            cmp   #26
            bcs   :lit0
            lda   #M_BADESC
            jmp   EC_REFUSE
:lit0       lda   CZ_T0
:lit        jmp   EC_EMITCH
:anch       lda   EC_ANCHO,x
            jsr   EC_EMIT
            jmp   EC_RETANCH
:cls        stx   CZ_T2            ;0 w, 1 W, 2 s, 3 S
            jsr   EC_CLRTMP
            lda   #4               ;alnum
            ldx   CZ_T2
            cpx   #2
            bcc   :ac
            lda   #5               ;space
:ac         jsr   EC_ADDCLS
            lda   CZ_T2
            cmp   #2
            bcs   :nou
            lda   #$5F             ;_
            sta   CZ_T0
            sta   CZ_T1
            jsr   EC_SETRNG
:nou        lda   CZ_T2
            and   #1
            beq   :nn
            jsr   EC_COMPL         ;W and S are complements
:nn         jmp   EC_EMITCLS

* EC_EMITCH -- emit a literal char (A, 7 bit); -i: letters CHARI
EC_EMITCH   sta   CZ_T0
            lda   EG_FLAGS
            and   #EGF_I
            beq   :plain
            lda   CZ_T0
            ora   #$20
            sec
            sbc   #$61
            cmp   #26
            bcs   :plain
            lda   CZ_T0
            ora   #$20
            sta   CZ_T0
            lda   #EGO_CHARI
            bra   :em
:plain      lda   #EGO_CHAR
:em         jsr   EC_EMIT
            lda   CZ_T0
            jsr   EC_EMIT
            jmp   EC_RETBYTE

*---------------------------------------------------------------
* bracket expressions: bits accumulate in CLSTMP (16 bytes,
* bit c%8 of byte c/8, as egrep_vec.class_bytes)
*---------------------------------------------------------------
EC_CLRTMP   ldx   #15
            lda   #0
:l          sta   CLSTMP,x
            dex
            bpl   :l
            rts
EC_COMPL    ldx   #15
:l          lda   CLSTMP,x
            eor   #$FF
            sta   CLSTMP,x
            dex
            bpl   :l
            rts
* EC_FOLD -- close CLSTMP under ASCII case
EC_FOLD     ldx   #3
:l          lda   CLSTMP+8,x
            ora   CLSTMP+12,x
            and   EC_LETMASK,x
            sta   CZ_T0
            ora   CLSTMP+8,x
            sta   CLSTMP+8,x
            lda   CZ_T0
            ora   CLSTMP+12,x
            sta   CLSTMP+12,x
            dex
            bpl   :l
            rts
* EC_SETRNG -- set bits CZ_T0..CZ_T1 inclusive (T0 <= T1)
EC_SETRNG   lda   CZ_T0
            and   #7
            tax
            lda   EC_BITS,x
            pha
            lda   CZ_T0
            lsr   a
            lsr   a
            lsr   a
            tax
            pla
            ora   CLSTMP,x
            sta   CLSTMP,x
            lda   CZ_T0
            cmp   CZ_T1
            beq   :r
            inc   CZ_T0
            bra   EC_SETRNG
:r          rts
* EC_ADDCLS -- A = index into EC_NAMES/EC_RNGTAB: add its ranges
EC_ADDCLS   tay
            ldx   #0
:skip       tya
            beq   :go
            dey
            txa
            clc
            adc   EC_RNGTAB,x
            adc   EC_RNGTAB,x
            adc   #1
            tax
            bra   :skip
:go         stx   CZ_B
            lda   EC_RNGTAB,x
            sta   CZ_B+1
:pair       lda   CZ_B+1
            beq   :r
            dec   CZ_B+1
            ldx   CZ_B
            lda   EC_RNGTAB+1,x
            sta   CZ_T0
            lda   EC_RNGTAB+2,x
            sta   CZ_T1
            inx
            inx
            stx   CZ_B
            jsr   EC_SETRNG
            bra   :pair
:r          rts
* EC_FINDCLS -- the name [SRC, SRC+T6) -> index in A, or refuse
EC_FINDCLS  ldx   #0
            stz   CZ_T0
:name       ldy   #0
:ch         lda   EC_NAMES,x
            beq   :tend
            cpy   CZ_T6
            bcs   :sk
            eor   (CZ_SRC),y
            and   #$7F
            bne   :sk
            inx
            iny
            bra   :ch
:tend       cpy   CZ_T6
            beq   :found
:sk         lda   EC_NAMES,x
            beq   :sk2
            inx
            bra   :sk
:sk2        inx
            inc   CZ_T0
            lda   CZ_T0
            cmp   #12
            bcc   :name
            lda   #M_BADCLASS
            jmp   EC_REFUSE
:found      lda   CZ_T0
            rts

* EC_CLASSITEM -- '[:name:]' '[=c=]' '[.c.]' inside a bracket;
* SRC is at the kind char. Leaves SRC after the closing ']'.
EC_CLASSITEM jsr  EC_NXT
            sta   CZ_T3
            ldy   #0
:sc         lda   (CZ_SRC),y
            beq   :unterm
            and   #$7F
            cmp   CZ_T3
            bne   :sn
            iny
            lda   (CZ_SRC),y
            dey
            and   #$7F
            cmp   #$5D
            beq   :found
:sn         iny
            bne   :sc
:unterm     lda   #M_UNTERMBR
            jmp   EC_REFUSE
:found      sty   CZ_T6
            lda   CZ_T3
            cmp   #$3A
            beq   :named
            cpy   #1
            beq   :one
            lda   #M_BADCOLL
            jmp   EC_REFUSE
:one        lda   (CZ_SRC)
            and   #$7F
            sta   CZ_T0
            sta   CZ_T1
            jsr   :adv
            jmp   EC_SETRNG
:named      jsr   EC_FINDCLS
            pha
            jsr   :adv
            pla
            jmp   EC_ADDCLS
:adv        clc                    ;SRC += len + 2
            lda   CZ_SRC
            adc   CZ_T6
            sta   CZ_SRC
            bcc   :a1
            inc   CZ_SRC+1
:a1         jsr   EC_SKIP
            jmp   EC_SKIP

* EC_BRACKET -- after '['; bits -> CLSTMP (folded if -i, then
* negated if '^'), Comp.bracket
EC_BRACKET  jsr   EC_CLRTMP
            stz   CZ_T5            ;negated
            jsr   EC_PEEK
            cmp   #$5E
            bne   :nn
            inc   CZ_T5
            jsr   EC_SKIP
:nn         lda   #1
            sta   CZ_T4            ;first
:lp         jsr   EC_PEEK
            bpl   :ok
            lda   #M_UNTERMBR
            jmp   EC_REFUSE
:ok         jsr   EC_SKIP
            cmp   #$5D
            bne   :notend
            ldx   CZ_T4
            beq   :end
:notend     stz   CZ_T4
            sta   CZ_T2            ;lo
            cmp   #$5B
            bne   :range
            jsr   EC_PEEK
            cmp   #$3A
            beq   :k
            cmp   #$3D
            beq   :k
            cmp   #$2E
            bne   :range
:k          jsr   EC_CLASSITEM
            bra   :lp
:range      lda   CZ_T2
            sta   CZ_T0
            sta   CZ_T1
            jsr   EC_PEEK
            cmp   #$2D
            bne   :single
            jsr   EC_PEEK1
            bmi   :single
            cmp   #$5D
            beq   :single
            jsr   EC_SKIP          ;the '-'
            jsr   EC_NXT           ;hi
            cmp   CZ_T2
            bcs   :rok
            lda   #M_BADRANGE
            jmp   EC_REFUSE
:rok        sta   CZ_T1
:single     jsr   EC_SETRNG
            bra   :lp
:end        lda   EG_FLAGS
            and   #EGF_I
            beq   :nf
            jsr   EC_FOLD
:nf         lda   CZ_T5
            beq   :r
            jsr   EC_COMPL
:r          rts

* EC_EMITCLS -- CLSTMP -> FAIL (empty) or CLASS idx (dedup,
* first-use order, limit CLASSMAX)
EC_EMITCLS  ldx   #15
            lda   #0
:or         ora   CLSTMP,x
            dex
            bpl   :or
            cmp   #0
            bne   :ne
            lda   #EGO_FAIL
            jsr   EC_EMIT
            lda   #3               ;kind 'fail' (spec S6)
            sta   CZ_KIND
            stz   CZ_NULL
            rts
:ne         lda   #<CLASSTAB
            sta   CZ_B
            lda   #>CLASSTAB
            sta   CZ_B+1
            ldx   #0
:next       cpx   EG_NCLS
            bcs   :new
            ldy   #15
:cmp        lda   (CZ_B),y
            cmp   CLSTMP,y
            bne   :nomatch
            dey
            bpl   :cmp
            bra   :have
:nomatch    inx
            clc
            lda   CZ_B
            adc   #16
            sta   CZ_B
            bcc   :next
            inc   CZ_B+1
            bra   :next
:new        cpx   #CLASSMAX
            bcc   :add
            lda   #M_MANYCLS
            jmp   EC_REFUSE
:add        ldy   #15
:cp         lda   CLSTMP,y
            sta   (CZ_B),y
            dey
            bpl   :cp
            inc   EG_NCLS
:have       lda   #EGO_CLASS
            jsr   EC_EMIT
            txa
            jsr   EC_EMIT
            jmp   EC_RETBYTE

*---------------------------------------------------------------
* POST-PASS (egrep_ref.Comp.post): ordinals, mark slots, nmemo,
* nruns, L (g), the f sweeps, E and rec. Arrays live on pages at
* ARENA+512: F (bytes), G lo, G hi / start map ($FF = no insn).
*---------------------------------------------------------------
EC_POST     lda   #>ARENA
            clc
            adc   #2
            sta   PZ_BF
            sta   EGC_BFS
            adc   #16
            sta   PZ_BGL
            adc   #16
            sta   PZ_BGH
            stz   PZ_FP
            stz   PZ_GL
            stz   PZ_GH
            stz   PZ_N
            stz   PZ_NB
            stz   PZ_DEPM
            stz   PZ_MAXD
            stz   PZ_FT
            ldx   #0               ;init F = 0, start map = $FF
:ip         txa
            clc
            adc   PZ_BF
            sta   PZ_FP+1
            txa
            clc
            adc   PZ_BGH
            sta   PZ_GH+1
            ldy   #0
:ib         lda   #0
            sta   (PZ_FP),y
            lda   #$FF
            sta   (PZ_GH),y
            iny
            bne   :ib
            cpx   EG_PLEN+1
            beq   :id
            inx
            bra   :ip
:id         lda   #0               ;pass 1: starts, ords
            jsr   EC_SETH
            jsr   EC_FWALK
            lda   PZ_N
            sta   EG_NMEMO
            lda   PZ_MAXD
            cmp   #MARKMAX+1
            bcc   :m1
            lda   #M_MANYNULL
            jmp   EC_REFUSE
:m1         stz   EG_L
            stz   EG_L+1
            lda   #2               ;pass 2: g -> L
            jsr   EC_SETH
            jsr   EC_RSWEEP
            lda   #4               ;pass 3: f to a fixpoint
            jsr   EC_SETH
            lda   PZ_NB
            sta   EGC_RND
            lda   #1
            sta   EGC_FIRST
:rnd        stz   PZ_CHG
            jsr   EC_RSWEEP
            lda   PZ_CHG
            ora   EGC_FIRST
            stz   EGC_FIRST
            beq   :fdone
            lda   EGC_RND
            beq   :fdone
            dec   EGC_RND
            bra   :rnd
:fdone      stz   PZ_Q             ;E = max f over the entries
            stz   PZ_Q+1
            ldx   #PO_Q
            jsr   EC_GETF
            sta   EG_REC+1
            lda   #6
            jsr   EC_SETH
            jsr   EC_FWALK
            lda   #2
            sta   EG_REC
            lda   PZ_NB
            bne   :done            ;looped: rec = E*256+2
            lda   PZ_BGL           ;loop-free: ftot into G lo's
            sta   PZ_BF            ;page (G is dead), one sweep
            lda   #1
            sta   PZ_FT
            lda   #4
            jsr   EC_SETH
            jsr   EC_RSWEEP
            stz   PZ_Q
            stz   PZ_Q+1
            ldx   #PO_Q
            jsr   EC_GETF          ;ftot(0)
            clc
            adc   #2
            tax                    ;t = ftot(0)+2 <= 257
            lda   #0
            adc   #0
            cmp   EG_REC+1         ;t < rec ?
            bcc   :less
            bne   :done
            cpx   EG_REC
            bcs   :done
:less       sta   EG_REC+1
            stx   EG_REC
:done       rts
