#!/bin/sh
# merlin32_locked.sh -- run merlin32 one-at-a-time PER SOURCE DIRECTORY and
# leave no _FileInformation.txt behind (SWEEP-FAST F1, docs/SWEEP-FAST.md).
#
# merlin32 keeps a sidecar, _FileInformation.txt, in the directory of the
# source it assembles (a65816_OMF.c UpdateFileInformation(): read the file
# if it exists, fopen(...,"w") it, rewrite every line, hide it). Two
# merlin32 runs in ONE source directory therefore share it: one truncates
# it under the other's read, one's `rm -f` (every Makefile recipe ends
# with one) deletes it between the other's read and rewrite, and a late
# writer leaves a sidecar nobody removes. The assembled bytes do not
# depend on it, but under `make -j` it is a shared file with no owner --
# and a stray one in src/ is what the F3 tree-identity check (H0/H1) would
# otherwise have to learn to ignore.
#
# The cure is the one that needs no change to any of ~80 recipes: this
# wrapper is $(MERLIN32)'s default. It takes an exclusive lock named for
# the source's directory (flock(1) where it exists, python's fcntl.flock
# where it does not -- the Mac), runs the real merlin32, and removes the
# sidecar BEFORE it releases the lock, so the next merlin32 in that
# directory starts clean and none is left after the last. Runs in
# different directories still go in parallel. The lock is released by the
# kernel if this process dies, so a killed build cannot wedge the next.
#
# DELIBERATE EXEMPTIONS, not misses: scripts/arena.py (private_listing) and
# scripts/check_shcensus.py call plain `merlin32` (their own $MERLIN32 default)
# because each assembles inside a UNIQUE PRIVATE tree, so no other run shares
# its source directory and its sidecar. Everything the Makefile assembles
# goes through $(MERLIN32).
#
# Usage: merlin32_locked.sh [merlin32 arguments]
#   MERLIN32_BIN   the real assembler (default: merlin32 on PATH)
#   M32_LOCKDIR    where the lock files live (default: <tree>/build/.m32locks)
if [ -z "${M32_INSIDE_LOCK:-}" ]; then
  d=.
  for a in "$@"; do
    case "$a" in *.s) d=$(dirname "$a") ;; esac
  done
  dabs=$(cd "$d" 2>/dev/null && pwd -P) || dabs="$d"
  here=$(cd "$(dirname "$0")" && pwd -P)
  lockdir="${M32_LOCKDIR:-$here/../build/.m32locks}"
  mkdir -p "$lockdir" 2>/dev/null || true
  lock="$lockdir/$(printf '%s' "$dabs" | tr '/ ' '__').lock"
  M32_INSIDE_LOCK="$dabs"
  export M32_INSIDE_LOCK
  if command -v flock >/dev/null 2>&1; then
    exec flock "$lock" "$0" "$@"
  fi
  exec python3 -c '
import fcntl, subprocess, sys
fd = open(sys.argv[1], "a")
fcntl.flock(fd, fcntl.LOCK_EX)
sys.exit(subprocess.call(sys.argv[2:]))
' "$lock" "$0" "$@"
fi
# Inside the lock: M32_INSIDE_LOCK is the (absolute) source directory.
"${MERLIN32_BIN:-merlin32}" "$@"
rc=$?
rm -f "$M32_INSIDE_LOCK/_FileInformation.txt"
exit $rc
