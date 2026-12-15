*---------------------------------------------------------------
* e2etest.s -- stage-1 differential harness (`make check-e2e`)
*
* docs/E2E.md sec 6 stage 1 + sec 9. Boots the maux kernel + a
* hardwired parent process (e2etestb.s), same skeleton as
* commtest.s/fleettest.s -- one phase only, `sh` runs the
* GENERATED script (/mnt/MAUX/E2E/SCRIPT, staged by `a2til
* mirror`
* from scripts/e2e_corpus.py) and every result lands in a file
* under /mnt/MAUX/E2E that mirror pulls back out for the host to
* compare against the host reference tools.
*
* This file contains NO expectations. It cannot: docs/E2E.md
* sec 4's rule is that no expected output in this corpus may be
* produced by running maux, and an on-device assertion is an
* expectation an author wrote. The oracle is /usr/bin.
*---------------------------------------------------------------

            lst   off
            xc
            org   $2000
            dsk   ../../build/MAUXE2E.SYSTEM
            typ   $FF
KBSS        equ   $0A00        ;kernel scratch home
            put   ../../inc/mm.kbss.equ

            put   ../../inc/mm.procbank.equ
            put   ../../inc/mm.procbnk2.equ
            put   ../../inc/mm.hw.equ
            put   ../../inc/mm.mli.equ
            put   ../../inc/mm.mlibuf.equ
            put   ../../inc/mm.annex.equ
            put   ../../inc/mm.annex2.equ
            put   ../../inc/sc.proc.equ
            put   ../../inc/sc.status.equ
            put   ../../inc/sc.file.equ
            put   ../../inc/sc.fd.equ
            put   ../../inc/sc.devfd.equ
            put   ../../inc/sc.fdact.equ
            put   ../../inc/errno.krn.equ
            put   ../../inc/errno.spawn.equ
            put   ../../inc/bankcopy.equ
            put   ../../inc/entry.frame.equ
            put   ../../inc/sched.equ
            put   ../../inc/kdisp.equ
* -- byeres.equ/procbye.s NOT put here (2026-09-25): this
* -- harness never calls SYS_BYE, and kdisp.s's SYS_BYE slot is
* -- wired to PRC_BYE_STUB (entry.s), not PRC_BYE directly --
* -- see entry.s's K_BYE_VEC comment. Dropping the real
* -- procbye.s closure fixes docs/BYE-SLICE1.md's gap 4.
            put   ../../inc/sched.zp.equ
            put   ../../inc/bankprobe.equ
            put   ../../inc/mli.const.equ
            put   ../../inc/proc.const.equ
            put   ../../inc/ultraterm.equ
            put   ../../inc/tty.equ

            jmp   ENTRY

*-- The FULL dispatch table (src/kernel/kdisp.s), replacing an
*-- inline 6-entry copy that had drifted: it stopped at PSTAT,
*-- so SYS_CLOCK/FORK/DUP2/TICK/FDSTAT all returned errors in
*-- THIS gate's kernel while every userland gate's kernel had
*-- them. Found 2026-08-28 the expensive way: stdio's SYS_FDSTAT
*-- buffering probe (docs/PERF-PLAN.md step 4) silently fell
*-- back to line mode here -- its conservative error path is
*-- exactly the shape that masks a missing syscall -- so a
*-- sabotage of the buffered path that check-sh and check-sed
*-- caught instantly sailed through all 141 e2e cases. The e2e
*-- differential is this tree's widest net; it must present the
*-- REAL syscall surface. Position is load-bearing: the table
*-- emits real bytes where the inline copy sat (astest.s's own
*-- note).
            put   ../kernel/kdisp.s

K_IRQ_HOOK  ds    2

            put   ../kernel/entry.s
            put   ../kernel/entry2.s
            put   ../kernel/ffpage.s
            put   ../kernel/ffstamp.s
            put   ../kernel/sched.s
            put   ../kernel/sched2.s
            put   ../kernel/bankcopy.s
            put   ../kernel/process.s
            put   ../kernel/process2.s
            put   ../kernel/procfile.s
            put   ../kernel/procfile4.s
            put   ../kernel/procfile2.s
            put   ../kernel/procfile3.s
            put   ../kernel/procfile5.s
            put   ../kernel/procdevs.s
            put   ../kernel/kbstores.s
            put   ../kernel/vroot.s
            put   ../kernel/ultraterm.s
            put   ../kernel/ultraterm2.s
            put   ../kernel/tty.s
            put   ../kernel/tty3.s
            put   ../kernel/tty2.s
            put   ../kernel/tty4.s
            put   ../kernel/tty5.s
            put   ../kernel/tty6.s
            put   ../kernel/tty7.s
            put   ../kernel/tty8.s
            put   ../kernel/tty9.s
            put   ../kernel/procspawn.s
            put   ../kernel/spawnpl.s
            put   ../kernel/procspawn3.s
            put   ../kernel/procspawn2.s
            put   ../kernel/procsig.s
            put   ../kernel/procsig2.s
            put   ../kernel/procfd.s
            put   ../kernel/procfd2.s
            put   ../kernel/procmli.s
            put   ../kernel/procmli3.s
            put   ../kernel/ser.s
            put   ../kernel/procmli2.s
            put   ../kernel/lazyfree.s
            put   ../kernel/procfork.s
            put   e2etestb.s
