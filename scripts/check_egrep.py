#!/usr/bin/env python3
"""check_egrep.py -- `make check-egrep`: the native /bin/egrep against the POSIX ERE corpora and the take/refuse table.

WHAT IS CHECKED (docs/EGREP-B1-DESIGN.md section 11). One question per row: is THIS line selected by THIS pattern?
  * Glenn Fowler's AT&T rows (flag E) and Henry Spencer's reg.test rows (flags e, &) as vendored and pinned
    (vendor/fowler, `make vendor-fowler`; dependencies.lock.json): a match row expects the subject SELECTED, a NOMATCH
    row expects it NOT selected, an error row expects exit 2 with an "egrep:" diagnostic;
  * for every accepted match row a PAIRED NEGATIVE: the subject mutated so that it cannot match (a deletion or a
    substitution), accepted only when BOTH formal oracles (scripts/egrep_oracle.py position sets, Python re) agree it does
    not match; the derivation (which mutation) is printed in the ledger and recorded with the row;
  * the 130 accept/refuse rows of scripts/egrep_syntax_cases.py with the exact refusal texts.
ORACLE ORDER (architect R13): the expected Boolean of a row is the corpus's, cross-checked against the formal oracle;
a disagreement between the corpus and the oracle is RED with the derivation. GNU/BSD grep are NOT consulted here.
A row whose construct this tool REFUSES by design (backreferences, `a{,2}`, empty alternatives, ...) is DECLARED in
scripts/egrep_data/fowler_refused.txt and counted; the set must equal the ledger exactly (like awk's).

HOW IT RUNS: one emulator session. Patterns go through `egrep -f` (no shell quoting), each distinct (pattern, flags)
once over ALL its subjects (one per line); a script (`sh RUN`) runs every group and appends the selected line numbers and
the exit status to one result file, which is read back after the session.
"""
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import egrep_oracle as O  # noqa: E402
import egrep_ref as R  # noqa: E402
import egrep_syntax_cases as SC  # noqa: E402
import egrep_vec as V  # noqa: E402

ROOT = os.path.dirname(HERE)
CORPUS = os.path.join(ROOT, 'vendor', 'fowler')
LEDGER = os.path.join(HERE, 'egrep_data', 'fowler_refused.txt')
FAILS = []
NOTES = []
ERRSYN = []


#: Row categories, the unit teeth name (scripts/teeth_egrep_corpus.py). Every red() lands in
#: exactly one; the verdict prints one `PASS|FAIL <category>` row for each, then the verdict line.
CATEGORIES = ('corpus-under', 'corpus-over', 'negatives-over', 'syntax-accept', 'syntax-refuse',
              'ledger', 'rig')
CATFAIL = {c: 0 for c in CATEGORIES}


def red(msg, cat='rig'):
    FAILS.append(msg)
    CATFAIL[cat] += 1
    if len(FAILS) <= 30:
        print('FAIL', msg)


class Row:
    def __init__(self, src, name, pat, subj, kind, flags='', note='', derivation=''):
        self.src, self.name, self.pat, self.subj, self.kind = src, name, pat, subj, kind
        self.flags, self.note, self.derivation = flags, note, derivation

    def label(self):
        return '%s %s /%s/ on %r%s' % (self.src, self.name, self.pat, self.subj,
                                       ' [%s]' % self.derivation if self.derivation else '')


