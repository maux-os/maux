#!/bin/sh
# box_gate.sh -- run maux's gate suite ON the Linux emulator box instead of
# this laptop (verilogapple#18 / spec-11). Provision once with
# scripts/box_provision.sh. Usage:
#   sh scripts/box_gate.sh                 # rsync, then make check-all-box
#   sh scripts/box_gate.sh check-vi        # rsync, then any make target(s)
#   sh scripts/box_gate.sh --prune [DAYS] [--force]   # stale branch trees
#
# check-all-box = check-all-cross minus the three gates whose ORACLE is this
# Mac: check-boot's rtl leg (the box is built without Verilator by design),
# and the two differential e2e gates (check-e2e, check-e2e-fs) whose host
# reference is BSD coreutils -- maux mirrors V7/BSD forms, and GNU cmp's
# wording/-l format and GNU ls's exit 2 for a missing operand are a
# DIFFERENT oracle, not a better one (first box run, 2026-09-05: those
# were the only reds left). Run those three on the Mac (~1 min).
#
# The box builds and gates a fresh copy: build/ is NOT synced (it is generated,
# and the reference artifacts check-all relies on -- see docs/TOOLCHAIN.md,
# never `make clean` -- are created there by `make image play-image` first).
#
# THE DEFAULT SWEEP IS PARALLEL (2026-09-15): check-all-box-par runs
# scripts/sweep_par.sh -- J (Makefile, 6) gates in flight plus serial lanes for
# the gates that share an image or depend on other gates -- ~485 s of
# gates at J=6 (2026-11-07) for 200 gates on the box against 3,871 s serial, validated
# 200/200 at the same commit as the serial loop. SWEEP-FAST (same day): the
# whole run is ~608 s, not 845 -- a -j8 pre-build, preflight overlapped
# with the sweep, no duplicate play-image, no nas-selfmake serial group
# (docs/SWEEP-FAST.md, docs/SWEEP-FAST-NOTES.md). `sh scripts/box_gate.sh
# check-all-box` still runs the serial loop.
#
# THREE knobs, all required (PLASMA since 2026-09-14: the six PLASMA
# gates compile .pla with the fork's xplasm + acme, provisioned by
# box_provision.sh steps 6-7 -- the Makefile's default is the Mac path): MAUX_SUPERVISOR is what the gate SCRIPTS spawn
# (scripts/mcp_drive.py); VERILOGAPPLE is what the MAKEFILE derives its
# $(MCP_SUPERVISOR) prerequisite from -- left unset, make tries to BUILD
# ~/src/verilogapple on the box and every emulator gate dies
# before launching (first box run, 2026-09-05: 60 reds in 154 s).
#
# HOST PACKAGES THE BOX NEEDS beyond a stock Debian: check-e2e-host
# (which DOES run here -- it only generates the host references; the
# comparison is the Mac's) refuses to run without every oracle binary
# in /bin or /usr/bin, and Debian ships uuencode/uudecode in
# `sharutils`, not coreutils, and cal in `ncal`, not util-linux.
# Installed 2026-09-14/15 (`sudo apt-get install sharutils ncal`)
# after the uuencode and cal landings' first sweeps each died at that
# gate with 0 PASS -- check-all-box stops at the first red. The box's
# OWN output format never matters for these (the comparison is the
# Mac's); only the binary's presence does.
#
# NODE, installed 2026-10-31 so check-apple2ts can join the box sweep
# instead of sitting in no sweep at all. NOT from apt: Debian 12 ships
# nodejs 18.20.4 and Apple2TS at the pinned commit declares
# `node >=24.22.1 <25 || >=26.12.1 <27` with `npm >=11`, so the distro
# package cannot satisfy it. v26.13.0 (LTS, npm 11.20.0) is unpacked at
# /opt/node-v26.13.0-linux-x64 with /opt/node symlinked to it and
# node/npm/npx linked into /usr/local/bin -- which IS on the PATH of a
# non-interactive ssh (verified: box_gate never gets a login shell, so
# an nvm-style install sourced from a profile would have been invisible
# here). Tarball sha256 checked against nodejs.org's SHASUMS256.txt.
set -eu

HOST="${BOX_HOST:-verilogapple.cornflower.au}"
VA_BOX="${VA_BOX:-/opt/verilogapple}"
HERE="$(cd "$(dirname "$0")/.." && pwd)"

