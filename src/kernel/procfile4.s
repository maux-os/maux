*---------------------------------------------------------------
* procfile4.s -- the second half of the file-syscall brokers.
*
* SPLIT OUT OF procfile.s (S9 L4, 2026-08-29): that file's own
* stripped text was 15468 B, past `as`'s 16126 B source window,
* so
* it could never be assembled inside maux as one REL module. The
* cut is at a section boundary and this file is `put`
* immediately
* after its parent, so the emitted bytes are unchanged -- which
* is
* what check-bytes asserts.
*---------------------------------------------------------------
* PRC_DOTDOT is gone (docs/VROOT.md): userland resolves `..`.
*---------------------------------------------------------------
* PRC_GFI -- MLI GET_FILE_INFO ($C4), stat() for userland (task:
* "wire GET_FILE_INFO into the kernel file-syscall broker and
* liba", 2026-08-19). Same shape as every other delegated file
* call: copy the caller's parmlist header, resolve the pathname
* via PCPY_MLI_PATH/PRC_ABSPATH, point PML_GFI_PARMS's pathname
* pointer at the kernel's own PRC_PATHBUF for the MLI's own
* dereference, call the interrupt-bracketed wrapper, then copy
* back ONLY the RESULT fields -- never offsets 0..2
* (param_count, pathname pointer), which the OPEN handler's
* ref_num-only copyback established as the rule (see that
* routine's own long comment, and SH-DESIGN.md, for the bug a
* whole-parmlist copyback caused: it silently corrupts a reused
* static parmlist's pathname pointer to a kernel-internal
* address).
*
* PML_GFI_PARMS is the SAME kernel-owned struct sticky.s (task
* #15) uses for its own warm-spawn mtime probe -- reused, not
* duplicated, per this task's own instructions. Safe to share:
* both sticky.s's calls (from PRC_SPAWN) and this handler (from
* PRC_FILECALL) run in process context only, on the one call
* stack a running process has -- there is no reentrancy for
* either to race against, and every field PML_GFI_PARMS carries
* is fully overwritten by the MLI call itself on every use, so
* no stale field from a previous caller (sticky.s or this) can
* leak into the next.
*---------------------------------------------------------------
PRC_GFI
            lda   #3              ;param_count + pathname ptr
            jsr   PCPI_CALLPARM
            bcc   :parmsok
            rts
:parmsok    jsr   PCPY_MLI_RAW
            bcc   :pathok
            rts
:pathok     lda   VR_PEND           ;"/", "/dev", "/mnt":
            beq   :real             ;are directories the kernel
            jsr   PRC_SYNCLASS      ;answers for itself (result
            bne   :gfiok            ;fields filled in, no MLI)
            jsr   VR_XLATE_P
            bcc   :real
            rts
:real       lda   #<PRC_PATHBUF
            sta   PML_GFI_PARMS+MLI_PATHLO
            lda   #>PRC_PATHBUF
            sta   PML_GFI_PARMS+MLI_PATHHI
            jsr   PMLI_GFI_CALL
            beq   :gfiok
            jmp   PRC_FAIL_A
:gfiok      jsr   PRC_SEL_CRBNK
            sta   P_BANK
            lda   #BC_KIND_MAIN
            sta   K_BC_SRCKIND
            clc
            lda   #<PML_GFI_PARMS
            adc   #MLI_GFI_ACC
            sta   K_BC_SRCADDR
            lda   #>PML_GFI_PARMS
            adc   #0
            sta   K_BC_SRCADDR+1
            stz   K_BC_SRCBANK
            lda   #BC_KIND_BANK
            sta   K_BC_DSTKIND
            clc
            lda   K_PARMLO
            adc   #MLI_GFI_ACC
            sta   K_BC_DSTADDR
            lda   K_PARMHI
            adc   #0
            sta   K_BC_DSTADDR+1
            lda   P_BANK
            sta   K_BC_DSTBANK
            lda   #MLI_GFI_RLEN
            sta   K_BC_LEN
            stz   K_BC_LEN+1
            jsr   BankCopy
            lda   K_BC_ERR
            beq   :copied
            lda   #ERR_INVAL
            jmp   PRC_FAIL_A
:copied     jsr   PRC_RET_OK0
            rts

* See K.PROCESS.TXT: "PRC_PSTAT -- read one process-table slot."
*
* PS-ARGS (docs/PS-ARGS.md, PS-ARGS-NOTES.md). The slot byte is
* slot (bits 0-5) + MODE (bits 6-7), and the answer is ALWAYS
* copied to the caller's buffer, so a caller that never sets a
* mode bit is byte-for-byte the old call:
*   mode 0 ($00)  the PSTAT_LEN head record (PID STATE WCHAN
*                 BANK PARENT EXITSTAT)
*   mode 1 ($40)  PSTAT_BLK raw bytes of that process's own
*                 $0200.. (its argv block as spawn staged it)
*   mode 2 ($80)  the spawned pathname's tag, LZ_PTH_SIZE bytes
*                 (length byte + chars), from the lazy-free slot
*                 for that bank; ERR_INVAL if the bank has none
* Modes 1 and 2 refuse an unused slot. Only the kernel can read
* another bank, so the kernel moves the bytes; what they MEAN
* (validate, join, truncate, fall back) is ps's job -- the
* flat image has 9 B of ratchet slack, not a validator.
PRC_PSTAT
            lda   #3              ;slot index + buffer pointer
            jsr   PCPI_CALLPARM
            bcc   :parmsok
            rts
:parmsok    lda   PRC_PARM+0
            err   PCB_COUNT/$41    ;the mask below needs <= $40
            and   #$3F
            tax
            cmp   #PCB_COUNT
            bcs   :bad
            lda   PRC_PARM+1      ;stash the buffer first, in
            sta   K_BC_DSTADDR    ;  BankCopy's own cell: PCB
            lda   PRC_PARM+2      ;  reads flip banks
            sta   K_BC_DSTADDR+1

            txa
            jsr   PCB_PTR_FOR
            stz   BANKSEL         ;annex holds the PCB array
            lda   #PCB_PID
            ldx   #7              ;PID..EXITSTAT, one read
            jsr   PCB_RD_FIELDS
            lda   K_PCB_SCRATCH+6 ;EXITSTAT closes the
            sta   K_PCB_SCRATCH+5 ;  gap SAVEDSP leaves

            jsr   PRC_SEL_CRBNK
            sta   K_BC_DSTBANK
            lda   #BC_KIND_BANK
            sta   K_BC_DSTKIND
            sta   K_BC_SRCKIND
            lda   K_PCB_SCRATCH+3 ;BANK: mode 1's source (and
            sta   K_BC_SRCBANK    ;  ignored for a MAIN source)
            stz   K_BC_LEN+1
            lda   PRC_PARM+0
            and   #$C0
            bne   :other
            lda   #BC_KIND_MAIN
            sta   K_BC_SRCKIND
            lda   #<K_PCB_SCRATCH
            sta   K_BC_SRCADDR
            lda   #>K_PCB_SCRATCH
            sta   K_BC_SRCADDR+1
            lda   #PSTAT_LEN
            sta   K_BC_LEN
            bra   :go
