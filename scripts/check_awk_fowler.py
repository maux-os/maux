#!/usr/bin/env python3
r"""check_awk_fowler.py -- `make check-awk-fowler`: the Fowler ERE rows, run
through awk ITSELF (docs/AWK-NOTES.md sec 2 measured them through sed with
a host-side translator, spikes/awk-phase0/ere_fowler.py; this gate runs the
real front end in the real awk, on the machine).

THE ROWS are the extended-RE rows (flag E) of Glenn Fowler's AT&T corpus in
vendor/fowler (basic.dat, nullsubexpr.dat, repetition.dat; `make
vendor-fowler` fetches them).  Each is a regex and a subject; awk has no
captures, so the question is the overall span: every row is the program

    NR == 1 { re = $0; next }  NR == 2 { s = $0 }
    END { if (match(s, re)) print RSTART, RLENGTH; else print 0, -1 }

with the regex on line 1 and the subject on line 2 of the input file, so
no row ever passes through awk's string-literal escapes.

THE VERDICT is the host awk's, byte for byte (the oracle is Kernighan's awk
20200816, awk_oracle.py), not the corpus's own expectation:

  pass      stdout and status equal the oracle's
  refused   awk refused the regex: status 2, nothing on stdout, a diagnostic
            of the documented regex refusals (docs/man/awk.1 REFUSED).  Every
            refused row is DECLARED in scripts/awk_fowler_refused.txt (file,
            regex, subject, class) and COUNTED; the set must equal the
            ledger exactly.  A refusal not in the ledger, or a ledger row that
            now matches, is a failure -- never an edit.
  oracle-rejects  the host awk itself exits non-zero on the regex: nothing
            to compare; counted
  FAIL      anything else.  A failing row is a STOP-AND-ASK: it is awk
            disagreeing with Kernighan's, and the fix is in awk or in a
            decision, not in this file's expectations.

Not run, and counted: the corpus's regcomp-error rows (a garbage regex is not
a span), rows with a newline/NUL/8-bit byte (not one maux text line), the
`mode flag` rows (case folding etc.), and rows past awk's 255-character
record.  Printed with the counts.

    check_awk_fowler.py                  every row, then the ledger check
    check_awk_fowler.py ID ...           these rows only (the teeth's way;
                                         no ledger check)
    check_awk_fowler.py --record         full run; with no FAIL, (re)write
                                         scripts/awk_fowler_refused.txt
    check_awk_fowler.py --list           no machine: the row counts, and
                                         the lint (ids unique, rows fit)
    check_awk_fowler.py --selftest       no machine: the verdict and ledger
                                         logic, each made to fail

Why its own lane and not rows in check-awk: it needs the fetched, gitignored
vendor/fowler (check-awk needs nothing fetched), and it is ~300 more awk runs
on the machine (~30 boot groups; check-awk's 703 rows are ~70), so folding it
in would near-double the gate that guards every awk edit.

Exit 0 green, 1 a row failed or the ledger disagrees, 2 rig problem (no
machine image, a wrong oracle, no ledger yet, the vendor files missing).
"""
import json
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import awk_oracle  # noqa: E402

ROOT = os.path.dirname(HERE)
LEDGER = os.path.join(HERE, 'awk_fowler_refused.txt')
FILES = ('basic.dat', 'nullsubexpr.dat', 'repetition.dat')
LIMIT = 255                       # awk's record/string limit

PROG = ('NR == 1 { re = $0; next }\n'
        'NR == 2 { s = $0 }\n'
        'END { if (match(s, re)) print RSTART, RLENGTH; '
        'else print 0, -1 }\n')

#: the regex refusals awk makes (src/awk/awk8.pla refuse(...); awk.1 REFUSED)
REFUSALS = (
    'a regex with more than 8 alternatives',
    'a quantified group of several alternatives',
    'too many [:classes:] in one bracket',
    'a very large bracket expression',
    'a regex nested over 8 deep',
    'a regex with ^ inside an alternative',
    'a regex with $ inside an alternative',
    'a regex with over 6 repetition operators',
    'a counted repeat of a group that may match empty',
)
REFUSAL_RE = re.compile(r'^awk: (.+) is not supported by this awk$', re.M)


