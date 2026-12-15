*---------------------------------------------------------------
* playtestb.s -- image body for playtest.s.
* Split out so the top-level stays a thin MANIFEST: real
* Merlin holds the resident top-level source AND the PUT
* file being read in the same 41215-byte buffer, so every
* byte here would come off every module's budget.
* (learning:01M051EM2HQ3ZVJTR1W9P3G86J)
*---------------------------------------------------------------


R_SH_PID        equ $1200
R_WAIT_PID      equ $1201
R_SH_STATUS     equ $1202
R_DONE          equ $1210
R_ERR           equ $1211
R_STEP          equ $1212
* -- INIT (docs/COVER-OFF.md sec 1). pid 1 respawns the console
* -- shell instead of parking, so `exit` at the prompt is no
* -- longer the end of the session. Observable by a gate:
R_RESPAWN       equ $1213      ;shells started after the first
R_FAST          equ $1214      ;too-fast exits in a row
R_T0            equ $1215      ;tick count at the last spawn
R_TMODE         equ $1217      ;K_TIMER_MODE as SYS_TICK reports
R_RCPID         equ $1218      ;pid /etc/rc got, 0 = none
R_RCDONE        equ $1219      ;boot script: a ONE-SHOT
R_BACKOFF       equ $121A      ;back-offs taken (flaps survived)
R_ISSLEN        equ $121E      ;bytes of /etc/issue printed
ISS_BUF         equ $1100      ;its read buffer, 255 bytes
R_SPIN          equ $121B      ;no-tick back-off: syscall count
INIT_FLAPT      equ 120        ;ticks; 2 s at 60 Hz
INIT_FLAPN      equ 5          ;that many in a row = back off
INIT_COOPN      equ 16         ;same, when there is no tick
INIT_BACKH      equ 3          ;back-off = this many x 256 ticks
                               ;(768 ticks, 12.8 s at 60 Hz)
INIT_POLLH      equ 200        ;poll ceiling: x 256 syscalls

* -- HOLD/READY/GO handshake (docs/CONSOLE.md section 6/11b, --
* 2026-08-19), so check_play.py can assert the boot-time --
* TTY_VT_SUITE battery cell by cell BEFORE the post-battery --
* clear (Fix 1) erases them. Fixed addresses in MAIN memory --
* -- ENTRY runs before any process/aux-bank switching, same as
* -- TTY_VT_SUITE itself, so these must be readable/pokeable by
* a -- harness before the FIRST emulator step, surviving
* ProDOS's -- own boot + BRUN of this SYSTEM file. $9300 follows
* the -- bankcopytest/writelanding precedent
* (scripts/check_bankcopy.py, --
* scripts/experiment_writelanding.py) and was independently --
* re-verified for THIS image/boot path (full ProDOS, not a raw
* -- block-0 loader): poked before the first step, it still
* reads -- back unchanged at the shell prompt.
*
* MOVED $9300 -> $97FC, 2026-09-20, and the reason is the whole
* point of this block. This image loads FLAT from $2000 and its
* sanctioned ceiling is PMLI_IBF_BASE ($9800) -- 30,720 B. The
* handshake sat at $9300, which is 29,440 B in, i.e. INSIDE the
* image's own growth room and 107 B above where the image
* actually ended. So ~100 B of new code in this file loaded
* OVER the magic the gate had poked, the pause never engaged,
* and FIFTEEN gates went red on BOTH hosts with `timed out
* waiting for TTY_VT_SUITE checkpoint (READY)` -- naming a
* battery that had nothing to do with it. Nothing gated the
* collision, because 30,720 was the only ceiling anyone had
* written down.
*
* At $97FC the four bytes are the LAST four below the ceiling,
* so the only image that can reach them is one that is already
* over budget -- and check_kernel_images.py fails that image
* first, by name. The two limits are now the same limit.
* MOVED $97E8-$97FF -> $9FE8-$9FFF, 2026-10-21 (B1): the pool
* went to $A000, so the block is again the last bytes below it.
PT_HOLD         equ $9FE8      ;gate pokes the TWO-BYTE magic
PT_HOLD2        equ $9FEB      ;$C5/$AA (HOLD and HOLD2) before
                               ;the first step to pause after
                               ;TTY_VT_SUITE; anything else
                               ;(default -- real play, MAME,
                               ;AppleWin) = no pause, boot
                               ;clears immediately. Two exact
                               ;bytes, not "nonzero": cold
                               ;hardware with randomized RAM
                               ;must not wander into a GO-less
                               ;spin (1/65536 vs a coin flip per
                               ;bit pattern)
PT_HOLD_MAG1    equ $C5
PT_HOLD_MAG2    equ $AA
PT_READY        equ $9FE9      ;boot writes $55 here once paused
                               ;and waiting for GO
PT_GO           equ $9FEA      ;gate pokes $5A here, after
                               ;running its battery asserts, to
                               ;release the boot into the clear
                               ;+ sh spawn

