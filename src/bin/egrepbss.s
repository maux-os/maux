*---------------------------------------------------------------
* egrepbss.s -- egrep's `dum` arena, SHARED by egrep.s and by
* the two test harnesses (src/test/egcomp.s, src/test/egvec.s).
* `put` it LAST, after libabss.s (it is anchored at LIBA_BSSEND
* like grep's arena, learning:01M0FNC75R7YSFRNS328WHXMHN), so it
* emits no image bytes.
*
* THE PUBLIC INTERFACE of the two native modules lives here:
*
*  egrepcomp.s   EGC_COMPILE
*      IN  EG_FLAGS (EGF_I|EGF_X), EG_NPAT, PATAREA, EG_ARENASZ
*      OUT carry CLEAR: PROG[0..EG_PLEN-1],
*      CLASSTAB[0..EG_NCLS*16-1],
*                       EG_NMEMO, EG_REC, EG_L, EG_NRUNS filled;
*          carry SET:   PTR0 -> NUL-terminated high-bit message
*                       (text AFTER "egrep: "); nothing else
*  valid egrepeng.s    EGE_SETUP  (once, after a successful
*      compile) IN  the compile outputs above, EG_KSTEPS (0 =
*          KSTEPS), EG_STKCAP (plain-mode stack records, 0 =
*          what fits), EG_FORCEMEMO (nonzero: every line runs in
*      memo mode) OUT dispatch tables, MEMO/BTSTK laid out in
*                ARENA EGE_RUN  (per line)
*      IN  MATCHBUF[0..EG_LEN-1] (7-bit text), EG_LEN
*      OUT carry CLEAR: line selected;
*          carry SET: A = EGE_NOMATCH | EGE_STKOVF | EGE_STEPOVF
*          EG_STEPS(3) steps of the final run, EG_HIGH(2)
*          records high-water over both runs, EG_REDO, EG_MODE
*          (0 plain,
*          1 memo) describe the run just made.
*---------------------------------------------------------------
            dum   LIBA_BSSEND
EG_FLAGS    ds    1
EG_NPAT     ds    1
EG_PLEN     ds    2
EG_NMEMO    ds    1
EG_REC      ds    2              ;stack bound, records
EG_L        ds    2              ;longest non-memo chain
EG_NRUNS    ds    1
EG_NCLS     ds    1
EG_ARENASZ  ds    2              ;bytes available to MEMO+BTSTK
                                 ;(set by the caller)
EG_KSTEPS   ds    2
EG_STKCAP   ds    2
EG_FORCEMEMO ds   1
EG_LEN      ds    1
EG_STEPS    ds    3
EG_HIGH     ds    2
EG_REDO     ds    1
EG_MODE     ds    1
EG_FIRST    ds    1              ;engine: first-byte prefilter
                                 ;byte
EG_FFLAGS   ds    1              ;engine: bit0 bol-only, bit1
                                 ;prefilter valid, bit2 caseless
                                 ;prefilter
MARKS       ds    MARKMAX
CLASSTAB    ds    CLASSMAX*16
PATAREA     ds    PATAREASZ
MATCHBUF    ds    LINEMAX+2
LINEBUF     ds    LINEMAX+2
CBUF        ds    255
PATHBUF     ds    65
DTAB        ds    40             ;engine: handler address table
                                 ;(data, so the text stays
                                 ;immutable)
PROG        ds    PROGMAX
*-- COMPILER SCRATCH (egrepcomp.s): live only while EGC_COMPILE
*-- runs. FIXED bss (it used to overlay the base of ARENA with a
*-- second `dum ARENA`; the native nas build cannot express an
*-- overlay, and ~180 bytes of arena is the price).
CF_BSL      ds    13             ;frame: current branch start
CF_BSH      ds    13
CF_JHL      ds    13             ;frame: open JMP chain head
CF_JHH      ds    13
CF_FN       ds    13             ;frame: some branch is nullable
CF_SN       ds    13             ;seq: nullable so far
CF_SC       ds    13             ;seq: items so far
CF_ATL      ds    13             ;rep: start of the current atom
CF_ATH      ds    13
CLSTMP      ds    16             ;bracket bits being built
EGC_SSP     ds    1              ;SP at EGC_COMPILE entry
EGC_PEND    ds    2              ;PROG+PROGMAX
EGC_NP      ds    1              ;patterns left
EGC_BFS     ds    1              ;page of the F array
EGC_RND     ds    1              ;f sweeps left
EGC_FIRST   ds    1
EGC_ACC     ds    3              ;24-bit step bound
*-- engine-private cells (egrepeng.s): kept out of zero page
*-- because they are read once per line / per mode entry.
E_KC        ds    2              ;plain step counter start: ~K
E_SLIMP     ds    2              ;plain-mode last record address
E_MB        ds    2              ;memo rows base (stack end)
*-- the 5 bytes just below ARENA are the bottom-of-stack record
*-- (kind EGR_END): popping it means "this start is exhausted".
BTSENT      ds    5
*-- everything above is FIXED bss; the arena is whatever
*-- remains.
ARENA       ds    0
EGBSS_END
            err   ARENA/ARENA_END      ;arena must not start
                                       ;past the window top
            err   ARENA+20480/ARENA_END ;and must leave >= 20 KB
                                        ;for MEMO+BTSTK
            dend
