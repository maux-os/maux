*---------------------------------------------------------------
* egrepbody.s -- egrep's driver: options, patterns, lines,
* output, exit status. PUT by egrep.s. Design:
* docs/EGREP-B1-DESIGN.md section 8; the exit table there is
* the contract (every row is a check-egrep-lines row).
*
* Shaped like grepbody.s on purpose (same option letters, same
* FILE: prefixes, same -c/-l/-n/-q/-s/-v) and DIFFERENT where
* the design says so:
*  - the line is length-delimited (NUL is an ordinary byte),
*    ends at $8D OR $0D, is kept in LINEBUF as ORIGINAL bytes
*    (output comes only from there) and as a 7-bit copy in
*    MATCHBUF (the engine reads only that);
*  - a line that reaches 256 bytes before a terminator ABORTS:
*    "egrep: FILE: line N: longer than 255 bytes", exit 2 -- no
*    silent truncation (stock grep truncates, and gives WRONG
*    answers for -x; EGREP-NOTES D3);
*  - the patterns are compiled ONCE (EGC_COMPILE, egrepcomp.s)
*    and the engine (EGE_RUN, egrepeng.s) answers per line;
*  - an EMPTY -f file contributes no pattern and selects
*    nothing (GNU grep 3.8 and pcre2grep 10.47 both exit 1 on
*    it, measured; POSIX.1-2024 is silent). The maux BRE grep
*    differs (grep.1:56); that is defect D5, not fixed here;
*  - -F and -P are "conflicting matchers" (egrep is the ERE
*    matcher); -E is accepted and ignored (grep -E hands off
*    with the flag still in argv).
*
* ZERO PAGE: $60-$7F (engine $10-$2F, compiler $40-$5F, liba
* $E0-$F1, $FF the kernel's).
*---------------------------------------------------------------
LN_LEN      equ   $60              ;bytes in LINEBUF
PI          equ   $61              ;output loop index
BUFPOS      equ   $62
BUFLEN      equ   $63
SRCFD       equ   $64
ARGIDX      equ   $65
WANT_V      equ   $66
WANT_N      equ   $67
WANT_C      equ   $68
WANT_I      equ   $69
WANT_L      equ   $6A
WANT_S      equ   $6B
WANT_Q      equ   $6C
WANT_X      equ   $6D
WANT_E      equ   $6E              ;-e/-f supplied the patterns
STDINF      equ   $6F              ;reading fd 0
PFX         equ   $70              ;>1 FILE: name every line
ERRFLAG     equ   $71
MATCHED     equ   $72
LDONE       equ   $73
NOPAT       equ   $74              ;no pattern at all: nothing
                                   ;is selected
PFMODE      equ   $75              ;GETLINE is reading a -f file
NLINE       equ   $76              ;2 bytes
NHIT        equ   $78              ;2 bytes
PUSED       equ   $7A              ;2 bytes: PATAREA bytes used
SELF        equ   $7C              ;this line selected (after
                                   ;-v)

START       stz   WANT_V
            stz   WANT_N
            stz   WANT_C
            stz   WANT_I
            stz   WANT_L
            stz   WANT_S
            stz   WANT_Q
            stz   WANT_X
            stz   WANT_E
            stz   STDINF
            stz   PFX
            stz   NOPAT
            stz   PFMODE
            stz   EG_NPAT
            stz   PUSED
            stz   PUSED+1
            lda   #<EGOPTS
            ldx   #>EGOPTS
            jsr   OPTINIT
:optlp      jsr   GETOPT
            bcc   :gotopt
            jmp   :optdone
:gotopt            cmp   #"v"                     ;'v'
            bne   :n1
            sta   WANT_V
            bra   :optlp
:n1         cmp   #"n"                     ;'n'
            bne   :n2
            sta   WANT_N
            bra   :optlp
:n2         cmp   #"c"                     ;'c'
            bne   :n3
            sta   WANT_C
            bra   :optlp
:n3         cmp   #"i"                     ;'i'
            bne   :n4
            sta   WANT_I
            bra   :optlp
:n4         cmp   #"l"                     ;'l'
            bne   :n5
            sta   WANT_L
            bra   :optlp
:n5         cmp   #"s"                     ;'s'
            bne   :n6
            sta   WANT_S
            bra   :optlp
:n6         cmp   #"q"                     ;'q'
            bne   :n7
            sta   WANT_Q
            bra   :optlp
:n7         cmp   #"x"                     ;'x'
            bne   :n8
            sta   WANT_X
            bra   :optlp
:n8         cmp   #"E"                     ;'E': accepted,
                                           ;ignored
            beq   :optlp
            cmp   #"F"                     ;'F'
            beq   :conflict
            cmp   #"P"                     ;'P'
            beq   :conflict
            cmp   #"e"                     ;'e' RE follows
            beq   :ise
            jmp   :n9
:ise
            sta   WANT_E
            lda   OPTARG                   ;OPTARG dies at the
                                           ;next
            sta   PTR0                     ;GETOPT: copy out now
            lda   OPTARG+1
            sta   PTR0+1
            jsr   ADDPAT
            jmp   :optlp
:n9         cmp   #"f"                     ;'f' patterns from a
                                           ;file
            bne   :usage1
            sta   WANT_E
            lda   OPTARG
            sta   PTR0
            lda   OPTARG+1
            sta   PTR0+1
            jsr   PATFILE
            jmp   :optlp
:usage1     jmp   :usage
:conflict   lda   #<CONFL
            sta   PTR0
            lda   #>CONFL
            sta   PTR0+1
            ldx   #FD_STDERR
            jsr   PUTS
            lda   #2
            jsr   EXIT
:optdone    lda   WANT_E
            bne   :havepats
            lda   ARGC
            sec
            sbc   OPTIND
            cmp   #1
            bcs   :positional
:usage      lda   #<USAGE
            sta   PTR0
            lda   #>USAGE
            sta   PTR0+1
            ldx   #FD_STDERR
            jsr   PUTS
            lda   #2
            jsr   EXIT
:positional lda   OPTIND
            jsr   GETARG
            inc   OPTIND
            jsr   ADDPAT
:havepats   lda   EG_NPAT
            bne   :compile
            lda   #1                       ;only an empty -f
                                           ;file:
            sta   NOPAT                    ;no pattern, no
                                           ;selection
            bra   :prepdone
:compile    lda   #0
            ldx   WANT_I
            beq   :fi
            ora   #EGF_I
:fi         ldx   WANT_X
            beq   :fx
            ora   #EGF_X
:fx         sta   EG_FLAGS
            sec                            ;EG_ARENASZ =
                                           ;ARENA_END -
            lda   #<ARENA_END              ;ARENA (the compiler
                                           ;checks
            sbc   #<ARENA                  ;its bounds against
                                           ;it)
            sta   EG_ARENASZ
            lda   #>ARENA_END
            sbc   #>ARENA
            sta   EG_ARENASZ+1
            stz   EG_KSTEPS
            stz   EG_KSTEPS+1
            stz   EG_STKCAP
            stz   EG_STKCAP+1
            stz   EG_FORCEMEMO
            jsr   EGC_COMPILE
            bcc   :compiled
            lda   #<EGPFX                  ;"egrep: " + the
                                           ;message
            sta   PTR1
            lda   #>EGPFX
            sta   PTR1+1
            jsr   PUTMSG
            lda   #2
            jsr   EXIT
