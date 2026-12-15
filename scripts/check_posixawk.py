#!/usr/bin/env python3
r"""check_posixawk.py -- `make check-posixawk`: the POSIX awk constructs
maux's awk does not have, held red so the divergence is gated
(docs/POSIX-GAPS.md sec 2, the `awk` row; rows in posixawk_cases.py).

check-awk proves what awk DOES (703 rows byte-exact against Kernighan's awk;
its refusal rows pass BECAUSE awk refuses).  This gate says the same
refusals out loud as POSIX gaps: every GAP row is a program POSIX requires
and the host awk runs, and it must stay RED -- status 2, empty stdout, a
diagnostic naming the construct.  A gap that starts passing is an error to
be retired by a human (the row and the POSIX-GAPS row), never absorbed; a
gap that fails some OTHER way is red for the wrong reason and also an
error.  CONTROL rows equal the oracle, so the rig is shown able to go green.

The machine side is check_awk.py's (staged with a2til on a copy of
build/awk.po, one boot per batch, each case typed at the shell prompt and
its stdout/stderr/status read back); this file adds only the verdict.

    check_posixawk.py            all rows
    check_posixawk.py --selftest the verdict function and the coverage rule,
                                 no machine (also run first by every run)
    check_posixawk.py NAME ...   only these rows

Summary line (read by posix_scoreboard.py):
    [check-posixawk] TOTAL <controls passing>/<rows> (<n> known gaps
    required to stay red)
Exit 0 green, 1 red or a gap closed, 2 rig problem.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import awk_oracle  # noqa: E402
import posixawk_cases as PC  # noqa: E402

ROOT = os.path.dirname(HERE)
AWK1 = os.path.join(ROOT, 'docs', 'man', 'awk.1')

#: words of awk.1's REFUSED section that name no construct of their own
#: (they qualify another word: "`|' in print and printf")
SKIP_NONE = ()


def refused_words(text):
    """The words set in .B / .BR / .I on the lines of awk.1's REFUSED
    section: getline, print, printf, system, close, rand, srand, exp, log,
    sin, cos, atan2, ENVIRON, nextfile, RS."""
    m = re.search(r'^\.SH REFUSED\n(.*?)^\.SH ', text, re.S | re.M)
    if not m:
        return None
    words = set()
    for ln in m.group(1).splitlines():
        mm = re.match(r'^\.(?:B|BR|I|IR)\s+(.*)$', ln)
        if mm:
            words.update(re.findall(r'[A-Za-z][A-Za-z0-9_]*',
                                    mm.group(1)))
    return words


def uncovered(gaps, words):
    have = set()
    for g in gaps:
        have.update(g['covers'])
    return sorted(set(words) - have)


def verdict(case, exp, got):
    """-> (state, detail).  state: ok | red | closed | wrong.
    ok     a control equals the oracle
    red    a gap refused as declared
    closed a gap now equals the oracle (retire it)
    wrong  everything else"""
    same = got['stdout'] == exp['stdout'] and got['rc'] == exp['rc']
    if case['kind'] == 'control':
        if same:
            return 'ok', ''
        return 'wrong', ('control differs from the oracle: want rc=%r '
                         'stdout=%r, got rc=%r stdout=%r stderr=%r'
                         % (exp['rc'], exp['stdout'][:120], got['rc'],
                            got['stdout'][:120],
                            got.get('stderr', '')[:120]))
    if exp['rc'] != 0 or not exp['stdout']:
        return 'wrong', ('the oracle does not run the construct (rc=%r '
                         'stdout=%r): the row proves nothing'
                         % (exp['rc'], exp['stdout'][:60]))
    if same:
        return 'closed', ('maux now gives the oracle\'s answer %r -- '
                          'retire this row and the POSIX-GAPS sec 2 awk '
                          'row' % got['stdout'][:80])
    bad = []
    if got['rc'] != 2:
        bad.append('status %r, not the refusal 2' % got['rc'])
    if got['stdout'] != b'':
        bad.append('stdout %r, not empty' % got['stdout'][:80])
    if case['msg'] not in got.get('stderr', ''):
        bad.append('stderr %r does not name %r'
                   % (got.get('stderr', '')[:120], case['msg']))
    if bad:
        return 'wrong', 'red for the wrong reason: ' + '; '.join(bad)
    return 'red', ''


def selftest():
    """The verdict and the coverage rule can each be made to fail."""
    gap = dict(PC.GAPS[0])
    ctl = dict(PC.CONTROLS[0])
    exp = {'stdout': b'2\n', 'rc': 0}
    refused = {'stdout': b'', 'rc': 2,
               'stderr': 'awk: %s is not supported by this awk\n'
               % gap['msg']}
    plan = [
        ('a refusal is red', gap, exp, refused, 'red'),
        ('a gap that now passes is closed', gap, exp,
         {'stdout': b'2\n', 'rc': 0, 'stderr': ''}, 'closed'),
        ('another status is wrong', gap, exp,
         dict(refused, rc=1), 'wrong'),
        ('output before the refusal is wrong', gap, exp,
         dict(refused, stdout=b'x\n'), 'wrong'),
        ('a refusal naming something else is wrong', gap, exp,
         dict(refused, stderr='awk: boom\n'), 'wrong'),
        ('an oracle that fails proves nothing', gap,
         {'stdout': b'', 'rc': 2}, refused, 'wrong'),
        ('a control that matches is ok', ctl, exp,
         {'stdout': b'2\n', 'rc': 0, 'stderr': ''}, 'ok'),
        ('a control that differs is wrong', ctl, exp, refused, 'wrong'),
    ]
    bad = []
    for label, case, e, g, want in plan:
        got, _ = verdict(case, e, g)
        if got != want:
            bad.append('%s: verdict %s, want %s' % (label, got, want))
    # the coverage rule: dropping the rand/srand row must be seen
    words = {'srand', 'rand', 'getline'}
    if uncovered(PC.GAPS, words):
        bad.append('selftest words uncovered by the real rows: %s'
                   % uncovered(PC.GAPS, words))
    cut = [g for g in PC.GAPS if 'srand' not in g['covers']]
    if uncovered(cut, words) != ['rand', 'srand']:
        bad.append('dropping the rand/srand row was not reported: %s'
                   % uncovered(cut, words))
    if refused_words('.SH REFUSED\n.B zork\n.BR quux ,\n.SH FILES\n') \
            != {'zork', 'quux'}:
        bad.append('refused_words misparses .B/.BR lines')
    # the oracle guard: mawk (the box's awk) and a missing binary are rig
    # problems, the macOS awk is not
    for label, kw, want_problem in (
            ('mawk is refused', dict(banner='mawk 1.3.4 20200120'), True),
            ('an empty banner is refused', dict(banner=''), True),
            ('a missing binary is refused', dict(host_awk='/nonexistent'),
             True),
            ('Kernighan 20200816 is accepted',
             dict(banner='awk version 20200816'), False)):
        if bool(awk_oracle.oracle_problem(**kw)) != want_problem:
            bad.append('oracle guard: %s' % label)
    for g in PC.GAPS:
        if g['cls'] not in ('NOT-YET', 'PERMANENT'):
            bad.append('%s: class %r' % (g['name'], g['cls']))
    names = [c['name'] for c in PC.GAPS + PC.CONTROLS]
    if len(set(names)) != len(names):
        bad.append('row names are not unique')
    bad += awk_oracle.scratch_selftest_ok('posixawk')
    for b in bad:
        print('[check-posixawk] SELFTEST FAIL: %s' % b, file=sys.stderr)
    if not bad:
        print('[check-posixawk] selftest ok: %d verdict plants, the '
              'coverage rule, the man-page parse, the scratch roots' % len(plan))
    return not bad


def coverage_ok():
    try:
        text = open(AWK1).read()
    except OSError as e:
        print('[check-posixawk] ERROR: %s' % e, file=sys.stderr)
        return False
    words = refused_words(text)
    if not words:
        print('[check-posixawk] ERROR: docs/man/awk.1 has no REFUSED '
              'section to cover', file=sys.stderr)
        return False
    miss = uncovered(PC.GAPS, words)
    if miss:
        print('[check-posixawk] FAIL: awk.1 REFUSED names %s with no held-'
              'red row (add one to posixawk_cases.py, covers=[...])'
              % ', '.join(miss), file=sys.stderr)
        return False
    return True


def main(argv):
    if '--selftest' in argv:
        return 0 if selftest() else 1
    if not selftest() or not coverage_ok():
        return 1
    # the machine: check_awk's staging, boot and read-back
    # its own scratch directory: check_awk names its boot images grp_N.po under
    # AWK_SCRATCH, and the sweep runs gates side by side
    os.environ.setdefault('AWK_SCRATCH',
                          awk_oracle.scratch_root('posixawk', environ={}))
    import check_awk as A
    prob = A.setup_oracle()
    if prob:
        print('[check-posixawk] ERROR: %s' % prob, file=sys.stderr)
        return 2
    sel = set(a for a in argv if not a.startswith('--'))
    rows = [c for c in PC.CONTROLS + PC.GAPS if not sel or c['name'] in sel]
    if not os.path.exists(A.DISK):
        print('error: %s not found -- run make awk-image first' % A.DISK,
              file=sys.stderr)
        return 2
    os.makedirs(A.SCRATCH, exist_ok=True)
    env = dict(os.environ)
    env['VERILOGAPPLE_ROMS'] = A.ROMS_DIR
    batches = [rows[i:i + A.BATCH] for i in range(0, len(rows), A.BATCH)]
    ngap = len([c for c in rows if c['kind'] == 'gap'])
    nctl = len(rows) - ngap
    print('[check-posixawk] %d rows (%d controls, %d gaps) vs %s, %d boot '
          'groups' % (len(rows), nctl, ngap, A.HOST_AWK, len(batches)))
    count = {'ok': 0, 'red': 0}
    problems = []
    errors = []
    for idx, batch in enumerate(batches):
        res = A.process_batch(env, batch, idx)
        if any(h for _, _, h in res):
            print('[check-posixawk] harness trouble in group %d; retrying '
                  'once' % (idx + 1), file=sys.stderr)
            res = A.process_batch(env, batch, idx)
        for case, got, herr in res:
            label = '%s/%s' % (case['group'], case['name'])
            if herr:
                errors.append((label, herr))
                continue
            try:
                exp = A.oracle(case)
            except Exception as e:  # noqa: BLE001
                errors.append((label, 'oracle: %s' % e))
                continue
            state, why = verdict(case, exp, got)
            if state in count:
                count[state] += 1
                tag = 'ok  ' if state == 'ok' else 'RED '
                extra = ('' if state == 'ok' else ' [%s] %s'
                         % (case['cls'], case['spec'][:70]))
                print('[check-posixawk] %s %s%s' % (tag, label, extra))
            else:
                problems.append((label, state, why))
                print('[check-posixawk] FAIL %s (%s): %s'
                      % (label, state, why), file=sys.stderr)
    print()
    if errors:
        print('[check-posixawk] ERROR: %d row(s) could not be judged (rig '
              'failure, not a verdict):' % len(errors), file=sys.stderr)
        for label, why in errors:
            print('  %s: %s' % (label, why[:300]), file=sys.stderr)
        return 2
    print('[check-posixawk] TOTAL %d/%d (%d known gaps required to stay '
          'red)' % (count['ok'], len(rows), ngap))
    A.SC.settle('check-posixawk', A.SCRATCH, A.MADE, not problems)
    if problems:
        print('[check-posixawk] FAIL: %d row(s):' % len(problems),
              file=sys.stderr)
        for label, state, why in problems:
            print('  %s (%s): %s' % (label, state, why[:400]),
                  file=sys.stderr)
        return 1
    print('[check-posixawk] PASS: %d/%d controls equal the host awk, '
          '%d/%d known gaps stayed red' % (count['ok'], nctl,
                                           count['red'], ngap))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
