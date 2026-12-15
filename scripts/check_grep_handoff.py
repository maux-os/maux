#!/usr/bin/env python3
"""check_grep_handoff.py -- `make check-grep-handoff`: grep -E hands the command line to /bin/egrep.

The matcher is replaced on the test image by src/test/hostub.s (build/hostub.bin), which prints exactly what it
was given (argv, environment, a stderr line) and can sleep/exit/copy stdin/report fd 3, so every property of the
HAND-OFF is observable without a real egrep (docs/EGREP-B1-DESIGN.md section 9, docs/EGREP-NOTES.md 1.2-1.4).
Rows: argv passthrough (clusters, `--`, `-e E`), conflicts, status passthrough, the environment sentinel (Q5),
stdin from a file and a pipe, stdout into a pipe, stderr redirected, fd 3 NOT inherited, a missing / non-program
/bin/egrep (127 / 126), and the TERM contract (section 9.2) swept over delays so every race window is crossed:
the PARENT's `wait` status, no orphan and no zombie left.
Boot-per-image sessions; the emulator is deterministic, so a delay sweep is a reproducible interleaving sweep.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import awknum_session as S  # noqa: E402
from egrep_rig import Rig, hb  # noqa: E402

FAILS = []
#: Category rows, the unit scripts/teeth_grep_handoff.py names. A check() belongs to the first category whose
#: key is a substring of its name; every category prints one `PASS|FAIL <category>` row at the end.
CATEGORIES = [('argv', ('argv passthrough', 'cluster', '-- and -e', 'not a hand-off', 'conflict', '-E -E')),
              ('env', ('environment sentinel',)),
              ('status', ('status ',)),
              ('stdio', ('stderr visible', 'stdin from', 'stdout into', 'stderr redirected')),
              ('fds', ('fd 3',)),
              ('exec-fail', ('missing /bin', 'not a program')),
              ('term-forward', ('TERM at the wrapper', 'TERM landed')),
              ('term-race', ('TERM racing child exit', 'sweep crossed')),
              ('term-ign', ('TERM-ignored',)),
              ('int-ign', ('INT-ignored',)),
              ('cleanup', ('after the TERM/INT',)),
              ('term-spawnfail', ('TERM racing spawn failure',))]
SEEN = {c: 0 for c, _k in CATEGORIES}
CATFAIL = {c: 0 for c, _k in CATEGORIES}


def category(name):
    for c, keys in CATEGORIES:
        if any(k in name for k in keys):
            return c
    raise SystemExit('check_grep_handoff: row %r has no category' % name)


def check(name, got, want):
    c = category(name)
    SEEN[c] += 1
    if got != want:
        FAILS.append(name)
        CATFAIL[c] += 1
        print('FAIL %-34s got %r want %r' % (name, got, want))
    else:
        print('PASS %-34s' % name)


def a_rows(out):
    return [r for r in out if r.startswith('A:')]


def static_rows():
    rig = Rig(egrep=hb('hostub'))
    try:
        rig.run('HOSENT=zz9')
        rig.run('export HOSENT')
        o = rig.run('grep -E foo bar')
        check('argv passthrough', a_rows(o), ['A:egrep', 'A:-E', 'A:foo', 'A:bar'])
        check('environment sentinel (Q5)', 'E:HOSENT=zz9' in o, True)
        check('child stderr visible', 'ERR:hostub' in o, True)
        check('cluster -iE', a_rows(rig.run('grep -iE x y')), ['A:egrep', 'A:-iE', 'A:x', 'A:y'])
        check('-- and -e E', a_rows(rig.run('grep -E -e E -- -x FOO')),
              ['A:egrep', 'A:-E', 'A:-e', 'A:E', 'A:--', 'A:-x', 'A:FOO'])
        o = rig.run('grep -e E FOO')
        check('-e E is not a hand-off', (a_rows(o), 'abE' in o), ([], True))
        o = rig.run('grep -E -F x; echo rc=$?')
        check('conflict -E -F', o, ['grep: conflicting matchers specified', 'rc=2'])
        o = rig.run('grep -F -E x; echo rc=$?')
        check('conflict -F -E', o, ['grep: conflicting matchers specified', 'rc=2'])
        check('-E -E is one matcher', a_rows(rig.run('grep -E -E x'))[:3], ['A:egrep', 'A:-E', 'A:-E'])
        check('status 3 passes', rig.run('grep -E x EXIT3; echo rc=$?')[-1], 'rc=3')
        check('status 0 passes', rig.run('grep -E x; echo rc=$?')[-1], 'rc=0')
        o = rig.run('grep -E x CAT < FOO')
        check('stdin from a file', 'abE' in o, True)
        o = rig.run('echo piped | grep -E x CAT')
        check('stdin from a pipe', 'piped' in o, True)
        o = rig.run('grep -E x y | grep A:')
        check('stdout into a pipe', o[1:3] if o and o[0] == 'ERR:hostub' else o[:2], ['A:egrep', 'A:-E'])
        rig.run('grep -E x 2> ERRF')
        check('stderr redirected', rig.run('cat ERRF'), ['ERR:hostub'])
        o = rig.run('grep -E x FD3 3> F3')
        check('fd 3 NOT inherited', 'fd3:closed' in o, True)
        o = rig.run('/bin/egrep x FD3 3> F3')
        check('control: fd 3 open when spawned directly', 'fd3:open' in o, True)
    finally:
        rig.close()


def missing_rows():
    rig = Rig(egrep=None)
    try:
        # PLAY carries no /BIN/EGREP yet (B1 lands it in UTILS later); make sure of it
        o = rig.run('rm /bin/egrep')
        o = rig.run('grep -E x; echo rc=$?')
        check('missing /bin/egrep', o, ['grep: /bin/egrep: not found', 'rc=127'])
    finally:
        rig.close()
    rig = Rig(egrep=b'hello\r', egrep_type=0x04)
    try:
        o = rig.run('grep -E x; echo rc=$?')
        check('/bin/egrep not a program', o, ['grep: /bin/egrep: cannot execute', 'rc=126'])
    finally:
        rig.close()


BASE = ['init', 'idle', 'sh']            # what ps shows with nothing of ours alive (command column starts with these)


def clean(rig):
    """no orphan, no zombie: only init, idle and the interactive sh remain"""
    extra = [x for x in rig.ps() if not (x[3].split()[0] in ('[init]', '[idle]', 'sh') and x[1] != 'Z')]
    return extra


def chain(rig, mode, n, tail, prefix=''):
    """ONE command line: start the job in the background, spin `n` builtin iterations (a delay of ~30k cycles each,
    so the signal can land inside the wrapper's start-up), then run `tail` (ps or kill) -- all inside the shell, so
    nothing waits for a prompt in between. Returns (job pid P, the output rows of tail)."""
    loop = ': ; ' * n
    o = rig.run('sh -c "%sgrep -E x %s; echo st=\\$?" > O 2> E & %s%s' % (prefix, mode, loop, tail))
    P = None
    rest = []
    for r in o:
        f = r.split()
        if len(f) == 2 and f[0] == '[1]' and f[1].isdigit():
            P = int(f[1])
        elif r.startswith('[1]'):
            continue                          # a job-status notice ("[1]+ Done ...")
        else:
            rest.append(r)
    return P, rest


def purge(rig):
    """kill -9 everything but init, idle and the interactive shell (pid 3); returns what had to be killed"""
    killed = []
    for _ in range(3):
        extra = [x for x in rig.ps() if x[0] > 3]
        if not extra:
            break
        for x in sorted(extra, reverse=True):
            rig.run('kill -9 %d' % x[0])
            killed.append(x)
        try:
            rig.run('wait', max_steps=2000)
        except S.DriverHang:
            pass
    return killed


def kill_row(rig, pid):
    """-> True if the kill reached a live process"""
    o = rig.run('kill %d' % pid)
    return not any('no such' in r or 'not found' in r or 'kill:' in r for r in o)


def launch(rig, mode, prefix=''):
    o = rig.run('sh -c "%sgrep -E x %s; echo st=\\$?" > O 2> E &' % (prefix, mode))
    for r in o:
        if r.startswith('[1]'):
            return int(r.split()[1])
    raise RuntimeError('no job line: %r' % o)


def finish(rig, limit=3000):
    """wait for the job; returns (status line or None, leftovers)"""
    try:
        rig.run('wait', max_steps=limit)
    except S.DriverHang:
        return None
    o = rig.run('cat O')
    st = [r for r in o if r.startswith('st=')]
    rig.last_o = o
    return st[0] if st else None


def term_rows():
    # a hostub padded with 24 KB of zeros: the loader reads the whole file, so spawn takes ~1 M cycles and the
    # 'TERM while spawn is in flight' window is wide enough to sweep
    rig = Rig(egrep=hb('hostub') + b'\0' * 44000)
    try:
        bad = []
        # S1/S2: SLEEP child, TERM aimed at the wrapper (pid P+1) every 10,000 cycles across the whole start-up
        # window. A kill that finds no such process (the wrapper does not exist yet) is not a row; of the rest,
        # the child's own output shows the phase: no "A:" line = TERM landed before the child ran (S1: the
        # signal was HELD while spawn was in flight), "A:" present = the wrapper was waiting (S2).
        missed = before = waiting = 0
        for n in range(0, 16):
            # which pid does the wrapper have? A transient command typed at the same place takes the lowest free
            # pid; the layout depends only on whether the wrapper exists by then, so a `ps` probe with the same
            # delay answers for the `kill` (the emulator is deterministic): wrapper P+1 if it exists, else P+2.
            P, o = chain(rig, 'SLEEP', n, 'ps')
            ps_rows = [r.split(None, 4) for r in o]
            W = None
            for f in ps_rows:
                if len(f) >= 5 and f[0].isdigit() and f[4].startswith('grep'):
                    W = int(f[0])
            W = W or P + 2
            purge(rig)
            P, o = chain(rig, 'SLEEP', n, 'kill %d' % W)
            if any('no such' in r for r in o):
                missed += 1
                purge(rig)
                continue
            st = finish(rig)
            extra = clean(rig) if st else ['hang']
            if st == 'st=143' and not extra:
                if any(r.startswith('A:') for r in rig.last_o):
                    waiting += 1
                else:
                    before += 1
            else:
                bad.append((n, st, extra))
                purge(rig)
        print('   sweep: missed %d, held-across-spawn %d, waiting %d, bad %d' % (missed, before, waiting, len(bad)))
        check('TERM at the wrapper: 143, nothing left', bad, [])
        check('  ... TERM landed while WAITING on the child (rows)', waiting >= 5, True)
        check('  ... TERM landed BEFORE the child ran (held across spawn)', before >= 1, True)
        # S3 and the races: a child that exits by itself after ~2 s; TERM swept across that moment
        out143 = out5 = 0
        bad = []
        for d in list(range(1_000_000, 2_400_000, 50_000)):
            P = launch(rig, 'NAP')
            rig.step(d)
            probe = [x for x in rig.ps() if x[2] == P and x[3].startswith('grep')]
            hit = bool(probe) and kill_row(rig, probe[0][0])        # (a gone wrapper = the child already exited)
            st = finish(rig)
            extra = clean(rig) if st else ['hang']
            if st == 'st=143':
                out143 += 1
            elif st == 'st=5':
                out5 += 1
            else:
                bad.append((d, st))
            if extra:
                bad.append((d, st, extra))
                purge(rig)
        check('TERM racing child exit: 143 or 5, nothing left', bad, [])
        check('  ... and the sweep crossed both regimes', (out143 > 0, out5 > 0), (True, True))
        def kill_wrapper(sig):
            """signal the wrapper by the pid `ps` shows (never a guessed P+n); False if there is none"""
            w = [x for x in rig.ps() if x[3].startswith('grep')]
            if len(w) != 1:
                return False
            rig.run('kill -%d %d' % (sig, w[0][0]))
            return True

        def reap_all():
            for x in rig.ps():
                if x[3].split()[0] in ('grep', 'egrep'):
                    rig.run('kill -9 %d' % x[0])
            finish(rig)

        # CONTROL for the two ignore rows: with no trap, the very same kill ends the wrapper (143). Without it a
        # wrong pid would leave both rows green for the wrong reason (found by the H2/H3 sabotage teeth).
        launch(rig, 'SLEEP')
        rig.step(900_000)
        hit = kill_wrapper(15)
        rig.step(600_000)
        st = finish(rig)
        check('TERM-ignored control: with no trap the same kill ends the wrapper (143)', (hit, st), (True, 'st=143'))
        reap_all()
        # TERM ignored by the parent: the wrapper must NOT terminate and the child must inherit the IGN
        launch(rig, 'SLEEP', "trap '' 15; ")
        rig.step(900_000)
        hit = kill_wrapper(15)
        rig.step(600_000)
        alive = [x[3].split()[0] for x in rig.ps()]
        # ... and the CHILD itself must have inherited the ignore (H3 sabotage: the IGN was not restored before
        # the spawn, so the child started with the default action; the wrapper-only kill above cannot see that)
        ch = [x for x in rig.ps() if x[3].startswith('egrep')]
        if len(ch) == 1:
            rig.run('kill -15 %d' % ch[0][0])
            rig.step(300_000)
        alive2 = [x[3].split()[0] for x in rig.ps()]
        check('TERM-ignored parent: wrapper and child both survive',
              (hit, 'grep' in alive, 'egrep' in alive, len(ch), 'egrep' in alive2),
              (True, True, True, 1, True))
        reap_all()
        # INT inherited-ignore
        launch(rig, 'SLEEP', "trap '' 2; ")
        rig.step(900_000)
        hit = kill_wrapper(2)
        rig.step(600_000)
        alive = [x[3].split()[0] for x in rig.ps()]
        check('INT-ignored parent: the child inherits the ignore', (hit, 'grep' in alive, 'egrep' in alive),
              (True, True, True))
        reap_all()
        check('after the TERM/INT rows: nothing left', clean(rig), [])
    finally:
        rig.close()


def term_spawnfail_rows():
    rig = Rig(egrep=None)
    try:
        rig.run('rm /bin/egrep')
        bad = []
        sts = set()
        # NOTE (measured 2026-11-09, scripts/teeth_grep_handoff.py H8): a refused spawn completes within ~500 cycles of
        # the wrapper existing, so no timed kill reaches the branch that keeps a TERM held across the failure; this row
        # holds that a TERM around a failing spawn never hangs, leaks or changes the status class -- not that branch.
        for d in (0, 20_000, 60_000, 120_000, 200_000, 300_000, 450_000):
            P = launch(rig, 'x')
            rig.step(d)
            hit = kill_row(rig, P + 1)
            st = finish(rig)
            sts.add(st)
            extra = clean(rig) if st else ['hang']
            if st not in ('st=127', 'st=143') or extra:
                bad.append((d, st, extra))
                purge(rig)
        check('TERM racing spawn failure: 127 or 143, nothing left', bad, [])
    finally:
        rig.close()


if __name__ == '__main__':
    which = sys.argv[1:] or ['static', 'missing', 'term', 'spawnfail']
    if 'static' in which:
        static_rows()
    if 'missing' in which:
        missing_rows()
    if 'term' in which:
        term_rows()
    if 'spawnfail' in which:
        term_spawnfail_rows()
    ran = [c for c, _k in CATEGORIES if SEEN[c]]
    for c in ran:
        print(('FAIL %s (%d)' % (c, CATFAIL[c])) if CATFAIL[c] else 'PASS %s' % c)
    if len(sys.argv) == 1:       # the whole gate: every category must have been exercised
        for c, _k in CATEGORIES:
            if not SEEN[c]:
                FAILS.append('category %s ran no rows' % c)
    bad = [c for c in ran if CATFAIL[c]]
    print('[check-grep-handoff] %s: %d of %d categories%s' % (
        'FAIL' if FAILS else 'PASS', len(bad), len(ran), (': ' + ' '.join(bad)) if bad else ''))
    print('RED' if FAILS else 'GREEN', len(FAILS), FAILS)
    sys.exit(1 if FAILS else 0)