# One box tree PER BRANCH: src/maux for main, src/maux--<branch> otherwise,
# with slashes in the branch turned into dashes (fix/gate-infra syncs to
# src/maux--fix-gate-infra). Two sessions syncing different branches into
# ONE src/maux with --delete clobbered each other (2026-09-14: a run found
# the other branch's tree, minus this branch's files, minutes after its own
# sync); the first fix keyed the name on the local DIRECTORY, which reads
# fine for a hand-made worktree and not at all for an agent's
# (src/agent-aa1550e05091c6b4d tells a reader nothing), and left two agents
# working the SAME checkout colliding as before. The branch is what a reader
# of `ls ~/src` on the box wants to see, and git already guarantees one
# checkout per branch. BOX_TREE still overrides -- pass it for a scratch
# tree, or to share one deliberately.
#
# Each tree is a FULL build (~450-500 MB on the box, and its first run there
# pays the whole `make image play-image` from scratch), so branches you are
# done with should go: `sh scripts/box_gate.sh --prune [DAYS]` LISTS every
# maux tree with no file touched in DAYS (default 14) and their sizes;
# adding --force removes exactly those, one `rm -rf` per name (the house
# rule for any cleanup loop: print the list and a count first, delete by
# explicit name). It never offers src/maux or this checkout's own tree.
proj_branch_tree() {
  _c=$(cd "$HERE" && git rev-parse --git-common-dir 2>/dev/null) || _c=''
  case "$_c" in
    '') printf 'src/%s\n' "$(basename "$HERE")"; return ;;   # not a git tree at all
    /*) ;;
    *)  _c="$HERE/$_c" ;;                                    # ".git", a plain checkout
  esac
  _proj=$(basename "$(dirname "$_c")")                       # the MAIN checkout's name
  _br=$(cd "$HERE" && git symbolic-ref --quiet --short HEAD 2>/dev/null) \
    || _br="detached-$(cd "$HERE" && git rev-parse --short HEAD 2>/dev/null || echo unknown)"
  _br=$(printf '%s' "$_br" | tr '/ ' '--' | tr -cd 'A-Za-z0-9._-')
  case "$_br" in
    main|master) printf 'src/%s\n' "$_proj" ;;
    *)           printf 'src/%s--%s\n' "$_proj" "$_br" ;;
  esac
}

if [ "${1:-}" = "--prune" ]; then
  DAYS="${2:-14}"
  KEEP="${BOX_TREE:-$(proj_branch_tree)}"
  printf '[box-gate] stale trees on %s: nothing touched in %s days, keeping src/maux and %s\n' \
    "$HOST" "$DAYS" "$KEEP"
  stale=$(ssh -o BatchMode=yes -o ConnectTimeout=8 "$HOST" \
    "cd ~/src 2>/dev/null || exit 0; for d in */; do d=\${d%/};
       [ -f \"\$d/scripts/box_gate.sh\" ] || continue;
       [ \"src/\$d\" = src/maux ] && continue;
       [ \"src/\$d\" = '$KEEP' ] && continue;
       [ -n \"\$(find \"\$d\" -newermt '-$DAYS days' -print -quit 2>/dev/null)\" ] && continue;
       printf '%s\t%s\n' \"\$d\" \"\$(du -sh \"\$d\" 2>/dev/null | cut -f1)\";
     done")
  [ -n "$stale" ] || { echo '[box-gate] none'; exit 0; }
  printf '%s\n' "$stale"
  printf '[box-gate] %s tree(s) listed\n' "$(printf '%s\n' "$stale" | wc -l | tr -d ' ')"
  case " $* " in
    *" --force "*) ;;
    *) echo '[box-gate] listing only -- add --force to remove these'; exit 0 ;;
  esac
  # Delete BY EXPLICIT NAME, one rm per name -- never a find -delete loop.
  for name in $(printf '%s\n' "$stale" | cut -f1); do
    printf '[box-gate] rm -rf ~/src/%s\n' "$name"
    ssh -o BatchMode=yes -o ConnectTimeout=8 "$HOST" "rm -rf ~/src/$name"
  done
  exit 0
fi

TARGETS="${*:-check-all-box-par}"   # parallel sweep (scripts/sweep_par.sh), J from the Makefile; pass check-all-box for the serial loop
TREE="${BOX_TREE:-$(proj_branch_tree)}"                   # relative to $HOME on the box

# A FULL sweep: the static front-door gates run (RULINGS-1 F13), and the
# order of work around the rsync depends on this.
FULL=''
case " $TARGETS " in
  *" check-all-box-par "*|*" check-all-box "*) FULL=1 ;;
esac

# PREFLIGHT (RULINGS-1 F13): the static front-door gates (make preflight,
# ~55 s: kledger table, encoding, modules, dialect, ascii, kbss, kernel
# images). Over a week 19 of 39 box sweeps went red and 215 box-minutes
# were spent, mostly on exactly these. Single-gate runs (box_gate.sh
# check-vi) skip it.
#
# SWEEP-FAST F3: the preflight RUNS CONCURRENTLY with the box sweep, AFTER
# the rsync -- not before it, and not beside it. Preflight WRITES tracked
# files (kledger.py --write truncates and rewrites docs/KLEDGER-TABLE.md)
# and merlin32 makes transient sidecars in source directories, so an rsync
# running beside it can ship a torn or never-verified tree. The order is:
#   H0 = hash of the set rsync ships;  rsync;  start the remote sweep AND
#   `make preflight`;  when preflight ends, H1 = hash again.  If preflight
#   is red, or H1 != H0 (preflight changed a synced file: the box is
#   sweeping a tree nobody verified), the remote sweep's whole process
#   GROUP is killed -- by group id, verified gone with pgrep -g
#   (scripts/box_kill.sh) -- and the run exits 1. The handshake is per
#   INVOCATION: a unique id names the group file, so a file left by an
#   abnormal earlier run is never mistaken for this run's group; a start
#   that has not happened yet is CANCELLED (a marker the remote half checks);
#   and a kill that cannot be verified -- no group id while the ssh is alive,
#   or members that survive -- is a distinct exit 5 ("UNVERIFIED"), never a
#   warning under exit 1.
# What RULINGS-1 F13 protected is kept: the box sweeps a verified tree (the
# H0/H1 identity check) and a doomed sweep costs the box at most the
# preflight's duration. The serial loop (check-all-box) and BOX_DETACH
# keep the old serial order, unchanged.
# Hooks for scripts/check_box_gate.sh (on-demand teeth, on the box):
#   BOX_GATE_PREFLIGHT_CMD  replaces `make preflight` (run in this tree)
#   BOX_GATE_REMOTE_CMD     replaces `make $TARGETS` on the box
PF_CMD="${BOX_GATE_PREFLIGHT_CMD:-env -u MAUX_SWEEP_FROZEN -u MAUX_FROZEN_IMAGES make preflight}"
REMOTE_CMD="${BOX_GATE_REMOTE_CMD:-make $TARGETS}"
# The overlap is for the PARALLEL full sweep only. The serial loop
# (check-all-box) keeps its old order, preflight BEFORE the rsync, exactly
# as before SWEEP-FAST; so does BOX_DETACH.
OVERLAP=''
case " $TARGETS " in
  *" check-all-box-par "*) [ -z "${BOX_DETACH:-}" ] && OVERLAP=1 ;;
