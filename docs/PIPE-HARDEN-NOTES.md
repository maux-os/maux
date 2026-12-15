# PIPE-HARDEN-NOTES -- stream A of docs/FIFO-1.md (anonymous pipes only)

Engineer notes, 2026-11-03. Base: main 497b85b5 + `design/fifo` (docs/FIFO-1.md
only). Branch `worktree-agent-a334bca338190b72a`. Gate: `make check-pipeharden`
(scripts/check_pipeharden.py). All gate runs below were on the box
(the gate box), times UTC, 2026-11-03.

## What changed (src/kernel only, no liba, no sh, no FIFO code)

| change | where | bytes |
|---|---|---:|
| PIPE_BUF: a write of 255 B or less that does not fit blocks on PIPE_WR_CHAN | procmli3.s PRC_WRITE `:space` | +14 |
| SET_EOF on OFT_PIPE_W is a no-op success (read end stays ERR_INVAL) | procfile3.s PRC_SETEOF | +7 |
| forced death releases the victim's pipe ends (shape (a)) | procspawn2.s PRC_DIE (+3) and new PRC_PIPE_REL (96 B + 2 cells) | +101 |
| total flat image | MAUXPLAY.SYSTEM 31,215 -> 31,337 | +122 |

KSEG (3,049 of 3,072) and LSEG (2,045 of 2,048) are unchanged: every piece
lands in the FLAT image (procmli3, procfile3, procspawn2 are flat modules).
`make kledger` was regenerated and is committed (docs/KLEDGER-TABLE.md).

## M1 -- headroom at the base (measured, base build, box 2026-11-03 ~11:55)

- `check-kernel-images`: MAUXPLAY.SYSTEM 31,215 B, ends `$99EF`, 15 harness cells
  at `$9FE8-$9FFF`: **1,529 B headroom**; the ratchet is 768 B, so 761 B of room
  above it. (Only the play image is built in a single-target run; the other 27
  images are measured in the full sweep.)
- KSEG 3,049 of 3,072 (23 free), LSEG 2,045 of 2,048 (3 free): as FIFO-1 says.
- After this stream: flat 31,337 B, headroom 1,407 B (639 above the ratchet).
  KSEG/LSEG unchanged. Stream B inherits 639 B of flat room above the ratchet;
  FIFO-1's guess of 450-650 B is therefore tight, and stream B must re-measure.

## Design notes

### PRC_WRITE (PIPE_BUF)
`PPP_REQ_LIMIT` caps P_COUNT at 255, so "request <= 255" is exactly
`PRC_PARM+MLI_REQHI == 0`. When room < P_COUNT and REQHI is 0 the call blocks
through the existing `PRC_BLCK_RTRY` on `PIPE_WR_CHAN+slot` (the same call the
BYTES=$FF arm uses); a 256+ request keeps today's prefix. A 255 B request into an
EMPTY ring fits (room 255), so a single raw 255 B write never deadlocks on an
empty pipe. The readers' existing wake of PIPE_WR_CHAN on every read is what
unblocks the writer; EPIPE after the last reader leaves is the existing arm.

### PRC_PIPE_REL (death walker) -- shape (a), with the analysis the spec asks for
- Callers: PRC_DIE is the single marking routine of all three forced-death routes
  (PRC_INTR_SWP :depth3 = ^C tick sweep, PRC_KILL :force = kill syscall,
  PRC_BRK_TRAP = BRK) and also of PRC_ADOPT's SIGHUP death of a stopped adoptee.
  One call in PRC_DIE covers all four.