:compiled   jsr   EGE_SETUP
:prepdone   lda   ARGC
            sec
            sbc   OPTIND
            cmp   #2
            bcc   :nopfx
            lda   #1
            sta   PFX
:nopfx      stz   MATCHED
            stz   ERRFLAG
            lda   ARGC
            cmp   OPTIND
            bne   :havefile
            lda   #FD_STDIN                ;no FILE: stdin
            sta   SRCFD
            lda   #1
            sta   STDINF
            jsr   GREPFD
            jsr   PRCOUNT
            bra   :done
:havefile   lda   OPTIND
            sta   ARGIDX
:looparg    lda   ARGIDX
            jsr   GETARG
            lda   #<PATHBUF
            sta   PTR1
            lda   #>PATHBUF
            sta   PTR1+1
            jsr   MKPATH
            lda   #<OPARM
            ldx   #>OPARM
            jsr   SC_OPEN
            bcs   :openerr
            lda   OPARM_REF
            sta   SRCFD
            jsr   GREPFD
            jsr   PRCOUNT
            ldx   SRCFD
            stx   CPARM_REF
            lda   #<CPARM
            ldx   #>CPARM
            jsr   SC_CLOSE
            bra   :nextarg
:openerr    lda   WANT_S                   ;-s: keep the status,
            bne   :errquiet                ;lose the noise
            lda   #<EGPFX
            sta   PTR1
            lda   #>EGPFX
            sta   PTR1+1
            jsr   PUTMSG1                  ;"egrep: "
            lda   #<ERRMSG
            sta   PTR0
            lda   #>ERRMSG
            sta   PTR0+1
            ldx   #FD_STDERR
            jsr   PUTS
            lda   ARGIDX
            jsr   GETARG
            ldx   #FD_STDERR
            jsr   PUTS
            lda   #$8D
            ldx   #FD_STDERR
            jsr   PUTC
