*---------------------------------------------------------------
* ffstamp.s -- the ONE synthesizer of the installed $FFxx page
* (KSPACE3 step A, docs/KSPACE3.md sec 4.2). `put` right after
* ffpage.s in every manifest that puts ffpage.s.
*
* The template (ffpage.s) is now 60 stub bytes + the 6 vector
* bytes (FFP_VECS), 66 B. The installed page is built, not
* copied: zero $FF00-$FFFF, stub bytes to $FF00, vector bytes
* to $FFFA. Byte-identical to the old 256-byte copy (BANK_ID
* is left as the template's placeholder 0; the caller that
* wants a real value stamps it).
*
* Nothing else may read FFP_SYSC_ENT/FFP_VECS (check-ffstamp).
*
* FFP_FILL_BK -- A = target aux bank. Selects the bank, opens
* the LC for write, flips ALTZP to it, fills, flips back,
* rts. NO stack traffic while ALTZP is aux: the return address
* was pushed on the caller's own stack before the flip and is
* popped after it (learning:01M11232CZ3JC28XXK6HM7RXHN). X is
* kept; A and Y are not.
* FFP_FILL -- the same fill into whatever LC is mapped NOW
* (main callers: the caller opens the LC write latch itself
* with two reads of LCBANK2_RAM, ALTZP main). The trailing
* ALTZPMAIN is a no-op for them.
*
* The literal 59 is FFP_VECS-FFP_SYSC_ENT-1 (a forward EQU
* would be a silent miscompile, learning:01M05519PC55WGJNE4PY5-
* HX4TH); check-ffstamp ties it in every listing.
*---------------------------------------------------------------
FFP_FILL_BK sta   BANKSEL
            lda   LCBANK2_RAM
            lda   LCBANK2_RAM
            sta   ALTZPAUX
FFP_FILL    ldy   #0
            tya
:z          sta   $FF00,y
            iny
            bne   :z
            ldy   #59
:h          lda   FFP_SYSC_ENT,y
            sta   $FF00,y
            dey
            bpl   :h
            ldy   #5
:v          lda   FFP_VECS,y
            sta   $FFFA,y
            dey
            bpl   :v
            sta   ALTZPMAIN
            rts
