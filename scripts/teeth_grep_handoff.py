#!/usr/bin/env python3
"""teeth_grep_handoff.py -- the sabotage runner behind check_grep_handoff.py (docs/EGREP-B1-DESIGN.md section 9
and 11, "prove the teeth of every gate"), on scripts/teeth_lib.py.  NOT a gate and in no sweep.

Run it ON THE BOX in the branch tree (it rebuilds build/grep.bin; the gate stages it with build/hostub.bin):
  python3 scripts/teeth_grep_handoff.py [--dry|--list] [H1 H2 ...]      (via `make teeth-grep-handoff`)

Each tooth edits ONE source (src/bin/grephand.s), rebuilds grep (the binary must DIFFER from the good build), runs
the gate and requires the NAMED categories red; the source is restored from the captured bytes and the final
rebuild must reproduce the good binary.  Categories: check_grep_handoff.CATEGORIES.

  H1  the wrapper never CATCHes TERM (it dies of it and orphans the child)       (HANDOFF, SC_SIGNAL x)
  H2  the old TERM action is not consulted: an inherited IGN is overridden        (HANDOFF, cmp #SIGA_IGN)
  H3  the IGN is not restored before the spawn: the child inherits a live TERM     (HANDOFF)
  H4  the environment is not passed                                                (HANDOFF, ENVPASS)
  H5  the child's status is not the exit status                                    (HANDOFF, :normal)
  H6  argv[0] is left as typed (the child sees `grep`, not `egrep`)                (HANDOFF)
  H7  spawn failure always says 126 (a missing /bin/egrep is not 127)             (:nf)
  H8  a TERM held across the spawn is dropped                                      (:drain)"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import teeth_lib as T  # noqa: E402

_PASS = re.compile(r'^PASS (\S+)(?: \(\d+\))?\s*$')
_FAIL = re.compile(r'^FAIL (\S+) \(\d+\)\s*$')


def _parse(out, rc, tag, cmd):
    # the gate prints per-check lines AND per-category rows; the category rows are the unit (one token, no
    # value text): a per-check `PASS argv passthrough ...` line has more than one word and does not match.
    rows, noise = T._scan(out, [_PASS], [_FAIL])
    return T.Parsed(rows, T._tagged_terminal(out, tag), noise, None)


T.REPORTERS['grephandoff'] = T.Reporter(_parse, True)

GATE = 'python3 -I scripts/check_grep_handoff.py'
HAND = 'src/bin/grephand.s'
ALLC = ('argv', 'env', 'status', 'stdio', 'fds', 'exec-fail', 'term-forward', 'term-race', 'term-ign', 'int-ign',
        'cleanup', 'term-spawnfail')


def chk(red, rule=T.ANY, controls=None):
    ctl = [c for c in ALLC if c not in red] if controls is None else controls
    return T.Check(GATE, 'grephandoff', T.Rows(red=red, controls=ctl, rule=rule), tag='check-grep-handoff')


TEETH = [
    T.Tooth('H1 the wrapper never CATCHes TERM',
            edits=[T.Edit(HAND, '            ldx   #SIGA_CATCH\n            jsr   SC_SIGNAL                ;A = previous action',
                          '            ldx   #SIGA_DFL\n            jsr   SC_SIGNAL                ;A = previous action')],
            checks=[chk(['term-forward'])]),
    T.Tooth('H2 the old TERM action is not consulted',
            edits=[T.Edit(HAND, '            cmp   #SIGA_IGN\n            bne   :spawn\n',
                          '            cmp   #SIGA_IGN\n            bra   :spawn\n')],
            checks=[chk(['term-ign'])]),
    T.Tooth('H3 the IGN is restored only after the spawn would have run (never)',
            edits=[T.Edit(HAND, '            lda   #15                      ;was IGN: put it back\n'
                                '                                           ;NOW\n'
                                '            ldx   #SIGA_IGN\n            jsr   SC_SIGNAL\n',
                          '            nop\n            nop\n            nop\n            nop\n            nop\n'
                          '            nop\n            nop\n')],
            checks=[chk(['term-ign'])]),
    T.Tooth('H4 the environment is not passed',
            edits=[T.Edit(HAND, '            jsr   ENVPASS                  ;SPWN_ENVP = our\n'
                                '                                           ;environment\n'
                                '            bcc   :envok\n',
                          '            clc\n            nop\n            nop\n            bcc   :envok\n')],
            checks=[chk(['env'])]),
    T.Tooth('H5 the child status is not the exit status',
            edits=[T.Edit(HAND, ':normal     lda   HO_ST\n            jsr   EXIT', ':normal     lda   #0\n            jsr   EXIT')],
            checks=[chk(['status', 'term-forward', 'term-race'], controls=['exec-fail', 'argv', 'env'])]),
    T.Tooth('H6 argv[0] is left as typed',
            edits=[T.Edit(HAND, '            lda   #<E_NAME                 ;argv[0] = "egrep"\n'
                                '            sta   ARGVLIST\n            lda   #>E_NAME\n            sta   ARGVLIST+1\n',
                          '            lda   #<E_NAME                 ;argv[0] = "egrep"\n'
                          '            nop\n            nop\n            nop\n            lda   #>E_NAME\n            nop\n            nop\n            nop\n')],
            checks=[chk(['argv'], controls=['exec-fail'])]),
    T.Tooth('H7 a refused spawn always says 126',
            edits=[T.Edit(HAND, ':nf         lda   #<NOTFND\n            sta   PTR0\n            lda   #>NOTFND\n'
                                '            sta   PTR0+1\n            lda   #127\n',
                          ':nf         lda   #<NOTFND\n            sta   PTR0\n            lda   #>NOTFND\n'
                          '            sta   PTR0+1\n            lda   #126\n')],
            checks=[chk(['exec-fail', 'term-spawnfail'], controls=['argv', 'env', 'status'])]),
    T.Tooth('H8 a TERM held across the spawn is dropped',
            edits=[T.Edit(HAND, ':spawnerr   pha\n            jsr   HOSIGPEND\n            beq   :nohold\n',
                          ':spawnerr   pha\n            jsr   HOSIGPEND\n            bra   :nohold\n')],
            checks=[chk(['term-spawnfail'])],
            retired='measured 2026-11-09: a refused spawn finishes within ~500 cycles of the wrapper existing (fine '
                    'sweeps of 0-26,000 and of a 44 KB non-program both show no live wrapper at any step), so no timed '
                    'TERM reaches the held-across-failure branch; the gate row only holds no-hang/no-leak there'),
]

T.main('teeth_grep_handoff', TEETH, prep=T.Make('build/grep.bin', 'build/hostub.bin'),
       artifacts=['build/grep.bin'], match=T.TOKEN)