* -- Same two-exact-byte poke pattern as HOLD, two more knobs
* -- (S3 console gates, 2026-08-23):
* -- N80: check_play80n.py pokes $E8/$1C before the first step;
* -- ENTRY then requests the NATIVE 80-column backend
* -- (TTY_BKND_REQ=2) before PRC_INIT runs TTY_INIT. Default
* -- (no poke) keeps auto selection, so check-play/check-play80
* -- see exactly the image they always saw.
* -- VC: check_vc.py pokes $7A/$B3; ENTRY then runs VC_SUITE --
* -- the per-console state roundtrip -- right after
* -- TTY_VT_SUITE, parking its verdict at R_VC_DONE for the
* -- gate to peek.
PT_N80          equ $9FEC
PT_N80B         equ $9FED
PT_N80_MAG1     equ $E8
PT_N80_MAG2     equ $1C
PT_VC           equ $9FEE
PT_VC2          equ $9FEF
PT_VC_MAG1      equ $7A
PT_VC_MAG2      equ $B3
R_VC_DONE       equ $9FF8      ;$66 = suite passed, $99 = failed
* -- F40: check_play.py / check_vc.py poke $F4/$0A before the
* -- first step; ENTRY then FORCES 40 columns (TTY_BKND_REQ=1).
* -- Auto boots the best surface present since 2026-09-03 (the
* -- card, else built-in 80), and those gates assert 40 cols.
PT_F40          equ $9FF0
PT_F40B         equ $9FF1
PT_F40_MAG1     equ $F4
PT_F40_MAG2     equ $0A
R_VC_ERR        equ $9FF9      ;failing step number on $99
R_VC_STEP       equ $9FFA      ;progress marker
R_VC_CK         equ $9FFC      ;live checksum lo/hi
R_VC_CKA        equ $9FFE      ;expected checksum lo/hi

SH_PATH         equ $1000
SH_ARG0         equ SH_PATH+5  ;the "sh",0 tail of the path
SPAWN_PARM      equ $1040
WAIT_PARM       equ $1050
ARGV_ARR        equ $1060
TICK_PARM       equ $1070
TICK_BUF        equ $1078
RC_PATH         equ $1090      ;[len][chars][0]: the MLI form
                               ;at +0, the spawn form at +1
RC_ARGP         equ $1091      ;== RC_PATH+1, spelled out: no
                               ;expression, no precedence doubt
RC_OPARM        equ $10A0      ;MLI OPEN parmlist (+5 = refnum)
RC_PCOPEN       equ 3          ;inc/mli.equ PCOUNT_OPEN
RC_PCCLOSE      equ 1          ;inc/mli.equ PCOUNT_CLOSE
ENTRY       sei
            cld
            ldx   #$FF
            txs

            jsr   INSTALL_COPY
            jsr   SCH_INIT
            jsr   TIMER_PROBE
* -- wire up `bye` (entry.s K_BYE_VEC comment, kbye.s's own
* -- header): playtest is the one image that actually calls
* -- SYS_BYE (check-bye's own target), so it is the one image
* -- that overwrites the K_BYE_VEC default -- with K_BYE_TRAMP's
* -- address, not PRC_BYE's own (PRC_BYE is segment-resident).
* -- INLINED 2026-09-27 (coordinator review, budget trim):
* -- PRC_BYE_INIT had exactly one caller (here); a `jsr`+`rts`
* -- round a 4-line body was pure overhead.
            lda   #<K_BYE_TRAMP
            sta   K_BYE_VEC
            lda   #>K_BYE_TRAMP
            sta   K_BYE_VEC+1
* -- N80 knob: must land BEFORE PRC_INIT, whose TTY_INIT reads
* -- TTY_BKND_REQ exactly once.
            lda   PT_N80
            cmp   #PT_N80_MAG1
            bne   :non80
            lda   PT_N80B
            cmp   #PT_N80_MAG2
            bne   :non80
            lda   #2
            sta   TTY_BKND_REQ             ;force native 80-col
:non80      lda   PT_F40
            cmp   #PT_F40_MAG1
            bne   :nof40
            lda   PT_F40B
            cmp   #PT_F40_MAG2
            bne   :nof40
            lda   #1
            sta   TTY_BKND_REQ             ;force 40-col (gates)
:nof40
            jsr   PRC_INIT
* -- BSEG (docs/KSPACE3.md sec 4.3): load the boot-once half of
* -- the harness into the idle io_buffer pool, jump into it.
* -- Poison the signature BEFORE the load: KSEG_ONE cannot see a
* -- file truncated on a page boundary (clean EOF = success),
* -- and
* -- the signature is the segment's LAST byte, so it is $B5 only
* -- if every page arrived, and only if it was not already $B5.
            stz   BSEG_SIG
            ldy   K_BOOTPFX               ;"/VOL/KSEG" ->
            lda   #BSEG_LTR               ;"/VOL/BSEG"
            sta   K_BOOTPFX-3,y
            lda   #>BSEG_ORG
            ldx   #BSEG_MAXPG
            jsr   KSEG_ONE                ;halts on error / 0 pg
            ldy   K_BOOTPFX
            lda   #KSEG_LTR
            sta   K_BOOTPFX-3,y           ;bye's reload needs it
            lda   BSEG_SIG
            cmp   #BSEG_SIGV
            bne   :short
            jmp   BOOT_TAIL
:short      lda   #K_HALT_KSEG
            jmp   PRC_HALT_CORE
