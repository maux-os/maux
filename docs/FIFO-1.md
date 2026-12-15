# FIFO-1 -- named pipes as on-disk nodes

Design spec and task brief. Architect: the session of 2026-10-28,
revisions 2 and 3 of 2026-11-03.
Status: AUTHORIZED TO BUILD (operator, 2026-11-01: "let's just push
on with getting it done and worry about type $42 later"). Revision 2
answers an external adversarial review of revision 1 (5 blockers, 11
other findings; sec 10 maps each one to where it is answered) and
takes the operator's open-semantics ruling of 2026-11-03 (sec 0,
ruling 5). Revision 3 answers the round-2 review of revision 2 (3
blockers, 8 others; sec 10.2); revision 4 answers round 3 ("BUILDABLE
WITH THESE FIXES": 2 blockers, 5 others; sec 10.3) and splits the
work into two streams (sec 11).
Base SHA: main 497b85b5 (revision 1 was drafted against 390ad45c);
an engineer measures there first (sec 7). Plane: MAUX-8.

## 0. The rulings this implements (operator, 2026-10-27 to 2026-11-03)

1. "we should uplift maux itself to provide a period IPC mechanism.
   named pipe ? give me some options." Four were offered: FIFOs, System
   V message queues, 4.2BSD Unix-domain sockets, V7 mpx.
2. "1a. see if GNO/ME did it and reuse its filetype, otherwise we'll
   come up with one." 1a: a FIFO is a NODE ON DISK. `mkfifo PATH`
   writes it in any directory, and open() of the node attaches a
   kernel pipe. Rejected: 1b, a kernel-only namespace such as
   `/dev/fifo`. GNO/ME never implemented FIFOs, so there is no type to
   reuse (learning:01M5X34E0E52CZDJRGDER7G1SX).
3. "yeah claim $F1F0 ;-)" -- aux type `$F1F0` (F1F0 reads FIFO).
4. The FILE TYPE byte is `$F1`, so the pair reads `$F1/$F1F0`.
   Architect's choice on "keep going", 2026-10-28; the operator
   pushed on to build with it on 2026-11-01 (sec 8, Q1).
5. **Open never blocks; the first read or write waits (operator,
   2026-11-03: "let's do the easy thing, then look at a refactor
   later").** The review found that a POSIX blocking open wedges the
   shell: sh opens redirections in the PARENT before SC_SPAWN
   (src/bin/shblt2.s BLD_FDCTS_STG, then SC_SPAWN), so `echo hi > q &`
   and `cat < q &` would block the interactive shell before the
   background process exists, with no ^C path (shsgrw.s arms signal
   handling only after a returned `$50`). Three options were priced:
   (1) open never blocks and the wait moves to the first read or
   write; (2) POSIX blocking open plus a defer bit for sh, CREAT and
   the probes; (3) child-side redirection through a new spawn fd
   action and a child start-up stub, which needs sh bytes it does not
   have (16 B left in the low image, scripts/check_modules.py
   SH_BUDGET, pinned at the history-ring wall). The operator chose (1).
   The refactor named in the ruling is (3), after the SH-CAPACITY
   split; its trigger is recorded in sec 9.

**Two standing documents disagree, and this spec supersedes them on
this one point:**

- docs/ANACHRONISMS.md W2 forgoes FIFOs because "ProDOS has no
  directory entry type for them" and inventing one "breaks
  interoperability with every other ProDOS tool". The first half is
  true only of STORAGE types. An unusual FILE type is ordinary ProDOS,
  and the `$F1-$F8` range exists for exactly this (ProDOS 8 TRM file
  type table: "ProDOS user defined files 1-8"). The second half does
  not hold: another ProDOS program sees an empty `$F1` file, which it
  can list, copy and delete like any other. W2 is rewritten when this
  lands (sec 6).
- docs/VROOT.md says the kernel-owned `/` lets "a symbolic link or a
  fifo exist without inventing ProDOS file types", quoting the
  operator's 2026-10-08 ruling ("allows the various unix filetypes to
  exist without forcing ProDOS to accomodate them"). Ruling 2 above is
  later and specific: FIFOs are on-disk nodes. VROOT keeps its mount
  points and devices. Its sentence about fifos is amended when this
  lands.

## 1. What a user gets

    $ mkfifo /tmp/q
    $ ls -l /tmp
    FIF      0 28-OCT-26 10:02 q
    $ cat /tmp/q &            # cat's first read waits for a writer
    $ echo hello > /tmp/q     # the writer arriving releases it
    hello
    $ rm /tmp/q

Semantics, at V7/System III scope, with the divergences listed in
sec 9:

- open() of a node never blocks. A process that opens a FIFO and then
  reads waits, in that read, until a writer has arrived; a process
  that opens and then writes waits, in that write, until a reader has
  arrived. For every shell idiom this is what a user sees on Unix,
  where the child would be waiting in open() instead.
- Once a writer and a reader have met, the node behaves exactly like
  an anonymous pipe (sec 3.6): the same 255-byte ring, read returns
  EOF when no writer is left, and write fails ERR_PIPE when no reader
  is left.
- An fd that is opened with no intent and never read or written takes
  no part (sec 3.3). Probing a node -- `test -e`, `ls`, `find -size`,
  liba's executable lookup -- disturbs nothing and blocks nothing. The
  one exception is sh's PATH_EXISTS (PATH search, `type`, `command
  -v`, `hash`, subshell lookup), which opens OPEN_RO and so attaches a
  reader for an instant (3.3, sec 9).
- The data never touches the disk. The node is a name and nothing
  more; its EOF stays 0.
- When the last end closes, unread data is discarded and the kernel
  slot is freed. The node stays on disk until rm.
- OPEN_AP_ND (sec 3.3) is the one way to ask "is anybody reading?":
  it fails `ERR_NXIO` when no reader is attached. A client of a FIFO
  server uses it to detect a dead server instead of hanging.

## 2. The node

| field | value | why |
|---|---|---|
| file_type | `$F1` | user-defined range, TRM; `$F1`'s de facto "OVL" mnemonic is harmless, because sec 3.1 matches type AND aux AND EOF 0 |
| aux_type | `$F1F0` | ruling 3 |
| storage_type | `$01` seedling | an empty seedling still allocates its key block (TRM; learning:01M0PE132J5YQTXRWH79H6W232), so a node costs one block and one directory entry |
| EOF | 0, always | the open path gates on this (sec 3.1) |
| access | `$C3` unlocked, as liba CREAT uses | there is no mode model (ANACHRONISMS W2); `mkfifo -m` is not offered |

**No kernel change is needed to CREATE a node.** SC_CREAT passes the
caller's whole ProDOS CREATE parmlist through; liba CREAT already
fills in file_type and storage_type (src/liba/creat.s). A new liba
routine, MKFIFO, is CREAT's parmlist with `$F1`/`$F1F0` and no OPEN.
Writing it touches src/liba, which needs a stop-and-ask, as
OAPPEND-1 did.

**Why not the `$F8` lesson.** Merlin squatted `$F8` from the same
user range and never registered it, and the community table has
carried a wrong description ever since
(learning:01M17WK8F92E2ZTRJ7RRP5DFBC, learning:01M18Z7280MJX814T726SRQGPM).
The protection here is the aux type: `$F1F0` plus EOF 0 is a
signature, not merely a type byte. A maux FTD file (FTN `$42`, its own
aux type `$0100` or higher) can name the pair "FIFO" for the Finder.
That is optional and out of scope (sec 8, Q4).

## 3. Kernel design

### 3.0 The shape, in one paragraph

A FIFO fd opened with no intent is an OFT entry of a new type,
OFT_FIFO, until its first read or write; one opened with read or
append intent is bound at open. Binding it finds or allocates
the node's pipe slot, and the entry becomes an ordinary OFT_PIPE_R or
OFT_PIPE_W entry with a NAMED flag (binds: 3.4). A bound entry also carries a
MATCHED latch, set once the other end has been seen. A read or write
on an unmatched entry blocks; a matched one behaves exactly like
today's anonymous pipe. open() itself never blocks. There are no
generation counters, no pending-open state and no K_FIFOPEND:
revision 1's open rendezvous is gone with the blocking open.

### 3.1 Recognizing a node -- ordinary opens pay one call, empty ones two

The open path (src/kernel/procfile3.s PRC_OPEN) runs PRC_DEVOPEN, then
VR_XLATE_P, then PRC_FILE_FIND, then the ProDOS OPEN. It never reads
the file type, and ProDOS OPEN gates on nothing
(learning:01M0PSV2PVPWKHZZF5A52EWX31). A GET_FILE_INFO before every
OPEN would add a directory read (1-2 blocks) to every open in the
system (learning:01M0BQQ6XN04NQAWE0WAQX1RG5), and the directory walk
is already what turnaround is spent on.

**A node that is already open is found before any ProDOS call.**
PRC_FILE_FIND's widened scan (3.2) matches any NAMED or OFT_FIFO
entry with the same identity, and PRC_OPEN goes straight to 3.3. A
joiner pays no ProDOS OPEN and no detection.

**Otherwise, after a successful ProDOS OPEN (`:openok`):**

1. GET_EOF on the raw refnum (procmli.s). It reads the FCB and does no
   disk I/O. All three EOF bytes are tested: a file of 256 or 65,536
   bytes is not empty.
   - GET_EOF fails: close the raw refnum through the CHECKED path
     (step 4's rules) and return the GET_EOF error. Nothing else is
     allocated.
   - EOF is not 0: today's path, unchanged.
2. EOF is 0: GET_FILE_INFO on PRC_PATHBUF (procfile4.s).
   - It fails: checked close, return the GET_FILE_INFO error. A failed
     detection is an error, never a fall-back to "ordinary file": a
     FIFO must not open as an empty disk file because a directory
     read failed.
   - The type is not `$F1`, or the aux type is not `$F1F0`: today's
     path, unchanged, with the raw refnum still open. An empty file
     made by `touch` or by liba CREAT behaves exactly as today.
3. It is a node.
4. **Close the raw refnum the way PRC_DEC_OBJ does (procfd2.s
   `:qfail`).** Call PCLS_RAWREF_A and check carry. On success free
   the io_buffer and go to 3.3. On failure QUARANTINE: leave the
   buffer unlent, count it in K_QUAR_CNT, and fail the open with the
   CLOSE error. No FIFO entry is created. Revision 1 freed the buffer
   unconditionally, which the review showed lends a page ProDOS may
   still own.

The original error is preserved across every cleanup: when the
cleanup itself fails, the open returns the FIRST error and the
quarantine count records the second.

So a non-empty file pays one MLI call and no block reads, and an
empty file adds one directory read. Measuring both is item M2 (sec 7).
The first open of a node briefly needs an io_buffer and may park
another file (learning:01M1WQP0J05MFRR0B03X6MB0ZR); the buffer goes
back before the call returns.

**A node that has data in it** (some other ProDOS program wrote to it)
fails step 1 and opens as an ordinary file. That is deliberate and
safe. `ls` and `test -p` (sec 4) apply the same three-part predicate
where they can see EOF; where they cannot, they use type + aux only.

### 3.2 Identity -- the canonical path, recorded WITHOUT the pin bit

A second opener must find the slot the first one made. The identity
is the **canonical absolute case-folded path**, which PRC_FILE_FIND
already compares for every OFT_FILE entry (PRC_CANON against
PRC_OFT_SLOTP, procfd2.s).

**Blocker (review 1): PRC_OFT_SETP must not be reused as it is.** For
a relative open it ORs OFTF_PIN (`$10`, mm.annex2.equ) into
OFT_PIPE,x (procfd2.s PRC_OFT_SETP). For a file that byte is a flag
byte; for a pipe end it is the PIPE ARRAY INDEX, so slot 1 would
become 17 and every read, write and close would index outside the
pipe arrays. Split it: the identity copy and LRU stamp become a
shared routine, and the OFTF_PIN store stays on the OFT_FILE path
only. Pipe ends never park, so they have no use for the pin.

**No identity, no FIFO.** PRC_OFT_SETP records PRC_CANLEN = 0 as "no
identity". An entry without one cannot be found by a second opener,
so it would silently become a private pipe. The engineer establishes
when PRC_CANLEN can be 0 on an open that reached `:openok`, and a node
opened in that state is refused ERR_INVAL with nothing allocated
(gate row 20). If PRC_CANLEN is never 0 there, say so in the notes
with the evidence and keep the refusal as a guard.

**The scans that widen.** Every scan that today filters on OFT_FILE
**The IDENTITY and BUSY scans -- and only those -- widen** to "OFT_FILE,
or OFT_FIFO, or a pipe end with NAMED set". Anonymous-pipe entries
never set an identity and their identity slot may hold stale bytes, so
the scans key on type and flag, never on the identity length. Scans
that ask about FILES stay file-only (review 2-5): the parked-file and
victim tests (procfd2.s PRC_ANYPARKED and the park-victim choice),
regular-file admission and PRC_ROMATES (procfile4.s, procfd2.s). An
unbound FIFO has buffer 0, so a widened PRC_ANYPARKED would call it
parked. The sites that widen; grep for more before claiming the list
is complete:

- PRC_FIND_FROM / PRC_FILE_FIND (the open-time join, 3.1).
- PRC_FILE_BUSY: **rm or rename of a node with any entry is refused
  `$50`**, exactly as for an open regular file (sec 8, Q2).
- PRC_ANCESTBSY: renaming a directory above such a node is refused.
- **VR_BUSY (procdev.s; review 8).** Unmount of a loop-mounted volume
  is refused while a node on it has any entry. Without this, an
  unmount followed by attaching another image with the same volume
  name lets an open of its `q` join the old pipe purely by path.
- **PRC_SETFI (SET_FILE_INFO) on a node with any entry is refused
  `$50` (review 2-6).** Entries cache the node's access bits (3.3), and
  a join trusts the path match; changing access, type or aux under
  live entries would make both stale.

Rejected alternative: key on (unit, key block), read from the FCB
after OPEN (+$01, +$0C/+$0D; learning:01M4DNNSZDP092F74MWANTQQDY).
That key survives a rename, but every joiner would then pay a ProDOS
OPEN just to read it, and the fields are undocumented and were
measured only on 2.4.

### 3.3 Open, and how an fd becomes a read end or a write end

The OPEN parmlist's param_count already carries intent (PRC_OPEN_INT,
procfile4.s): `OPEN_RO` `$83`, `OPEN_APPEND` `$23`, or 3 for no
intent. One new value is added.

| param_count | regular file | FIFO at open | FIFO binds as |
|---|---|---|---|
| `$83` OPEN_RO | as today | bound as a read end now, RONLY | (bound); WRITE or SET_EOF is ERR_INVAL, before and after any read |
| 3 (no intent) | as today | OFT_FIFO entry, unbound | read end at first READ, write end at first WRITE or SET_EOF |
| `$23` OPEN_APPEND | as today | bound as a write end now | (bound) |
| `$27` OPEN_AP_ND (new) | as `$23` | bound as a write end now, or `ERR_NXIO` | (bound) |

**Why bind a no-intent open lazily.** The review found that every
tool with no declared intent (sort, cut, cp's source, split, csplit,
uuencode, uudecode, editors, the toolchain) would have opened a FIFO
as the WRITE end, read ERR_INVAL, and treated it as EOF: a silent
empty result. And the probes that open with no intent -- liba's
executable lookup (pathres.s) and find's OPEN/GET_EOF/CLOSE size
query (findtst.s GETSIZE, PCOUNT_OPEN) -- would have counted as an
end and disturbed a waiting peer. Binding at the first data operation
fixes both with no tool changes. POSIX has no "no intent"; a ProDOS
open with no intent is read/write, and POSIX leaves O_RDWR on a FIFO
undefined, so this is not a divergence.

**Why OPEN_RO binds at open (review 2-9).** Revision 2 bound `$83`
lazily too, and the round-2 review found the cost: `cat q &` opens and
is preempted before its first READ; `true > q` binds a writer, sees
no bound reader, and closes; the slot is freed, and cat then waits
forever for an EOF that already happened. On Unix the writer's open
could not have completed without the reader. Binding a declared
reader at open makes it visible to every writer from the moment
open() returns, which closes that window for every OPEN_RO reader
(sh `<`, cat, head, tail, wc, grep, more, cmp, comm, join, paste, pr,
diff). The window stays open for NO-INTENT readers (sort, cut, ...):
an empty writer that comes and goes before their first READ is not
seen. That is a stated divergence (sec 9) and a gate row (row 11b).
The price: sh's PATH_EXISTS probe opens with OPEN_RO (shpath.s), so
it binds a reader and closes it, exactly as a Unix process that
opened and closed would. Unix shells stat instead of opening; that is
sh's divergence, recorded in sec 9, not the kernel's.

**Why `$23` binds at open.** sh's `>>` asks SC_FDSTAT about the fd
straight after opening it (shpath.s OPEN_REDIR_AP). A bound write end
answers FDST_PIPE_W, and the 4-byte sh fix (sec 8, Q5) skips the seek.

**Why SET_EOF binds a write end.** liba CREAT is CREATE, OPEN with
count 3, SET_EOF 0. Binding there makes `cmd > q` a writer from the
moment it is opened, and makes `true > q` -- open and close with no
write -- deliver EOF to a waiting reader, as on Unix.

**OPEN_AP_ND (`$27`)** is OPEN_APPEND that refuses to wait for a
reader. If the node has no slot, or its slot has PIPE_RREFS = 0 --
including a slot that exists only because writers hold it -- the
open fails `ERR_NXIO` and allocates nothing (check before allocating;
there is nothing to roll back). PRC_OPEN_INT keeps its exact-match
rule, accepts `$27`, and rewrites it like `$23` for a regular file.
`$A3` stays reserved. There is no non-blocking READ in this stream
(sec 8, Q3).

`ERR_NXIO equ $EC`. `$EB` went to ERR_NOEXEC (errno.spawn.equ) in the
spawn-refusal audit after revision 1 was drafted; grep every
inc/errno*.equ again before taking `$EC`, and give it a message
wherever liba names errors (syscallp.s, spawnwhy.s).

**The open itself, for a node (from 3.1 step 4, or a join from the
scan):**

1. Check access (review 2-6). ProDOS OPEN never ran for a join, and
   for a first open the kernel replaces every later disk operation
   with a ring operation, so the node's access byte must be enforced
   here. A first open has it from 3.1 step 2's GET_FILE_INFO; a join
   copies it from an existing entry of the node (cached in OFT_FFLG;
   PRC_SETFI is refused while entries exist, 3.2). `$83` needs read
   access, `$23`/`$27` need write access, and a no-intent open
   records which directions are allowed so that binding (3.4) can
   refuse the other with the ProDOS access error `$4E`.
2. Allocate an OFT entry with type OFT_FIFO, NAMED, the access bits
   (plus RONLY for `$83`), OFT_PIPE = 0 (no slot yet; confirm slot 0
   is never a pipe against PRC_ALLC_PIPE), and the identity recorded
   per 3.2. **Not through PALOBJ_TYPED as it is (review 2-5):** after
   allocating, it increments PIPE_RREFS for OFT_PIPE_R and PIPE_WREFS
   for EVERY other type (procfd2.s), so a type-5 entry would bump
   PIPE_WREFS[0], and nothing would ever undo it. Add an arm that
   allocates an OFT_FIFO entry and touches neither pipe-ref array.
3. Install it in the caller's fd table.
4. For `$83`, bind it as a read end now; for `$23`/`$27`, as a write
   end (3.4).

Each step that fails undoes the ones before it, following the
anonymous-pipe precedent (process2.s, the unwind after a PALOBJ
failure): an fd-table-full failure frees the OFT entry, and a bind
failure in step 4 closes the fd. **Rule for every allocation in this
spec (review 7): name the rollback for each later failure, and gate
each resource's exhaustion separately (row 12).**

**OFT_FIFO is a new OFT_TYPE value, 5.** It must be audited
everywhere an OFT_TYPE is compared, in the kernel AND in userland
(SC_FDSTAT returns OFT_TYPE raw, inc/sc.proc.equ FDST_*). The
round-2 review's inventory, to be re-verified at the base SHA and
completed by the engineer in the notes (an unlisted site is a review
finding):

| site (main 497b85b5) | what type 5 needs |
|---|---|
| procfd2.s PALOBJ_TYPED | the no-pipe-ref arm above |
| procmli.s PRC_READ | lazy READ bind |
| procmli3.s PRC_WRITE | lazy WRITE bind |
| procfile3.s GET_EOF | return 0 |
| procfile3.s PRC_SETEOF | bind as writer; RONLY refuses |
| procfd2.s PRC_FILE_BUSY, PRC_ANCESTBSY; procdev.s VR_BUSY | widen (3.2) |
| procfd2.s PRC_INC_OBJ_A | already leaves type 5 out of the pipe counts |
| procfd2.s PRC_DEC_OBJ | type 5 already skips pipe reclaim and, by the EXACT OFT_FILE compare, goes straight to `:clear`; clear OFT_FFLG there. (Revision 2 said it would close a raw refnum; it does not.) |
| procfile3.s SET_MARK, GET_MARK | existing rejection is right |
| procfd2.s PRC_ANYPARKED, park-victim choice | keep file-only |
| procfd2.s free-slot tests; kdevblk.s | already accept any nonzero type |
| procmli2.s SC_FDSTAT | returns the raw type; add FDST_FIFO |

Userland: the review found no SC_FDSTAT consumer that mishandles 5
(they test the device bit, exact tty handles, or route non-files to
the spill path: tty, edparse, exname, man, findact, xargsinv, nohupfd,
more, shlex, shpath, liba SIO_MODEOF). Add `FDST_FIFO equ 5` beside
the other FDST_* values; check-process's fdstat cases assert it.

**What an unbound entry answers:** READ and WRITE bind it (3.4).
SET_EOF binds it as a write end and succeeds (the access check of
step 1 applies). GET_EOF returns 0
(find -size). SET_MARK and GET_MARK fail as they do on a pipe today.
CLOSE frees the entry: there is no slot, no refnum and no buffer to
release.

### 3.4 Binding and waiting -- the MATCHED latch

maux blocks a syscall by REWINDING it: PRC_BLCK_RTRY backs the user
PC up to the JSR, and the call runs again on wake
(learning:01M5E6QWWAJGWQM5B0920ZDV3C). So the rule is the one
revision 1 found, moved from open to the first data operation:
**bind first, then wait.** The first run binds; every rerun finds the
entry already bound and only re-tests the latch.

**Bind (first READ, WRITE or SET_EOF on an OFT_FIFO entry; or open
with `$83`, `$23` or `$27`):**

1. Find the node's slot: scan for a bound NAMED entry with the same
   identity. If there is none, allocate one (PRC_ALLC_PIPE). If that
   fails, the READ or WRITE fails ERR_AGAIN and the entry stays
   unbound, holding nothing.
2. Set OFT_PIPE to the slot and OFT_TYPE to OFT_PIPE_R or OFT_PIPE_W.
   Add the entry's OFT_REFCNT to PIPE_RREFS or PIPE_WREFS, NOT 1: an
   unbound entry inherited or dup'd is shared (PRC_INC_OBJ_A
   increments OFT_REFCNT, and pipe refs are counted per fd reference),
   and every one of those references becomes an end at once.
3. If the OTHER end's refs are above 0, it is a meeting: set MATCHED
   on this entry and on every entry bound to the other end of this
   slot, then wake the other end's channel (`PIPE_RD_CHAN+slot` for a
   new writer, `PIPE_WR_CHAN+slot` for a new reader). Otherwise leave
   MATCHED clear.

**Sharing and reruns (review 2-10).** A no-intent entry may be
shared before it binds (spawn fdactions, dup2). The first conversion
chooses the direction for EVERY sharer; a later operation in the other
direction on that shared entry gets ERR_INVAL. The refs added are the
entry's OFT_REFCNT at the moment of conversion, so a sharer that closed
before the bind is not counted. Conversion happens before any sleep,
so a rerun finds the entry already bound and adds nothing; syscalls run
masked, so two sharers' first operations serialize. A no-intent entry
also checks its recorded access bits at conversion (`$4E` for a
direction the node does not allow). Invariant: a bound entry holds a
pipe reference, so its slot cannot be freed and reallocated under it
while it says MATCHED.

**Then the operation:**

- READ on an unmatched read end: block on `PIPE_RD_CHAN+slot`.
- WRITE on an unmatched write end: block on `PIPE_WR_CHAN+slot`.
- On a matched entry: today's pipe semantics exactly. A read with data
  returns it; an empty ring with writers blocks; an empty ring with
  no writers is EOF (trans_count 0, carry clear;
  learning:01M0PYBMS4TSKS0RW5N2NAENV2). A write with no readers is
  ERR_PIPE; otherwise the atomic-write rule of 3.6.

**Why a latch and not a counter (review 2).** Revision 1 snapshotted
a 1-byte generation. A reader stopped with ^Z while a writer opened
and closed 256 times saw the counter wrap to its snapshot and slept
forever. A latch that is set at the meeting and never cleared cannot
be missed, however long its owner sleeps or stays stopped.

**The latch never clears.** After every writer leaves, a matched
reader's read returns EOF at once, which is POSIX for a reader whose
open has returned. A NEW reader that binds while no writer is
attached starts unmatched and waits for the next writer, which is
what POSIX's blocking open would have done. One writer meeting
several waiting readers matches all of them.

Signals need nothing new: a READ or WRITE blocked here is an ordinary
blocked pipe call, and PRC_BLCK_RTRY returns ERR_INTR for a held
caught signal as it does today. The fd stays open and stays bound.

Wake context: the bind-time wakes run in syscall context, like
PRC_DEC_OBJ's. The death path of 3.6 also wakes; if that can run
from a tick hook it must restore the current bank afterwards
(learning:01M28001EKW3KDXM109P97AJHH). SCH_WAKEUP's cost is the
wait-shadow scan (learning:01M5DVRGRWJFFR48P8EAZ0GJ3R).

### 3.5 State added

| item | where | size |
|---|---|---|
| OFT_FIFO = 5 | inc/mm.annex2.equ, beside OFT_BLK | equate |
| FDST_FIFO = 5 | inc/sc.proc.equ | equate |
| OFT_FFLG: NAMED $01, MATCHED $02, RONLY $04, RD_OK $08, WR_OK $10 | main, an OFT_COUNT array | 16 B |

Do NOT put the flags in OFT_IOBUF or OFT_REFNUM, even though pipe
entries leave both unused: PRC_DEC_OBJ's `:mate` loop compares
OFT_IOBUF across EVERY entry against a buffer id, and other paths scan
refnums. And not in OFT_PIPE, whose flag bits mean something else for
files (3.2). OFT_FFLG is zeroed wherever PRC_DEC_OBJ's `:clear` zeros
an entry, and set fresh at every allocation.

### 3.6 Pipe behaviour FIFOs make load-bearing

- **PIPE_BUF atomicity.** PRC_WRITE (procmli3.s) today transfers
  min(room, request): a partial write, carry clear
  (learning:01M3PMNZ8R65Y07S1SN16B0R34). With several writers to one
  FIFO, which is the classic server pattern, records interleave
  mid-record. The rule becomes: when request <= 255 and room <
  request, block on PIPE_WR_CHAN rather than write a prefix. Requests
  over 255 keep today's behaviour. This applies to anonymous pipes
  too. **Deadlock, stated correctly (review 16):** a writer waiting
  for room makes progress if and only if some reader makes progress;
  an empty ring always has room for 255 bytes, so a reader that runs
  independently always frees the writer. A process that holds both
  ends and writes before reading can block itself, as on Unix with a
  full pipe. That is an application cycle, not a kernel deadlock.
- **SET_EOF on a writable pipe end is a no-op success** (on an
  unbound FIFO it also binds, 3.3; a RONLY entry refuses it bound or
  unbound, review 2-11), as it already is for a character device
  (PRC_SETEOF's comment gives the reason: liba CREAT SET_EOFs every fd
  it opens). Today it is ERR_INVAL. It must not discard queued data
  (row 11).
- **`>>` must not seek a pipe.** sh's OPEN_REDIR_AP (shpath.s) skips
  the SEEK_END only for devices. A FIFO opened `$23` reports
  FDST_PIPE_W, gets seeked, fails, and is closed. The 4-byte fix is
  sec 8, Q5. POSIX lseek on a pipe is ESPIPE, so the kernel keeps
  refusing the seek.
- **A forced death releases pipe ends at death, not at reap (review
  3).** PRC_DIE (procspawn2.s) leaves a killed process's fds "for the
  parent's reap" (PRC_REAP_ONE, process2.s, PCLS_ALL_FDS). Until the
  parent waits, a killed writer still counts in PIPE_WREFS, so a
  reader never sees EOF, and a killed reader leaves writers blocked
  instead of getting ERR_PIPE. This is a bug in anonymous pipes TODAY,
  hidden because sh always waits for its pipelines; named pipes,
  whose ends are often unrelated processes, make it load-bearing.
  **Requirement:** before any other process runs after a forced
  death, every pipe-type fd of the victim (OFT_PIPE_R, OFT_PIPE_W,
  OFT_FIFO) has been closed through PRC_DEC_OBJ's pipe arm and its
  fd-table slot cleared, so that reap's close-all finds it already
  closed and cannot decrement twice. File fds stay for reap, which
  needs the MLI. The pipe arm makes no MLI call, but PRC_DIE can run
  in tick context (PRC_INTR_SWP's ^C sweep): the engineer establishes
  whether a tick can interrupt a syscall that is using P_OBJ or the
  other PRC_DEC_OBJ scratch, and picks one of two shapes, saying which
  and why in the notes: (a) close them in PRC_DIE with private
  scratch and a bank restore after the wake; or (b) PRC_DIE sets a
  flag and the next syscall entry or scheduler pass, in syscall
  context, closes them. Stopped (^Z) processes keep their ends, as on
  Unix.
  **Revision 3 picks shape (a) (review 2-7).** Shape (b) cannot meet
  the requirement: after a tick-sweep kill the scheduler may resume a
  process that never makes another syscall, or the idle process, and
  the reader the deferred close would have woken stays asleep. Shape
  (a) is sound because a tick cannot interrupt a pipe syscall: syscall
  entry masks IRQs (ffpage.s), MLI windows hold K_NOSWITCH, and the
  main IRQ shim does not run SCH_TICK (procmli.s, timer.s). So: in
  PRC_DIE, walk the victim's fd table, close each pipe-type fd through
  PRC_DEC_OBJ (bound ends take its pipe arm; an OFT_FIFO entry takes
  its generic clear), clear the slot, and keep the existing tty and
  alt-screen backstops. Reap is then safe: PCLS_ONE_FD returns at once
  on a zero object (procfd.s), so nothing is decremented twice. Cover
  all three death routes: ^C (tick), kill (syscall) and the BRK trap.
  **The walker's clobber contract (review 3-5).** A close can wake
  another process, and SCH_WAKEUP calls PCB_PTR_FOR for THAT process:
  it clobbers K_PCB_PTR, X and Y and leaves BANKSEL 0. A walker that
  reuses the victim's PCB pointer after a wake would clear another
  process's fd table and leave the victim's reference for reap to
  decrement again. So: re-derive the victim's PCB pointer before EVERY
  fd-table write, as PCLS_ONE_FD / PRC_SET_FDOBJ do (procfd.s); keep
  the walker's index, the victim pid, and whatever caller or sweep
  state P_OBJ staging overwrites in private cells; restore K_CURBANK
  after the annex work. Gate a victim with several pipe fds, with
  wakes that actually hit, and a sweep that kills several victims.
- **spawn refuses a node with ProDOS's access error `$4E`, not
  ERR_NOEXEC (review 2-1).** Today a non-BIN/SYS type earns ERR_NOEXEC
  (procspawn3.s), and sh answers ERR_NOEXEC by running SHEB_FIX, whose
  XEC_PEEK OPENs the path and READs 62 bytes (shblt2.s, shpath.s).
  On a node that READ binds a reader: typing `./q` would consume a
  waiting writer's bytes, or block sh with no peer. Unix's execve of a
  FIFO fails EACCES without reading it. With `$4E`, sh's `:refused`
  path reaches PR_SPAWNFAIL, which prints `sh: command not found`, and
  sets status 1 (Unix says "Permission denied" and 126; sec 9). env,
  nohup, timeout and xargs print "cannot execute" / "cannot invoke
  utility" and exit 126; liba SPAWNWHY knows only `$E0`/`$E9` and
  prints nothing for `$4E`; ex and vi bang commands spawn sh, which
  refuses as above (round 3's trace). Kernel only, a few bytes;
  measure which segment procspawn3.s's check lives in (M1).
  **It must fail closed (review 3-1).** When spawn's GET_FILE_INFO
  fails, the loader today deliberately carries on to its OPEN "to
  report the real error" (procspawn3.s); on a node that OPEN finds EOF
  0 and the path ends in ERR_NOEXEC, and SHEB_FIX's READ is back.
  Return the GET_FILE_INFO error instead of falling through. Gate it
  with an injected GFI failure on `./q`, and observe SYS_READ ENTRY,
  not MLI READ calls: a ring read issues no MLI READ.
- **Do not raise PIPE_COUNT in this stream.** FIFOs share the pool of
  8 and the OFT with anonymous pipes. Only 15 OFT entries are
  allocatable (process2.s), so 8 fully paired pipes cannot exist; a
  bind that finds no slot gets ERR_AGAIN, as pipe() does today.
  Raising it is an annex question (256 B of aux ring per slot), and
  PIPE_COUNT is a tree-wide contract (check.memmap.s asserts it). Grep
  before costing it (learning:01M5QZ58QBZ9YJE8SKCSYHE1SC).

## 4. Userland

| item | change |
|---|---|
| `mkfifo FILE...` (new) | liba MKFIFO per operand. Exits >0 if any fails; ERR_DUPFN reads "File exists". No `-m` (W2) |
| `ls -l` | type column `FIF` for `$F1`/`$F1F0` with EOF 0; `ls -F` appends `\|`. **liba change (review 3-6):** readdir's record has the type and EOF but no aux type (inc/readdir.equ, src/liba/readdir.s), so add RD_AUX in two of its padding bytes, keep RD_SIZE 32, fill it for real entries and initialize it for synthetic ones. Gate an OVL `$F1` file with another aux listing as an ordinary file |
| `test -p` | true when GET_FILE_INFO says `$F1`/`$F1F0`. testeval.s's "CONSTANT FALSE, no FIFOs" comment goes |
| `test -f` | **false for a node (review 15).** testeval.s implements `-f` as "anything that is not a directory", so a node would satisfy both `-p` and `-f`. State what `-s` (the block-based approximation) does for a node |
| `rm` | none: DESTROY of an idle node works, and one with entries is refused `$50` (3.2) |
| sh | the `>>` seek skip (sec 8, Q5) |
| `mv` | **in scope (review 3-2).** mvtop.s falls back to COPYFILE whenever ProDOS RENAME cannot do the move -- every cross-directory move, even on one volume -- and also after a RENAME refused `$50`. On a node that copy creates a second node and READs the first: a hang, or a writer's data consumed. Keep a successful rename; propagate a busy refusal instead of copying; in the copy fallback, recreate the node (CREATE only, no stream) and remove the source only after the create and the closes succeed. Gate a single node and a tree, idle and live |
| `cp` | **in scope (review 2-2).** cp copies the source's type and aux into the destination's CREATE (cp.s), so `cp q NEW` made NEW a second node and then blocked writing it. A plain copy FROM a node reads the stream into an ORDINARY destination, TXT as liba CREAT makes for `>`, and `-p` must not restore `$F1`/`$F1F0` onto it. A recursive copy recreates a node as a node (the CREATE alone, no READ), as GNU `cp -R` copies a FIFO. **Two code paths (review 3-3):** a direct operand goes through cp.s's single-file path (CPONE), even with `-R`; a node nested in a tree goes through liba's cptree (CPT_COPY1, cptree.s / cptree2.s), which creates the destination and streams it. Classify with the full predicate before any transfer, in both, and gate both. For the stream copy, change CREATE's type/aux and PREPATTR's eventual SET_FILE_INFO type/aux consistently; the existing READ loop can consume the stream |
| sh builtin I/O on a node | **known defect, pinned (review 2-3, 2-4).** `echo hi > q` already runs the external echo (shbltn.s rejects an output pathname) and `read x < q` is refused, but `exec 3<q; read x <&3`, `exec >q; echo hi`, and a backgrounded builtin (`read x <&3 &`: builtins dispatch before RUN_PIPELINE, so `&` does not move them into a child, shlex.s) make sh ITSELF wait on a pipe channel. ^C cannot reach it: ED_EXIT clears the foreground set, the sweep targets that set, and the tty fallback wake targets tty readers only. The builtin-`&` part is a pre-existing sh defect independent of FIFOs. Pin each form as a two-sided KNOWN_DEFECTS row, record whether a kill from another console frees the shell, and name the trigger (sec 9) |
| `more FIFO` | **known gap, pinned (review 11).** morefile.s sizes an operand by seeking (SIZEFROMFD; READ_AT seeks before reading), so `more q` would page nothing; only stdin is spilled. If routing a pipe-type operand through the stdin spill path costs little, do it; otherwise pin it as a two-sided KNOWN_DEFECTS row that FAILS once fixed, with the cost in the notes |
| man | mkfifo.1 (new); ls.1, test.1, sh.1 (`>>`), open(2)'s intent table, and the sec 9 divergences wherever FIFOs are documented |

## 5. Gates -- `make check-fifo`

Each row runs in verilogapple fast and is named in the notes. Rows
marked * are the ones the obvious wrong implementation passes; they
carry the teeth. A row asserts the STATE it names (peeks of OFT_TYPE,
OFT_FFLG, OFT_REFCNT, PIPE_RREFS/WREFS/USED/BYTES, the fd table, the
wait channel, K_QUAR_CNT), never only the final output: the review
showed most output-only rows pass on favourable scheduling.

1. * Reader first. `cat q &`; assert cat is blocked on
   `PIPE_RD_CHAN+slot` with MATCHED clear BEFORE the writer starts.
   Then `echo hi > q`: output `hi`, both exit 0.
2. Writer first, from one shell: `echo hi > q &` (confirm whether sh
   runs a backgrounded `echo` as the builtin or the binary, and gate
   both forms), then `cat q`. Same result, and the shell's prompt
   returned between the two.
3. * The latch survives a stopped reader. R binds and blocks; stop R
   (^Z or SYS_STOP); a writer opens, writes, closes, then opens and
   closes 300 more times without writing; continue R. R returns the
   data, then EOF. A counter that can wrap fails this.
4. * Atomic writes. Two writers issue raw 100-byte writes (the syscall,
   not stdio, which may coalesce: stdio.s, stdiofl.s) with the reader
   stopped and room forced below 100. Assert that PIPE_BYTES did not
   move (no prefix was committed), then continue the reader: every
   record arrives intact.
5. * EOF only at the LAST writer. Two independently opened writers
   plus one dup'd reference; the reader sees no EOF until the last
   of the three closes.
6. * EPIPE wakes a blocked writer. Fill the ring so a writer blocks;
   close the last reader; the writer wakes and gets ERR_PIPE.
7. * No leak on failure, in two kinds (review 2-8). (a) Reclaiming
   failures -- injected GET_EOF and GET_FILE_INFO failures, ERR_AGAIN
   binds, ERR_NXIO, ERR_INVAL for no identity: repeat each 20 times;
   after each, OFT, fd table, pipe slots, raw refnums and io_buffer
   ownership are back to idle. (b) Quarantine failures -- an injected
   CLOSE failure: ONE per fresh boot or isolated fixture (there are
   only six io_buffers, so repeats exhaust the pool), asserting the
   buffer is RETAINED, K_QUAR_CNT + 1, and no FIFO entry exists. (c)
   A GET_EOF or GET_FILE_INFO failure PLUS a cleanup CLOSE failure:
   the open returns the first error.
8. * Signals. A process with a catcher installed blocks in READ on an
   unmatched node; deliver the signal: READ returns ERR_INTR, the fd
   is still open and bound, OFT_FFLG intact. A writer then arrives and
   the next READ gets the data. (Without CATCH, ^C kills; that is row
   9's case, not this one.)
9. * Death without reap. Kill a writer whose parent is alive and NOT
   waiting: PIPE_WREFS drops before any reap, and the reader sees EOF.
   Kill the last reader the same way: a blocked writer gets ERR_PIPE.
   Then let the parent reap, and assert no count went negative
   (no double close).
10. * Busy. With a bound end, an unbound end, and no ends: rm, rename,
    rename of the parent directory, an alias path (relative vs.
    absolute, other case), and unmount of a loop-mounted volume
    holding the node. Refused `$50` (unmount: its own busy error) in
    the first two states, accepted in the third.
11b. * The no-intent window (sec 9). A no-intent reader opens and is
    held before its first READ; `true > q` comes and goes; the
    reader's READ then waits. Pin it two-sided. The same schedule with
    an OPEN_RO reader (`cat`) delivers EOF.
11. * `> q` keeps queued data. Write unread data into the ring, then
    run `true > q`: the data is still there. `>> q` works. lseek on a
    pipe still fails.
12. * Exhaustion, each resource on its own, each repeated after
    recovery: pipe slots (8 nodes, one bound end each, then a 9th
    bind gets ERR_AGAIN from READ/WRITE and leaks nothing); OFT
    entries (open fails, nothing leaked); one process's 8 fds (open
    fails, the OFT entry was freed).
13. * Cost, from an MLI trace, not timing: a non-empty file's open
    adds exactly ONE call (GET_EOF) and no block reads; an empty
    ordinary file adds two; files of 0, 1, 255, 256 and 65,536 bytes
    classify correctly (EOF is three bytes); a join of an active node
    issues NO ProDOS OPEN.
14. * Signature controls: `$F1` with another aux, `$F1F0` aux with
    another type, and a node with data all open as ordinary files and
    read and write normally. a2til copies a node on the host; it
    stays `$F1`/`$F1F0`, EOF 0, and still opens as a FIFO.
15. Anonymous pipes unchanged: an existing pipeline sweep runs
    byte-identically, and the syscall counts of a fixed pipeline match
    the base SHA except where 3.6's atomic rule adds a block.
16. * Probes disturb nothing. With a writer blocked unmatched: `test
    -e q`, `test -p q` (true), `test -f q` (false), `find . -size 0`, `ls -l`, and sh resolving
    `./q` as a command (spawn refuses it `$4E`, so SHEB_FIX's READ
    never runs; assert no READ in the MLI trace). The writer is still
    blocked, still unmatched, and nothing leaked. Mirror it with a
    READER waiting. sh's PATH_EXISTS (OPEN_RO) is the one probe that
    binds; it is recorded, not hidden (3.3).
17. * No-intent readers work. `sort q` with a writer: sorted output.
    Repeat for cut. `cp q NEW` with a fresh NEW and with `-p`: NEW is
    an ordinary TXT file holding the bytes, never a node.
18. OPEN_AP_ND: no reader gives ERR_NXIO and allocates nothing; with
    a reader bound, it succeeds and writes.
19. The shell's own I/O, as two-sided KNOWN_DEFECTS pins (sec 4):
    `exec 3<q; read x <&3`, `exec >q; echo hi`, and `read x <&3 &`,
    each with no peer. Assert the blocked process IS the shell (pid)
    and its channel is the pipe's, then that ^C does not free it.
    Each pin fails once the defect is fixed. Also confirm the forms
    that do NOT hang the shell: `echo hi > q` runs the external echo,
    `read x < q` is refused.
20. * Identity. A process that never cd'd opens `q` by a relative
    path, another opens it by its absolute path: one slot, and
    OFT_PIPE on both entries equals that slot index (no OFTF_PIN
    bit). A node opened with no canonical identity is refused
    ERR_INVAL.
21. Two readers and one writer: both readers bind and wait; one
    writer matches both; together they receive every byte once.

### 5.1 What each row must ALSO do (review 2-10)

Every row gets an exact operation sequence, a scheduling barrier
(stop/continue, or a held process) and an expected intermediate state.
These additions close the blind spots the round-2 review found:

| row | defect the stated case still missed | addition |
|---|---|---|
| 1 | writer-first binding broken | the reverse order, with state asserted |
| 2 | async builtin runs in the parent | the genuine builtin `&` case is row 19's pin |
| 3 | an 8-bit counter survives "300 more" | exactly 256 BOUND writer arrivals (open with `$23`, or open and write), not bare open/close |
| 4 | requests of 256+ treated as atomic | raw 255- and 256-byte writes at the boundary |
| 5 | bind adds 1 instead of OFT_REFCNT | duplicate and inherit WHILE still type 5; a sharer closing before the bind |
| 6 | the close wakes only slot 1 | repeat on another slot |
| 7 | a cleanup error replaces the first | row 7(c) |
| 8 | WRITE waits lack signal handling | a catcher blocked in an unmatched WRITE |
| 9 | cleanup added only to the kill syscall | ^C (tick) and user-BRK victims, separately |
| 10 | a cwd on the volume masks a missing VR_BUSY widening | move every cwd off the volume before the detach |
| 11 | an empty writer disappears before the reader binds | row 11b |
| 12 | SET_EOF bind exhaustion leaks or half-binds | exhaustion through CREAT / SET_EOF |
| 13 | a join issues GET_FILE_INFO despite "no detection" | assert the join's complete MLI trace, not just "no OPEN" |
| 14 | metadata changes under live entries | SET_FILE_INFO refused `$50` while entries exist |
| 15 | NAMED/MATCHED survives OFT reuse | run the anonymous cases after a FIFO entry and slot are reused |
| 16 | a probe binds transiently and closes | inspect counts and type DURING the probe; the reader-waiting mirror |
| 17 | `cp -p` restores the FIFO signature | row 17's `-p` case |
| 18 | `$27` tests slot existence, not PIPE_RREFS | a slot held only by a writer |
| 20 | the no-identity refusal leaks raw ownership | force a canonicalization failure while OPEN succeeds |
| 21 | only one reader wakes | both readers complete and both see EOF |

Binding cases besides: inheritance through fdactions and dup2 before
binding; two sharers retrying the same first operation (only the first
conversion adds refs); opposite first operations on a shared no-intent
entry (the second gets ERR_INVAL). Arrival and departure cases
distinguish a NEW unmatched entry (a new reader waits when no writer
remains) from an EXISTING matched one (it drains, then EOF; a matched
writer gets ERR_PIPE after the last reader). One arrival latches every
waiting entry on the other side.

Teeth: plant each of these, confirm the kernel image differs, and
show the named row goes red:

- the latch replaced by "the other refcount is above 0" (row 3);
- partial writes kept (row 4);
- refs added as 1 instead of OFT_REFCNT at bind (row 5);
- pipe ends left for reap (row 9);
- PRC_OFT_SETP's pin OR reaching a pipe entry (row 20);
- VR_BUSY not widened (row 10);
- binding at open for no-intent opens (rows 16, 17);
- the io_buffer freed before CLOSE is checked (row 7);
- GET_FILE_INFO on every open (row 13);
- detection testing only EOF's low byte (row 13);
- PALOBJ_TYPED's WREFS bump left in for type 5 (rows 7, 12);
- spawn returning ERR_NOEXEC for a node (row 16);
- cp copying the signature onto a stream destination (row 17);
- the access check skipped on a join (a write-locked node, row 14);
- spawn's GFI-failure fallback left in (row 16, injected GFI failure);
- mv's copy fallback streaming a node (sec 4 mv rows);
- cptree streaming a nested node (sec 4 cp rows);
- ls classifying by type and EOF without aux (sec 4 ls row);
- the death walker reusing a stale PCB pointer after a wake (row 9,
  several victims).

## 6. Documents that change when this lands

- ANACHRONISMS.md W2: the FIFO row moves out of "Forgo", citing
  ruling 2, and gains sec 9's divergences.
- VROOT.md: the fifo clause.
- POSIX-GAPS.md: `mkfifo` leaves the "filesystem semantics ProDOS
  lacks" row (`check-posix` scoreboard); sec 9's divergences go in as
  gap rows with their triggers.
- testeval.s: the -p comment.
- The man pages listed in sec 4.
- SYSCALL.md: the open intent table, OFT_FIFO / FDST_FIFO, ERR_NXIO.

## 7. Measure first, on the base SHA

- M1: kernel headroom of every kernel .SYSTEM image
  (check-kernel-images), the flat image against its ratchet, and the
  KSEG/LSEG segments (KLEDGER-TABLE on main: flat 31,215 B; kseg
  3,049 of 3,072; lseg 2,045 of 2,048). The architect's guess for
  revision 3 is 450-650 B of kernel code plus 16 B of BSS; it is
  INFERRED, not measured. Say which segment each new piece lands in;
  KSEG (23 B free) and LSEG (3 B) cannot take any of it as they stand. If headroom is short, stop and report; do
  not trim something else to fit.
- M2: the cycle cost of today's OPEN of an empty file and of a
  non-empty file. After the change, the same two opens plus a node's
  first open and a join.
- M3: the sh low image's free bytes (16 B at the SH_BUDGET wall on
  main) against Q5's 4 bytes.

## 8. Questions, settled 2026-11-01

The operator said to build and to leave `$42` for later. The rest
are architect's calls with obvious defaults.

- Q1: file type `$F1`, with aux `$F1F0`. It is one equate.
- Q2: rm of a node with entries is refused `$50`, the house rule for
  open files. Unix-style unlink-while-open would need identity
  detached on DESTROY, and it is not in this stream.
- Q3: no non-blocking READ or WRITE (EAGAIN). OPEN_AP_ND's ENXIO is
  the only no-wait form; the rest needs a per-fd flag and is a later
  stream.
- Q4: DEFERRED by the operator ("worry about type $42 later"). No FTD
  file ships in this stream.
- Q5: sh's `>>` fix is a bug fix, not a feature, so it does not wait
  on the SH-CAPACITY ruling. It costs 4 bytes in OPEN_REDIR_AP
  (shpath.s): after the existing `bmi :done`, add
  `cmp #FDST_FILE` / `bcc :done`, so FDST_PIPE_R (1) and
  FDST_PIPE_W (2) skip the seek. FDST_FILE (3), FDST_BLK (4) and
  FDST_FIFO (5) still seek; a `$23` open is always bound, so 5 does
  not reach this test. The low image has 16 B (M3).

## 9. Divergences from POSIX, stated rather than hidden

maux is Unix, not Unix-like: a divergence is acceptable only when it
is unavoidable or ruled, and each one here is a gap row with a
trigger, not a design choice dressed up.

| divergence | why | trigger to close it |
|---|---|---|
| open() of a FIFO never blocks; the first read or write waits | ruling 5 (operator, 2026-11-03): sh opens redirections in the parent, and child-side redirection does not fit in sh today | the SH-CAPACITY split lands; then child-side redirection (spawn fd action + child start-up stub), and open() blocks as POSIX says |
| a write with no reader returns ERR_PIPE, with no SIGPIPE | pre-existing for every maux pipe (procmli3.s) | a SIGPIPE stream; not FIFO-specific |
| PIPE_BUF is 255, not POSIX's 512 minimum | the ring is 256 B in the aux annex (PIPE_RNG_SIZE); atomicity above the ring size is impossible | a larger ring (annex budget) |
| rm of an open FIFO is refused | ProDOS semantics for open files, the house rule (Q2) | unlink-while-open for files and FIFOs together |
| `more FIFO` pages nothing, if pinned (sec 4) | more sizes operands by seeking | the stdin spill path generalised |
| a no-intent reader that has not yet read misses an empty writer that came and went (row 11b) | lazy binding (3.3); OPEN_RO readers are not affected | the child-side refactor of ruling 5, which restores blocking open |
| the shell's own builtin I/O on a node with no peer cannot be interrupted by ^C (sec 4, row 19) | sh has no ^C path for itself while blocked in its own syscall; builtins with `&` run in the shell (pre-existing) | a ^C-to-the-shell mechanism, or builtins honouring `&`; part of the SH-CAPACITY follow-up |
| executing a node prints `sh: command not found` with status 1, not "Permission denied" and 126 (env, nohup, timeout, xargs: 126) | spawn returns `$4E` so sh skips its shebang READ (3.6); mapping `$4E` to 126 costs sh bytes | the next sh stream with room |
| sh's PATH_EXISTS probe opens a node as a reader and closes it | sh probes by OPEN where Unix shells stat | sh probing by GET_FILE_INFO |

Not divergences: an fd opened with no intent binds at its first use
(POSIX leaves O_RDWR on a FIFO undefined), and probes that open with
no intent disturb nothing (on Unix they would use stat).

**Unsupported, stated:** changing an ACTIVE node, its ancestors or
its volume from the host (a2til writes directory entries directly, so
PRC_SETFI never sees it, and joins trust cached access and the old
path). Host edits are supported only while the node has no entries
(review 3-4); row 14's host copy runs offline.

## 10. Review findings, finding by finding

### 10.1 Round 1 (revision 1)

| # | finding | answered in |
|---|---|---|
| 1 | B: PRC_OFT_SETP ORs OFTF_PIN into a pipe index | 3.2, row 20 |
| 2 | B: 1-byte generations wrap | 3.4 (latch), row 3 |
| 3 | B: forced death leaves pipe ends until reap | 3.6, row 9 |
| 4 | B: background FIFO redirection blocks the parent shell | ruling 5, sec 1, rows 2, 19 |
| 5 | B: io_buffer freed after an unchecked CLOSE | 3.1 step 4, row 7 |
| 6 | M: a blocking redirection open is not ^C-able | ruling 5 (no blocking open); row 19 for sh's own I/O |
| 7 | M: allocation rollback; "8 pipes of any mix" impossible | 3.3, 3.6, row 12 |
| 8 | M: VR_BUSY ignores named entries | 3.2, row 10 |
| 9 | M: no-intent readers open the wrong end | 3.3 (lazy bind), row 17 |
| 10 | M: probes block or disturb | 3.3, row 16 |
| 11 | M: `more q` cannot page a FIFO | sec 4, sec 9 |
| 12 | M: detection has no error transaction | 3.1 steps 1-4, row 7 |
| 13 | M: POSIX label overstated (NDELAY, SIGPIPE, PIPE_BUF) | sec 9; NDELAY reads dropped (Q3) |
| 14 | M: gate rows pass on the defects they name | sec 5 rewritten |
| 15 | m: `test -f` true for a node | sec 4, row 16 |
| 16 | m: "cannot deadlock" overstated | 3.6 |

The review could not reach the commons (approval unavailable in its
session) or System III / SVR2 source; its POSIX comparisons cite
vendor open(2)/read(2)/write(2) pages and the SVID.

### 10.2 Round 2 (revision 2): NOT BUILDABLE, answered by revision 3

| # | finding | answered in |
|---|---|---|
| 1 | B: `./q` runs SHEB_FIX, whose 62-byte READ binds and consumes | 3.6 (spawn `$4E`), row 16, sec 9 |
| 2 | B: `cp q NEW` makes NEW a node and blocks | sec 4 (cp in scope), row 17 |
| 3 | B: sh's own builtin waits cannot be ^C'd; row 19 used forms that never reach them | sec 4 pin, row 19 rewritten, sec 9 |
| 4 | M: `&` does not move a builtin into a child | sec 4 pin (pre-existing sh defect), sec 9 |
| 5 | M: PALOBJ_TYPED bumps PIPE_WREFS for type 5; CLOSE was misdescribed; scan widening too broad | 3.3 step 2 and the site table; 3.2 narrowed |
| 6 | M: FIFO opens and joins skip access enforcement; SFI under live entries | 3.3 step 1, 3.2 (SETFI refused), row 14 |
| 7 | M: death shape (b) can defer forever | 3.6: shape (a) chosen |
| 8 | M: row 7 required incompatible states | row 7 (a)/(b)/(c) |
| 9 | M: an empty writer can vanish before a lazy reader binds | 3.3 (OPEN_RO binds at open), row 11b, sec 9 |
| 10 | M: rows still miss their defects; round-1 closure overstated | 5.1, binding cases in 3.4 |
| 11 | m: SET_EOF on RONLY changes after binding | 3.3 table, 3.6 |

Round 2 confirmed, from the source: no userland SC_FDSTAT consumer
mishandles type 5; reap after shape (a) cannot double-close; a
tick cannot interrupt an in-flight pipe syscall; the recorded flat
headroom (31,215 B, ending `$99EF` against the first play-image cell
at `$9FE8`) leaves 1,529 B, 761 above the 768 B ratchet, while KSEG
has 23 B and LSEG 3 B.

### 10.3 Round 3 (revision 3): BUILDABLE WITH THESE FIXES, answered by revision 4

| # | finding | answered in |
|---|---|---|
| 1 | B: spawn's GFI-failure fallback still ends in ERR_NOEXEC and SHEB_FIX's READ | 3.6 (fail closed), row 16, teeth |
| 2 | B: mv's copy fallback streams a node (every cross-directory move) | sec 4 mv row, teeth |
| 3 | M: recursive cp goes through liba cptree as well as cp.s | sec 4 cp row, teeth |
| 4 | M: host (a2til) edits of an active node bypass SETFI | sec 9 "Unsupported, stated" |
| 5 | M: death walker must survive wakes clobbering K_PCB_PTR | 3.6 clobber contract, row 9 |
| 6 | M: readdir has no aux type for ls | sec 4 ls row (RD_AUX, liba) |
| 7 | m: universal "probes disturb nothing" claims; `$83` missing from the bind entry | sec 1, 3.4 |

Round 3 also traced `$4E` through every spawner (3.6) and confirmed
PATH_EXISTS is the only node-reaching OPEN_RO probe; XEC_PEEK is
OPEN_RO too but is reached only through SHEB_FIX, which the
fail-closed refusal protects.

## 11. Two streams, in order (review 3's recommendation, taken)

One engineer at a time, each stream gated and box-swept on its own
before the next starts.

**Stream A -- PIPE-HARDEN: anonymous pipes only, no FIFO code.**
- PIPE_BUF atomicity for writes of 255 B or less (3.6).
- Pipe ends released at a forced death, with the walker's clobber
  contract (3.6, shape (a)). This fixes today's bug for anonymous
  pipes (a killed pipeline stage whose parent has not reaped).
- SET_EOF on a writable pipe end is a no-op success (3.6).
- Gates: rows 4, 6, 9 and 15 in their anonymous-pipe forms, with the
  sec 5.1 additions for those rows, and their teeth.
- Row 15 in stream A is the OUTPUT and idle-state half only. The
  syscall-count half moves to stream B, which builds the
  syscall-entry trace rig: A's paths are count-neutral by
  construction (the walker and SET_EOF make no syscall; a write
  blocks only where 3.6 says it may), while B rewrites open, read
  and write, which is where retry churn could hide. Trigger: stream
  B does not land without it.
- Measure M1 at its start and report the bytes it spent at its end.

**Stream B -- FIFO-1 proper**, on top of A, in this order, so that
nothing can CREATE a node until every consumer handles one:
1. Kernel: detection (3.1), identity and widened scans (3.2), OFT_FIFO
   and the open table (3.3), binding and the latch (3.4), access and
   SETFI, spawn's fail-closed `$4E` (3.6), ERR_NXIO.
2. Consumers: cp and cptree, mv, readdir's RD_AUX and ls, test `-p`
   and `-f`, sh's `>>` seek skip (Q5), and the `more` decision.
3. Last: liba MKFIFO and the `mkfifo` utility, then the documents
   (sec 6).
- Gates: every remaining row, with sec 5.1, the KNOWN_DEFECTS pins
  and all the teeth, and row 15's syscall-count oracle (deferred
  from stream A), pinned against the stream A SHA.

src/liba changes (readdir, cptree, MKFIFO) need the usual stop-and-ask:
the architect raises them with the operator before stream B step 2
starts. Stream A touches no liba.

## Library notes

- learning:01M5X34E0E52CZDJRGDER7G1SX -- GNO/ME never implemented
  FIFOs; there is no type to reuse, and this is why maux chose its own.
- learning:01M18SQJ4CN8RQXDPPTPK0YTJ9 -- GNO has no mknod either: copy
  the mechanism, never the spelling.
- learning:01M18Z7280MJX814T726SRQGPM -- the file-type registry; the
  `$F1-$F8` user range and its de facto squats.
- learning:01M17WK8F92E2ZTRJ7RRP5DFBC -- the cost of the `$F8` squat;
  why the aux type is the signature.
- learning:01M0PE132J5YQTXRWH79H6W232 -- an empty seedling still costs
  one allocated block; the node's footprint.
- learning:01M0PSV2PVPWKHZZF5A52EWX31 -- ProDOS OPEN has no type gate,
  so the kernel must look (3.1).
- learning:01M0BQQ6XN04NQAWE0WAQX1RG5 -- GET_FILE_INFO costs a
  directory read; why it is gated on EOF 0.
- learning:01M1WQP0J05MFRR0B03X6MB0ZR -- io_buffer lending and the
  16-entry OFT; a first-end open borrows a buffer briefly.
- learning:01M4DNNSZDP092F74MWANTQQDY -- the FCB identity fields, the
  rejected (unit, key block) key (3.2).
- learning:01M5E6QWWAJGWQM5B0920ZDV3C -- blocked syscalls rerun from
  the JSR; the rendezvous must be idempotent (3.4).
- learning:01M5DVRGRWJFFR48P8EAZ0GJ3R -- wake cost and the wait
  shadow; why waiter bits from the shadow race.
- learning:01M28001EKW3KDXM109P97AJHH -- restore the bank after a wake
  from tick context.
- learning:01M3PMNZ8R65Y07S1SN16B0R34 -- pipe writes are short today;
  the PIPE_BUF fix (3.6).
- learning:01M0PYBMS4TSKS0RW5N2NAENV2 -- EOF is trans_count 0 with
  carry clear; gate row 5.
- learning:01M5HJXBT6988KG9VCNE4TNCBR -- OAPPEND-1: intent in
  param_count, and the `>>` path a FIFO goes through.
- learning:01M5QZ58QBZ9YJE8SKCSYHE1SC -- grep a limit constant
  tree-wide before costing it (PIPE_COUNT).
- learning:01M10ADWC1TJQVCVKTWQ6Q7ZD2 -- liba full-buffers fd >= 3, and
  a bare close drops the tail; FIFO writers in gates must flush.

Coverage gap, stated as a search result: FIFO open semantics
(System III / POSIX rendezvous, O_NDELAY, ENXIO) were not found by
the queries "named pipe FIFO ProDOS file type", "System III named
pipe open blocks until writer rendezvous O_NDELAY ENXIO" or "maux
pipe close last writer EOF reader SIGPIPE EPIPE broken pipe" on
2026-10-28. Section 1's semantics are POSIX open(2) and mkfifo(3).
Before build, check them against the System III or SVR2 source
(sec 8 review) and deposit what that settles.

## 12. Build departures, dated 2026-11-05 (stream B steps 1-2)

Recorded by the engineer, accepted or pending the architect's ruling; each
is also in docs/FIFO-1-NOTES.md with its evidence.

- **RONLY (OFT_FFLG `$04`) is redundant and was not built.** sec 3.3's
  table binds a `$83` open as a read end AT OPEN, so the entry is
  OFT_PIPE_R from the moment it exists: WRITE and SET_EOF on it are
  ERR_INVAL by TYPE, before and after any read. There is no unbound
  RONLY entry for a flag to describe (the external review of step 1, NIT 6,
  agrees). sec 3.5's flag list is NAMED `$01`, MATCHED `$02`, RD_OK
  `$08`, WR_OK `$10`.
- **A zero-length READ or WRITE on a named end returns 0 at once**, before
  the wait for a peer (review finding 4). A zero-length write to a pipe
  with no reader therefore returns 0, not ERR_PIPE, for anonymous pipes
  too (POSIX leaves it unspecified; the check-pipeharden rows do not
  exercise it).
- **spawn's `$4E` needs EOF 0 as well as the signature** (review finding
  3): the signature only sends spawn to the OPEN, whose GET_EOF decides.
  A `$F1/$F1F0` file WITH data is a plain non-executable file
  (ERR_NOEXEC), like any other.
- **A `$F1/$F1F0` file WITH data copies as an ordinary TXT file** in cp,
  mv and cptree. Keeping the signature on the EMPTY copy would CREATE a
  node, and the copy loop's first WRITE would then bind a writer and wait
  (found by the gate: `cp c3 x` hung). The copy loses its type; the data
  survives.
- **`test -p` is true for a `$F1/$F1F0` file with data** (type + aux only:
  GET_FILE_INFO has no EOF), and `ls -l`/`-F` on an OPERAND is the same;
  a directory listing sees EOF and shows only a real node as `FIF`/`|`.
- **`more FIFO` pages nothing** (sec 4's "known gap"): a spill-path route
  was tried (+45 B in more) and the stream arrived but nothing was
  displayed; reverted and pinned (check-fifo-u U6). Trigger unchanged.
- **ERR_NXIO has no message string yet**: liba has no errno-to-text table
  and nothing issues `$27` until a client exists; the text goes in with
  the first caller (step 3).
- **sh capacity is now ZERO**: `test -p/-f` took the $D000 segment to its
  hard wall (4,095 of 4,095 B) and `>>`'s four bytes left the low image
  1 B (25,719 of 25,720). The next sh feature needs the SH-CAPACITY
  split first.
