*---------------------------------------------------------------
* grephand.s -- grep -E: hand the whole command line to
* /bin/egrep. PUT by grep.s. (EGREP stream, B1; design
* docs/EGREP-B1-DESIGN.md section 9; the signal rules are
* docs/EGREP-NOTES.md 1.3 and the architect's TERM ruling.)
*
* maux has no exec-replace, so this is spawn + wait + exit
* with the child's status. What it must NOT change, and how:
*   argv         unchanged except argv[0] = "egrep" (the
*                child ignores its own -E)
*   environment  PASSED (ENVPASS + a copied argv; the
*                kernel's argv block is rewritten nowhere)
*   status       the child's wait byte is the exit status,
*                so a signalled child's $80|signo passes
*                through
*   fds 0-2      inherited by spawn (procfd.s PRC_DFLT_FDS);
*                fd 3-7 are NOT (spawn, unlike fork, copies
*                three) -- gated
*   INT          never caught here: ^C reaches wrapper and
*                child (the foreground sweep includes
*                descendants) and an inherited IGN is
*                inherited by the child
*   TERM         a `kill` names ONE pid, so the wrapper
*                CATCHes TERM and forwards it -- but only if
*                TERM was DEFAULT. The old action is read
*                first (SC_SIGNAL returns it): if it was IGN
*                it is restored AT ONCE (spawn resets CATCH
*                to default, procsig.s:163-190, so a late
*                restore would hand the child a live TERM)
*                and nothing is forwarded.
*                After the reap, a TERM that could not be
*                forwarded (the child was already gone, or
*                it arrived after the reap) makes the wrapper
*                restore DEFAULT and exit($8F). That is a
*                STATED EQUIVALENCE, not re-delivery: maux
*                has no getpid, kill(self) is defined as
*                exit($80|signo) (sc.proc.equ:125), and the
*                parent's wait status is identical. kill -9
*                on the wrapper orphans the child (accepted,
*                written into grep.1).
*
* LOCAL spawn/wait/signal stubs, not liba/syscallp.s: that
* module links whole (+216 B) and grep needs five of its
* calls' worth of stubs (measured, EGREP-NOTES 1.5).
* ERR_INTR is restated, not put (errno.krn.equ also defines
* ERR_SRCH at the byte errno.spawn.equ gives ERR_2BIG;
* spawnwhy.s makes the same trade).
*---------------------------------------------------------------
HO_ERRINTR  equ   $E8              ;errno.krn.equ ERR_INTR
HO_MAXARG   equ   126              ;argv pointers + NULL must
                                   ;fit ARGVLIST

*-- HOSCAN -- one throwaway GETOPT pass BEFORE any -e/-f side
*-- effect (GETOPT is pure; -f opens and reads its file inside
*-- the real option loop). OUT: A = 1 -> hand off to egrep;
*-- A = 0 -> plain grep. A conflicting set exits 2 here. The
*-- options are rewound for the real pass.
HOSCAN      stz   HO_E
            stz   HO_F
:scan       jsr   GETOPT
            bcs   :done
            cmp   #"E"                     ;'E'
            bne   :f
            sta   HO_E
            bra   :scan
:f          cmp   #"F"                     ;'F'
            bne   :scan
            sta   HO_F
            bra   :scan
:done       lda   HO_E
            beq   :rewind
            lda   HO_F
            beq   :rewind
            jmp   HOCONFLICT
:rewind     lda   #<GREPOPTS
            ldx   #>GREPOPTS
            jsr   OPTINIT
            lda   HO_E
            beq   :out
            lda   #1
:out        rts

HOCONFLICT  lda   #<CONFL
            sta   PTR0
            lda   #>CONFL
            sta   PTR0+1
            ldx   #FD_STDERR
            jsr   PUTS
            lda   #2
            jsr   EXIT

*-- HANDOFF -- never returns.
HANDOFF     lda   ARGC
            cmp   #HO_MAXARG
            bcc   :room
            lda   #<TOOBIG
            sta   PTR0
            lda   #>TOOBIG
            sta   PTR0+1
            ldx   #FD_STDERR
            jsr   PUTS
            lda   #2
            jsr   EXIT
:room       asl   a
            sta   HO_N                     ;2*argc
            ldx   #2                       ;argv[1..] unchanged
:cp         cpx   HO_N
            bcs   :cpdone
            lda   ARGV,x
            sta   ARGVLIST,x
            inx
            bra   :cp
:cpdone     stz   ARGVLIST,x               ;NULL terminator
            stz   ARGVLIST+1,x
            lda   #<E_NAME                 ;argv[0] = "egrep"
            sta   ARGVLIST
            lda   #>E_NAME
            sta   ARGVLIST+1
            jsr   ENVPASS                  ;SPWN_ENVP = our
                                           ;environment
            bcc   :envok
            lda   #<ENVBIG
            sta   PTR0
            lda   #>ENVBIG
            sta   PTR0+1
            ldx   #FD_STDERR
            jsr   PUTS
            lda   #126
            jsr   EXIT
:envok      stz   HO_HELD
            stz   HO_NOFWD
            lda   #15                      ;TERM: ask the old
                                           ;action
            ldx   #SIGA_CATCH
            jsr   SC_SIGNAL                ;A = previous action
            cmp   #SIGA_IGN
            bne   :spawn
            lda   #15                      ;was IGN: put it back
                                           ;NOW
            ldx   #SIGA_IGN
            jsr   SC_SIGNAL
            lda   #1
            sta   HO_NOFWD
:spawn      lda   #<E_PATH
            sta   PTR0
            lda   #>E_PATH
            sta   PTR0+1
            lda   #<ARGVLIST
            sta   PTR1
            lda   #>ARGVLIST
            sta   PTR1+1
            stz   PTR2
            stz   PTR2+1
            jsr   SC_SPAWN
            bcs   :spawnerr
            sta   HO_PID
:wait       lda   #<WSTATUS
            sta   PTR0
            lda   #>WSTATUS
            sta   PTR0+1
            jsr   SC_WAIT
            bcc   :reaped
            cmp   #HO_ERRINTR              ;only a held signal
                                           ;may
            bne   :waitbad                 ;interrupt the wait
:drain      jsr   HOSIGPEND
            beq   :wait
            sta   HO_SIG
            lda   HO_NOFWD
            bne   :drain                   ;ignored: nothing to
                                           ;send
            lda   HO_PID
            ldx   HO_SIG
            jsr   SC_KILL
            bcc   :drain
            lda   HO_SIG                   ;child already gone:
                                           ;keep
            sta   HO_HELD                  ;it for the post-reap
                                           ;exit
            bra   :drain
:reaped     lda   WSTATUS
            sta   HO_ST
:post       jsr   HOSIGPEND                ;arrived after the
                                           ;reap?
            beq   :postdone
            sta   HO_HELD
            bra   :post
:postdone   lda   HO_HELD
            beq   :normal
            jmp   HOTERM
:normal     lda   HO_ST
            jsr   EXIT
:waitbad    lda   #126
            jsr   EXIT

*-- spawn refused: a TERM held meanwhile still wins (exit
*-- $8F), else name the cause. MLI $40/$44/$45/$46 = a missing
*-- file (the set sh maps to 127, shblt2.s); the machine
*-- conditions go through SPAWNWHY.
:spawnerr   pha
            jsr   HOSIGPEND
            beq   :nohold
            pla
            jmp   HOTERM
:nohold     pla
            pha
            ldx   #<G_PFX
            ldy   #>G_PFX
            jsr   SPAWNWHY
            bcc   :other
            pla
            lda   #126
            jsr   EXIT
:other      jsr   HONAMEPFX                ;"grep: /bin/egrep: "
            pla
            cmp   #$46
            beq   :nf
            cmp   #$45
            beq   :nf
            cmp   #$44
            beq   :nf
            cmp   #$40
            beq   :nf
            lda   #<CANTRUN
            sta   PTR0
            lda   #>CANTRUN
            sta   PTR0+1
            lda   #126
            bra   :say
:nf         lda   #<NOTFND
            sta   PTR0
            lda   #>NOTFND
            sta   PTR0+1
            lda   #127
:say        pha
            ldx   #FD_STDERR
            jsr   PUTS
            pla
            jsr   EXIT

*-- TERM that could not be forwarded: restore DEFAULT, exit $8F.
HOTERM      lda   #15
            ldx   #SIGA_DFL
            jsr   SC_SIGNAL
            lda   #$8F
            jsr   EXIT

HONAMEPFX   lda   #<G_PFX
            sta   PTR0
            lda   #>G_PFX
            sta   PTR0+1
            ldx   #FD_STDERR
            jsr   PUTS
            lda   #<E_PATH
            sta   PTR0
            lda   #>E_PATH
            sta   PTR0+1
            ldx   #FD_STDERR
            jsr   PUTS
            rts

*---------------------------------------------------------------
* HOSIGPEND -- liba's SC_SIGPEND with Z set when no signal is
* pending (SC_SIGPEND leaves the flags to the kernel).
*---------------------------------------------------------------
HOSIGPEND   jsr   SC_SIGPEND
            cmp   #0
            rts

G_PFX       asc   "grep: "
            dfb   0
CONFL       asc   "grep: conflicting matchers specified"
            dfb   $8D,0
TOOBIG      asc   "grep: too many arguments to hand off"
            dfb   $8D,0
ENVBIG      asc   "grep: environment too large to pass on"
            dfb   $8D,0
NOTFND      asc   ": not found"
            dfb   $8D,0
CANTRUN     asc   ": cannot execute"
            dfb   $8D,0
E_NAME      asc   "egrep"
            dfb   0
E_PATH      asc   "/bin/egrep"
            dfb   0