esac
# Test hook (scripts/check_box_gate.sh): record the order of the steps.
order() { [ -z "${BOX_GATE_ORDER_LOG:-}" ] || echo "$1" >>"$BOX_GATE_ORDER_LOG"; }

run_preflight() {   # prints its output on failure; returns its status
  order preflight
  printf '[box-gate] make preflight (local)\n'
  pf_start=$(date +%s)
  if ! pf=$(cd "$HERE" && sh -c "$PF_CMD" 2>&1); then
    printf '%s\n' "$pf"
    return 1
  fi
  printf '[box-gate] preflight green in %ss\n' "$(( $(date +%s) - pf_start ))"
  return 0
}

if [ -n "$FULL" ] && [ -z "$OVERLAP" ]; then
  # BOX_DETACH: today's serial order. A red preflight aborts and syncs nothing.
  if ! run_preflight; then
    printf '[box-gate] ABORT: make preflight is red; nothing was synced\n'
    exit 1
  fi
fi

H0=''
if [ -n "$OVERLAP" ]; then
  H0=$(mktemp "${TMPDIR:-/tmp}/box-gate-H0.XXXXXX")
  trap 'rm -f "$H0"' EXIT
  python3 "$HERE/scripts/box_manifest.py" record "$H0" "$HERE" \
    | sed 's/^/[box-gate] H0: /'