:errquiet   lda   #2
            sta   ERRFLAG
:nextarg    inc   ARGIDX
            lda   ARGIDX
            cmp   ARGC
            bcc   :looparg
:done       lda   ERRFLAG                  ;an error outranks a
                                           ;match
            bne   :exit
            lda   MATCHED
            beq   :nomatch
            lda   #0
            bra   :exit
:nomatch    lda   #1
:exit       jsr   EXIT

*---------------------------------------------------------------
* PUTMSG -- stderr: the text at PTR1 (a prefix), then the
* compiler's message at PTR0, then CR. PUTMSG1 prints only the
* prefix.
*---------------------------------------------------------------
PUTMSG      lda   PTR0
            pha
            lda   PTR0+1
            pha
            jsr   PUTMSG1
            pla
            sta   PTR0+1
            pla
            sta   PTR0
            ldx   #FD_STDERR
            jsr   PUTS
            lda   #$8D
            ldx   #FD_STDERR
            jmp   PUTC
PUTMSG1     lda   PTR1
            sta   PTR0
            lda   PTR1+1
            sta   PTR0+1
            ldx   #FD_STDERR
            jmp   PUTS

*---------------------------------------------------------------
* ADDPAT -- append the NUL-terminated text at PTR0 to PATAREA.
* "pattern too long" over 255 bytes, "too many patterns" when
* the area (2,560 B) or the count (255) is full: never a
* silent drop.
*---------------------------------------------------------------
ADDPAT      lda   EG_NPAT
            cmp   #255
            bcs   :many
            ldy   #0
:len        lda   (PTR0),y
            beq   :lenok
            iny
            bne   :len
            bra   :long
:lenok      sty   PI                       ;len <= 255 (a 256th
                                           ;byte
                                           ;wrapped Y to 0
                                           ;above)
            clc                            ;T = PUSED + len + 1
            lda   PUSED
            adc   PI
            sta   PTR1
            lda   PUSED+1
            adc   #0
            sta   PTR1+1
            inc   PTR1
            bne   :t
            inc   PTR1+1
:t          lda   PTR1+1                   ;T <= PATAREASZ
                                           ;($0400)?
            cmp   #>PATAREASZ
            bcc   :room
            bne   :many
            lda   PTR1
            bne   :many
:room
            clc                            ;dst = PATAREA +
                                           ;PUSED
            lda   #<PATAREA
            adc   PUSED
            sta   PTR1
            lda   #>PATAREA
            adc   PUSED+1
            sta   PTR1+1
            ldy   #0
:cp         lda   (PTR0),y
            sta   (PTR1),y
            beq   :cpdone
            iny
            bra   :cp
:cpdone     tya                            ;Y = len (0..255)
            sec                            ;+1 for the NUL, via
            adc   PUSED                    ;carry, no INY
            sta   PUSED
            bcc   :nc
            inc   PUSED+1
:nc         inc   EG_NPAT
            rts
:long       lda   #<LONGMSG
            ldx   #>LONGMSG
            bra   :die
:many       lda   #<MANYMSG
            ldx   #>MANYMSG