def load_rows():
    """-> (rows, notrun): rows are case dicts for check_awk's machinery;
    notrun is {reason: count}.  Needs vendor/fowler."""
    import check_fowler as F
    rows, notrun = [], {}

    def note(why):
        notrun[why] = notrun.get(why, 0) + 1
    for fn in FILES:
        path = os.path.join(F.CORPUS, fn)
        if not os.path.exists(path):
            raise FileNotFoundError(path)
        cases, skipped = F.load_fowler(path, 'E')
        for _, why in skipped:
            note('skipped: ' + why.split(' ')[0] + (' flag' if why.startswith('mode') else ''))
        for c in cases:
            if c.kind == 'error':
                note('regcomp-error row (no span to compare)')
                continue
            if len(c.regex) > LIMIT or len(c.string) > LIMIT:
                note('past awk\'s %d-character record' % LIMIT)
                continue
            rid = '%s:%s' % (fn, c.name)
            rows.append(dict(
                group='fowler', name=rid, prog=PROG,
                inp=c.regex + '\n' + c.string + '\n', args=[], files={},
                results=[], refuse=False, foreign=False, argv=[],
                noinput=False, hand=None, msg=None, either=None,
                ovlhack=None, regex=c.regex, string=c.string, file=fn,
                expect=c.match if c.kind == 'match' else None))
    return rows, notrun


def judge(exp, got):
    """-> (state, detail): pass | refused | oracle-rejects | FAIL."""
    if exp['rc'] != 0:
        return 'oracle-rejects', ''
    m = REFUSAL_RE.search(got.get('stderr', ''))
    if got['rc'] == 2 and got['stdout'] == b'' and m:
        if m.group(1) in REFUSALS:
            return 'refused', m.group(1)
        return 'FAIL', ('refused for a reason that is not a regex refusal '
                        'awk.1 lists: %r' % m.group(1))
    if got['rc'] == exp['rc'] and got['stdout'] == exp['stdout']:
        return 'pass', ''
    return 'FAIL', ('want rc=%r stdout=%r, got rc=%r stdout=%r stderr=%r'
                    % (exp['rc'], exp['stdout'][:60], got['rc'],
                       got['stdout'][:60], got.get('stderr', '')[:100]))


def key(row):
    return (row['file'], row['regex'], row['string'])


def read_ledger(path=LEDGER):
    """{(file, regex, string): class}, or None when never recorded."""
    if not os.path.exists(path):
        return None
    led = {}
    for ln in open(path, encoding='ascii'):
        if ln.strip() and not ln.startswith('#'):
            f, r, s, c = json.loads(ln)
            led[(f, r, s)] = c
    return led


def write_ledger(refused, path=LEDGER):
    with open(path, 'w', encoding='ascii') as fh:
        fh.write('# scripts/awk_fowler_refused.txt -- the Fowler ERE rows awk '
                 'REFUSES, by name\n# (check_awk_fowler.py; one JSON line '
                 'per row: file, regex, subject, refusal).\n# Written by '
                 '`check_awk_fowler.py --record` from a run with no failing '
                 'row; a change\n# to it is reviewed like a change to awk '
                 'itself (docs/AWK-LAND-NOTES.md).\n')
        for k in sorted(refused):
            fh.write(json.dumps(list(k) + [refused[k]], ensure_ascii=True)
                     + '\n')


def ledger_problems(refused, ledger):
    """Observed refusals {key: class} against the ledger -> list of why."""
    p = []
    for k in sorted(set(refused) - set(ledger)):
        p.append('refused but not in the ledger: %s /%s/ on %r (%s)'
                 % (k + (refused[k],)))
    for k in sorted(set(ledger) - set(refused)):
        p.append('in the ledger but no longer refused: %s /%s/ on %r -- it '
                 'now runs (or fails); retire the line by hand' % k)
    for k in sorted(set(refused) & set(ledger)):
        if refused[k] != ledger[k]:
            p.append('refusal changed: %s /%s/ on %r: was %r, now %r'
                     % (k + (ledger[k], refused[k])))
    return p