fi

order rsync
printf '[box-gate] rsync %s -> %s:%s\n' "$HERE" "$HOST" "$TREE"
# -i: itemise what was transferred, and TOUCH exactly those files on the
# box afterwards. rsync -a preserves the SOURCE mtime, and build/ is not
# synced: a file edited at 00:13 arrives on the box with mtime 00:13,
# while an artifact the previous sweep built from the OLD source at
# 00:19 sits there newer -- make calls it up to date and the gate
# compares against a stale reference (2026-10-08: check-nas-librel red
# on six kernels, "nas 8 B longer than ref", Mac green on the same
# commit; build/MAUXDUTEST.SYSTEM was the previous sweep's). Touching
# the changed files makes them newer than every artifact, which is the
# invariant make needs and the one a normal edit-then-build gives.
# (_FileInformation.txt, merlin32's transient sidecar, is not shipped.)
changed=$(rsync -azi --delete \
  --exclude 'build/' --exclude '.git/' --exclude '.claude/' --exclude '.DS_Store' \
  --exclude '__pycache__/' --exclude '_FileInformation.txt' \
  "$HERE/" "$HOST:$TREE/" | awk '/^[<>]f/ {print $2}')
if [ -n "$changed" ]; then
  printf '[box-gate] %s file(s) changed; touching them on the box\n' \
    "$(printf '%s\n' "$changed" | wc -l | tr -d ' ')"
  printf '%s\n' "$changed" | ssh -o BatchMode=yes "$HOST" "cd ~/$TREE && xargs -r touch"
fi

# SWEEP-FAST F2: the parallel sweep's own pre-build (scripts/sweep_par.sh)
# already builds `image play-image` -- and play-image is PHONY, so building
# it here first built play.po TWICE per sweep. Nothing the parallel sweep
# runs depends on anything only this first command makes. The serial loop
# (check-all-box) and single gates keep it.
PRE_STEP='make image play-image >/dev/null'
case " $TARGETS " in
  *" check-all-box-par "*|*" check-all-cross-par "*) PRE_STEP='' ;;
esac

printf '[box-gate] on %s: %s%s\n' "$HOST" "${PRE_STEP:+make image play-image }" "$TARGETS"
REMOTE="set -eu; unset MAUX_SWEEP_FROZEN MAUX_FROZEN_IMAGES; export PATH=\$HOME/bin:\$PATH
   export MAUX_SUPERVISOR=$VA_BOX/src/sim/mcp/obj_dir/mcp_supervisor
   export VERILOGAPPLE=$VA_BOX/src
   export PLASMA=\$HOME/src/PLASMA
   cd ~/$TREE && ${PRE_STEP:+$PRE_STEP && }$REMOTE_CMD"
# Test hook (scripts/check_box_gate.sh T2): show the remote command, stop.
if [ -n "${BOX_GATE_PRINT_REMOTE:-}" ]; then printf '%s\n' "$REMOTE"; exit 0; fi
# BOX_DETACH=1: a gate that outlives a laptop session (the make-driven
# nas self-make is ~40 min in one boot; a killed local ssh takes the
# remote job with it). Runs under nohup ON the box, log at
# ~/$TREE/box-gate.log there; poll it with
#   ssh $HOST tail -5 $TREE/box-gate.log
# and read '[box-gate] exit N' from it.
if [ -n "${BOX_DETACH:-}" ]; then
  # The box has no user session manager (no tmux/screen, systemd-run
  # --user cannot reach a bus), so the job runs under nohup with every
  # fd redirected, launched by a LOCAL ssh that is backgrounded and
  # then left alone: sshd holds the channel open while the job's
  # process group lives, and killing that ssh -- even ten seconds
  # after the launch -- took the remote job with it (2026-09-14).
  # The orphaned local ssh exits by itself when the job ends.
  nohup ssh -n -o BatchMode=yes -o ConnectTimeout=8 "$HOST" \
    "cd ~/$TREE && nohup sh -c '($(printf '%s' "$REMOTE" | tr '\n' ';')) 2>&1; echo \"[box-gate] exit \$?\"' > box-gate.log 2>&1 < /dev/null & echo \"[box-gate] detached: ~/$TREE/box-gate.log\"" \
    > /dev/null 2>&1 < /dev/null &
  printf '[box-gate] detached on %s: poll with  ssh %s tail -5 %s/box-gate.log\n' "$HOST" "$HOST" "$TREE"
  exit 0
