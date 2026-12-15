#!/usr/bin/env python3
"""egrep_g2.py -- row printing and the teeth_lib reporter shared by check_egrep_zp.py, check_egrep_stack.py and
check_egrep_vectors.py (EGREP B1, gate-writer G2).

House row shape (one line per row, no spaces in the name):
    PASS name
    FAIL name got ... want ...
and ONE terminal verdict line on stdout, which scripts/teeth_lib.py reads:
    [check-NAME] PASS: N rows            exit 0
    [check-NAME] FAIL: K of N rows       exit 1
`Gate.row` records the row; `Gate.finish` prints the verdict and returns the exit status for main()."""
import re
import sys


def short(x, n=240):
    s = x if isinstance(x, str) else repr(x)
    return s if len(s) <= n else s[:n - 3] + '...'


class Gate:
    def __init__(self, tag):
        self.tag = tag
        self.rows = []              # (name, ok)

    def row(self, name, ok, got=None, want=None, detail=None):
        assert re.fullmatch(r'\S+', name), name
        self.rows.append((name, bool(ok)))
        if ok:
            print('PASS %s' % name, flush=True)
        else:
            tail = ''
            if got is not None or want is not None:
                tail = ' got %s want %s' % (short(got), short(want))
            if detail:
                tail += ' | ' + short(detail, 400)
            print('FAIL %s%s' % (name, tail), flush=True)

    def note(self, msg):
        print('note: %s' % msg, flush=True)

    def finish(self):
        bad = [n for n, ok in self.rows if not ok]
        if bad:
            print('[%s] FAIL: %d of %d rows: %s' % (self.tag, len(bad), len(self.rows), ' '.join(bad[:12])),
                  flush=True)
            return 1
        print('[%s] PASS: %d rows' % (self.tag, len(self.rows)), flush=True)
        return 0


_ROW_PASS = re.compile(r'^PASS (\S+)')
_ROW_FAIL = re.compile(r'^FAIL (\S+)')


def register_reporter(T, name='egrepg2'):
    """Teach scripts/teeth_lib.py to read these gates: `PASS row` / `FAIL row ...` lines plus the terminal line."""
    def parse(out, rc, tag, cmd):
        rows, noise = T._scan(out, [_ROW_PASS], [_ROW_FAIL])
        return T.Parsed(rows, T._tagged_terminal(out, tag), noise, None)
    T.REPORTERS[name] = T.Reporter(parse, True)
    return name


if __name__ == '__main__':
    sys.exit(0)
