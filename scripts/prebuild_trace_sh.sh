#!/bin/sh
# prebuild_trace_sh.sh -- a make SHELL= wrapper that logs every recipe
# line before running it (SWEEP-FAST F1, the structural once-only oracle,
# scripts/check_prebuild_j.py). `make SHELL=$PWD/scripts/prebuild_trace_sh.sh`
# routes EVERY recipe line through here -- GNU make otherwise execs a
# plain command with no shell metacharacters directly, which would hide
# exactly the lines (`merlin32 -v1 x.s`) the oracle counts. Verified on
# make 3.81 (Mac) and 4.3 (box): a non-default SHELL takes the slow path.
#
# One trace line per recipe line: "<pid> <expanded recipe line>", with
# newlines and tabs flattened, appended to $PREBUILD_TRACE in ONE write
# (O_APPEND), so concurrent jobs do not tear a line.
#
# The wrapper is unconditional about running the command: it only adds
# the log line, then execs the real shell with the same arguments.
case "${1:-}" in
  -c|-ec) cmd="${2:-}" ;;
  *) cmd="" ;;
esac
if [ -n "$cmd" ] && [ -n "${PREBUILD_TRACE:-}" ]; then
  flat=$(printf '%s' "$cmd" | tr '\n\t' '  ')
  printf '%s %s\n' "$$" "$flat" >>"$PREBUILD_TRACE"
fi
exec /bin/sh "$@"
