#!/usr/bin/env python3
"""check_awk_open.py -- how awk opens files, as the shell sees it
(`make check-awk-open`; docs/AWK-LAND-NOTES.md, review items 1 and 2).

check-awk compares bytes against Kernighan's awk, which cannot hold a file
open from a second process, make a FIFO node or lock a file.  These rows
need the machine: they boot build/awk.po and type each row at the shell,
the check_oappend_sh.py idiom (check_openrw's helpers are imported).

The kernel's OPEN takes the caller's intent from the parmlist count byte
(OPEN-RW-2: $83 read only; OAPPEND-1: $23 append).  awk used to declare
none, and `print >` was DESTROY + CREATE + OPEN.  Rows:

  O1  `print > F` on a BIN file leaves it a BIN file (DESTROY used to make
      it TXT) holding only the new text.
  O2  `print > F` on a longer file truncates it (SET_EOF 0): wc -c.
  O3  `print > F` on a LOCKED file is refused cleanly -- `can't redirect`,
      status 2 -- and the file keeps its text (it used to open the old
      content and fail at the first write).
  O4  `print > Q` on a FIFO node writes into the pipe (a background
      `cat Q > R` ends up holding `hi`; the glass order of sh's prompt and
      cat's output is a race the row does not read) and the node is still a
      node afterwards (`ls -l` shows FIF; DESTROY used to delete an idle one
      and put an ordinary file in its place).
  O5  awk reading a FIFO node as an operand gets what a writer sends and
      then end of file (read intent binds the end at open).
  O6  awk reads a file a background script holds open for writing (the
      OPEN-RW-2 group: a no-intent open is `$50`).
  O7  `print >> LOG` beside a background `sh W >> LOG` (OAPPEND-1: every
      append joins): both writers' lines, intact, and no refusal.
  O8  `print >> N` creates a missing file; `print > N2` too.

ASCII only.  Exit 0 green, 1 red (listed), 2 rig problem.
"""
import argparse
import os
import re
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_openrw as W  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IMAGE = os.path.join(ROOT, 'build', 'awk.po')
DEFAULT = ['O1', 'O2', 'O3', 'O4', 'O5', 'O6', 'O7', 'O8']
#: the glass wraps at 40 columns; run_line appends ' #NN' and asserts 38
MAXLINE = 34


class Glass(W.Rig):
    """The parts of the rig these rows use: the glass, with no sh symbol
    table (no retry counters are read here)."""

    def __init__(self, client):
        self.c = client


def run(rig, line, label, failures, **kw):
    assert len(line) <= MAXLINE, f'{label}: {line!r} is {len(line)} columns'
    out, _ = W.run_line(rig, line, label, failures, **kw)
    return out


def fx(rig, lines, label, failures):
    for ln in lines:
        assert len(ln) <= MAXLINE, f'{label}: {ln!r} is {len(ln)} columns'
    return W.fixture_lines(rig, lines, failures)


def put(rig, name, text, failures):
    """File `name` holds `text` (a line, or a list of lines), one echo
    per line, single quotes kept for the shell."""
    lines = [text] if isinstance(text, str) else list(text)
    cmds = [f"echo '{ln}' {'>' if i == 0 else '>>'} {name}"
            for i, ln in enumerate(lines)]
    return fx(rig, cmds, 'fixture', failures)


def eq(label, got, want, failures):
    if got != want:
        failures.append(f'{label}: got {got!r}, want {want!r}')


def status(rig, label, failures):
    out = run(rig, 'echo S$?', label, failures)
    return (out or [''])[-1]


def poll(rig, line, want, label, failures, tries=40):
    """Re-type `line` until its output equals `want` (wait on observed
    state, never a fixed settle: docs/GATE-RACE-1)."""
    out = None
    for _ in range(tries):
        out = run(rig, line, label, failures)
        if out == want:
            return True
    failures.append(f'{label}: {line!r} never read {want!r}; last {out!r}')
    return False