:bad        lda   #ERR_INVAL
            jmp   PRC_FAIL_A
:other      ldx   K_PCB_SCRATCH+1 ;STATE
            beq   :bad            ;unused slot
            cmp   #$40
            bne   :path
            stz   K_BC_SRCADDR
            lda   #>PRC_LOWFREE
            sta   K_BC_SRCADDR+1
            lda   #<PSTAT_BLK
            sta   K_BC_LEN
            lda   #>PSTAT_BLK
            sta   K_BC_LEN+1
            bra   :go
:path       lda   K_BC_SRCBANK
            jsr   LZ_FIND_BNK     ;X = slot
            bcs   :bad            ;untagged: ps prints `?`
            stz   K_BC_SRCBANK    ;the annex holds the tags
            txa
            jsr   LZ_ENT_ADDR
            lda   LZ_ENTADR
            sta   K_BC_SRCADDR
            lda   LZ_ENTADR+1
            sta   K_BC_SRCADDR+1
            lda   #LZ_PTH_SIZE
            sta   K_BC_LEN
:go         jsr   BankCopy
            lda   K_BC_ERR
            bne   :bad
            jmp   PRC_RET_OK0

* -- PRC_DEVLIST MOVED to kdevblk.s (the segment) + procdev.s (a
* -- flat KSEG_CALL trampoline of the same name) + procdevs.s (a
* -- flat ERR_NOSYS stub for the ~31 non-play images),
* -- 2026-09-30
* -- (docs/DEVFS.md/DEVFS-NOTES.md): the real body pure-reads
* -- ProDOS's global page (no MLI call, no ALTZP flip), which
* -- fits KSEG.md's segment rules cleanly, and MAUXPLAY.SYSTEM
* -- had no flat headroom left for it (188 B over PMLI_IBF_BASE,
* -- measured by check-kernel-images) -- moving it, and its own
* -- 16-byte PDL_REC scratch (process.s), off the universal path
* -- entirely was the fix, not a trim of either.

