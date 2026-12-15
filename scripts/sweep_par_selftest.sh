#!/bin/bash
# sweep_par_selftest.sh -- prove scripts/sweep_par.sh cannot report a
# sweep green when it ran fewer gates than it launched (HYG-2).
#
# Hermetic: a stub `make` first on PATH answers the three questions the
# driver asks (`-pn`: the rule database, `-s image play-image`: build,
# `-s <gate>`: run one gate), so there is no emulator, no image, no
# lock on build/ and the whole file takes a couple of seconds. It does
# NOT touch the real tree: logs, pid file and the stub live in one
# mktemp directory, removed on exit.
#
# Usage: bash scripts/sweep_par_selftest.sh [path/to/sweep_par.sh]
# The optional argument runs the same rows against another copy of the
# driver, which is how the rows are shown red on the base:
#   git show 67c06a18:scripts/sweep_par.sh >/tmp/old.sh
#   bash scripts/sweep_par_selftest.sh /tmp/old.sh
set -u
HERE="$(cd "$(dirname "$0")/.." && pwd)"
DRIVER="${1:-$HERE/scripts/sweep_par.sh}"
W=$(mktemp -d "${TMPDIR:-/tmp}/maux-sweeppar.XXXXXX") || exit 1
trap 'rm -rf "$W"' EXIT INT TERM
mkdir "$W/bin" "$W/build"
printf 'base image' >"$W/build/play.po"

# The stub gate's behaviour is its NAME, so a row is just a target list:
#   check-ok*    pass            check-red*   exit 1
#   check-kself* kill -9 its own make (the stub): the driver sees a
#                failed make and must print FAIL
#   check-klane* kill -9 the PARENT of the stub: in a serial lane that
#                is the lane subshell, in the pool it is xargs's sh -c.
#                No line is ever echoed for it, or for what follows it.
#   check-playk* as check-klane. Names play-image like check-play*; since
#                SWEEP-PLAYSPLIT that is an ordinary POOL member, so
#                the kill costs the pool worker and nothing else
#   check-play*  names play-image as a prerequisite (once the serial
#                PLAY lane's key; now it must change nothing)
#   check-envf*  passes iff the freeze is exported to the gate
#   check-clobber* atomically replaces build/play.po with a copy that
#                differs in one byte (T2: the exit hash check)
#   check-clobberred* clobbers build/play.po, then FAILS (T2 on a red sweep)
#   check-clobberk*   clobbers build/play.po, then kills its pool worker
#                (T2 on the HYG-2 abort path)
#   check-dnew*  recipe names build/demo-new.po, which is NOT a recorded
#                frozen image (review 1 B2: must trip the tripwire)
#   check-pb*    recipe names build/play.po, a recorded frozen image
#                (exempt from the tripwire)
#   check-impl*  names build/foo, which an implicit rule builds by
#                appending to counter.log (T5: built once, pre-pool)
cat >"$W/bin/make" <<'EOF'
#!/bin/sh
if [ "$1" = -pn ]; then
  for g in $FAKE_GATES; do
    case $g in
      check-play*) echo "$g: play-image" ;;
      check-impl*) echo "$g: build/foo" ;;
      check-dnew*) printf '%s:\n\tpython3 x.py build/demo-new.po\n' "$g" ;;
      check-zz*) printf '%s: build/zz.obj\nbuild/zz.obj:\n\tpython3 scripts/check_zz.py x\n' "$g" ;;
      check-ys*) printf '%s: build/ys.obj\n\tpython3 scripts/check_ys.py\nbuild/ys.obj:\n\tpython3 scripts/check_ys.py x\n' "$g" ;;
      check-pb*) printf '%s:\n\tpython3 x.py build/play.po\n' "$g" ;;
      *) echo "$g:" ;;
    esac
  done
  exit 0