def row_o1(rig, failures):
    lab = 'O1'
    put(rig, 'T', 'old old old', failures)
    run(rig, 'chtyp -t BIN T', lab, failures)
    put(rig, 'P', 'BEGIN{print "new">"T"}', failures)
    run(rig, 'awk -f P', lab, failures)
    out = run(rig, 'ls -l T', lab, failures) or []
    if not any(re.match(r'^BIN\b', x.strip()) for x in out):
        failures.append(f'{lab}: T is no longer a BIN file: {out!r}')
    eq(f'{lab}: T holds only the new text', run(rig, 'cat T', lab, failures),
       ['new'], failures)


def row_o2(rig, failures):
    lab = 'O2'
    put(rig, 'T', ['a much longer line', 'than the one awk', 'writes'], failures)
    put(rig, 'P', 'BEGIN{print "x">"T"}', failures)
    run(rig, 'awk -f P', lab, failures)
    eq(f'{lab}: truncated, then written', run(rig, 'wc -c T', lab, failures),
       ['2 T'], failures)


def row_o3(rig, failures):
    lab = 'O3'
    put(rig, 'L', 'keep', failures)
    run(rig, 'chmod -w L', lab, failures)
    put(rig, 'P', 'BEGIN{print "x">"L"}', failures)
    out = run(rig, 'awk -f P', lab, failures) or []
    if not any("can't redirect to L" in x for x in out):
        failures.append(f"{lab}: no `can't redirect to L`: {out!r}")
    eq(f'{lab}: status', status(rig, lab, failures), 'S2', failures)
    eq(f'{lab}: the file keeps its text', run(rig, 'cat L', lab, failures),
       ['keep'], failures)


def row_o4(rig, failures):
    lab = 'O4'
    run(rig, 'mkfifo Q', lab, failures)
    put(rig, 'P', 'BEGIN{print "hi">"Q"}', failures)
    # the reader writes to a FILE, not the glass: after awk exits both sh
    # (waiting) and cat (end of file) are runnable and which prints first is
    # run-queue order -- a prompt line `$ hi` is as legal as `hi` then `$`
    run(rig, 'cat Q > R &', lab, failures)
    run(rig, 'awk -f P', lab, failures)
    run(rig, 'wait', lab, failures, q=100_000, polls=4000)
    out = run(rig, 'cat R', lab, failures) or []
    eq(f'{lab}: the reader got what awk wrote',
       [x.strip() for x in out if not x.startswith('[')], ['hi'], failures)
    ls = run(rig, 'ls -l Q', lab, failures) or []
    if not any(re.match(r'^FIF\b', x.strip()) for x in ls):
        failures.append(f'{lab}: Q is no longer a FIFO node: {ls!r}')


def row_o5(rig, failures):
    lab = 'O5'
    run(rig, 'mkfifo Q', lab, failures)
    put(rig, 'P', ['{print "got",$0}', 'END{print "eof"}'], failures)
    run(rig, 'awk -f P Q &', lab, failures)
    run(rig, 'echo one > Q', lab, failures)
    out = run(rig, 'wait', lab, failures, q=100_000, polls=4000) or []
    got = [x.strip() for x in out]
    eq(f'{lab}: what the writer sent, then end of file',
       [x for x in got if x in ('got one', 'eof')], ['got one', 'eof'],
       failures)


def row_o6(rig, failures):
    lab = 'O6'
    if not fx(rig, ['echo "exec 3> F" > H', 'echo "echo line >&3" >> H',
                    'echo "sleep 9" >> H'], lab, failures):
        return
    run(rig, 'sh H &', lab, failures)
    if not poll(rig, 'wc -c F', ['5 F'], lab, failures):
        return
    put(rig, 'P', '{print "r:" $0}', failures)
    out = run(rig, 'awk -f P F', lab, failures) or []
    eq(f'{lab}: awk reads what the writer wrote', [x.strip() for x in out],
       ['r:line'], failures)
    run(rig, 'wait', lab, failures, q=100_000, polls=4000)


