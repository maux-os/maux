#!/bin/sh
# check_box_gate.sh -- teeth for scripts/box_gate.sh's SWEEP-FAST F2/F3
# machinery (docs/SWEEP-FAST.md sec 4: T2, T3a, T3b). ON-DEMAND, run from
# the Mac against the BOX (`make check-box-gate`): it needs ssh to the box
# and a few minutes, so it is in no sweep and not in preflight. Re-run it
# whenever scripts/box_gate.sh, box_run.sh, box_kill.sh or box_manifest.py
# changes.
#
#   T3b  a real remote job with a child and a grandchild in one setsid
#        group is killed through the pgid path (box_kill.sh); afterwards
#        `pgrep -g` finds NOTHING. The same verification run after a
#        local-ssh-only kill FINDS the survivors -- the broken method is red.
#   T3a  a concurrent writer touches the tracked docs/KLEDGER-TABLE.md
#        during preflight; box_gate.sh must detect H1 != H0, kill the remote
#        job (verified gone) and exit 1. A control run with no writer holds
#        the identity and exits with the remote command's own status.
#   T2   the F2 prelude: for a parallel target the remote command carries no
#        `make image play-image`; for a serial or single-gate target it does.
#
# It drives box_gate.sh from a COPY of this tree (so the "writer" edits a
# copy, never the real docs/KLEDGER-TABLE.md) and uses two scratch box
# trees, which it removes by explicit name at the end.
set -u
[ -n "${CBG_TRACE:-}" ] && set -x
HERE="$(cd "$(dirname "$0")/.." && pwd)"
# the box, exactly as box_gate.sh names it (the default is read from there)
HOST="${BOX_HOST:-$(sed -n 's/^HOST="${BOX_HOST:-\(.*\)}"$/\1/p' "$HERE/scripts/box_gate.sh")}"
KT=maux--sf-kill
IT=maux--sf-t3a
bad=0
ok()   { printf 'ok    %s\n' "$1"; }
fail() { printf 'FAIL  %s\n' "$1"; bad=$((bad + 1)); }
sshb() { ssh -o BatchMode=yes -o ConnectTimeout=8 "$HOST" "$@"; }
SCRATCH=$(mktemp -d "${TMPDIR:-/tmp}/check-box-gate.XXXXXX")
cleanup() {
  rm -rf "$SCRATCH"
  sshb "rm -rf ~/src/$KT ~/src/$IT" 2>/dev/null || true
}
trap cleanup EXIT
# CBG_ONLY="t3b" (or "t3a", "hs", "order", "t2") runs one part: each tooth sabotages one thing
want() { case " ${CBG_ONLY:-t3b t3a hs order t2} " in *" $1 "*) return 0 ;; esac; return 1; }

# ---------------------------------------------------------------- T3b
JOB='sleep 90 & (sleep 91 & sleep 92 & wait) & wait'
if want t3b; then
sshb "mkdir -p ~/src/$KT/scripts ~/src/$IT" || { echo "no ssh to $HOST"; exit 2; }
scp -q "$HERE/scripts/box_run.sh" "$HOST:src/$KT/scripts/box_run.sh"

start_job() {   # launch the group, wait for it to have children; sets PG and LOCALSSH
  sshb "mkdir -p ~/src/$KT/build; rm -f ~/src/$KT/build/.box-gate.t3b.*"
  ssh -o BatchMode=yes "$HOST" \
      "cd ~/src/$KT && setsid -w sh scripts/box_run.sh build/.box-gate.t3b.pgid '' '$JOB'" \
      >/dev/null 2>&1 &
  LOCALSSH=$!
  i=0; PG=''
  while [ "$i" -lt 30 ]; do
    PG=$(sshb "cat ~/src/$KT/build/.box-gate.t3b.pgid 2>/dev/null")
    n=$(sshb "pgrep -g ${PG:-0} 2>/dev/null | wc -l" 2>/dev/null)
    [ -n "$PG" ] && [ "${n:-0}" -ge 5 ] && break
    i=$((i+1)); sleep 1
  done
}
members() { sshb "pgrep -g $1 2>/dev/null | wc -l" | tr -d ' '; }

start_job
N=$(members "$PG")
if [ -n "$PG" ] && [ "$N" -ge 5 ]; then ok "T3b: remote group $PG up with $N members (shell, child, grandchildren)"
else fail "T3b: the remote group did not come up (pgid '$PG', members '$N')"; fi
out=$(sh "$HERE/scripts/box_kill.sh" "$HOST" "src/$KT" build/.box-gate.t3b.pgid 2>&1); krc=$?
echo "      $out"
N=$(members "$PG")
if [ "$krc" -eq 0 ] && [ "$N" = 0 ]; then ok "T3b: box_kill.sh killed the group; pgrep -g finds nothing"
else fail "T3b: after box_kill.sh rc=$krc, $N member(s) of group $PG survive"; fi
wait "$LOCALSSH" 2>/dev/null