def selftest():
    bad = []
    exp = {'stdout': b'1 2\n', 'rc': 0}
    ref = {'stdout': b'', 'rc': 2, 'stderr': 'awk: a quantified group of '
           'several alternatives is not supported by this awk\n'}
    plan = [
        ('equal output passes', exp, {'stdout': b'1 2\n', 'rc': 0,
                                      'stderr': ''}, 'pass'),
        ('a different span fails', exp, {'stdout': b'1 3\n', 'rc': 0,
                                         'stderr': ''}, 'FAIL'),
        ('a listed refusal is refused', exp, ref, 'refused'),
        ('a refusal naming something else fails', exp,
         dict(ref, stderr='awk: getline is not supported by this awk\n'),
         'FAIL'),
        ('status 2 with output fails', exp, dict(ref, stdout=b'0 -1\n'),
         'FAIL'),
        ('a crash fails', exp, {'stdout': b'', 'rc': 1, 'stderr': 'boom'},
         'FAIL'),
        ('an oracle that rejects is counted', {'stdout': b'', 'rc': 2}, ref,
         'oracle-rejects'),
    ]
    for label, e, g, want in plan:
        got = judge(e, g)[0]
        if got != want:
            bad.append('%s: %s, want %s' % (label, got, want))
    k1, k2 = ('basic.dat', 'a|b*', 'x'), ('basic.dat', '(a|bc)*', 'y')
    cls = 'a quantified group of several alternatives'
    led = {k1: cls}
    for label, obs, want in (
            ('equal sets agree', {k1: cls}, 0),
            ('a new refusal is reported', {k1: cls, k2: cls}, 1),
            ('a closed refusal is reported', {}, 1),
            ('a changed class is reported', {k1: 'a regex nested over 8 '
                                            'deep'}, 1)):
        if len(ledger_problems(obs, led)) != want:
            bad.append('ledger: %s' % label)
    with tempfile.TemporaryDirectory() as d:
        pth = os.path.join(d, 'l')
        write_ledger({k1: cls, k2: cls}, pth)
        if read_ledger(pth) != {k1: cls, k2: cls}:
            bad.append('ledger does not round-trip')
        if read_ledger(os.path.join(d, 'none')) is not None:
            bad.append('a missing ledger must read as None (unrecorded)')
    # the refusal list is the source's: every message the table names must
    # be a refuse("...") of awk8.pla, so a reworded diagnostic is seen here
    try:
        src = open(os.path.join(ROOT, 'src', 'awk', 'awk8.pla')).read()
        have = set(re.findall(r'refuse\("([^"]+)"\)', src))
        for r in REFUSALS:
            if r not in have:
                bad.append('REFUSALS names %r, which awk8.pla no longer '
                           'says' % r)
        for r in sorted(have - set(REFUSALS)):
            bad.append('awk8.pla refuses %r, which REFUSALS lacks' % r)
    except OSError as e:
        bad.append('cannot read awk8.pla: %s' % e)
    bad += awk_oracle.scratch_selftest_ok('awkfowler')
    for b in bad:
        print('[check-awk-fowler] SELFTEST FAIL: %s' % b, file=sys.stderr)
    if not bad:
        print('[check-awk-fowler] selftest ok: %d verdict plants, 4 ledger '
              'plants, the ledger round-trip, the refusal list against '
              'awk8.pla' % len(plan))
    return not bad


def lint(rows, notrun):
    ids = [r['name'] for r in rows]
    bad = []
    if len(set(ids)) != len(ids):
        bad.append('row ids are not unique')
    for r in rows:
        if not r['regex'] and not r['string']:
            continue
    print('[check-awk-fowler] %d rows to run through awk; not run: %s'
          % (len(rows), '; '.join('%s x%d' % (k, v) for k, v in
                                  sorted(notrun.items())) or 'none'))
    for b in bad:
        print('[check-awk-fowler] LINT: %s' % b, file=sys.stderr)
    return not bad


