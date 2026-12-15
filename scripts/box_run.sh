#!/bin/sh
# box_run.sh -- the REMOTE half of scripts/box_gate.sh (SWEEP-FAST F3).
# Runs ON the box, from the tree root, under `setsid -w` so that this
# shell's pid IS the process-group id of everything the sweep spawns:
#   ssh HOST "cd ~/TREE && setsid -w sh scripts/box_run.sh PGIDFILE PRE CMD"
# The controller on the Mac kills that group by id (scripts/box_kill.sh)
# when the overlapped `make preflight` goes red or the tree it verified is
# not the tree the box swept. Killing the local ssh alone proves nothing:
# with no pty, sshd just closes the channel and the job runs on.
#
#   PGIDFILE  where to record the group id (kept after the run). It is
#             unique per invocation (box_gate.sh names it for the run), and
#             its siblings NAME.cancel (dropped by box_kill.sh) and NAME.done
#             (this script's exit status) are the rest of the handshake.
#   PRE       a command to run first (may be empty), output discarded
#   CMD       the sweep command ("make check-all-box-par J=4")
#
# The environment is the one box_gate.sh's REMOTE string always set: the
# three knobs (MAUX_SUPERVISOR, VERILOGAPPLE, PLASMA) and $HOME/bin first
# on PATH, with a stale freeze cleared.
set -u
pgidfile="$1"; pre="$2"; cmd="$3"
base="${pgidfile%.pgid}"
cancel="$base.cancel"; donef="$base.done"
mkdir -p "$(dirname "$pgidfile")"
# housekeeping: handshake files of long-dead runs
find "$(dirname "$pgidfile")" -maxdepth 1 -name '.box-gate.*' -mtime +2 -exec rm -f {} + 2>/dev/null
# The controller may have given up on this start before it happened
# (box_kill.sh drops a cancel marker first): then do not run at all.
if [ -e "$cancel" ]; then
  echo "[box-run] cancelled before start"; echo 125 >"$donef"; exit 125
fi
echo $$ >"$pgidfile"
if [ -e "$cancel" ]; then      # cancelled between the check and the write
  echo "[box-run] cancelled at start"; echo 125 >"$donef"; rm -f "$pgidfile"; exit 125
fi
unset MAUX_SWEEP_FROZEN MAUX_FROZEN_IMAGES
PATH="$HOME/bin:$PATH"; export PATH
VA_BOX="${VA_BOX:-/opt/verilogapple}"
MAUX_SUPERVISOR="$VA_BOX/src/sim/mcp/obj_dir/mcp_supervisor"; export MAUX_SUPERVISOR
VERILOGAPPLE="$VA_BOX/src"; export VERILOGAPPLE
PLASMA="$HOME/src/PLASMA"; export PLASMA
rc=0
if [ -n "$pre" ]; then
  sh -c "$pre" >/dev/null || rc=$?
fi
if [ "$rc" -eq 0 ]; then
  sh -c "$cmd" || rc=$?
fi
# The group file STAYS: a leader that returns while a background descendant
# remains in its process group is exactly the case box_kill.sh must still
# be able to find and kill, `.done` or not. (Housekeeping removes it later.)
echo "$rc" >"$donef"
exit "$rc"
