;**********************************************************
;*
;* awknummap.inc -- AWKNUM's shared memory map
;*
;* Included by BOTH halves of the number layer:
;*   src/awk/awknum.pla      the PLASMA module (low image): the
;*                           int32 fast path and the loader
;*   src/awk/awknumlc.acme  the language-card segment: the
;*                           parser and printf glue
;* docs/AWK-NOTES.md sec 11.10 is the design.
;*
;* ZERO PAGE $34-$5C belongs to AWKNUM while one of its entries
;* runs.  SANE owns $00-$33 (no save/restore), the PLASMA VM owns
;* $06-$09 transient and $9E-$CF; $5D-$9D are free.  Nothing else
;* in awk may keep state in $00-$5C across a call into the
;* number layer.
;*
;*   $34-$37 NA   int32 operand A (also acc10's temp)
;*   $38-$3B NB   int32 operand B
;*   $3C-$3F NR   int32 result; the number being printed or
;*                parsed
;*   $40-$44 NT   scratch; utoa's BCD accumulator
;*   $45-$47      NCT NSG NSA: counters and flags
;*   $48-$4D      NPA NPB NPD: pointers
;*   $4E     NSV  the PLASMA eval-stack index, saved at entry
;*   $50-$5C      the glue's pointers and temps (WP SP NL PV
;*                T1-T3 LIM)
;*
;* LANGUAGE CARD ($D000-$FEFF of the process's own card; the
;* kernel owns $FF00-$FFFF):
;*
;*   $D000-$DFFF  glue code (awknumlc.acme), segment A: the $C08B
;*                side, the default
;*   $D000-$DFFF  the OTHER side ($C083): segment E,
;*                the exact engine (code to $D8FF, its variables
;*                $D900, numerator $DA00, BCD $DB00, the digit store
;*                $DC00-$DFFF) -- entered and left from segment B only
;*   $E000-$F7FF  FP6502 (/usr/lib/SANE)
;*   $F800-$FBFF  glue code, segment B (common: visible from both banks)
;*   $FC60-$FCFF  the glue's variables (awknumlc.acme)
;*   $FD00-$FD04  the parser's decimal record header (DSGN DEXP DLEN)
;*   $FD05-$FDFF  DDIG: the literal's digits (up to 250)
;*   $FE00-$FEFF  free
;*
;* THE GLUE'S ENTRY TABLE is the first 15 bytes of segment A:
;* five JMPs.  The low image reaches the glue through them
;* only.  awknumlc.acme asserts each address.
;**********************************************************
NA0     =   $34
NA1     =   $35
NA2     =   $36
NA3     =   $37
NB0     =   $38
NB1     =   $39
NB2     =   $3A
NB3     =   $3B
NR0     =   $3C
NR1     =   $3D
NR2     =   $3E
NR3     =   $3F
NT0     =   $40
NT1     =   $41
NT2     =   $42
NT3     =   $43
NT4     =   $44
NCT     =   $45
NSG     =   $46
NSA     =   $47
NPA     =   $48
NPB     =   $4A
NPD     =   $4C
NSV     =   $4E
WP      =   $50
SP      =   $52
NL      =   $54
PV      =   $56
T1      =   $58
T2      =   $59
T3      =   $5A
LIM     =   $5B
; the glue's entry table (segment A, offset 0)
GL_NPARSE   = $D000
GL_NFMT     = $D003
GL_NTRUNC   = $D006
GL_NISTRUNC = $D009
GL_NCLS     = $D00C
