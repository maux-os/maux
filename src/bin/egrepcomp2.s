*---------------------------------------------------------------
* egrepcomp2.s -- the ERE compiler, second half: the post-pass
* (EC_SETH .. EC_REFUSE's message table). PUT by egrep.s and the
* test harnesses straight AFTER egrepcomp.s, which holds the
* equates, zero-page maps and the parse half. Split out so real
* Merlin's source buffer (check-dialect budget 3) holds the
* manifest plus the largest put. Contract: egrepbss.s header.
*---------------------------------------------------------------
* EC_SETH -- A = 2*handler index (EC_HTAB)
EC_SETH     tax
            lda   EC_HTAB,x
            sta   PZ_HND
            lda   EC_HTAB+1,x
            sta   PZ_HND+1
            rts
EC_DOHND    jmp   (PZ_HND)

* EC_SETI -- PZ_I := the 16-bit at PZ_Q+X (X = PO_Q/PO_NX/PO_TG)
EC_SETI     lda   PZ_Q,x
            sta   PZ_I
            lda   PZ_Q+1,x
            sta   PZ_I+1
            rts
* EC_QSET -- pointers PZ_FP/GL/GH for PZ_I; Y := low byte
EC_QSET     clc
            lda   PZ_I+1
            adc   PZ_BF
            sta   PZ_FP+1
            lda   PZ_I+1
            adc   PZ_BGL
            sta   PZ_GL+1
            lda   PZ_I+1
            adc   PZ_BGH
            sta   PZ_GH+1
            ldy   PZ_I
            rts
* EC_GETF -- X = PO_* of an offset: A = F[offset]
EC_GETF     jsr   EC_SETI
            jsr   EC_QSET
            lda   (PZ_FP),y
            rts
* EC_GETG -- X = PO_* of an offset: A = G lo, X = G hi
EC_GETG     jsr   EC_SETI
            jsr   EC_QSET
            lda   (PZ_GH),y
            tax
            lda   (PZ_GL),y
            rts

* EC_DECODE -- PZ_Q -> PZ_PA, PZ_OP, PZ_LEN (run + its atom),
* PZ_NX, and PZ_TG for SPLIT SPLITB JMP LOOP
EC_DECODE   clc
            lda   PZ_Q
            adc   #<PROG
            sta   PZ_PA
            lda   PZ_Q+1
            adc   #>PROG
            sta   PZ_PA+1
            lda   (PZ_PA)
            sta   PZ_OP
            tax
            lda   EC_LENT,x
            sta   PZ_LEN
            cpx   #EGO_RSTAR
            beq   :run
            cpx   #EGO_RPLUS
            bne   :nr
:run        ldy   #2
            lda   (PZ_PA),y
            tay
            lda   EC_LENT,y
            clc
            adc   PZ_LEN
            sta   PZ_LEN
:nr         clc
            lda   PZ_Q
            adc   PZ_LEN
            sta   PZ_NX
            lda   PZ_Q+1
            adc   #0
            sta   PZ_NX+1
            ldy   #1
            cpx   #EGO_SPLIT
            beq   :tg
            cpx   #EGO_SPLITB
            beq   :tg
            cpx   #EGO_JMP
            beq   :tg
            cpx   #EGO_LOOP
            bne   :nt
            iny
:tg         clc
            lda   (PZ_PA),y
            adc   PZ_Q
            sta   PZ_TG
            iny
            lda   (PZ_PA),y
            adc   PZ_Q+1
            sta   PZ_TG+1
:nt         rts

* EC_FWALK -- every instruction, in order, through PZ_HND
EC_FWALK    stz   PZ_Q
            stz   PZ_Q+1
:lp         lda   PZ_Q
            cmp   EG_PLEN
            lda   PZ_Q+1
            sbc   EG_PLEN+1
            bcs   :r
            jsr   EC_DECODE
            jsr   EC_DOHND
            clc
            lda   PZ_Q
            adc   PZ_LEN
            sta   PZ_Q
            bcc   :lp
            inc   PZ_Q+1
            bra   :lp
:r          rts
* EC_RSWEEP -- every instruction, last to first, through PZ_HND
EC_RSWEEP   lda   EG_PLEN
            sta   PZ_Q
            lda   EG_PLEN+1
            sta   PZ_Q+1
:lp         lda   PZ_Q
            ora   PZ_Q+1
            beq   :r
            lda   PZ_Q
            bne   :d
            dec   PZ_Q+1
:d          dec   PZ_Q
            ldx   #PO_Q
            jsr   EC_SETI
            jsr   EC_QSET
            lda   (PZ_GH),y
            cmp   #$FF
            beq   :lp              ;inside an instruction
            jsr   EC_DECODE
            jsr   EC_DOHND
            bra   :lp
:r          rts

* handler 0: starts, ordinals, mark slots, counts
EC_HINIT    ldx   #PO_Q
            jsr   EC_SETI
            jsr   EC_QSET
            lda   #0
            sta   (PZ_GH),y
            ldx   PZ_OP
            lda   EC_CAT,x
            cmp   #4
            bcc   :nm
            lda   PZ_N             ;ordinal at LEN-1
            cmp   #ORDMAX
            bcc   :o
            lda   #M_ALTS
            jmp   EC_REFUSE
:o          ldy   EC_LENT,x
            dey
            sta   (PZ_PA),y
            inc   PZ_N
            lda   EC_CAT,x
            cmp   #5
            bne   :n5
            inc   PZ_NB
            bra   :nm
:n5         cmp   #6
            bne   :nm
            inc   EG_NRUNS
:nm         cpx   #EGO_MARK
            bne   :nmk
            ldy   #1
            lda   PZ_DEPM
            sta   (PZ_PA),y
            inc   PZ_DEPM
            lda   PZ_DEPM
            cmp   PZ_MAXD
            bcc   :r
            sta   PZ_MAXD
            rts
:nmk        cpx   #EGO_LOOP
            bne   :r
            dec   PZ_DEPM
            ldy   #1
            lda   PZ_DEPM
            sta   (PZ_PA),y
:r          rts

* handler 1: g (longest chain of non-memo instructions) -> L
EC_HG       ldx   PZ_OP
            lda   EC_CAT,x
            beq   :nx
            cmp   #2
            beq   :nx
            cmp   #1
            beq   :one
            cmp   #3
            beq   :tg
            lda   #0
            sta   PZ_V
            sta   PZ_V+1
            bra   :st
:one        lda   #1
            sta   PZ_V
            stz   PZ_V+1
            bra   :st
:tg         ldx   #PO_TG
            bra   :ad
:nx         ldx   #PO_NX
:ad         jsr   EC_GETG
            clc
            adc   #1
            sta   PZ_V
            txa
            adc   #0
            sta   PZ_V+1
:st         ldx   #PO_Q
            jsr   EC_SETI
            jsr   EC_QSET
            lda   PZ_V
            sta   (PZ_GL),y
            lda   PZ_V+1
            sta   (PZ_GH),y
            lda   PZ_V+1           ;L = max(L, g)
            cmp   EG_L+1
            bcc   :r
            bne   :nl
            lda   PZ_V
            cmp   EG_L
            bcc   :r
            beq   :r
:nl         lda   PZ_V
            sta   EG_L
            lda   PZ_V+1
            sta   EG_L+1
:r          rts

* EC_INC1 -- A := min(A+1, 255)
EC_INC1     cmp   #$FF
            bcs   :r
            adc   #1
:r          rts

* handler 2: f (PZ_FT set: ftot, consuming ops pass through)
EC_HF       ldy   PZ_OP
            lda   EC_CAT,y
            beq   :c0
            cmp   #1
            beq   :zero
            cmp   #2
            beq   :nx
            cmp   #3
            beq   :tg
            cmp   #4
            beq   :split
            cmp   #5
            beq   :back
            ldx   #PO_NX           ;RSTAR/RPLUS
            jsr   EC_GETF
            jsr   EC_INC1
            bra   :clip
:c0         lda   PZ_FT
            beq   :zero
:nx         ldx   #PO_NX
            jsr   EC_GETF
            bra   :clip
:tg         ldx   #PO_TG
            jsr   EC_GETF
            bra   :clip
:zero       lda   #0
            bra   :clip
:split      ldx   #PO_NX           ;max(1+f(next), f(target))
            jsr   EC_GETF
            jsr   EC_INC1
            sta   PZ_V
            ldx   #PO_TG
            jsr   EC_GETF
            bra   :max
:back       ldx   #PO_TG           ;max(1+f(target), f(next))
            jsr   EC_GETF
            jsr   EC_INC1
            sta   PZ_V
            ldx   #PO_NX
            jsr   EC_GETF
:max        cmp   PZ_V
            bcs   :clip
            lda   PZ_V
:clip       cmp   EG_NMEMO
            bcc   :st
            lda   EG_NMEMO
:st         sta   PZ_V
            ldx   #PO_Q
            jsr   EC_GETF
            cmp   PZ_V
            beq   :r
            lda   PZ_V
            sta   (PZ_FP),y
            inc   PZ_CHG
:r          rts

* handler 3: E = max f(entry); entry = after an atom or a run
EC_HE       ldy   PZ_OP
            lda   EC_CAT,y
            beq   :ent
            cmp   #6
            bne   :r
:ent        ldx   #PO_NX
            jsr   EC_GETF
            cmp   EG_REC+1
            bcc   :r
            sta   EG_REC+1
:r          rts

*---------------------------------------------------------------
* compile_set's two resource refusals, in the model's order:
* need_bytes = rec*5 + nmemo*32 > arena; steps_bound >= 2^24
*---------------------------------------------------------------
EC_BOUNDS   lda   EG_REC
            sta   PZ_V
            lda   EG_REC+1
            sta   PZ_V+1
            stz   PZ_V+2
            ldx   #2
:sh         asl   PZ_V
            rol   PZ_V+1
            rol   PZ_V+2
            dex
            bne   :sh
            clc
            lda   PZ_V
            adc   EG_REC
            sta   PZ_V
            lda   PZ_V+1
            adc   EG_REC+1
            sta   PZ_V+1
            lda   PZ_V+2
            adc   #0
            sta   PZ_V+2
            lda   EG_NMEMO
            lsr   a
            lsr   a
            lsr   a
            tax
            lda   EG_NMEMO
            asl   a
            asl   a
            asl   a
            asl   a
            asl   a
            clc
            adc   PZ_V
            sta   PZ_V
            txa
            adc   PZ_V+1
            sta   PZ_V+1
            lda   PZ_V+2
            adc   #0
            sta   PZ_V+2
            bne   :arena
            lda   EG_ARENASZ
            cmp   PZ_V
            lda   EG_ARENASZ+1
            sbc   PZ_V+1
            bcs   :s1
:arena      lda   #M_ARENA
            jmp   EC_REFUSE
:s1         stz   PZ_V             ;S=256+512*nm+32896*nr
            lda   #1
            sta   PZ_V+1
            stz   PZ_V+2
            ldx   EG_NMEMO
            beq   :n1
:a1         lda   PZ_V+1
            clc
            adc   #2
            sta   PZ_V+1
            bcc   :a1b
            inc   PZ_V+2
:a1b        dex
            bne   :a1
:n1         ldx   EG_NRUNS
            beq   :n2
:a2         clc
            lda   PZ_V
            adc   #$80
            sta   PZ_V
            lda   PZ_V+1
            adc   #$80
            sta   PZ_V+1
            bcc   :a2b
            inc   PZ_V+2
:a2b        dex
            bne   :a2
:n2         clc                    ;M = L+1, acc = S*M (24 bits)
            lda   EG_L
            adc   #1
            sta   PZ_Q
            lda   EG_L+1
            adc   #0
            sta   PZ_Q+1
            stz   EGC_ACC
            stz   EGC_ACC+1
            stz   EGC_ACC+2
            ldx   #16
:mu         asl   EGC_ACC
            rol   EGC_ACC+1
            rol   EGC_ACC+2
            bcs   :over
            asl   PZ_Q
            rol   PZ_Q+1
            bcc   :nb
            clc
            lda   EGC_ACC
            adc   PZ_V
            sta   EGC_ACC
            lda   EGC_ACC+1
            adc   PZ_V+1
            sta   EGC_ACC+1
            lda   EGC_ACC+2
            adc   PZ_V+2
            sta   EGC_ACC+2
            bcs   :over
:nb         dex
            bne   :mu
            rts
:over       lda   #M_STEPS
            jmp   EC_REFUSE

*---------------------------------------------------------------
* tables (immutable data)
*---------------------------------------------------------------
* instruction length / category by opcode. category: 0 consuming
* 1 MATCH FAIL  2 pass-through  3 JMP  4 SPLIT  5 SPLITB LOOP
* 6 RSTAR RPLUS (4..6 are memo points; ordinal at LEN-1)
EC_LENT     dfb   1,2,2,1,2,4,4,3,1,1,1,1,1,1,2,5,2,2,1
EC_CAT      dfb   1,0,0,0,0,4,5,3,2,2,2,2,2,2,2,5,6,6,1
EC_HTAB     da    EC_HINIT,EC_HG,EC_HF,EC_HE
EC_BITS     dfb   1,2,4,8,16,32,64,128
EC_LETMASK  dfb   $FE,$FF,$FF,$07
EC_ANCHC    dfb   $3C,$3E,$62,$42          ;< > b B
EC_ANCHO    dfb   EGO_WBEG,EGO_WEND,EGO_WORDB,EGO_NWORDB
EC_CESC     dfb   $77,$57,$73,$53          ;w W s S
* POSIX class names (NUL separated, LOW-bit `asc`; EC_FINDCLS
* compares through `and #$7F`, so the bit is moot) and,
* in the same order, their ranges: count, then lo,hi pairs
EC_NAMES    asc   'alpha'
            dfb   0
            asc   'digit'
            dfb   0
            asc   'lower'
            dfb   0
            asc   'upper'
            dfb   0
            asc   'alnum'
            dfb   0
            asc   'space'
            dfb   0
            asc   'blank'
            dfb   0
            asc   'cntrl'
            dfb   0
            asc   'print'
            dfb   0
            asc   'graph'
            dfb   0
            asc   'punct'
            dfb   0
            asc   'xdigit'
            dfb   0
EC_RNGTAB   dfb   2,65,90,97,122              ;alpha
            dfb   1,48,57                     ;digit
            dfb   1,97,122                    ;lower
            dfb   1,65,90                     ;upper
            dfb   3,48,57,65,90,97,122        ;alnum
            dfb   2,9,13,32,32                ;space
            dfb   2,9,9,32,32                 ;blank
            dfb   2,0,31,127,127              ;cntrl
            dfb   1,32,126                    ;print
            dfb   1,33,126                    ;graph
            dfb   4,33,47,58,64,91,96,123,126 ;punct
            dfb   3,48,57,65,70,97,102        ;xdigit
* refusal texts, NUL terminated, text after "egrep: "
EC_MSGS     asc   "empty alternative"
            dfb   0
            asc   "repetition operator operand invalid"
            dfb   0
            asc   "nested repetition operators"
            dfb   0
            asc   "interval not terminated"
            dfb   0
            asc   "invalid interval"
            dfb   0
            asc   "repeat count too large (max 255)"
            dfb   0
            asc   "unmatched ("
            dfb   0
            asc   "trailing backslash"
            dfb   0
            asc   "unterminated bracket expression"
            dfb   0
            asc   "invalid range in bracket expression"
            dfb   0
            asc   "unknown character class"
            dfb   0
            asc   "invalid collating element"
            dfb   0
            asc   "unknown escape"
            dfb   0
            asc   "backreferences are not supported "
            asc   "(use pcregrep)"
            dfb   0
            asc   "groups nested too deeply"
            dfb   0
            asc   "too many bracket classes"
            dfb   0
            asc   "too many nullable repeated groups"
            dfb   0
            asc   "pattern too complex (program full)"
            dfb   0
            asc   "pattern too complex "
            asc   "(too many alternatives)"
            dfb   0
            asc   "pattern too complex (stack bound "
            asc   "exceeds the arena)"
            dfb   0
            asc   "pattern too complex (step bound)"
            dfb   0