:die        sta   PTR1
            stx   PTR1+1
            lda   #<EGPFX
            sta   PTR0
            lda   #>EGPFX
            sta   PTR0+1
            ldx   #FD_STDERR
            jsr   PUTS
            lda   PTR1
            sta   PTR0
            lda   PTR1+1
            sta   PTR0+1
            ldx   #FD_STDERR
            jsr   PUTS
            lda   #2
            jsr   EXIT

*---------------------------------------------------------------
* PATFILE -- -f: every LINE of the file at PTR0 is a pattern.
* Lines end at $0D or $8D (mixed is fine); a final
* unterminated line is a pattern; an empty line is the empty
* pattern (matches every line); an EMPTY FILE adds nothing.
* The reader is the input reader.
*---------------------------------------------------------------
PATFILE     lda   #<PATHBUF
            sta   PTR1
            lda   #>PATHBUF
            sta   PTR1+1
            jsr   MKPATH
            lda   #<OPARM
            ldx   #>OPARM
            jsr   SC_OPEN
            bcs   :openerr
            lda   OPARM_REF
            sta   SRCFD
            stz   BUFPOS
            stz   BUFLEN
            lda   #1
            sta   PFMODE
:line       jsr   GETLINE
            bcs   :eof
            ldy   LN_LEN                   ;NUL-terminate the
                                           ;copy
            lda   #0
            sta   LINEBUF,y
            lda   #<LINEBUF
            sta   PTR0
            lda   #>LINEBUF
            sta   PTR0+1
            jsr   ADDPAT
            bra   :line
:eof        stz   PFMODE
            ldx   SRCFD
            stx   CPARM_REF
            lda   #<CPARM
            ldx   #>CPARM
            jsr   SC_CLOSE
            stz   BUFPOS
            stz   BUFLEN
            rts
:openerr    lda   #<EGPFX
            sta   PTR0
            lda   #>EGPFX
            sta   PTR0+1
            ldx   #FD_STDERR
            jsr   PUTS
            lda   #<NOPATF
            sta   PTR0
            lda   #>NOPATF
            sta   PTR0+1
            ldx   #FD_STDERR
            jsr   PUTS
            lda   #2
            jsr   EXIT

*---------------------------------------------------------------
* GREPFD -- read SRCFD line by line, print the selected ones.
*---------------------------------------------------------------
GREPFD      stz   BUFPOS
            stz   BUFLEN
            stz   NLINE
            stz   NLINE+1
            stz   NHIT
            stz   NHIT+1
            stz   LDONE
:loop       jsr   GETLINE
            bcs   :eof
            inc   NLINE
            bne   :test
            inc   NLINE+1
:test       jsr   TESTLINE
            lda   LDONE
            bne   :eof
            bra   :loop
:eof        rts

*---------------------------------------------------------------
* TESTLINE -- is LINEBUF selected? EGE_RUN answers on MATCHBUF.
*---------------------------------------------------------------
TESTLINE    stz   SELF
            lda   NOPAT
            bne   :decided
            lda   LN_LEN
            sta   EG_LEN
            jsr   EGE_RUN
            bcc   :hit
            cmp   #EGE_NOMATCH
            beq   :decided
            jmp   ENGFAIL                  ;an assertion path
:hit        lda   #1
            sta   SELF
:decided    lda   WANT_V
            beq   :useit
            lda   SELF
            eor   #1
            sta   SELF
:useit      lda   SELF
            bne   :selected
            rts
:selected   lda   #1
            sta   MATCHED
            lda   WANT_Q                   ;-q: exit 0 AT ONCE;
                                           ;later
            beq   :notq                    ;input is never read
            lda   #0
            jsr   EXIT
:notq       lda   WANT_L
            beq   :counted
            jmp   PRNAME                   ;-l overrides -c and
                                           ;-n
:counted    inc   NHIT
            bne   :cnt
            inc   NHIT+1
:cnt        lda   WANT_C
            bne   :out
            jsr   PRPFX
            lda   WANT_N
            beq   :emit
            lda   NLINE
            sta   U2DEC_VAL
            lda   NLINE+1
            sta   U2DEC_VAL+1
            ldx   #FD_STDOUT
            jsr   PRNUM
            lda   #":"
            ldx   #FD_STDOUT
            jsr   PUTC
