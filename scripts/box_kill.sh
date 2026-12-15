#!/bin/sh
# box_kill.sh -- kill a box sweep's whole process GROUP and VERIFY it is gone
# (SWEEP-FAST F3). Usage: box_kill.sh HOST TREE PGIDFILE [WAIT-SECONDS]
#
# PGIDFILE is the per-invocation file scripts/box_run.sh was told to write
# (build/.box-gate.<run id>.pgid); NAME.cancel and NAME.done beside it are
# the rest of the handshake. Nothing here ever looks at any other run's
# files. The kill is by GROUP -- never by name, never `pkill -P`, never just
# the local ssh -- and is not believed until `pgrep -g` finds no member:
# TERM, wait up to 10 s, KILL, wait, look.
#
# Order: drop the cancel marker FIRST (a remote start that has not happened
# yet will then refuse to run), then wait up to WAIT-SECONDS (default 40) for
# either the group id or the done file.
#   exit 0  the group is gone and VERIFIED (a finished job's group is still
#           checked with pgrep -g: its leader may have returned while a
#           background descendant stayed in the group), or the start was
#           cancelled before it ever ran (a done file and NO group file)
#   exit 3  members survived the TERM and the KILL; they are listed
#   exit 4  UNVERIFIED: no group id and no done file appeared in time (the
#           remote start is late or lost; the cancel marker stops it if it
#           ever comes), or the tree is missing, or the id is not a number
HOST="$1"; TREE="$2"; FILE="$3"; WAIT="${4:-40}"
[ -n "$FILE" ] || { echo "usage: box_kill.sh HOST TREE PGIDFILE [WAIT]" >&2; exit 4; }
ssh -o BatchMode=yes -o ConnectTimeout=8 "$HOST" "
  cd ~/$TREE 2>/dev/null || { echo '[box-kill] UNVERIFIED: no such tree'; exit 4; }
  F='$FILE'; B=\${F%.pgid}
  mkdir -p \$(dirname \$F)
  : > \$B.cancel
  n=0
  while [ ! -f \$F ] && [ ! -f \$B.done ] && [ \$n -lt $WAIT ]; do sleep 1; n=\$((n+1)); done
  if [ ! -f \$F ] && [ -f \$B.done ]; then
    echo \"[box-kill] cancelled before it started (status \$(cat \$B.done)); nothing ran\"
    exit 0
  fi
  if [ ! -f \$F ]; then
    echo '[box-kill] UNVERIFIED: no group id appeared in $WAIT s; a late start is cancelled'
    exit 4
  fi
  pg=\$(cat \$F)
  case \$pg in ''|*[!0-9]*) echo \"[box-kill] UNVERIFIED: bad group id '\$pg'\"; exit 4 ;; esac
  if ! pgrep -g \$pg >/dev/null 2>&1; then
    echo \"[box-kill] group \$pg already empty\"; exit 0
  fi
  kill -TERM -- -\$pg 2>/dev/null
  n=0
  while pgrep -g \$pg >/dev/null 2>&1 && [ \$n -lt 10 ]; do sleep 1; n=\$((n+1)); done
  if pgrep -g \$pg >/dev/null 2>&1; then
    kill -KILL -- -\$pg 2>/dev/null
    n=0
    while pgrep -g \$pg >/dev/null 2>&1 && [ \$n -lt 5 ]; do sleep 1; n=\$((n+1)); done
  fi
  if pgrep -g \$pg >/dev/null 2>&1; then
    echo \"[box-kill] SURVIVORS in group \$pg:\"; pgrep -a -g \$pg; exit 3
  fi
  echo \"[box-kill] group \$pg gone (verified: pgrep -g finds no member)\"
"