fi
[ "$1" = -s ] && shift
case "$1" in -j*) shift ;; esac    # SWEEP-FAST F1: the pre-build is `make -s -jN`
case "$1" in check-*) echo "$1" >>order.log ;; esac   # start order, for the long-pole row
[ "$1" = image ] && echo "[$MAUX_SWEEP_FROZEN][$MAUX_FROZEN_IMAGES]" >prebuild.env
build_foo() {
  if [ ! -f build/foo ]; then
    sleep 0.3; echo built >>counter.log; : >build/foo
  fi
}
build_zz() {
  if [ ! -f build/zz.obj ]; then
    sleep 0.3; echo built >>zz.log; : >build/zz.obj
  fi
}
for a in "$@"; do
  [ "$a" = build/foo ] && build_foo
  [ "$a" = build/zz.obj ] && build_zz
done
case "$1" in
  check-impl*) build_foo; exit 0 ;;
  check-zz*) build_zz; exit 0 ;;
  check-envf*) [ "$MAUX_SWEEP_FROZEN" = 1 ] || exit 1
               case "$MAUX_FROZEN_IMAGES" in */build/play.po*) exit 0 ;; esac
               exit 1 ;;
  check-clobbernas*) printf 'Z' >build/nas-selfmake.po.new; mv build/nas-selfmake.po.new build/nas-selfmake.po; exit 0 ;;
  check-clobberred*) printf 'Z' >build/play.po.new; mv build/play.po.new build/play.po; exit 1 ;;
  check-clobberk*) printf 'Z' >build/play.po.new; mv build/play.po.new build/play.po; kill -9 $PPID; sleep 1; exit 0 ;;
  check-clobber*) printf 'Z' >build/play.po.new; mv build/play.po.new build/play.po; exit 0 ;;
  image|play-image) exit 0 ;;
  check-ok*) exit 0 ;;
  check-red*) exit 1 ;;
  check-kself*) kill -9 $$ ;;
  check-klane*) kill -9 $PPID; sleep 1; exit 0 ;;
  check-playk*) kill -9 $PPID; sleep 1; exit 0 ;;
  check-play*) exit 0 ;;
esac
exit 0
EOF
chmod +x "$W/bin/make"

bad=0
# row NAME WANT_RC WANT_REGEX-or-"" GATES... (env: LOGDIR, GROUPS_ENV)
row() {
  name=$1; want_rc=$2; want_re=$3; shift 3
  ld=${ROW_LOGDIR:-$W/logs}
  mkdir -p "$ld"
  out=$(cd "$W" && PATH="$W/bin:$PATH" FAKE_GATES="$*" CHECKLOGDIR="$ld" \
        SWEEP_PIDFILE="$W/pid" SWEEP_GROUPS="${ROW_GROUPS:-}" \
        bash "$DRIVER" 4 "$@" 2>&1); rc=$?
  ok=1
  [ "$rc" = "$want_rc" ] || ok=0
  if [ -n "$want_re" ]; then printf '%s\n' "$out" | grep -Eq -- "$want_re" || ok=0; fi
  if [ $ok = 1 ]; then printf 'ok    %-34s rc=%s\n' "$name" "$rc"
  else
    printf 'FAIL  %-34s rc=%s (want %s, /%s/)\n' "$name" "$rc" "$want_rc" "$want_re"
    printf '%s\n' "$out" | sed 's/^/      | /' | tail -12
    bad=$((bad + 1))
  fi
  rm -rf "$ld"
}

# 1. A normal sweep: the count line keeps its shape and it exits 0.
row "normal sweep" 0 '^sweep_par: 6 PASS, 0 FAIL, [0-9]+s wall, 4 lanes \+ 0 serial groups \(0 gates\)$' \
  check-ok1 check-ok2 check-ok3 check-ok4 check-ok5 check-play1