:emit       stz   PI                       ;the ORIGINAL bytes
:eloop      lda   PI
            cmp   LN_LEN
            bcs   :eol
            tay
            lda   LINEBUF,y
            ldx   #FD_STDOUT
            jsr   PUTC
            inc   PI
            bra   :eloop
:eol        lda   #$8D
            ldx   #FD_STDOUT
            jsr   PUTC
:out        rts

*-- the engine returned an assertion code (A): name it, exit 2.
ENGFAIL     pha
            lda   #<EGPFX
            sta   PTR0
            lda   #>EGPFX
            sta   PTR0+1
            ldx   #FD_STDERR
            jsr   PUTS
            pla
            cmp   #EGE_STKOVF
            bne   :stepmsg
            lda   #<STKMSG
            ldx   #>STKMSG
            bra   :f2
:stepmsg    lda   #<STEPMSG
            ldx   #>STEPMSG
:f2         sta   PTR0
            stx   PTR0+1
            ldx   #FD_STDERR
            jsr   PUTS
            jsr   PRNLINE
            lda   #2
            jsr   EXIT
PRNLINE     lda   #<LINEMSG
            sta   PTR0
            lda   #>LINEMSG
            sta   PTR0+1
            ldx   #FD_STDERR
            jsr   PUTS
            lda   NLINE
            sta   U2DEC_VAL
            lda   NLINE+1
            sta   U2DEC_VAL+1
            ldx   #FD_STDERR
            jsr   PRNUM
            lda   #")"                     ;')'
            ldx   #FD_STDERR
            jsr   PUTC
            lda   #$8D
            ldx   #FD_STDERR
            jmp   PUTC

*---------------------------------------------------------------
* PRPFX / PRCOUNT / PRNAME -- as grepbody.s (FILE: prefixes,
* -c, -l)
*---------------------------------------------------------------
PRPFX       lda   PFX
            beq   :out
            lda   ARGIDX
            jsr   GETARG
            ldx   #FD_STDOUT
            jsr   PUTS
            lda   #":"
            ldx   #FD_STDOUT
            jsr   PUTC
:out        rts
PRCOUNT     lda   WANT_Q
            bne   :out
            lda   WANT_L
            bne   :out
            lda   WANT_C
            beq   :out
            jsr   PRPFX
            lda   NHIT
            sta   U2DEC_VAL
            lda   NHIT+1
            sta   U2DEC_VAL+1
            ldx   #FD_STDOUT
            jsr   PRNUM
            lda   #$8D
            ldx   #FD_STDOUT
            jsr   PUTC
:out        rts
PRNAME      lda   STDINF
            bne   :stdin
            lda   ARGIDX
            jsr   GETARG
            bra   :say
:stdin      lda   #<M_STDIN
            sta   PTR0
            lda   #>M_STDIN
            sta   PTR0+1
:say        ldx   #FD_STDOUT
            jsr   PUTS
            lda   #$8D
            ldx   #FD_STDOUT
            jsr   PUTC
            lda   #1
            sta   LDONE
            rts

*---------------------------------------------------------------
* GETLINE -- next line from SRCFD into LINEBUF (original bytes)
* and MATCHBUF (7-bit), LN_LEN = its length. Ends at $8D or $0D.
* OUT: carry clear = a line; carry set = EOF with nothing
* pending (a final
* unterminated line IS returned). The 256th byte before a
* terminator aborts (pattern files: "pattern too long").
*---------------------------------------------------------------
GETLINE     stz   LN_LEN
:loop       ldx   BUFPOS
            cpx   BUFLEN
            bcc   :scan
            jsr   REFILL
            bcs   :eof
            ldx   BUFPOS
:scan       ldy   LN_LEN
:byte       lda   CBUF,x
            inx
            cmp   #$8D
            beq   :end
            cmp   #$0D
            beq   :end
            cpy   #LINEMAX
            bcs   :toolong
            sta   LINEBUF,y
            and   #$7F
            sta   MATCHBUF,y
            iny
            cpx   BUFLEN
            bcc   :byte
            sty   LN_LEN
            stx   BUFPOS
            bra   :loop
:end        stx   BUFPOS
            sty   LN_LEN
            clc
            rts
:eof        lda   LN_LEN                   ;a final unterminated
            bne   :ret                     ;line is a line
            sec
            rts
