#!/usr/bin/env python3
"""teeth_egrep_stack.py -- the sabotage runner behind check_egrep_stack.py (docs/EGREP-B1-DESIGN.md section 3,
"prove the teeth of every gate"), on scripts/teeth_lib.py.  NOT a gate and in no sweep.

Run it ON THE BOX in the branch tree (it rebuilds build/egstk.bin, the harness the gate stages):
  export PATH=$HOME/bin:$PATH MAUX_SUPERVISOR=/opt/verilogapple/src/sim/mcp/obj_dir/mcp_supervisor \\
         VERILOGAPPLE=/opt/verilogapple/src PLASMA=$HOME/src/PLASMA
  python3 scripts/teeth_egrep_stack.py [--dry|--list|--observe] [S1 S2 S3]

Each tooth edits src/bin/egrepcomp.s, rebuilds build/egstk.bin (the file must DIFFER from the good build),
runs the gate and requires the NAMED rows red and the controls green; the runner restores the source from
the bytes it captured and the final rebuild must reproduce the good harness byte for byte.
  S1  a group's recursion leaks 2 bytes per level (PHX PHX around the nested EC_BRANCHES)
      -> the deepest nests blow the 94 budget AND the per-level slope row goes red; flat programs stay green
  S2  a LEAF routine (EC_EMIT) pushes 14 extra bytes while it runs
      -> the deepest nests blow the budget; the per-level SLOPE stays green (a constant extra, not a leak)
  S3  a group's recursion leaks 1 byte per level (PHX around EC_BRANCHES)
      -> the 12-deep rows blow the budget; the flat programs stay green"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import teeth_lib as T  # noqa: E402
import egrep_g2  # noqa: E402

egrep_g2.register_reporter(T)

GATE = 'python3 -I scripts/check_egrep_stack.py'
COMP = 'src/bin/egrepcomp.s'
RECUR = ('            jsr   EC_BRANCHES\n            jsr   EC_PEEK\n            cmp   #$29\n'
         '            beq   :cl')
LEAK2 = ('            phx\n            phx\n            jsr   EC_BRANCHES\n            plx\n            plx\n'
         '            jsr   EC_PEEK\n            cmp   #$29\n            beq   :cl')
LEAK1 = ('            phx\n            jsr   EC_BRANCHES\n            plx\n'
         '            jsr   EC_PEEK\n            cmp   #$29\n            beq   :cl')
ALWAYS = ['stack-harness', 'stack-accepted']
FLAT = ['stack-flat-alt', 'stack-big-program']


def chk(red, controls):
    return T.Check(GATE, 'egrepg2', T.Rows(red=red, controls=controls + ALWAYS), tag='check-egrep-stack')


TEETH = [
    T.Tooth('S1 a group level leaks 2 bytes of stack',
            edits=[T.Edit(COMP, RECUR, LEAK2)],
            checks=[chk(['stack-deep-groups', 'stack-deep-alt', 'stack-per-level'], FLAT + ['stack-passes-agree'])]),
    T.Tooth('S2 a leaf routine pushes 14 extra bytes while it runs',
            edits=[T.Edit(COMP, 'EC_EMIT     pha\n', 'EC_EMIT     pha\n' + '            phx\n' * 14 + '            plx\n' * 14)],
            checks=[chk(['stack-deep-groups', 'stack-deep-alt'], ['stack-per-level', 'stack-passes-agree'])]),
    T.Tooth('S3 a group level leaks 1 byte of stack',
            edits=[T.Edit(COMP, RECUR, LEAK1)],
            checks=[chk(['stack-deep-groups'], FLAT + ['stack-passes-agree'])]),
]

T.main('teeth_egrep_stack', TEETH, prep=T.Make('build/egstk.bin'), artifacts=['build/egstk.bin'], match=T.TOKEN)