# the broken method: kill only the LOCAL ssh. The verification must find
# survivors (this is the "so red" half of T3b).
start_job
kill "$LOCALSSH" 2>/dev/null; wait "$LOCALSSH" 2>/dev/null
sleep 3
N=$(members "$PG")
if [ "${N:-0}" -gt 0 ]; then ok "T3b: with a local-ssh-only kill $N member(s) of group $PG SURVIVE -- the verification would be red"
else fail "T3b: a local-ssh-only kill left no survivor, so the pgid path is not proven necessary"; fi
sh "$HERE/scripts/box_kill.sh" "$HOST" "src/$KT" build/.box-gate.t3b.pgid >/dev/null 2>&1

fi

# ---------------------------------------------------------------- T3a
if want t3a || want hs || want order || want t2; then
CP="$SCRATCH/tree"
mkdir -p "$CP"
rsync -a --exclude build/ --exclude .git/ --exclude .claude/ \
  --exclude __pycache__/ --exclude vendor/ "$HERE/" "$CP/"
# a tracked file the "writer" will touch; make sure it exists in the copy
[ -f "$CP/docs/KLEDGER-TABLE.md" ] || { echo "no docs/KLEDGER-TABLE.md"; exit 2; }
fi

if want t3a; then
box_gate() {  # box_gate PREFLIGHT_CMD REMOTE_CMD
  ( cd "$CP" && BOX_TREE="src/$IT" BOX_GATE_PREFLIGHT_CMD="$1" \
      BOX_GATE_REMOTE_CMD="$2" sh scripts/box_gate.sh check-all-box-par ) 2>&1
}
out=$(box_gate "sleep 5; echo tampered >> docs/KLEDGER-TABLE.md" "$JOB"); rc=$?
echo "$out" | sed 's/^/      /'
if [ "$rc" -eq 1 ] && echo "$out" | grep -q 'changed docs/KLEDGER-TABLE.md' \
   && echo "$out" | grep -q 'group [0-9]* gone (verified'; then
  ok "T3a: H1 != H0 detected (docs/KLEDGER-TABLE.md), remote group killed and verified gone, exit 1"
else fail "T3a: rc=$rc; expected exit 1 naming docs/KLEDGER-TABLE.md and a verified group kill"; fi
n=$(sshb "pgrep -f 'sleep 9[0-2]' | wc -l" | tr -d ' ')
[ "$n" = 0 ] && ok "T3a: no sleeper from the killed sweep survives on the box" \
              || fail "T3a: $n sleeper(s) survive on the box"

# control: preflight touches nothing, the remote command exits 3
out=$(box_gate "true" "sleep 2; exit 3"); rc=$?
echo "$out" | sed 's/^/      /'
if [ "$rc" -eq 3 ] && echo "$out" | grep -q 'tree identity held'; then
  ok "T3a control: identity held (H1 == H0) and the exit status is the remote command's (3)"
else fail "T3a control: rc=$rc"; fi
fi

# ---------------------------------------------------------------- handshake
# Review 1, B1. The group file is per invocation, a late start is cancelled,
# and an unverifiable kill is its own exit status.
if want hs; then
hsrun() {  # hsrun PREFLIGHT_CMD [ENV=VAL ...] ; runs box_gate on the copy
  pf="$1"; shift
  ( cd "$CP" && env "$@" BOX_TREE="src/$IT" BOX_GATE_PREFLIGHT_CMD="$pf" \
      BOX_GATE_REMOTE_CMD="$JOB" sh scripts/box_gate.sh check-all-box-par ) 2>&1
}
sleepers() { sshb "pgrep -f 'sleep 9[0-2]' | wc -l" | tr -d ' '; }
sshb "mkdir -p ~/src/$IT/build"
# (1) STALE files from earlier runs, naming a bystander group that must
#     survive: the legacy name and an old per-run name. The red preflight
#     comes after the new group is up.
BY=$(sshb "cd ~/src/$IT && (setsid sleep 123 </dev/null >/dev/null 2>&1 & echo \$!)")
sshb "cd ~/src/$IT/build && echo $BY > .box-gate.pgid && echo $BY > .box-gate.OLD-1.pgid"
out=$(hsrun "sleep 8; false"); rc=$?
echo "$out" | sed 's/^/      /' | tail -6
by_alive=$(sshb "pgrep -g $BY | wc -l" | tr -d ' ')
if [ "$rc" -eq 1 ] && [ "$(sleepers)" = 0 ] && [ "${by_alive:-0}" -ge 1 ]; then
  ok "handshake 1: stale pgid files ignored -- the new group is dead, the bystander group $BY is alive, exit 1"
else fail "handshake 1: rc=$rc sleepers=$(sleepers) bystander-members=$by_alive"; fi
# (2) DELAYED START: the preflight is red before the remote half has begun,
#     and the stale legacy file is STILL there naming the bystander (the old
#     scheme read it and killed the wrong group, then the real one started).
sshb "cd ~/src/$IT/build && rm -f .box-gate.*.* && echo $BY > .box-gate.pgid"
out=$(hsrun "false" BOX_GATE_START_DELAY=15); rc=$?
echo "$out" | sed 's/^/      /' | tail -4
sleep 25
by_alive=$(sshb "pgrep -g $BY | wc -l" | tr -d ' ')
if [ "$rc" -eq 1 ] && [ "$(sleepers)" = 0 ] && [ "${by_alive:-0}" -ge 1 ]; then
  ok "handshake 2: a delayed start is cancelled -- no sweep ever ran, the bystander lives, exit 1"