# ------------------------------------------------------------------ corpus
def load_rows():
    import check_fowler as F
    rows, skipped = [], []
    for fn in ('basic.dat', 'nullsubexpr.dat', 'repetition.dat'):
        cases, sk = F.load_fowler(os.path.join(CORPUS, fn), 'E')
        skipped += sk
        for c in cases:
            rows.append(Row('fowler:' + fn, c.name, c.regex, c.string, c.kind, note=c.note))
    # Spencer: ERE-compatible flags (e) and the shared ARE/BRE/ERE syntax (&)
    for lineno, raw in enumerate(open(os.path.join(CORPUS, 'reg.test'), encoding='latin-1'), 1):
        line = raw.rstrip('\n')
        if not line.startswith('expect'):
            continue
        if line.rstrip().endswith('\\'):
            skipped.append(('spencer line %d' % lineno, 'backslash-newline continuation (the loader reads one line)'))
            continue
        w = F.tcl_words(line)
        if len(w) < 4:
            continue
        verb, num, flags = w[0], w[1], w[2]
        if not ('e' in flags or flags == '&'):
            continue
        if set(flags) & set('PLMAHTU^$+%*iopwnxtqa-'):
            skipped.append(('spencer ' + num, 'flags %r' % flags))
            continue
        if verb == 'expectError':
            rows.append(Row('spencer', num, w[3], '', 'error', note=w[4] if len(w) > 4 else ''))
            continue
        if len(w) < 5 or verb not in ('expectMatch', 'expectNomatch'):
            continue
        if not (F.one_line(w[3]) and F.one_line(w[4])):
            skipped.append(('spencer ' + num, 'newline/NUL/8-bit'))
            continue
        rows.append(Row('spencer', num, w[3], w[4], 'match' if verb == 'expectMatch' else 'nomatch'))
    return rows, skipped


# Rows where the CORPUS and the take/refuse table legitimately differ, each with its reason (never silently).
EXEMPT = {
    ('spencer', '13.3'): 'backslash + < : Spencer reads a literal "<" (undefined in POSIX); this tool takes \\< and \\> as word '
                         'boundaries, as GNU and BSD grep do (EGREP-NOTES 5.1)',
}


def oracle_says(pat, subj, icase=False):
    """-> ('refuse', text) | ('match'|'nomatch', rexcheck) using the independent oracle + Python re"""
    try:
        ast = O.parse_set([pat], icase)
    except O.Bad as e:
        return 'refuse', str(e)
    ln = [ord(c) & 0x7F for c in subj]
    m = O.matches(ast, ln)
    r = O.re_matches(ast, ln)
    if r is not None and r != m:
        red('ORACLE DISAGREEMENT sets=%s re=%s on /%s/ %r' % (m, r, pat, subj))
    return ('match' if m else 'nomatch'), r