*---------------------------------------------------------------
* OAPPEND-1 (docs/OAPPEND-1.md): the OPEN-time half of per-write
* O_APPEND. MOVED OUT of PRC_OPEN (procfile3.s) rather than
* added to it: the intent parse and the admission count are
* subroutines here, so procfile3.s got SMALLER.
*
* PRC_OPEN_INT -- the caller's param_count -> PRC_ROI, the
* OFT flag the new entry will carry: OPEN_RO ($83) = OFTF_RO,
* OPEN_APPEND ($23) = OFTF_AP, anything else 0 (a no-intent,
* write-capable open). EXACT matches only, so 3, a zero and an
* $A5-poisoned count stay no-intent. A match rewrites the count
* to 3: the MLI answers $04 to any other count. OPEN_RO_APP
* ($A3, read + append) contradicts itself and is RESERVED:
* refused ERR_INVAL, carry set, reported; nothing is opened.
*---------------------------------------------------------------
PRC_OPEN_INT
            stz   PRC_NDFLG
            ldx   #OFTF_RO
            lda   PRC_PARM
            cmp   #OPEN_RO
            beq   :set
            ldx   #OFTF_AP
            cmp   #OPEN_APPEND
            beq   :set
            cmp   #OPEN_AP_ND       ;FIFO-1: append, no wait
            bne   :n1               ;for a reader; a plain file
            inc   PRC_NDFLG         ;takes it as OPEN_APPEND
            bra   :set
:n1         ldx   #0
            cmp   #OPEN_RO_APP
            bne   :store
            lda   #ERR_INVAL
            jsr   PRC_FAIL_A
            sec
            rts
:set        lda   #3                ;the MLI count
            sta   PRC_PARM
:store      stx   PRC_ROI
            clc
            rts