def main(argv):
    if '--selftest' in argv:
        return 0 if selftest() else 1
    flags = [a for a in argv if a.startswith('--')]
    sel = set(a for a in argv if not a.startswith('--'))
    if not selftest():
        return 1
    try:
        rows, notrun = load_rows()
    except FileNotFoundError as e:
        print('[check-awk-fowler] ERROR: %s missing -- make vendor-fowler'
              % e, file=sys.stderr)
        return 2
    if not lint(rows, notrun):
        return 1
    if '--list' in flags:
        return 0
    full = not sel
    if sel:
        unknown = sel - {r['name'] for r in rows}
        if unknown:
            print('[check-awk-fowler] ERROR: no such row(s) %s'
                  % sorted(unknown), file=sys.stderr)
            return 2
        rows = [r for r in rows if r['name'] in sel]
    ledger = read_ledger()
    if full and '--record' not in flags and ledger is None:
        print('[check-awk-fowler] ERROR: scripts/awk_fowler_refused.txt does '
              'not exist -- the refused set has never been recorded. Run '
              '`python3 scripts/check_awk_fowler.py --record` on the machine, '
              'read the diff, commit it.', file=sys.stderr)
        return 2
    os.environ.setdefault('AWK_SCRATCH',
                          awk_oracle.scratch_root('awkfowler', environ={}))
    import check_awk as A
    prob = A.setup_oracle()
    if prob:
        print('[check-awk-fowler] ERROR: %s' % prob, file=sys.stderr)
        return 2
    if not os.path.exists(A.DISK):
        print('[check-awk-fowler] ERROR: %s missing -- make awk-image'
              % A.DISK, file=sys.stderr)
        return 2
    os.makedirs(A.SCRATCH, exist_ok=True)
    env = dict(os.environ)
    env['VERILOGAPPLE_ROMS'] = A.ROMS_DIR
    batches = [rows[i:i + A.BATCH] for i in range(0, len(rows), A.BATCH)]
    print('[check-awk-fowler] %d rows vs %s, %d boot groups'
          % (len(rows), A.HOST_AWK, len(batches)), flush=True)
    count = {'pass': 0, 'refused': 0, 'oracle-rejects': 0, 'FAIL': 0}
    refused, fails, errors = {}, [], []
    for idx, batch in enumerate(batches):
        res = A.process_batch(env, batch, idx)
        if any(h for _, _, h in res):
            print('[check-awk-fowler] harness trouble in group %d; retrying '
                  'once' % (idx + 1), file=sys.stderr)
            res = A.process_batch(env, batch, idx)
        for case, got, herr in res:
            rid = case['name']
            if herr:
                errors.append((rid, herr))
                continue
            try:
                exp = A.oracle(case)
            except Exception as e:  # noqa: BLE001
                errors.append((rid, 'oracle: %s' % e))
                continue
            state, why = judge(exp, got)
            count[state] += 1
            if state == 'refused':
                refused[key(case)] = why
            if state == 'FAIL':
                fails.append((rid, why))
                print('[check-awk-fowler] %s: FAIL' % rid)
            else:
                print('[check-awk-fowler] %s: PASS' % rid)
    print()
    if errors:
        print('[check-awk-fowler] ERROR: %d row(s) could not be judged (rig '
              'failure, not a verdict):' % len(errors), file=sys.stderr)
        for rid, why in errors:
            print('  %s: %s' % (rid, why[:300]), file=sys.stderr)
        return 2
    A.SC.settle('check-awk-fowler', A.SCRATCH, A.MADE, not fails)
    kinds = {}
    for v in refused.values():
        kinds[v] = kinds.get(v, 0) + 1
    summary = ('%d rows: %d match the oracle, %d refused (%s), %d oracle '
               'rejects, %d FAILED; not run: %s'
               % (len(rows), count['pass'], count['refused'],
                  '; '.join('%s x%d' % kv for kv in sorted(kinds.items()))
                  or 'none', count['oracle-rejects'], count['FAIL'],
                  '; '.join('%s x%d' % kv for kv in sorted(notrun.items()))
                  or 'none'))
    print('[check-awk-fowler] ' + summary)
    if fails:
        print('[check-awk-fowler] FAIL: %d row(s) differ from the oracle -- '
              'STOP AND ASK, do not edit an expectation:' % len(fails),
              file=sys.stderr)
        for rid, why in fails:
            print('  - %s: %s' % (rid, why[:400]), file=sys.stderr)
        return 1
    if '--record' in flags:
        if not full:
            print('[check-awk-fowler] ERROR: --record needs the full run',
                  file=sys.stderr)
            return 2
        write_ledger(refused)
        print('[check-awk-fowler] recorded %d refused row(s) in %s -- read '
              'the diff' % (len(refused), LEDGER))
        return 0
    if full:
        probs = ledger_problems(refused, ledger)
        if probs:
            print('[check-awk-fowler] FAIL: the refused set is not the '
                  'ledger:', file=sys.stderr)
            for x in probs:
                print('  - %s' % x.replace(':', ' |', 1), file=sys.stderr)
            return 1
    print('[check-awk-fowler] PASS: ' + summary)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