- Can a tick interrupt a syscall using P_OBJ? The sweep hook runs from SCH_TICK
  *after* `lda K_NOSWITCH / beq :mayswitch`: a tick that lands in an MLI window
  (K_NOSWITCH set) returns before the sweep. Syscalls otherwise run masked. So at
  the sweep the P_*/K_PCB_* scratch is dead (PRC_INTR_SWP's header says so). The
  BRK trap is taken from user code (ALTZP=aux), never mid-syscall. In the kill
  syscall the walker runs in the syscall's own context, where PRC_DIE already
  clobbered P_PID/P_FD. PRC_PIPE_REL nevertheless uses private cells (PRW_PID,
  PRW_FD), saves and restores P_OBJ (PRC_DEC_OBJ's cell), and ends in
  PRC_SEL_CRBNK; it does not touch P_PID, P_FD, P_TMP2 or P_COUNT (the sweep keeps
  its "current process killed" flag in P_COUNT).
- Clobber contract: every fd-table access re-derives the victim's PCB pointer
  (`lda PRW_PID / jsr PCB_PTR_FOR / stz BANKSEL`) because PRC_DEC_OBJ's
  SCH_WAKEUP leaves K_PCB_PTR on another process and BANKSEL 0. Tooth T3 plants
  the stale pointer.
- Only fds whose OFT entry type is below OFT_FILE (OFT_PIPE_R, OFT_PIPE_W) are
  closed; devices (tty handles) and files stay for the reap, which needs the MLI
  and PRC_TMD_RST (which reads fd0) runs BEFORE the walker. The walker runs after
  PRC_ZOMB, so the victim's wait shadow is clear and its own wakes cannot match it.
- Reap is safe: PCLS_ONE_FD returns at once on a zero object (procfd.s), so the
  later close-all decrements nothing twice (the gate checks every count is back
  at the idle baseline after the reap).
- **For stream B**: the walker tests `OFT_TYPE < OFT_FILE`. An OFT_FIFO (5) entry
  is NOT closed by it. FIFO-1 sec 3.6 wants OFT_FIFO closed too ("an OFT_FIFO
  entry takes its generic clear"); stream B must widen that test when it adds
  the type.
- K_PCB_SCRATCH is clobbered by the walker. No caller reads it after PRC_DIE
  (checked in PRC_INTR_SWP, PRC_KILL, PRC_BRK_TRAP, PRC_ADOPT).

### PRC_SETEOF
OFT_PIPE_W returns `PRC_RET_OK0` before any bookkeeping, as a device does; no data
is discarded (gate: PIPE_BYTES unchanged). The read end is still ERR_INVAL.

## The gate: scripts/check_pipeharden.py

Fixtures are tiny 65C02 BIN programs generated in the script (a minimal
emitter), staged into /TMP with a2til. Each publishes a role magic at `$0B06` in its
own bank so the gate finds processes by role, and logs `{A, P, trans_lo}` of each
write at `$0B10+3i`. Every row asserts kernel STATE by peek (PIPE_RREFS/WREFS/
BYTES/USED, OFT_TYPE/REFCNT/PIPE, the fd tables, PCB state/wchan/exit status).
"Parent alive and not waiting" is built in: the victim's parent is a fixture that
spins, so "before any reap" is a stable state (the gate asserts the victim is still
a ZOMBIE when it reads the counts). One fresh boot per row, so a red row cannot
cascade. Cleanup demands the kernel is back at its idle baseline (every count
equal to the post-boot snapshot -- this is where a double decrement shows).

Rows: R4a (255 B into a ring holding 10 B blocks, BYTES stays 10), R4b (256 B keeps
the short write: 245 B, ring full), R4c (255 B into an empty ring fits), R4d (two
writers, 100 B records, held reader: both writers blocked at BYTES=200, then ten
intact records, five each), R6a/R6b (EPIPE wakes the blocked writer on slot 1 and
on slot 2), R9wk/R9wb/R9wt (killed writer: kill, BRK, ^C), R9rk/R9rb/R9rt (killed
last reader), R9mk/R9mt (a victim with four pipe fds whose death wakes a blocked
writer on one pipe and a blocked reader on another; kill, and a ^C sweep that
kills three victims), RS (SET_EOF), R15 (pipeline sweep + idle baseline).

Sec 5.1 additions covered: row 4's 255/256 boundary (R4a/R4b/R4c) and a
second writer (R4d); row 6 on another slot (R6b); row 9 tick, kill and BRK
victims separately, several victims and wakes that actually hit (R9m*, the
woken processes' fd tables are asserted untouched in R9mk).

## Red on base (box 2026-11-03 12:20:58, kernel = base, gate at caee316a)

`MAUXPLAY.SYSTEM` sha256 `ac9282a2...8af5`, 31,215 B. Result: 10 rows RED, 6 GREEN:

- RED: R4a (`got (2, 0, 255, [0,176,245])`: the 255 B write returned 245 and ring
  full instead of blocking), R4d (BYTES 255, not 200; record stream of 865 B, not
  1000, not intact), R9wk/R9wb/R9wt (WREFS 1 after the death; the reader never saw
  EOF), R9rk/R9rb/R9rt (RREFS 1; the blocked writer never woken), R9mk/R9mt (V's
  pipe fds still in its table, counts (1,2,2,1) not (0,1,1,0)), RS (SET_EOF on a
  write end: carry set).
- GREEN: R4b, R4c (controls: unchanged behaviour), R15 (unchanged sweep), and
  **R6a and R6b are GREEN on the base** -- the explicit-close path already wakes
  the blocked writer. The brief required rows 4 and 9 red and they are; row 6 is a
  regression pin with its own tooth (T4), not a defect on the base.
- Earlier base runs (same kernel) showed the same reds; the first M9T attempt on the
  base ended in `Trace/BPT trap` because a fixture branch outgrew rel8 (a gate bug,
  fixed in caee316a: fork now emits a long jump); the base was re-run after.

## Green after (box 2026-11-03 12:26:51, exit 0)

All 16 rows PASS on the fixed kernel (31,337 B, sha256 `6fe5a4aa...8da1`).

## Teeth (each: WIP commit, plant, box run, cmp against the good image, revert)

The good image is `/tmp/ph-good.SYSTEM` on the box; every sabotaged
MAUXPLAY.SYSTEM printed `IMAGE-DIFFERS` against it.

| tooth | plant | box time | rows that went red |
|---|---|---|---|
| T1 partial writes kept (row 4) | `bne :wavail` -> `bra :wavail` | 12:30:06 | R4a, R4d |
| T7 256 B treated as atomic (5.1 row 4) | the REQHI test replaced by nops | 12:33:08 | R4b |
| T2 pipe ends left for the reap (row 9) | the `jsr PRC_PIPE_REL` in PRC_DIE nopped | 12:36:32 | R9wk wb wt rk rb rt mk mt |
| T3 stale PCB pointer after a wake (row 9, several victims) | the re-derivation after PRC_DEC_OBJ nopped | 12:39:27 | R9wk wb rk rb rt mk mt (R9wt stayed green: its one wake does not clobber in a way that row sees) |
| T4 close wakes only slot 1 (row 6) | reader-close wake channel fixed at PIPE_WR_CHAN+1 | 12:42:34 | R6b only (slot 1 stays green, as the tooth predicts) |
| T5 SET_EOF write-end stays ERR_INVAL | `bne :einval` -> `bra :einval` | 12:45:28 | RS |

Each plant was reverted with `git revert` (history keeps the WIP and the revert);
`git diff 6e69fc06 HEAD -- src` was empty after every revert, and the tree's final
kernel bytes equal the good image. Row 15 has no named tooth in the brief; it is a
control that the sweep and the idle baseline are unchanged.

## Gates run (box, exit codes)

| run | commit | result |
|---|---|---|
| `check-kernel-images check-kledger` (M1, base) | main 497b85b5 + FIFO-1 doc | kernel-images: play image `1529 B` headroom; the run stopped at "27 images not built" (single-target runs never build them -- the full sweep does) |
| `check-pipeharden` x4 base runs, last 12:20:58 | caee316a | exit 2: 10 rows red (see above) |
| `check-pipeharden` | 6e69fc06 | exit 0 (12:26:51), 16 rows PASS |
| `check-dialect check-modules check-ascii check-kbss check-lseg check-kseg check-kernel-images` | 9771330d | exit 2 ONLY at `check-kernel-images` ("27 images not built", the same single-target limitation as at the base); every gate before it passed, after the 7 over-long lines of the first attempt were rewrapped (first attempt: `check-modules` FAIL "7 lines exceed 64") |
| default sweep `check-all-box-par` (preflight local green 52 s) | 47a9ea08 | exit 2: 181 PASS, 1 FAIL = `check-ser` (box 13:5x UTC): `sertestb.s` `ds $8000-*` negative by 30 B -- the +122 B of kernel put the serial harness 30 B past its fence. A harness-size consequence of this stream, not a behavioural failure. Fixed by the house pattern (one more block: sertest.s NBLOCKS 60 -> 61, sertestb.s fence `$8000` -> `$8200`), commit 3c3ef8f4 |
| final default sweep (`sh scripts/box_gate.sh`, check-all-box-par J=4; preflight green 53 s; 1,938 s wall) | 95a0090f | **exit 0: sweep_par 182 PASS, 0 FAIL (85 gates)**, including check-pipeharden and check-ser. A later docs-only commit records this row. |

Two preflight findings fixed on the way: `check-publish` wanted
`scripts/check_pipeharden.py` pinned in WITHHELD_RIG (a rig driver), and it
flagged a coding-agent name in `docs/FIFO-1.md` line 7 (reworded to "an external
adversarial review" -- the only edit to the architect's document) and a LAN
hostname in an earlier draft of these notes.

## Departures from the spec, and why

1. Row 6 is green on the base (above); no kernel change was needed for it.
2. Gate rows run one boot each, not one shared boot: a red kernel leaves live
   processes that wedge the shell (observed on the first base runs).
3. The spec's "two writers" are one process and its fork() child (both hold the
   write end), not two shell-started processes: sh in this tree does not take a
   `(a & b) | c` form, and fork gives the same shared write end with a fixed
   schedule barrier (the held reader).
4. Row 15 compares a fixed pipeline sweep's OUTPUT and the kernel's idle state
   (byte-identical output, no leaked OFT/pipe slot). The "syscall counts of a fixed
   pipeline match the base" clause was not built: it needs a syscall-entry trace
   rig that nothing here has. The brief's own acceptance is "byte-identical sweep".
   Review (2026-11-04) flagged this as a should-fix. The architect moved the
   count clause to stream B, which must build the rig before it lands (FIFO-1
   sec 11).
5. sh refused a four-stage pipeline (`syntax error`) and `(list) | cmd`
   (`no redirect|pipe`) on the base; the sweep uses forms it accepts.
6. The walker closes pipe-type entries only (see "For stream B" above).

## Round 2 -- typed end-to-end coverage (2026-11-04)

Round 1 proved the mechanism with BIN fixtures and kernel peeks. Round 2 adds
the rows a person would type, in `check-pipeharden` (`E*` rows) and, for the
many-ring data integrity, in check-e2e's oracle corpus (E12). Work started
from 3e11238b; the kernel did not change in round 2 (31,337 B flat, kledger
untouched, no bytes spent).

### The open question, answered by measurement

**Was the death-release bug ever visible from the shell, or did sh's reaping
hide it? It was hidden in every form a person normally types, and visible in
exactly one: a `kill` that is itself backgrounded.**

On the BASE kernel (497b85b5's procmli3/procfile3/procspawn2):

- `kill PID` typed plainly (E3, E4, E5a, E5b): green. The `kill` command runs
  as a child of sh and sh waits for it with wait-any; the wait returns the
  killed stage (a zombie) first, sh reaps it, the dead stage's pipe ends are
  released at that reap, and the neighbour wakes a moment later. The printed
  state at the prompt shows it: victim already UNUSED (0), neighbour still
  RUNNING (2) and gone a few cycles later.
- `^C` on a foreground pipeline (E1, E2): green. sh is waiting, so it reaps the
  swept stages at once.
- `kill %1`, `^Z` then `kill %1` (E6a, E6b), a BRK stage in either position (E7a,
  E7b): green, same reason.
- `kill N > /dev/null &` (E3x, E4x, E5ax, E5bx): **RED on the base**. sh returns
  to the prompt without waiting, nothing reaps, and the victim stays a ZOMBIE
  holding its pipe end. Measured at the prompt: `cat state 3 (blocked), sleep
  state 4 (zombie)`; the blocked writer or reader never ends until the user
  types some later command that makes sh reap. The leftovers in the base run:
  PIPE_USED[1]=1, a WREFS held, an OFT pair live, a `cat` still in `ps`.

So the bug exists for a user, but only when the parent is not sitting in a
wait: a backgrounded kill, or any parent that is not sh. This is the same
property as round 1's fixtures (a spinning parent), now shown from the terminal.

### Base vs tip, per typed row

Base = commit 2c122297 (the new rows plus the base kernel, box 2026-11-04);
tip = 8dbaf6e1 (box 2026-11-04, exit 0). "pin" = green on the base, a regression
pin.

| row | what is typed | base | tip |
|---|---|---|---|
| E1 | `cat /bin/sh \| more`, ^C at the `--More--` prompt | green (pin) | green |
| E2 | `cat /bin/sh \| sleep 30`, ^C (writer blocked on a full ring) | green (pin) | green |
| E3 | `cat /bin/sh \| sleep 30 > /dev/null &`, `ps`, `kill <sleep>` | green (pin; sh reaped it) | green |
| E3x | the same, `kill <sleep> > /dev/null &` | **RED**: writer never ends, ring and slot leak | green |
| E4 | `sleep 30 \| wc -c > /tmp/e4 &`, kill the sleep, `cat /tmp/e4` = 0 | green (pin) | green |
| E4x | the same with a backgrounded kill | **RED**: wc never ends, no output | green |
| E5a | `cat /bin/sh \| cat \| sleep 30 > /dev/null &`, kill the middle cat | green (pin) | green |
| E5ax | backgrounded kill | **RED**: upstream cat never ends | green |
| E5b | `sleep 30 \| cat \| wc -c > /tmp/e5 &`, kill the middle cat, wc prints 0 | green (pin) | green |
| E5bx | backgrounded kill | **RED**: wc never ends | green |
| E6a | `kill %1` on the stalled three-stage background job | green (pin) | green |
| E6b | `^Z` the foreground three-stage job, then `kill %1` | green (pin) | green |
| E7a | `/tmp/brkfix \| wc -c` (a BRK writer) | green (pin) | green |
| E7b | `cat /bin/sh \| /tmp/brkfix` (a BRK reader) | green (pin) | green |
| E8 | `/tmp/at1` (255 B write into a ring holding 10 B), ^C | **RED**: not parked on PIPE_WR_CHAN (partial write) | green |
| E9 | `/tmp/recfork \| wc -c`, `... \| sort \| wc -l`, `... \| sort \| uniq -c` | **RED**: 865 B not 1000, 7 lines not 10, counts 3,1,1,1,1 not 5,5 | green |
| E10 | ten pipelines: four plain, three ^C'd, two killed in the background, one more | green (pin) | green |
| E11 | `cat /bin/sh \| tee /tmp/t11 \| wc -c`, `cmp` | green (pin) | green |
| E12 | `echo one \| cat \| cat \| cat` | `sh: syntax error` (recorded) | same |

Every E row ends with the same finish: the prompt is back, `ps` shows no
stage, the PCB table has no stage, and the kernel is back at its idle baseline
(OFT, fd tables, PIPE_USED/RREFS/WREFS; PIPE_BYTES left out for the stale-count
reason in `idle_check`). E3x/E4x/E5ax/E5bx also assert that the killed stage is
still a ZOMBIE when the neighbour is checked, so the "nobody reaped" regime is
real and not assumed. The three E9 lines are what a user sees: the data-loss
the base showed (865 of 1000 bytes) is the visible form of the short write.

No row was red on the tip. **No new kernel or userland bug was found by the
typed rows**; every red was either the round-1 defect (visible, on the base)
or a gate bug fixed before the tip run (job notices sharing the screen with
`wc` output).

### Adaptations of the requested commands

- `kill` of a stalled stage by pid needs the stage to be stalled: the stages are
  `cat /bin/sh` into a reader that does not read (`sleep 30`). `/bin/sh` is the
  37 KB source of "BIG".
- A background pipeline needs its last stage redirected (`> /dev/null` or a
  file), or sh prints `sh: background output not redirected`.
- E3/E4/E5 were run twice, plain and with `kill N > /dev/null &` (the "x" rows),
  because the plain form is hidden by sh's reaping; that is the whole answer to
  the open question.
- E5 is two rows: E5a (middle killed, upstream gets EPIPE, downstream is a
  non-reader) and E5b (middle killed, downstream wc gets EOF, upstream is a
  sleep). One three-stage pipeline cannot hold both neighbours in a state where
  each outcome is observable without a controllable stage.
- E6b: `^Z` works on a foreground pipeline here: all three stages go STOPPED and
  `kill %1` ends them.
- E7: `/tmp/brkfix` is a one-byte `$00` BIN (the check_brk fixture shape).
- E8 launches the round-1 fixture `/tmp/at1` from the shell (it holds both ends
  of its own pipe); the assertion that matters is that it is parked on
  PIPE_WR_CHAN before the ^C.
- E9 uses a new fixture `/tmp/recfork` (fork, two writers, five 100 B text
  records each, fill `$C1`/`$C2`, CR terminated). sh refuses a four-stage line,
  so the checker is `sort | wc -l` (ten whole records) and `sort | uniq -c`
  (two lines, count 5 each) instead of `sort | uniq -c | ...`.
- E10 runs 9 pipelines after boot (4 plain, 3 ^C'd, 2 killed) and a tenth;
  PIPE_COUNT is 8, so a slot leaked per pipeline ends it by the ninth.
- E11: see below.
- E12: sh still refuses a four-stage pipeline (`sh: syntax error`), as on the
  base. The Mac oracle corpus got `pipe-ring-3` (`cat FPWEXACT | cat | wc -c`,
  46 KB, about 180 ring fills) and `pipe-sort-uniq-wc` (`sort FSEDBIG | uniq |
  wc -l`), both byte-for-byte with the host, plus `pipe-ring-4`, the
  requested four-stage line, pinned as a KNOWN DEFECT
  (`'a pipeline of four stages is refused'`, scripts/e2e_divergence.py).

### E11: SET_EOF reachability

`grep -rn SC_SETEOF src/bin src/liba`: as.s (comment), shsgcld.s (a string),
moreio.s:473, excmd2.s:746, edfil2.s:302, nulib2add.s:190, liba/creat.s:70. Every
call is on an fd the program has itself just OPENed or CREATed from a PATHNAME
(more's spill file, ex/ed `w`, nulib2's archive, CREAT for `>`, `tee`, `cp`).
In stream A a pathname can only name a file or a device (`/dev/null` is a
no-op device case in PRC_SETEOF already); there is no way to name a pipe, and
nothing issues SET_EOF on an inherited fd 0/1/2. So **SET_EOF on a pipe is not
reachable from the shell in this stream**; the round-1 fixture row `RS` is the
only way to exercise it. It becomes reachable in stream B when a FIFO node can
be CREATed and `>`-redirected. The typed row E11 instead pins the neighbouring
real path (`tee` into a file in the middle of a pipeline loses no byte).

### Teeth for the typed rows (box 2026-11-04, kernel plants, WIP-committed,
### `cmp` against the good image printed IMAGE-DIFFERS each time, reverted)

| plant | what | box time UTC | typed rows that went red |
|---|---|---|---|
| TT1 no release at death | the `jsr PRC_PIPE_REL` in PRC_DIE nopped | 02:54:34 | E3x, E4x, E5ax, E5bx (the plain forms stay green: sh's reap hides it) |
| TT2 no EPIPE wake | the SCH_WAKEUP when the last reader leaves, in PRC_DEC_OBJ, nopped | 02:58:30 | E3, E3x, E5a, E5ax, E7b, E10 |
| TT3 leaked slot | PIPE_USED never cleared on the last close | 03:01:39 | every E row (the finish check sees the leaked slot; E10 would also hit the 9th) |
| TT4 partial writes kept | `bne :wavail` -> `bra :wavail` | 03:04:37 | E8, E9 |

Per behaviour class: no release at death (TT1, typed), no EPIPE wake (TT2,
typed), a leaked slot (TT3, typed), atomicity (TT4, typed). TT3 makes E10's
own claim ("it only shows on the ninth") untestable in isolation, because the
idle check catches the leak after the first pipeline; E10's value is the
exhaustion path, and it is not independently toothed.

## Library

Fetched: 01M3PMNZ8R65Y07S1SN16B0R34 (short writes; shaped the PRC_WRITE change),
01M5E6QWWAJGWQM5B0920ZDV3C (rerun-on-wake; the block reuses PRC_BLCK_RTRY),
01M28001EKW3KDXM109P97AJHH (bank restore after a tick wake; PRC_PIPE_REL ends in
PRC_SEL_CRBNK), 01M5DVRGRWJFFR48P8EAZ0GJ3R (SCH_WAKEUP, channel 0, the shadow),
01M0PYBMS4TSKS0RW5N2NAENV2 (EOF is trans_count 0 with carry clear; R9w asserts
ERRA=0, ERRC=0, EOFS=1), 01M10ADWC1TJQVCVKTWQ6Q7ZD2 (not exercised: fixtures use raw
syscalls, no stdio). Own search ("pipe close at process death release ends before
reap; SCH_WAKEUP clobbers K_PCB_PTR"): no entry on the death-release bug itself.

### Round 2 gates (commit 63488c0f, 2026-11-04)

| run | result |
|---|---|
| `sh scripts/box_gate.sh` (check-all-box-par J=4, preflight 64 s) | exit 0: sweep_par 182 PASS, 0 FAIL (85 gates), 1,941 s wall |
| Mac `make check-boot check-e2e check-e2e-fs` | exit 0: boot fast+rtl PASS; check-e2e 329 cases, 3 pinned (incl. `pipe-ring-4`); check-e2e-fs 155 agree, 6 pinned |
| `make check-ascii check-publish check-doctruth` (local) | exit 0 |
| kledger | unchanged (the kernel did not change in round 2) |

## Round 3 -- E13, SET_EOF on a pipe from the terminal (2026-11-04)

Fixtures generated by the emitter and staged like brkfix/recfork:
`/tmp/seteof1` (write 100 B text to fd 1, SET_EOF(fd 1, 0), write 100 B more,
one-line verdict on fd 2: `SETEOF OK` or `SETEOF ERR xx`, hex errno, exit 0),
`/tmp/seteof0` (SET_EOF on fd 0 only) and `/tmp/e13exp` (the expected 200 B:
two records of 99 `A` + CR, high-bit text). Kernel unchanged in round 3.

| row | typed | base (WIP commit 1221cba6) | tip |
|---|---|---|---|
| E13a | `/tmp/seteof1 \| wc -c` | **RED**: verdict `SETEOF ERR E1` (the write end got ERR_INVAL); wc still saw 200 | green: `SETEOF OK`, 200 |
| E13b | `/tmp/seteof1 \| cat > /tmp/e13`, `cmp /tmp/e13 /tmp/e13exp` | **RED**: verdict `SETEOF ERR E1` (cmp was silent: data intact) | green: `SETEOF OK`, file identical, 200 B |
| E13c | `echo x \| /tmp/seteof0` | green (pin): `SETEOF ERR E1` | green |

Every row also checks the prompt returns, `ps` is clean, no stage in the PCB
table, and `idle_check`. Queued data is not discarded: all 200 B arrive, in order.

Tooth T5 (SET_EOF on a write end stays ERR_INVAL: `bne :einval` -> `bra
:einval`), WIP commit, box 2026-11-04 03:56:54 UTC, `cmp` printed IMAGE-DIFFERS:
E13a and E13b RED, E13c green (it pins the read end, which T5 does not touch).
Reverted by `git revert`; `git diff 90003ab2 HEAD -- src` was empty.

One gate fix on the way: check-encoding's preflight pin counts scripts that set
bit 7 by hand; the verdict strings are therefore built with a2til's
`convert.text_from_host(..., high_bit=True)`.

### Round 3 gates, at the swept SHA 06e7af4a (this notes commit is the only commit after it)

| run | result |
|---|---|
| fresh `sh scripts/box_gate.sh` (check-all-box-par J=4, preflight green) | exit 0: sweep_par 182 PASS, 0 FAIL (85 gates), 1,923 s wall |
| Mac `make check-boot check-e2e check-e2e-fs` | exit 0: boot fast+rtl PASS; check-e2e 329 cases (3 pinned); check-e2e-fs 155 agree (6 pinned) |
| `make check-ascii check-publish check-encoding` | exit 0 |