else fail "handshake 2: rc=$rc sleepers=$(sleepers) bystander-members=$by_alive"; fi
# (3) UNVERIFIED: the start is later than the kill will wait.
out=$(hsrun "false" BOX_GATE_START_DELAY=30 BOX_KILL_WAIT=3); rc=$?
echo "$out" | sed 's/^/      /' | tail -4
if [ "$rc" -eq 5 ] && echo "$out" | grep -q UNVERIFIED; then
  ok "handshake 3: no group id while the start is pending -> UNVERIFIED, exit 5"
else fail "handshake 3: rc=$rc (want 5 and UNVERIFIED)"; fi
sleep 45
[ "$(sleepers)" = 0 ] && ok "handshake 3: the late start was cancelled -- nothing ran" \
                      || fail "handshake 3: a sweep started after the controller gave up"
sshb "kill -TERM -- -$BY 2>/dev/null; rm -f ~/src/$IT/build/.box-gate.*" >/dev/null 2>&1
# (4) A LEADER THAT RETURNS while a background descendant stays in its group
#     (`sleep 95 &`, and the command does NOT wait for it): the done file is
#     written at once, and the kill must still find the group and kill the
#     descendant. Review 2.
out=$(env BOX_TREE="src/$IT" BOX_GATE_PREFLIGHT_CMD="sleep 10; false" \
        BOX_GATE_REMOTE_CMD="sleep 95 & echo leader-exits" \
        sh -c 'cd "$1" && sh scripts/box_gate.sh check-all-box-par' sh "$CP" 2>&1); rc=$?
echo "$out" | sed 's/^/      /' | tail -4
n95=$(sshb "pgrep -f 'sleep 9[5]' | wc -l" | tr -d ' ')
if [ "$rc" -eq 1 ] && [ "$n95" = 0 ] && echo "$out" | grep -q 'group [0-9]* gone (verified'; then
  ok "handshake 4: a leader that exited leaving a background child -> the child is killed and verified, exit 1"
else fail "handshake 4: rc=$rc survivors=$n95"; fi
fi

# ---------------------------------------------------------------- order
# Review 1, S2. The overlap is for the PARALLEL full sweep only: the serial
# loop keeps preflight BEFORE the rsync.
if want order; then
ol="$SCRATCH/order.log"
rm -f "$ol"
( cd "$CP" && BOX_GATE_ORDER_LOG="$ol" BOX_GATE_PRINT_REMOTE=1 BOX_TREE="src/$IT" \
    BOX_GATE_PREFLIGHT_CMD=true sh scripts/box_gate.sh check-all-box ) >/dev/null 2>&1
if [ "$(tr '\n' ' ' <"$ol" 2>/dev/null)" = "preflight rsync " ]; then
  ok "order: serial check-all-box: preflight BEFORE the rsync (unchanged)"
else fail "order: serial check-all-box ran: $(tr '\n' ' ' <"$ol" 2>/dev/null)"; fi
rm -f "$ol"
( cd "$CP" && BOX_GATE_ORDER_LOG="$ol" BOX_TREE="src/$IT" BOX_GATE_PREFLIGHT_CMD=true \
    BOX_GATE_REMOTE_CMD=true sh scripts/box_gate.sh check-all-box-par ) >/dev/null 2>&1
if [ "$(tr '\n' ' ' <"$ol" 2>/dev/null)" = "rsync preflight " ]; then
  ok "order: parallel check-all-box-par: rsync, THEN preflight beside the sweep"
else fail "order: parallel sweep ran: $(tr '\n' ' ' <"$ol" 2>/dev/null)"; fi
fi

# ---------------------------------------------------------------- T2
# The remote command box_gate.sh would run. BOX_GATE_PRINT_REMOTE stops it
# right after the string is built.
if want t2; then
pr() { ( cd "$CP" && BOX_GATE_PRINT_REMOTE=1 BOX_TREE="src/$IT" BOX_GATE_PREFLIGHT_CMD=true \
         BOX_DETACH=1 sh scripts/box_gate.sh "$@" ) 2>&1; }
p1=$(pr check-all-box-par J=4); p2=$(pr check-all-box); p3=$(pr check-vi)
echo "$p1" | grep -q 'make image play-image' && fail "T2: the PARALLEL target still builds play-image first" \
                                              || ok "T2: parallel target: no pre-sweep make image play-image"
echo "$p2" | grep -q 'make image play-image' && ok "T2: serial check-all-box keeps it" \
                                              || fail "T2: serial check-all-box lost make image play-image"
echo "$p3" | grep -q 'make image play-image' && ok "T2: a single gate keeps it" \
                                              || fail "T2: a single gate lost make image play-image"
fi

[ "$bad" -eq 0 ] && { echo "check_box_gate: PASS"; exit 0; }
echo "check_box_gate: $bad row(s) FAILED"; exit 1