fi

start=$(date +%s)
rc=0
if [ -z "$OVERLAP" ]; then
  ssh -o BatchMode=yes -o ConnectTimeout=8 "$HOST" "$REMOTE" 2>&1 || rc=$?
  printf '[box-gate] exit %s, wall time %ss\n' "$rc" "$(( $(date +%s) - start ))"
  exit $rc
fi

# The overlapped path. The remote half is scripts/box_run.sh under
# `setsid -w`, so its pid is the process-group id of the whole sweep.
RUNID="$$-$(date +%s)"
PGFILE="build/.box-gate.$RUNID.pgid"
START_DELAY="${BOX_GATE_START_DELAY:-0}"   # test hook: a delayed remote start
RCF=$(mktemp "${TMPDIR:-/tmp}/box-gate-rc.XXXXXX")
trap 'rm -f "$H0" "$RCF"' EXIT
( trap - EXIT   # a subshell would otherwise run THIS shell's EXIT trap and delete $H0 and $RCF
  # (and this script runs under `set -e`, which the subshell inherits: a
  # sweep that fails makes ssh exit nonzero, and without the `|| rc_=$?` the
  # subshell would die BEFORE it wrote the status -- and the controller,
  # waiting for the file, would wait forever on exactly the failing sweep)
  rc_=0
  ssh -o BatchMode=yes -o ConnectTimeout=8 "$HOST" \
    "cd ~/$TREE && sleep $START_DELAY && VA_BOX=$VA_BOX setsid -w sh scripts/box_run.sh '$PGFILE' '$PRE_STEP' '$REMOTE_CMD'" 2>&1 || rc_=$?
  echo "$rc_" >"$RCF" ) &
sshpid=$!

kill_remote() {
  # by process group, verified (scripts/box_kill.sh). Once the group is
  # gone the remote command has ended and the local ssh exits by itself;
  # it gets a few seconds, then it is stopped by pid (never by name).
  krc=0
  sh "$HERE/scripts/box_kill.sh" "$HOST" "$TREE" "$PGFILE" "${BOX_KILL_WAIT:-40}" || krc=$?
  KRC=$krc
  n=0
  while kill -0 "$sshpid" 2>/dev/null && [ "$n" -lt 10 ]; do sleep 1; n=$((n+1)); done
  if kill -0 "$sshpid" 2>/dev/null; then
    pkill -P "$sshpid" 2>/dev/null || true
    kill "$sshpid" 2>/dev/null || true
  fi
  wait "$sshpid" 2>/dev/null || true
}
# A kill that is not VERIFIED ends the run with its own status, whatever
# else went wrong: the box may still be sweeping.
finish_aborted() {
  if [ "${KRC:-0}" -ne 0 ]; then
    printf '[box-gate] UNVERIFIED: the remote sweep could not be shown to be dead (box_kill.sh exit %s);\n' "$KRC"
    printf '[box-gate]             check the box before anything else runs there. Exit 5.\n'
    exit 5
  fi
  exit 1
}

if ! run_preflight; then
  printf '[box-gate] ABORT: make preflight is red; killing the remote sweep\n'
  kill_remote
  finish_aborted
fi
if ! python3 "$HERE/scripts/box_manifest.py" verify "$H0" "$HERE"; then
  printf '[box-gate] ABORT: preflight changed a file the box was synced with (listed above);\n'
  printf '[box-gate]        the box is sweeping a tree nobody verified. Killing the remote sweep.\n'
  printf '[box-gate]        Commit the regenerated file and run again.\n'
  kill_remote
  finish_aborted
fi
printf '[box-gate] tree identity held (H1 == H0); waiting for the remote sweep\n'
# Wait on the status file as well as `wait`: the background subshell ALWAYS
# writes it when ssh ends, however it ends. (The first version lost the
# sweep's exit status: the subshell ran this shell's EXIT trap when it
# finished and deleted the file before it was read; see `trap - EXIT` above.)
while [ ! -s "$RCF" ]; do sleep 1; done
wait "$sshpid" 2>/dev/null || true
rc=$(cat "$RCF" 2>/dev/null || true)
case "$rc" in ''|*[!0-9]*) rc=1 ;; esac
printf '[box-gate] exit %s, wall time %ss\n' "$rc" "$(( $(date +%s) - start ))"
exit "$rc"
