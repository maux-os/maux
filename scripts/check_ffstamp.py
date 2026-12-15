#!/usr/bin/env python3
"""check_ffstamp.py -- the $FFxx page synthesizer's census (`make
check-ffstamp`, docs/KSPACE3.md sec 4.2 / 4.5 A2).  Static.

After KSPACE3 the $FFxx template (src/kernel/ffpage.s) is 66 bytes,
not 256, and the installed page is BUILT by src/kernel/ffstamp.s's
FFP_FILL.  A reader that still copies 256 bytes from FFP_SYSC_ENT
would paste 190 bytes of unrelated image over $FF3C-$FFF9 (KBRK
deliberately jumps into $FF60).  Review 1 found eight such loops in
test harnesses that the first draft of the spec had not listed.

  (i)   No instruction in src/**/*.s reads FFP_SYSC_ENT or FFP_VECS
        INDEXED (`lda FFP_SYSC_ENT,y`, `lda FFP_VECS+2,x`, ...)
        except inside src/kernel/ffstamp.s.
  (ii)  The literals in FFP_FILL (`ldy #59`, `ldy #5`) equal
        FFP_VECS-FFP_SYSC_ENT-1 and 6-1, in EVERY built listing
        (build/*_Output.txt) that carries both labels, and
        ffstamp.s is put right after ffpage.s in every manifest
        that puts ffpage.s (ffpage.size.s excepted).
  (iii) The static caller list of PRC_STMP_BANK / FFP_FILL /
        FFP_FILL_BK is PINNED (CALLERS below).  A new caller fails
        until it is added on purpose.  bye (kbye.s, byeres.s,
        procbye.s) is NOT a stamp path and must stay absent.

Built-in teeth (every run): a planted indexed read, a wrong literal,
a missing put and an unpinned caller are each refused; the clean
fixtures pass.  `--census` prints every indexed reader found (the
positive control run against the pre-KSPACE3 tree).
ASCII only.  Exit 0 green, 1 red, 2 rig problem.
"""
import glob
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

STAMP = 'src/kernel/ffstamp.s'
IDX_RE = re.compile(
    r'\b(?:FFP_SYSC_ENT|FFP_VECS)\s*(?:[+-]\s*\w+)?\s*,\s*[xyXY]\b')
#: an optional LABEL (column 0), then the opcode: `NEWSTAMP jsr FFP_FILL`
#: counts (KSPACE3 code review 1)
CALL_RE = re.compile(
    r'^(?:[A-Za-z_:][\w:]*)?[ \t]+(?:jsr|jmp)[ \t]+'
    r'(PRC_STMP_BANK|FFP_FILL_BK|FFP_FILL)\b', re.M | re.I)

# file -> {target: count}.  Everything not listed has zero.
CALLERS = {
    'src/kernel/process2.s': {'PRC_STMP_BANK': 1},
    'src/kernel/procfork.s': {'PRC_STMP_BANK': 1},
    'src/kernel/procspawn3.s': {'FFP_FILL_BK': 1},
    'src/test/argvtestb.s': {'PRC_STMP_BANK': 1, 'FFP_FILL': 1},
    'src/test/fdatestb.s': {'PRC_STMP_BANK': 1, 'FFP_FILL': 1},
    'src/test/forktestb.s': {'PRC_STMP_BANK': 1, 'FFP_FILL': 1},
    'src/test/playbseg.s': {'PRC_STMP_BANK': 2},   #: moved with BOOT_TAIL
    'src/test/processtestb.s': {'PRC_STMP_BANK': 1, 'FFP_FILL': 1},
    'src/test/sched.common.s': {'FFP_FILL_BK': 1, 'FFP_FILL': 1},
    'src/test/syscalltestb.s': {'FFP_FILL_BK': 1, 'FFP_FILL': 1},
}
# the one-call-per-harness boot stamps
for _n in ('as bufio catread chmod comm diff du e2e ed env expr ex '
           'fileproc find fleet ld ls nm pipewrap sed seek ser shlang '
           'sh sticky sumdate tail testev').split():
    CALLERS['src/test/%stestb.s' % _n] = {'PRC_STMP_BANK': 1}