def row_o7(rig, failures):
    lab = 'O7'
    lines = []
    for i in range(1, 9):
        lines.append('echo "sleep 1" >> W')
        lines.append(f'echo "echo A{i}" >> W')
    if not fx(rig, lines, lab, failures):
        return
    put(rig, 'P', ['BEGIN{for(i=1;i<9;i++)', 'print "B" i>>"LOG"}'], failures)
    run(rig, 'sh W >> LOG &', lab, failures)
    out = run(rig, 'awk -f P', lab, failures) or []
    eq(f'{lab}: awk is not refused', [x for x in out if "can't" in x], [],
       failures)
    run(rig, 'wait', lab, failures, q=100_000, polls=4000)
    for tag in 'AB':
        eq(f'{lab}: the {tag} lines, intact and in order',
           run(rig, f"grep '^{tag}' LOG", lab, failures),
           [f'{tag}{i}' for i in range(1, 9)], failures)


def row_o8(rig, failures):
    lab = 'O8'
    put(rig, 'P', ['BEGIN{print "a">>"N"', 'print "b">"N2"}'], failures)
    run(rig, 'awk -f P', lab, failures)
    eq(f'{lab}: >> created N', run(rig, 'cat N', lab, failures), ['a'],
       failures)
    eq(f'{lab}: > created N2', run(rig, 'cat N2', lab, failures), ['b'],
       failures)


ROWS = {'O1': row_o1, 'O2': row_o2, 'O3': row_o3, 'O4': row_o4,
        'O5': row_o5, 'O6': row_o6, 'O7': row_o7, 'O8': row_o8}


def lint():
    """Offline: every typed line of every row fits the glass.  Runs the
    rows against a recording rig (no machine) so a too-long line is found
    on a laptop, not in a 20 minute box run."""
    typed = []

    class Rec(Glass):
        def __init__(self):
            pass

    def fake_run_line(rig, line, label, failures, **kw):
        typed.append((label, line))
        return ['5 F'] if line.startswith('wc -c F') else [], 0

    def fake_fixture(rig, lines, failures):
        for ln in lines:
            typed.append(('fixture', ln))
        return True
    real = (W.run_line, W.fixture_lines)
    W.run_line, W.fixture_lines = fake_run_line, fake_fixture
    try:
        for tag in DEFAULT:
            try:
                ROWS[tag](Rec(), [])
            except AssertionError as e:
                print(f'lint: {tag}: {e}')
                return 1
    finally:
        W.run_line, W.fixture_lines = real
    over = [(lab, ln) for lab, ln in typed if len(ln) > MAXLINE]
    for lab, ln in over:
        print(f'lint: {lab}: {ln!r} is {len(ln)} columns')
    print(f'check-awk-open lint: {len(typed)} typed lines in {len(DEFAULT)} '
          f'rows, {len(over)} too long')
    return 1 if over else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--img', default=IMAGE)
    ap.add_argument('--lint', action='store_true',
                    help='no machine: check that every typed line fits')
    ap.add_argument('rows', nargs='*', help=' '.join(DEFAULT))
    args = ap.parse_args()
    if args.lint:
        return lint()
    img = os.path.abspath(args.img)
    if not os.path.exists(img):
        print(f'check-awk-open: {img} missing -- make awk-image')
        return 2
    want = args.rows or DEFAULT
    unknown = [r for r in want if r not in ROWS]
    if unknown:
        print(f'check-awk-open: unknown row(s) {unknown}; rows are '
              f'{DEFAULT}')
        return 2
    failures = []
    t0 = time.time()
    for tag in want:
        tmp = tempfile.mkdtemp(prefix='maux-awkopen-')
        try:
            client = W.boot(img, tmp)
            try:
                rig = Glass(client)
                W.fixture_lines(rig, ['cd /tmp'], failures)
                n0 = len(failures)
                try:
                    ROWS[tag](rig, failures)
                except RuntimeError as exc:
                    failures.append(f'{tag}: {exc}')
                print(f'[check-awk-open] {tag}: '
                      f'{"PASS" if len(failures) == n0 else "FAIL"}',
                      flush=True)
            finally:
                client.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    if failures:
        print(f'[check-awk-open] FAIL: {len(failures)} problem(s)')
        for x in failures:
            print(f'  - {x}'.replace('\n', '\n    '))
        return 1
    print(f'[check-awk-open] PASS: {len(want)} row(s) ({time.time() - t0:.0f} s)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