# 2. An ordinary red is still red, and still exit 1 (not the new code).
row "a red gate" 1 '^sweep_par: 2 PASS, 1 FAIL' check-ok1 check-red1 check-ok2
# 3. The trigger: a 400+ character CHECKLOGDIR. Every gate must run.
long="$W/logs"; while [ ${#long} -lt 420 ]; do long="$long/aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"; done
ROW_LOGDIR=$long row "420-char CHECKLOGDIR, all run" 0 '^sweep_par: 5 PASS, 0 FAIL' \
  check-ok1 check-ok2 check-ok3 check-ok4 check-ok5
rm -rf "$W/logs"
# 4. A gate whose own make is killed: FAIL, exit 1.
row "gate's make killed -> FAIL" 1 '^check-kself1 FAIL$' check-ok1 check-kself1
# 5. A serial-lane subshell killed mid-lane: the gate that killed it and
#    the one behind it never report. Red, naming both.
ROW_GROUPS="check-ok1,check-klane1,check-ok2" \
row "lane subshell killed" 3 'never reported: check-klane1 check-ok2' \
  check-ok1 check-klane1 check-ok2 check-ok3
# 6. SWEEP-PLAYSPLIT D3 (T4): there is NO play.po lane. A gate that names
#    play-image is a pool member; killing one costs exactly that gate
#    (with the old lane the kill also lost check-play2 behind it), and
#    the summary shows no play.po lane.
row "play gate killed: pool, no PLAY lane" 3 '^sweep_par: never reported: check-playk1$' \
  check-ok1 check-play1 check-playk1 check-play2
row "no play.po lane in the summary" 0 'serial groups \(0 gates\)$' \
  check-play1 check-play2 check-play3
# 7. A pool worker (xargs's sh -c) killed: xargs says so, the name is missing.
row "xargs worker killed" 3 'never reported: check-klane2' check-ok1 check-klane2 check-ok2
# 8. A target requested twice would be reported twice: red, not silently
#    counted as two passes.
row "duplicate target" 3 'reported more than once: check-ok1' check-ok1 check-ok1 check-ok2

# 9. D1: the freeze reaches the gates' environment (T2's counterpart).
row "freeze exported to gates" 0 '^sweep_par: 2 PASS, 0 FAIL' check-envf1 check-envf2
# 10. T2: a gate that replaces a frozen image makes the sweep FAIL at exit,
#     with a nonzero rc, naming the image -- though every gate passed.
row "frozen image changed -> rc 4, named" 4 'CHANGED .*build/play\.po' check-ok1 check-clobber1
printf 'base image' >"$W/build/play.po"
# 10b. T2 on a RED sweep and on the HYG-2 abort path: the exit hash check
#      must still report the change (rc 4), whatever else went wrong.
row "gate fails AND image changed -> rc 4" 4 'CHANGED .*build/play\.po' check-ok1 check-clobberred1
printf 'base image' >"$W/build/play.po"
row "HYG-2 abort AND image changed -> rc 4" 4 'CHANGED .*build/play\.po' check-ok1 check-clobberk1 check-ok2
printf 'base image' >"$W/build/play.po"
# 10b2. SWEEP-FAST F4: build/nas-selfmake.po is a frozen base image like
#      play.po. A gate that replaces it fails the sweep at exit, naming it.
printf 'base nas image' >"$W/build/nas-selfmake.po"
row "nas-selfmake.po frozen -> rc 4, named" 4 'CHANGED .*build/nas-selfmake\.po' check-ok1 check-clobbernas1
printf 'base nas image' >"$W/build/nas-selfmake.po"
# 10b3. SWEEP-FAST F4: the long pole starts FIRST. With the serial group gone,
#      check-nas-selfmake is an ordinary pool gate, and a 7-minute gate late
#      in a FIFO pool ends the sweep. SWEEP_FIRST (default check-nas-selfmake)
#      moves it to the head. Eight gates ahead of it in the request, J=4: it
#      must be among the first four to start.
rm -f "$W/order.log"
row "long pole in the request's tail" 0 '^sweep_par: 9 PASS, 0 FAIL' \
  check-ok1 check-ok2 check-ok3 check-ok4 check-ok5 check-ok6 check-ok7 check-ok8 check-nas-selfmake
if head -4 "$W/order.log" 2>/dev/null | grep -q '^check-nas-selfmake$'; then
  echo "ok    long pole started among the first four"
else echo "FAIL  long pole did not start first: $(tr '\n' ' ' <"$W/order.log" 2>/dev/null)"; bad=$((bad + 1)); fi
rm -f "$W/order.log"
SWEEP_FIRST='' row "same request, SWEEP_FIRST empty" 0 '^sweep_par: 9 PASS, 0 FAIL' \
  check-ok1 check-ok2 check-ok3 check-ok4 check-ok5 check-ok6 check-ok7 check-ok8 check-nas-selfmake
if head -4 "$W/order.log" 2>/dev/null | grep -q '^check-nas-selfmake$'; then
  echo "FAIL  without SWEEP_FIRST the long pole still started early (the row proves nothing)"; bad=$((bad + 1))
else echo "ok    without SWEEP_FIRST it starts last (the row has teeth)"; fi
# 10c. review 1 B2: the two-lanes tripwire exempts EXACTLY the recorded
#      set. Two gates naming an unrecorded build/demo-new.po must trip it;
#      two naming the recorded build/play.po must not.
row "unrecorded demo-new.po in two lanes trips" 2 'WARNING: build/demo-new\.po is booted by' check-dnew1 check-dnew2
row "recorded play.po in two lanes is exempt" 0 '^sweep_par: 2 PASS' check-pb1 check-pb2
# 10d. review 1 B1: an inherited freeze never reaches the pre-build, and
#      the driver clears it before building anything.
MAUX_SWEEP_FROZEN=1 MAUX_FROZEN_IMAGES=/nonexistent/junk.po row "inherited freeze cleared" 0 '^sweep_par: 1 PASS' check-ok1
if [ "$(cat "$W/prebuild.env" 2>/dev/null)" = "[][]" ]; then echo "ok    pre-build saw no inherited freeze"
else echo "FAIL  pre-build saw: $(cat "$W/prebuild.env" 2>/dev/null)"; bad=$((bad + 1)); fi
# 10e. review 2 S2: an artifact whose recipe runs a check_X.py that NO
#      requested gate runs has no lane, so it must be PRE-BUILT (once), not
#      excluded; one whose script a requested gate DOES run is left to its
#      lane (0 direct prerequisites).
rm -f "$W/build/zz.obj" "$W/zz.log"
row "unlaned check_zz.py artifact is pre-built" 0 '\(1 direct build/ prerequisites\)' check-zz1 check-zz2
n=$(wc -l <"$W/zz.log" 2>/dev/null | tr -d ' ')
if [ "$n" = 1 ]; then echo "ok    build/zz.obj built exactly once (counter=$n)"
else echo "FAIL  build/zz.obj built $n times (want 1)"; bad=$((bad + 1)); fi
row "laned check_ys.py artifact is left to its lane" 0 '\(0 direct build/ prerequisites\)' check-ys1 check-ys2
# 11. T5: a build/ prerequisite shared by two gates is built ONCE, by the
#     pre-build, not once per racing gate.
rm -f "$W/build/foo" "$W/counter.log"
row "shared build/ prerequisite built once" 0 '^sweep_par: 2 PASS' check-impl1 check-impl2
n=$(wc -l <"$W/counter.log" 2>/dev/null | tr -d ' ')
if [ "$n" = 1 ]; then echo "ok    shared build/foo built exactly once (counter=$n)"
else echo "FAIL  shared build/foo built $n times (want 1)"; bad=$((bad + 1)); fi

if [ $bad -eq 0 ]; then echo "sweep_par_selftest: PASS"; else echo "sweep_par_selftest: $bad row(s) FAILED"; exit 1; fi