def strip_code(line):
    """The instruction text of a source line, '' for comments."""
    if line.startswith('*') or not line.strip():
        return ''
    return line.split(';', 1)[0]


def indexed_readers(files):
    """files: {path: text}.  -> [(path, lineno, text)] outside ffstamp."""
    out = []
    for path, text in files.items():
        if path == STAMP:
            continue
        for n, ln in enumerate(text.split('\n'), 1):
            code = strip_code(ln)
            if code and IDX_RE.search(code):
                out.append((path, n, ln.strip()))
    return out


def caller_problems(files):
    got = {}
    for path, text in files.items():
        if path == STAMP:
            continue
        code = '\n'.join(strip_code(l) for l in text.split('\n'))
        for m in CALL_RE.finditer(code):
            d = got.setdefault(path, {})
            d[m.group(1)] = d.get(m.group(1), 0) + 1
    probs = []
    for path in sorted(set(got) | set(CALLERS)):
        if got.get(path, {}) != CALLERS.get(path, {}):
            probs.append(f'{path}: callers {got.get(path, {})} != pinned '
                         f'{CALLERS.get(path, {})} (bye is not a stamp '
                         f'path; add a new caller to CALLERS on purpose)')
    return probs


def literal_problems(stamp_text, listings):
    """listings: {name: (sysc_addr, vecs_addr)}."""
    probs = []
    lits = re.findall(r'\bldy\s+#(\d+)', stamp_text)
    if lits != ['0', '59', '5']:
        probs.append(f'ffstamp.s ldy literals are {lits}, expected '
                     f"['0', '59', '5']")
    for name, (a, b) in sorted(listings.items()):
        if b - a != 60:
            probs.append(f'{name}: FFP_VECS-FFP_SYSC_ENT = {b - a}, '
                         f'but FFP_FILL copies 59+1 = 60 stub bytes')
    return probs


def put_problems(files):
    probs = []
    for path, text in files.items():
        if not path.startswith('src/test/') or path.endswith(
                'ffpage.size.s'):
            continue
        # whitespace-normalised: `put ../kernel/X` with any spacing
        lines = [' '.join(strip_code(l).split()) for l in
                 text.split('\n')]
        for i, l in enumerate(lines):
            if l == 'put ../kernel/ffpage.s':
                nxt = lines[i + 1] if i + 1 < len(lines) else ''
                if nxt != 'put ../kernel/ffstamp.s':
                    probs.append(f'{path}:{i + 1}: ffpage.s is not '
                                 f'followed by put ffstamp.s')
    return probs


LAB_RE = re.compile(r'\|\s*[0-9A-F]{2}/([0-9A-F]{4})\s*\|\s*'
                    r'(FFP_SYSC_ENT|FFP_VECS)\s*$')


def read_listings():
    out = {}
    for f in sorted(glob.glob(os.path.join(ROOT, 'build', '*_Output.txt'))):
        got = {}
        with open(f, errors='replace') as fh:
            for ln in fh:
                m = LAB_RE.search(ln.rstrip())
                if m:
                    got[m.group(2)] = int(m.group(1), 16)
        if len(got) == 2:
            out[os.path.basename(f)] = (got['FFP_SYSC_ENT'],
                                        got['FFP_VECS'])
    return out


def load_sources():
    files = {}
    for dp, _, fns in os.walk(os.path.join(ROOT, 'src')):
        for fn in fns:
            if fn.endswith('.s'):
                p = os.path.join(dp, fn)
                with open(p, errors='replace') as fh:
                    files[os.path.relpath(p, ROOT)] = fh.read()
    return files