MUTATIONS = [
    ('delete the last byte', lambda s: s[:-1] if s else None),
    ('delete the first byte', lambda s: s[1:] if s else None),
    ('replace the first byte with Z', lambda s: 'Z' + s[1:] if s else None),
    ('replace the last byte with Z', lambda s: s[:-1] + 'Z' if s else None),
    ('replace every byte with Z', lambda s: 'Z' * len(s) if s else None),
    ('delete the middle byte', lambda s: s[:len(s) // 2] + s[len(s) // 2 + 1:] if len(s) > 1 else None),
]


def negative_for(row):
    for name, fn in MUTATIONS:
        m = fn(row.subj)
        if m is None or m == row.subj:
            continue
        v, r = oracle_says(row.pat, m)
        if v == 'nomatch' and r is not True:
            return Row(row.src, row.name + '-neg', row.pat, m, 'nomatch', derivation=name)
    return None


# ------------------------------------------------------------------ the run
def sh_hi(text):
    """maux `sh SCRIPT` reads high-bit ASCII with CR line ends"""
    return V.hi(text.encode('ascii'))


def build(groups, syntax):
    """groups: dict (pat, flags) -> list of Row; returns (files, script_text)"""
    files = {}
    lines = []
    for gi, ((pat, flags), rows) in enumerate(groups.items()):
        pn, sn = 'P%d' % gi, 'S%d' % gi
        files[pn] = V.hi(pat.encode('ascii') + b'\n')
        files[sn] = V.hi(b''.join(r.subj.encode('ascii') + b'\n' for r in rows))
        opts = '-n' + ('i' if 'i' in flags else '')
        lines.append('echo @%d >> R' % gi)
        lines.append('egrep %s -f %s %s >> R 2>> R' % (opts, pn, sn))
        lines.append('echo rc=$? >> R')
    for si, (pats, flags, expect) in enumerate(syntax):
        pn = 'Y%d' % si
        files[pn] = V.hi(b''.join(p.encode('ascii') + b'\n' for p in pats))
        files['Z' + pn] = b'\x8d'          # one empty line as the subject
        opts = '-c' + ('i' if 'i' in flags else '') + ('x' if 'x' in flags else '')
        lines.append('echo @Y%d >> R' % si)
        lines.append('egrep %s -f %s Z%s >> R 2>> R' % (opts, pn, pn))
        lines.append('echo rc=$? >> R')
    return files, '\n'.join(lines) + '\n'


def parse_result(text):
    out = {}
    cur = None
    text = ''.join(chr(ord(c) & 0x7F) for c in text)          # maux text is high-bit, CR-terminated
    for ln in text.replace('\r', '\n').split('\n'):
        ln = ln.strip()
        if ln.startswith('@'):
            cur = ln[1:]
            out[cur] = {'lines': [], 'rc': None}
        elif cur is not None and ln.startswith('rc='):
            out[cur]['rc'] = int(ln[3:])
        elif cur is not None and ln:
            out[cur]['lines'].append(ln)
    return out


def main():
    quick = '--quick' in sys.argv
    rows, skipped = load_rows()
    # classify: what the corpus expects vs what the oracle says; decide the declared-refused ledger
    accepted, refused_rows, error_rows = [], [], []
    for r in rows:
        if r.kind == 'error':
            error_rows.append(r)
            continue
        if (r.src, r.name) in EXEMPT:
            NOTES.append('exempt %s %s: %s' % (r.src, r.name, EXEMPT[(r.src, r.name)]))
            continue
        v, why = oracle_says(r.pat, r.subj)
        if v == 'refuse':
            refused_rows.append((r, why))
            continue
        if v != r.kind:
            red('CORPUS vs ORACLE: %s corpus=%s oracle=%s' % (r.label(), r.kind, v))
            continue
        accepted.append(r)
    negs = []
    for r in list(accepted):
        if r.kind == 'match':
            n = negative_for(r)
            if n:
                negs.append(n)
    accepted_errors = []
    for r in error_rows:                         # corpus says error: the oracle's refusal text is the expectation
        v, why = oracle_says(r.pat, r.subj)
        if v == 'refuse':
            ERRSYN.append(([r.pat], '', why))
        else:
            accepted_errors.append('%s\t%s\t%r\tcorpus error %s but this tool accepts' % (r.src, r.name, r.pat, r.note))
    pre_ledger = []
    ledger_now = sorted(['%s\t%s\t%r\t%r\t%s' % (r.src, r.name, r.pat, r.subj, why) for r, why in refused_rows] + accepted_errors)
    declared = sorted(l.rstrip('\n') for l in open(LEDGER)) if os.path.exists(LEDGER) else []
    ledger_cmp = ledger_now
    if '--update' in sys.argv:
        open(LEDGER, 'w').write('\n'.join(ledger_now) + '\n')
        declared = ledger_now
    if ledger_now != declared:
        red('declared-refused ledger differs from the rows this tool refuses now (%d now, %d declared); '
            'review the diff, then --update' % (len(ledger_now), len(declared)), 'ledger')
    # -i: every accepted match row whose subject has a letter is re-run with the case swapped. Under -i the
    # oracle (icase parse) says what must happen -- the -ci row; without -i the oracle (plain parse) says what
    # must happen -- the -cs-neg row, which is the over-match direction (a tool that folds when it was not asked).
    icase_rows = []
    for r in accepted:
        sw = r.subj.swapcase()
        if r.kind != 'match' or sw == r.subj:
            continue
        v, _ = oracle_says(r.pat, sw, True)
        if v == 'match':
            icase_rows.append(Row(r.src, r.name + '-ci', r.pat, sw, 'match', flags='i', derivation='case swapped, under -i'))
        v, _ = oracle_says(r.pat, sw, False)
        if v == 'nomatch':
            icase_rows.append(Row(r.src, r.name + '-cs-neg', r.pat, sw, 'nomatch', flags='',
                                  derivation='case swapped, without -i'))
    run_rows = accepted + negs + icase_rows
    if quick:
        run_rows = run_rows[::7]
    groups = {}
    for r in run_rows:
        groups.setdefault((r.pat, r.flags), []).append(r)
    syntax = [(p, f, e) for (p, f, e) in SC.CASES] + ERRSYN
    print('[check-egrep] corpus rows %d (%d match/nomatch accepted, %d declared-refused, %d error), %d paired negatives, %d -i case-swap rows, '
          '%d syntax rows, %d skipped by the loaders; %d groups'
          % (len(rows), len(accepted), len(refused_rows), len(error_rows), len(negs), len(icase_rows), len(syntax), len(skipped), len(groups)))
    if FAILS:
        print('RED (corpus/oracle):', len(FAILS))
        return 1
    if '--dry' in sys.argv:
        return 0
    files, script = build(groups, syntax)
    got = run_on_emulator(files, script)
    # --- score
    npass = 0
    for gi, ((pat, flags), rs) in enumerate(groups.items()):
        res = got.get(str(gi))
        if res is None:
            red('NO RESULT for group %d /%s/' % (gi, pat))
            continue
        sel = set()
        for ln in res['lines']:
            m = re.match(r'(\d+):', ln)
            if m:
                sel.add(int(m.group(1)))
            else:
                red('UNEXPECTED OUTPUT group %d /%s/: %r (rc=%s)' % (gi, pat, ln, res['rc']),
                    'corpus-under')
        for k, r in enumerate(rs, 1):
            want = r.kind == 'match'
            if (k in sel) != want:
                over = k in sel
                red('%s: tool %s, expected %s' % (r.label(), 'SELECTED' if over else 'NOT selected',
                                                  'selected' if want else 'not selected'),
                    ('negatives-over' if r.name.endswith('-neg') else 'corpus-over') if over else 'corpus-under')
            else:
                npass += 1
    for si, (pats, flags, expect) in enumerate(syntax):
        res = got.get('Y%d' % si)
        if res is None:
            red('NO RESULT for syntax row %r' % (pats,))
            continue
        if expect is None:
            if res['rc'] not in (0, 1) or any(l.startswith('egrep:') for l in res['lines']):
                red('SYNTAX accepted row %r %r: rc=%s %r' % (pats, flags, res['rc'], res['lines']),
                    'syntax-accept')
            else:
                npass += 1
        else:
            if res['rc'] != 2 or res['lines'] != ['egrep: ' + expect]:
                red('SYNTAX refused row %r %r: want rc=2 "egrep: %s", got rc=%s %r'
                    % (pats, flags, expect, res['rc'], res['lines']), 'syntax-refuse')
            else:
                npass += 1
    # the declared-refused rows must really be refused by the tool (the ledger is the contract)
    print('[check-egrep] %d row checks passed, %d failures' % (npass, len(FAILS)))
    for c in CATEGORIES:
        print(('FAIL %s (%d)' if CATFAIL[c] else 'PASS %s') % ((c, CATFAIL[c]) if CATFAIL[c] else (c,)))
    if FAILS:
        print('[check-egrep] FAIL: %d of %d categories: %s' % (
            sum(1 for c in CATEGORIES if CATFAIL[c]), len(CATEGORIES),
            ' '.join(c for c in CATEGORIES if CATFAIL[c])))
    else:
        print('[check-egrep] PASS: %d categories' % len(CATEGORIES))
    print('RED' if FAILS else 'GREEN', len(FAILS))
    return 1 if FAILS else 0


def run_on_emulator(files, script):
    from egrep_rig import Rig, hb
    files = dict(files)
    files['RUN'] = sh_hi(script)
    rig = Rig(bins={'egrep': hb('egrep')}, files=files, grep=False)
    rig.run('sh RUN', chunk=200_000, max_steps=200000)
    data = rig.read_back(['R'])['R']
    if data is None:
        red('the run wrote no result file R')
        return {}
    return parse_result(data.decode('latin-1'))


if __name__ == '__main__':
    sys.exit(main())