*---------------------------------------------------------------
* PRC_ADMIT -- may this open JOIN the path's open entries? IN: X
* = the first matching OFT entry (PRC_FILE_FIND's), PRC_ROI =
* the incoming intent. OUT: carry CLEAR = join, SET = refuse
* ($50 is the caller's). Counts EVERY entry of the path,
* resident and parked (PRC_FIND_FROM walks them; slot order is
* not open order), in three classes: readers (OFTF_RO),
* appenders
* (OFTF_AP) and no-intent writers (neither).
*
*   incoming reader     joins iff NO no-intent writer, or
*                       exactly
*                       one and no appenders
*   incoming appender   joins iff NO no-intent writer
*   incoming no-intent  joins iff NO writer of either kind
*
* Mixed append + no-intent stays refused (A8): a no-intent
* writer's mark is its own and would be overwritten by the
* appenders' seeks. Clobbers A, X, Y, PRC_VICT (no-intent
* count), PRC_LENDX (appender count; the unpark that owns it
* cannot be in flight here).
*---------------------------------------------------------------
PRC_ADMIT
            stz   PRC_VICT
            stz   PRC_LENDX
:cnt        lda   OFT_PIPE,x
            bmi   :nxt
            and   #OFTF_AP
            beq   :nowr
            inc   PRC_LENDX
            bra   :nxt
:nowr       inc   PRC_VICT
:nxt        inx
            jsr   PRC_FIND_FROM
            bcs   :cnt
            lda   PRC_ROI
            bmi   :rd
            lda   PRC_VICT         ;appender: no-intent count
            ldx   PRC_ROI
            bne   :tst
            ora   PRC_LENDX        ;no-intent: any writer
            bra   :tst
:rd         lda   PRC_VICT         ;reader: one no-intent writer
            beq   :tst             ;is fine, if no appender
            dec   a
            ora   PRC_LENDX
:tst        cmp   #1               ;carry set = refuse
            rts

*---------------------------------------------------------------
* FIFO-1 stream B step 1 (docs/FIFO-1.md sec 3; docs/FIFO-1-
* NOTES.md). A FIFO is a NODE ON DISK: an empty file of type
* FIFO_FTYPE and aux type FIFO_ATYPE. open() never blocks; the
* first READ/WRITE (or an open with declared intent) BINDS the
* entry to the node's pipe slot, and an end waits there until
* the other end has been seen (OFFF_MATCH, a latch that never
* clears). Everything below is process context, masked.
*---------------------------------------------------------------

*-- PRC_ISNODE -- PML_GFI_PARMS holds a GET_FILE_INFO answer:
*-- carry set iff it is FIFO_FTYPE / FIFO_ATYPE. Clobbers A.
PRC_ISNODE
            lda   PML_GFI_PARMS+MLI_GFI_ACC+1  ;(= FTYPE)
            eor   #FIFO_FTYPE
            bne   :n
            lda   PML_GFI_PARMS+MLI_GFI_ATYPE
            eor   #<FIFO_ATYPE
            bne   :n
            lda   PML_GFI_PARMS+MLI_GFI_ATYPE+1
            eor   #>FIFO_ATYPE
            bne   :n
            sec
            rts
:n          clc
            rts

*-- FIFO_DETECT -- 3.1, after a successful ProDOS OPEN (the
*-- raw refnum is in PRC_PARM+MLI_OPEN_REF, its buffer in
*-- PRC_IOBUF_ID). A = 0 clc: an ordinary file, the raw refnum
*-- still open. A = 1 clc: a NODE, the raw refnum CLOSED and its
*-- buffer freed (a failed CLOSE quarantines the buffer instead
*-- and fails the open with the CLOSE error). Carry set: failed,
*-- reported, the first error kept, the raw refnum cleaned.
FIFO_DETECT
            lda   PRC_PARM+MLI_OPEN_REF
            sta   PML_GTF_PARMS+MLI_REF
            jsr   PMLI_GTF_CALL
            bne   :fail
            lda   PML_GTF_PARMS+MLI_EOFLO
            ora   PML_GTF_PARMS+MLI_EOFHI
            ora   PML_GTF_PARMS+MLI_EOFBANK
            bne   :ord                 ;ALL 3 bytes: 256 B != 0
            jsr   PRC_GFI_PATH
            bne   :fail                ;error: not ordinary
            jsr   PRC_ISNODE
            bcc   :ord
            lda   PRC_PARM+MLI_OPEN_REF
            jsr   PCLS_RAWREF_A
            bcs   :cfail
            lda   PRC_IOBUF_ID
            jsr   PRC_FR_IBF_A
            lda   #1
            clc
            rts
:ord        lda   #0
            clc
            rts
:cfail      inc   K_QUAR_CNT
            bra   :rep
:fail       pha
            lda   PRC_PARM+MLI_OPEN_REF
            jsr   PCLS_RAWREF_A
            bcs   :q
            lda   PRC_IOBUF_ID
            jsr   PRC_FR_IBF_A
            bra   :p
:q          inc   K_QUAR_CNT
:p          pla
:rep        jsr   PRC_FAIL_A
            sec
            rts

*-- FIFO_FIRST -- PRC_OPEN, the first open of a node (access
*-- from the GET_FILE_INFO answer). FIFO_JOIN -- X = entry
*-- of an already-open node: no ProDOS call at all, access
*-- copied from that entry. FIFO_OPEN -- A = the new entry's
*-- OFT_FFLG, PRC_CANON/CANLEN = the node's identity. Reaches
*-- PRC_OPEN_FD with the entry allocated; every failure here
*-- allocated nothing.
FIFO_FIRST
            lda   PML_GFI_PARMS+MLI_GFI_ACC
            and   #3
            asl   a
            asl   a
            asl   a                    ;rd -> RDOK, wr -> WROK
            ora   #OFFF_NAMED
            bra   FIFO_OPEN
FIFO_JOIN
            lda   OFT_FFLG,x
            and   #OFFF_ACC
FIFO_OPEN
            pha
            lda   PRC_CANLEN
            beq   :noid                ;3.2: no identity
            lda   PRC_NDFLG
            beq   :alloc
            jsr   FIFO_FSLOT       ;AP_ND: a bound reader?
            bcc   :nxio
            tax
            lda   PIPE_RREFS,x
            bne   :alloc
:nxio       pla
            lda   #ERR_NXIO
            jmp   PRC_FAIL_A
:noid       pla
            lda   #ERR_INVAL
            jmp   PRC_FAIL_A
:alloc      jsr   PALOBJ_FIFO
            bcc   :got
            pla
            rts                        ;reported
:got        sta   P_OBJ
            pla
            sta   OFT_FFLG,x
            jsr   PRC_OFT_IDENT
            jmp   PRC_OPEN_FD

*-- FIFO_OB -- PRC_OPEN, a FIFO entry now holds an fd: a
*-- declared intent binds it NOW ($83 read, $23/$27 write); no
*-- intent stays an unbound OFT_FIFO. A failed bind closes it.
FIFO_OB
            lda   PRC_ROI
            beq   :ret
            bmi   :rd
            lda   #OFT_PIPE_W
            bra   :b
:rd         lda   #OFT_PIPE_R
:b          ldx   P_OBJ
            jsr   FIFO_BIND
            bcc   :ret
            lda   K_RESULT
            pha
            jsr   PCLS_ONE_FD
            pla
            jmp   PRC_FAIL_A
:ret        jmp   PRDOP_RETFD

*-- FIFO_FSLOT -- PRC_CANON/PRC_CANLEN = a node identity:
*-- carry set + A = the pipe slot a BOUND entry of that node
*-- holds; carry clear if none does. Clobbers X, Y, P_PTR3.
FIFO_FSLOT
            ldx   #1
:n          jsr   PRC_FIND_FROM
            bcc   :ret
            lda   OFT_TYPE,x
            cmp   #OFT_FILE
            bcc   :ok                  ;a pipe end
            inx
            bra   :n
:ok         lda   OFT_PIPE,x
            sec
:ret        rts

*-- FIFO_BIND -- 3.4. X = an OFT_FIFO entry, A = the end
*-- (OFT_PIPE_R or _W). Checks the node's access ($4E), finds or
*-- allocates the node's pipe slot (ERR_AGAIN: the entry stays
*-- unbound), makes the entry that end, adds its OFT_REFCNT (not
*-- 1) to the slot's refs, and on a meeting latches OFFF_MATCH
*-- on every entry bound to the other end, then wakes that end's
*-- channel. Carry clear: bound, X = the entry. Carry set:
*-- reported, nothing changed.
FIFO_BIND
            sta   PFB_DIR
            stx   PFB_X
            asl   a
            asl   a
            asl   a                    ;R -> RDOK, W -> WROK
            and   OFT_FFLG,x
            bne   :allowed
            lda   #MLIE_ACCESS
            jsr   PRC_FAIL_A
            sec
            rts