def selftest(files, stamp_text):
    ok = True

    def want(label, probs, expect_red):
        nonlocal ok
        if bool(probs) != expect_red:
            print(f'[check-ffstamp] FAIL: self-test "{label}": '
                  f'{"not refused" if expect_red else "wrongly refused"}'
                  f' {probs[:1]}')
            ok = False
    planted = {}      # an empty tree: a real fault elsewhere must not
                      # muddy the verdict on the planted lines
    planted['src/test/zz.s'] = '            lda   FFP_SYSC_ENT,y\n'
    want('planted indexed read', indexed_readers(planted), True)
    planted['src/test/zz.s'] = '            lda   FFP_VECS+2,x ;x\n'
    want('planted vector read', indexed_readers(planted), True)
    planted['src/test/zz.s'] = '* lda FFP_SYSC_ENT,y\n lda #1 ;FFP_VECS,y\n'
    want('comments are not readers', indexed_readers(planted), False)
    want('wrong literal', literal_problems(
        stamp_text.replace('#59', '#58'), {'x': (0, 60)}), True)
    want('wrong listing delta', literal_problems(
        stamp_text, {'x': (0, 61)}), True)
    want('clean literals', literal_problems(stamp_text, {'x': (0, 60)}),
         False)
    bad = dict(files)
    k = [p for p in bad if p.endswith('processtestb.s')][0]
    bad = dict(files)
    bad['src/test/processtest.s'] = files['src/test/processtest.s'].replace(
        'put   ../kernel/ffstamp.s\n', '')
    want('missing put', put_problems(bad), True)
    bad = dict(files)
    bad['src/kernel/kbye.s'] = '            jsr   PRC_STMP_BANK\n'
    want('bye as a caller', caller_problems(bad), True)
    bad = dict(files)
    bad['src/test/zz.s'] = '            jsr   FFP_FILL\n'
    want('unpinned caller', caller_problems(bad), True)
    bad['src/test/zz.s'] = 'NEWSTAMP    jsr   FFP_FILL\n'
    want('labelled unpinned caller', caller_problems(bad), True)
    bad['src/test/zz.s'] = 'NEWSTAMP\tJMP\tFFP_FILL_BK ;x\n'
    want('labelled tab/upper-case caller', caller_problems(bad), True)
    bad['src/test/zz.s'] = ':loc  jsr FFP_FILL\n'
    want('local-labelled caller', caller_problems(bad), True)
    alt = dict(files)
    alt['src/test/processtest.s'] = files[
        'src/test/processtest.s'].replace(
            'put   ../kernel/ffstamp.s', 'put\t\t../kernel/ffstamp.s')
    want('alternate spacing of the stamp put is accepted',
         put_problems(alt), False)
    alt['src/test/processtest.s'] = alt[
        'src/test/processtest.s'].replace(
            'put\t\t../kernel/ffstamp.s\n', '')
    want('missing stamp put, alternate spacing of ffpage put',
         put_problems(alt), True)
    return ok


def main():
    files = load_sources()
    if '--census' in sys.argv:
        r = indexed_readers(files)
        for p, n, t in r:
            print(f'{p}:{n}: {t}')
        print(f'[check-ffstamp] census: {len(r)} indexed reader(s) of the '
              f'template outside ffstamp.s')
        return 0
    if STAMP not in files:
        print('[check-ffstamp] FAIL: src/kernel/ffstamp.s is missing')
        return 1
    stamp_text = files[STAMP]
    ok = selftest(files, stamp_text)
    r = indexed_readers(files)
    for p, n, t in r:
        print(f'[check-ffstamp] FAIL: {p}:{n}: indexed read of the '
              f'template: {t}')
    ok = ok and not r
    listings = read_listings()
    probs = (literal_problems(stamp_text, listings) + put_problems(files)
             + caller_problems(files))
    for p in probs:
        print(f'[check-ffstamp] FAIL: {p}')
    ok = ok and not probs
    if not listings:
        print('[check-ffstamp] FAIL: no built listing carries both '
              'FFP_SYSC_ENT and FFP_VECS (build play-image first)')
        return 2
    if ok:
        print(f'[check-ffstamp] PASS: no indexed template reader outside '
              f'ffstamp.s; literals tied in {len(listings)} listing(s); '
              f'{len(CALLERS)} pinned caller file(s); self-test refused '
              f'every planted fault')
        return 0
    return 1


if __name__ == '__main__':
    sys.exit(main())
