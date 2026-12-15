*---------------------------------------------------------------
* mkfifo.s -- make FIFO nodes.
*
* Usage: mkfifo FILE...
*
* CONTRACT (POSIX mkfifo, V7 shape): for each FILE, in order,
* create a FIFO node there (liba MKFIFO: a CREATE of type $F1 /
* aux $F1F0, docs/FIFO-1.md sec 2). The node is a name and
* nothing more; it stays on disk until `rm`. A FILE that cannot
* be created prints "mkfifo: cannot create FILE" to stderr --
* with ": File exists" when the CREATE said duplicate name ($47)
* -- and is SKIPPED; mkfifo continues with the remaining
* operands (mkdir's shape). Exit status 0 when every node was
* made, 1 when any failed, 2 for a usage error. No operand, or
* any option, is a usage error (a first operand of exactly "--"
* ends option parsing and is skipped): there is no -m: ProDOS
* has no mode model (docs/ANACHRONISMS.md W2).
*
* Uses ONLY liba -- no direct syscalls, no raw gate address.
*---------------------------------------------------------------
            lst   off
            xc
            put   ../../inc/mm.procbank.equ
            put   ../../inc/sc.proc.equ
            put   ../../inc/sc.file.equ
            put   ../../inc/sc.fd.equ
            org   LOAD_BASE
            dsk   ../../build/mkfifo.bin
            typ   $00

            put   ../../inc/zp.equ
            put   ../../inc/stdio.equ
            put   ../../inc/startup.equ
            put   ../../inc/mli.equ

* -- ProDOS MLI error $47, "duplicate filename" (P8 TRM ch. 4's
* -- CREATE error table); the same constant mkdir.s/cp.s carry.
ERR_DUPFN   equ   $47

START       lda   ARGC
            cmp   #2
            bcc   :usage                 ;no operand
            lda   #1
            sta   ARGIDX
            jsr   GETARG                 ;-> PTR0 = argv[1]
            ldy   #0
            lda   (PTR0),y
            cmp   #"-"
            bne   :ok                    ;not an option
            iny
            lda   (PTR0),y
            cmp   #"-"
            bne   :usage                 ;-x: an option
            iny
            lda   (PTR0),y
            bne   :usage                 ;--x: an option
            inc   ARGIDX                 ;"--" ends options:
            lda   ARGIDX                 ;consumed (POSIX 10),
            cmp   ARGC                   ;operand needed
            bcc   :ok
:usage      lda   #<USAGE
            sta   PTR0
            lda   #>USAGE
            sta   PTR0+1
            ldx   #FD_STDERR
            jsr   PUTS
            lda   #2
            jsr   EXIT

:ok         stz   ERRFLAG
:looparg    lda   ARGIDX
            jsr   GETARG                 ;-> PTR0 = argv[ARGIDX]
            lda   #<PATHBUF
            sta   PTR1
            lda   #>PATHBUF
            sta   PTR1+1
            jsr   MKPATH                 ;liba -> MLI path
            jsr   MKFIFO
            bcc   :nextarg
            sta   LASTERR
            lda   #<ERRMSG
            sta   PTR0
            lda   #>ERRMSG
            sta   PTR0+1
            ldx   #FD_STDERR
            jsr   PUTS
            lda   ARGIDX
            jsr   GETARG                 ;re-fetch (PUTS ate it)
            ldx   #FD_STDERR
            jsr   PUTS
            lda   LASTERR
            cmp   #ERR_DUPFN
            bne   :nl
            lda   #<EXISTMSG
            sta   PTR0
            lda   #>EXISTMSG
            sta   PTR0+1
            ldx   #FD_STDERR
            jsr   PUTS
:nl         lda   #$8D
            ldx   #FD_STDERR
            jsr   PUTC
            lda   #1
            sta   ERRFLAG
:nextarg    inc   ARGIDX
            lda   ARGIDX
            cmp   ARGC
            bcc   :looparg
            lda   ERRFLAG
            jsr   EXIT

USAGE       asc   "usage: mkfifo FILE..."
            dfb   $8D,$00
ERRMSG      asc   "mkfifo: cannot create "
            dfb   $00
EXISTMSG    asc   ": File exists"
            dfb   $00

            put   ../liba/string.s
            put   ../liba/mli.s
            put   ../liba/stdio.s
            put   ../liba/stdiofl.s
            put   ../liba/print.s
            put   ../liba/argv.s
            put   ../liba/mkfifo.s
            put   ../liba/syscalls.s
            put   ../liba/libabss.s

*---------------------------------------------------------------
* mkfifo's bss -- `dum`/`dend` at the TEXTUAL END, anchored at
* LIBA_BSSEND (learning:01M0FNC75R7YSFRNS328WHXMHN).
* NOTHING ZEROES THIS ARENA (docs/STICKY.md sec 21):
*  - ERRFLAG: `stz` at :ok, the only path that reads it.
*  - ARGIDX: `sta` at :ok before the first read.
*  - LASTERR: stored from the CREATE's errno before its read.
*  - PATHBUF: MKPATH writes chars then the count byte.
*---------------------------------------------------------------
            dum   LIBA_BSSEND
ARGIDX      ds    1
ERRFLAG     ds    1
LASTERR     ds    1
PATHBUF     ds    65             ;1 count byte + up to 64 chars
* -- ARENA-END TRIPWIRE: `*` inside `dum` is this arena's end;
* -- $BF00 tops the process window.
            err   */$BF00
            dend