:allowed    jsr   PRC_ID_LOAD
            jsr   FIFO_FSLOT
            bcs   :have
            jsr   PRC_ALLC_PIPE
            bcs   :ret                 ;ERR_AGAIN, reported
            lda   P_PIPE
:have       sta   P_PIPE
            ldx   PFB_X
            sta   OFT_PIPE,x
            lda   PFB_DIR
            sta   OFT_TYPE,x
            lda   OFT_REFCNT,x
            ldy   P_PIPE
            ldx   PFB_DIR
            dex
            bne   :isw
            clc
            adc   PIPE_RREFS,y
            sta   PIPE_RREFS,y
            lda   PIPE_WREFS,y         ;reader meets writers
            beq   :done
            ldx   #PIPE_WR_CHAN
            bra   :match
:isw        clc
            adc   PIPE_WREFS,y
            sta   PIPE_WREFS,y
            lda   PIPE_RREFS,y         ;writer meets readers
            beq   :done
            ldx   #PIPE_RD_CHAN
:match      phx
            ldx   PFB_X
            lda   OFT_FFLG,x
            ora   #OFFF_MATCH
            sta   OFT_FFLG,x
            lda   #3
            sec
            sbc   PFB_DIR
            sta   P_TMP                ;the other end's type
            ldx   #1
:m          lda   OFT_TYPE,x
            cmp   P_TMP
            bne   :nx
            lda   OFT_PIPE,x
            cmp   P_PIPE
            bne   :nx
            lda   OFT_FFLG,x
            ora   #OFFF_MATCH
            sta   OFT_FFLG,x
:nx         inx
            cpx   #OFT_COUNT
            bne   :m
            pla
            clc
            adc   P_PIPE
            jsr   SCH_WAKEUP
            jsr   PRC_SEL_CRBNK        ;(tick-ctx rule)
:done       ldx   PFB_X
            clc
:ret        rts

*-- PRC_NMWAIT -- a named pipe end whose other end has not been
*-- seen WAITS. X = the OFT entry, P_PIPE = its slot, A = the
*-- channel base (PIPE_RD_CHAN for a read, PIPE_WR_CHAN for a
*-- write). Carry set: it blocked (PRC_BLCK_RTRY rewinds the
*-- call; the caller returns). Carry clear: go on.
PRC_NMWAIT
            pha
            lda   OFT_FFLG,x
            and   #OFFF_NM
            cmp   #OFFF_NAMED
            bne   :go
            pla
            clc
            adc   P_PIPE
            jsr   PRC_BLCK_RTRY
            sec
            rts
:go         pla
            clc
            rts