:ret        clc
            rts
:toolong    lda   PFMODE
            beq   :lineabort
            lda   #<LONGMSG                ;"egrep: pattern too
                                           ;long"
            ldx   #>LONGMSG
            bra   :say
:lineabort  jsr   TOOLONGMSG
:say        sta   PTR1                     ;(pattern-file case)
            stx   PTR1+1
            lda   #<EGPFX
            sta   PTR0
            lda   #>EGPFX
            sta   PTR0+1
            ldx   #FD_STDERR
            jsr   PUTS
            lda   PTR1
            sta   PTR0
            lda   PTR1+1
            sta   PTR0+1
            ldx   #FD_STDERR
            jsr   PUTS
            lda   #2
            jsr   EXIT

*-- the input-file abort: "egrep: FILE: line N: longer than 255
*-- bytes". N counts the line that overflowed (NLINE+1). Exits.
TOOLONGMSG  lda   #<EGPFX
            sta   PTR0
            lda   #>EGPFX
            sta   PTR0+1
            ldx   #FD_STDERR
            jsr   PUTS
            lda   STDINF
            bne   :stdin
            lda   ARGIDX
            jsr   GETARG
            bra   :nm
:stdin      lda   #<M_STDIN
            sta   PTR0
            lda   #>M_STDIN
            sta   PTR0+1
:nm         ldx   #FD_STDERR
            jsr   PUTS
            lda   #<LINEMSG2
            sta   PTR0
            lda   #>LINEMSG2
            sta   PTR0+1
            ldx   #FD_STDERR
            jsr   PUTS
            clc
            lda   NLINE
            adc   #1
            sta   U2DEC_VAL
            lda   NLINE+1
            adc   #0
            sta   U2DEC_VAL+1
            ldx   #FD_STDERR
            jsr   PRNUM
            lda   #<BYTESMSG
            sta   PTR0
            lda   #>BYTESMSG
            sta   PTR0+1
            ldx   #FD_STDERR
            jsr   PUTS
            lda   #2
            jsr   EXIT

*---------------------------------------------------------------
* REFILL -- one SC_READ into CBUF. Carry set on EOF or error (a
* read error is EOF, the v1 convention, docs/USERLAND.md).
*---------------------------------------------------------------
REFILL      lda   SRCFD
            sta   RPARM_REF
            lda   #<RPARM
            ldx   #>RPARM
            jsr   SC_READ
            bcs   :eof
            lda   RPARM_TRANS
            ora   RPARM_TRANS+1
            beq   :eof
            lda   RPARM_TRANS
            sta   BUFLEN
            stz   BUFPOS
            clc
            rts
:eof        sec
            rts

EGPFX       asc   "egrep: "
            dfb   0
CONFL       asc   "egrep: conflicting matchers specified"
            dfb   $8D,0
LONGMSG     asc   "pattern too long"
            dfb   $8D,0
MANYMSG     asc   "too many patterns"
            dfb   $8D,0
NOPATF      asc   "cannot open pattern file"
            dfb   $8D,0
STKMSG      asc   "backtrack stack overflow ("
            dfb   0
STEPMSG     asc   "step budget exceeded ("
            dfb   0
LINEMSG     asc   "line "
            dfb   0
LINEMSG2    asc   ": line "
            dfb   0
BYTESMSG    asc   ": longer than 255 bytes"
            dfb   $8D,0
USAGE       asc   "usage: egrep [-cilnqsvx][-e RE][-f F] RE.."
            dfb   $8D,0
ERRMSG      asc   "cannot open "
            dfb   0
M_STDIN     asc   "(standard input)"
            dfb   0
EGOPTS      asc   "cnvilsqxEFPe:f:"
            dfb   0

OPARM       dfb   OPEN_RO
OPARM_PATH  da    PATHBUF
OPARM_IOBUF da    $0000
OPARM_REF   dfb   0

RPARM       dfb   PCOUNT_READ
RPARM_REF   dfb   0
RPARM_BUF   da    CBUF
RPARM_REQ   da    255
RPARM_TRANS da    0

CPARM       dfb   PCOUNT_CLOSE
CPARM_REF   dfb   0
