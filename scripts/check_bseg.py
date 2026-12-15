#!/usr/bin/env python3
"""check_bseg.py -- the play harness's boot-once segment (`make
check-bseg`, docs/KSPACE3.md sec 4.5).

BSEG (src/test/playbseg.s) is loaded ONCE at boot into main RAM at
BSEG_ORG ($A400, the io_buffer pool above the load's own buffer 0),
entered by a plain `jmp BOOT_TAIL` from ENTRY's loader, and abandoned
by `jmp SCH_START`.  It is never reloaded: `bye` does not touch it,
and the pool is ordinary memory again from the first file open.

STATIC (no emulator; also in the host sweep: `check-bseg-static`).
Reads the merlin32 -v1 listing's EXECUTABLE rows (Line Type `Code`)
and the symbol table.  Only executable references count; equates,
comments, the manifest's own `org`/label lines, scripts and docs are
ignored by construction.  A reference is a SYMBOL, never a number:
$A4xx is also an ordinary io_buffer address.

  S1 layout.  BSEG_ORG >= PMLI_IBF_BASE + $400; BSEG_END <=
     PMLI_XFER_BUF; BSEG_END - BSEG_ORG <= BSEG_MAXPG*256;
     BSEG_SIG == BSEG_END-1; the byte at BSEG_SIG in
     build/MAUXPLAY_BSEG is $B5; the loader's `stz BSEG_SIG` comes
     before its `jsr KSEG_ONE` in ENTRY.
  S2 the only way in is the loader.  The executable rows OUTSIDE the
     segment that name a BSEG label, BSEG_ORG or BSEG_MAXPG are
     EXACTLY the loader's five: stz BSEG_SIG, lda #>BSEG_ORG, ldx
     #BSEG_MAXPG, lda BSEG_SIG, jmp BOOT_TAIL.
  S3 nothing reaches BSEG after SCH_START.  (i) BSEG leaves by exactly
     one `jmp SCH_START` and has no `jsr SCH_START`; no BSEG address
     is ever stored into a hook cell (K_*_HOOK, K_*_VEC, BB_*VEC*);
     (ii) no reload path: nothing reachable from KSEG_RELOAD names
     BSEG, and the only `lda #BSEG_LTR` (the filename letter swap)
     outside the segment is the loader's.

DYNAMIC (box; verilogapple fast backend; scripts/check_bseg_dyn.py).
  D1 untouched while live: at SCH_START the pool bytes
     BSEG_ORG..BSEG_END-1 equal build/MAUXPLAY_BSEG byte for byte,
     K_IBF_INUSE == 0 and MLI_BUF_USED all zero.
  D2 a short file halts, deterministically: BSEG truncated ON A PAGE
     BOUNDARY (whole last page dropped: clean EOF, KSEG_LOAD returns
     success), destination pre-poisoned with $B5 over the whole
     segment, signature included.  K_HALT_MARK == K_HALT_KSEG at
     PRC_HALT_CORE.  Control: the full BSEG over the same poison
     boots to the prompt.
  D3 never reloaded: at the prompt MLI_BUF_USED[0] and [1] are clear
     (else the row says so); 16 sentinel bytes at BSEG_ORG survive a
     `bye` round trip.

Built-in teeth (every run, static): the analysis is re-run on mutated
copies of the real listing and each must be refused (a kernel `jsr
VC_SUITE`; BSEG_END past $B800; the poison after the load; a hook
store of a BSEG address; BSEG named in KSEG_RELOAD); the clean copy
must pass.
ASCII only.  Exit 0 green, 1 red, 2 rig problem.
"""
import copy
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import kledger as K                                         # noqa: E402

ROOT = os.path.dirname(HERE)
LISTING = os.path.join(ROOT, 'build', 'MAUXPLAY.SYSTEM_Output.txt')
BSEG_BIN = os.path.join(ROOT, 'build', 'MAUXPLAY_BSEG')
PLAY = os.path.join(ROOT, 'build', 'play.po')
OUT = os.path.join(ROOT, 'build', 'bseg_gate')

SIG = 0xB5
K_HALT_KSEG = 0x4B
ID_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
HOOK_RE = re.compile(r"^(K_\w*(HOOK|VEC)\w*|BB_\w*VEC\w*)$")
LOADER = [('stz', 'BSEG_SIG'), ('lda', '#>BSEG_ORG'),
          ('ldx', '#BSEG_MAXPG'), ('lda', 'BSEG_SIG'),
          ('jmp', 'BOOT_TAIL')]
BRANCHES = ('jsr', 'jmp', 'bra', 'bcc', 'bcs', 'beq', 'bne', 'bmi',
            'bpl', 'bvc', 'bvs')


class R(object):
    """A listing row with the operand text of the ORIGINAL source line.
    The listing prints an immediate equate already substituted
    (`lda #>{$A400}`, `ldx #{20}`), so a SYMBOL match needs the source
    (the row names its file and line)."""
    def __init__(self, r, oper):
        self.label, self.ltype, self.mnem = r.label, r.ltype, r.mnem
        self.oper, self.path, self.line = oper, r.path, r.line


_SRC = {}


def src_oper(r):
    if r.ltype != 'Code':
        return r.oper
    rel = r.path
    cands = [os.path.join(ROOT, 'src', 'test', rel),
             os.path.join(ROOT, 'src', 'test', os.path.basename(rel)),
             os.path.join(ROOT, 'src', 'kernel', os.path.basename(rel))]
    for c in cands:
        if os.path.exists(c):
            if c not in _SRC:
                with open(c, errors='replace') as fh:
                    _SRC[c] = fh.read().split('\n')
            lines = _SRC[c]
            if 0 < r.line <= len(lines):
                body = lines[r.line - 1]
                if body[:1] not in (' ', '\t', ''):
                    parts = body.split(None, 1)
                    body = parts[1] if len(parts) > 1 else ''
                mp = body.strip().split(None, 1)
                if len(mp) == 2 and mp[0].lower() == r.mnem:
                    return mp[1].split(';', 1)[0].strip()
                if len(mp) == 1 and mp[0].lower() == r.mnem:
                    return ''
            break
    return r.oper


def enrich(rows):
    return [R(r, src_oper(r)) for r in rows]


def norm(s):
    return re.sub(r'\s+', '', s)


def split_rows(rows):
    """-> (inside, outside) lists of (index, row).  BSEG is every row
    after the BSEG_LOW label up to the BSEG_END label."""
    inside, outside, state = [], [], 0
    for i, r in enumerate(rows):
        if state == 0 and r.label == 'BSEG_LOW':
            state = 1
            outside.append((i, r))
            continue
        if state == 1 and r.label == 'BSEG_END':
            state = 2
            outside.append((i, r))
            continue
        (inside if state == 1 else outside).append((i, r))
    return inside, outside


def code(rs):
    return [(i, r) for i, r in rs if r.ltype == 'Code']


def analyze(rows, syms, seg_bytes):
    """All static problems for a parsed listing (S1, S2, S3)."""
    p = []
    inside, outside = split_rows(rows)
    if not inside:
        return ['no rows between BSEG_LOW and BSEG_END']
    need = ('BSEG_ORG', 'BSEG_END', 'BSEG_MAXPG', 'BSEG_SIG',
            'PMLI_IBF_BASE', 'PMLI_XFER_BUF')
    miss = [n for n in need if n not in syms]
    if miss:
        return ['symbols missing from the listing: %s' % miss]
    org, end, maxpg = syms['BSEG_ORG'], syms['BSEG_END'], syms['BSEG_MAXPG']
    sig = syms['BSEG_SIG']
    # ---- S1
    if org < syms['PMLI_IBF_BASE'] + 0x400:
        p.append('S1: BSEG_ORG $%04X is inside buffer 0 of the pool '
                 '(< PMLI_IBF_BASE+$400)' % org)
    if end > syms['PMLI_XFER_BUF']:
        p.append('S1: BSEG_END $%04X is past PMLI_XFER_BUF $%04X' %
                 (end, syms['PMLI_XFER_BUF']))
    if end - org > maxpg * 256:
        p.append('S1: segment is %d B, more than BSEG_MAXPG=%d pages' %
                 (end - org, maxpg))
    if sig != end - 1:
        p.append('S1: BSEG_SIG $%04X is not BSEG_END-1 ($%04X)' %
                 (sig, end - 1))
    if seg_bytes is not None:
        off = sig - org
        if off < 0 or off >= len(seg_bytes) or seg_bytes[off] != SIG:
            p.append('S1: the byte at BSEG_SIG in build/MAUXPLAY_BSEG is '
                     'not $%02X' % SIG)
    ent = [i for i, r in outside if r.label == 'ENTRY']
    if not ent:
        p.append('S1: no ENTRY label in the listing')
    else:
        stz = [i for i, r in code(outside) if i > ent[0] and
               r.mnem == 'stz' and norm(r.oper) == 'BSEG_SIG']
        one = [i for i, r in code(outside) if i > ent[0] and
               r.mnem == 'jsr' and norm(r.oper) == 'KSEG_ONE'
               and any(norm(q.oper) == '#>BSEG_ORG' for _, q in
                       code(outside) if q is not r and
                       i - 8 < _ < i)]
        if len(stz) != 1 or len(one) != 1 or stz[0] > one[0]:
            p.append('S1: the loader must `stz BSEG_SIG` BEFORE its '
                     '`jsr KSEG_ONE` (found stz at %s, load at %s)' %
                     (stz, one))
    # ---- S2
    bs_labels = {r.label for _, r in inside if K.is_global(r.label)}
    names = bs_labels | {'BSEG_ORG', 'BSEG_MAXPG'}
    got = []
    for i, r in code(outside):
        if names & set(ID_RE.findall(r.oper)):
            got.append((r.mnem, norm(r.oper)))
    if got != LOADER:
        p.append('S2: executable references into BSEG from outside are '
                 '%s, expected exactly the loader %s' % (got, LOADER))
    # ---- S3 (i)
    ci = code(inside)
    jsr_start = [r for _, r in ci if r.mnem == 'jsr' and
                 norm(r.oper) == 'SCH_START']
    jmp_start = [r for _, r in ci if r.mnem == 'jmp' and
                 norm(r.oper) == 'SCH_START']
    if jsr_start or len(jmp_start) != 1:
        p.append('S3: BSEG must leave by exactly one `jmp SCH_START` and '
                 'never `jsr` it (jsr %d, jmp %d)' %
                 (len(jsr_start), len(jmp_start)))
    for n, (i, r) in enumerate(ci):
        pass
    allcode = code(list(enumerate(rows)))
    for k, (i, r) in enumerate(allcode):
        if r.mnem == 'lda' and re.match(r'#[<>]', norm(r.oper)):
            tgt = ID_RE.findall(r.oper)
            if tgt and tgt[0] in bs_labels:
                for _, q in allcode[k + 1:k + 4]:
                    if q.mnem == 'sta':
                        ids = ID_RE.findall(q.oper)
                        if ids and HOOK_RE.match(ids[0]):
                            p.append('S3: a BSEG address (%s) is stored '
                                     'into hook cell %s' % (tgt[0],
                                                            ids[0]))
    # ---- S3 (ii)
    graph, cur = {}, None
    for i, r in code(outside):
        pass
    for i, r in outside:
        if r.ltype in ('Code', 'Data', 'Empty') and K.is_global(r.label):
            cur = r.label
        if r.ltype == 'Code' and cur and r.mnem in BRANCHES:
            ids = ID_RE.findall(r.oper)
            if ids:
                graph.setdefault(cur, set()).add(ids[0])
    seen, todo = set(), ['KSEG_RELOAD']
    while todo:
        n = todo.pop()
        if n in seen:
            continue
        seen.add(n)
        todo.extend(graph.get(n, ()))
    if 'ENTRY' in seen or 'BOOT_TAIL' in seen:
        p.append('S3: KSEG_RELOAD reaches ENTRY/BOOT_TAIL')
    cur = None
    for i, r in outside:
        if r.ltype in ('Code', 'Data', 'Empty') and K.is_global(r.label):
            cur = r.label
        if r.ltype == 'Code' and cur in seen and \
                names & set(ID_RE.findall(r.oper)):
            p.append('S3: %s (reachable from KSEG_RELOAD) names BSEG: '
                     '%s %s' % (cur, r.mnem, r.oper))
    swaps = [r for _, r in code(outside) if r.mnem == 'lda' and
             norm(r.oper) in ("#'B'", '#BSEG_LTR')]
    if len(swaps) != 1:
        p.append("S3: %d `lda #'B'` filename swaps outside the segment, "
                 'expected exactly the loader\'s' % len(swaps))
    return p


# --------------------------------------------------------------------
# built-in teeth: mutated copies of the REAL listing
# --------------------------------------------------------------------
def mkrow(proto, mnem='', oper='', label='', ltype='Code'):
    r = copy.copy(proto)
    r.label, r.mnem, r.oper, r.ltype = label, mnem, oper, ltype
    r.comment = ''
    return r


def teeth(rows, syms, seg):
    ok = True

    def want(label, probs, red):
        nonlocal ok
        if bool(probs) != red:
            print('[check-bseg] FAIL: tooth "%s": %s %s' %
                  (label, 'NOT refused' if red else 'wrongly refused',
                   probs[:1]))
            ok = False
    want('clean control', analyze(rows, syms, seg), False)
    proto = next(r for r in rows if r.ltype == 'Code')
    idx = next(i for i, r in enumerate(rows) if r.label == 'PRC_INIT')
    m = list(rows)
    m.insert(idx + 1, mkrow(proto, 'jsr', 'VC_SUITE'))
    want('a kernel jsr VC_SUITE', analyze(m, syms, seg), True)
    s2 = dict(syms, BSEG_END=0xB900, BSEG_SIG=0xB8FF)
    want('BSEG_END past $B800', analyze(rows, s2, seg), True)
    # the poison after the load: swap the stz with the jsr KSEG_ONE
    ent = next(i for i, r in enumerate(rows) if r.label == 'ENTRY')
    iz = next(i for i in range(ent, len(rows)) if rows[i].mnem == 'stz'
              and norm(rows[i].oper) == 'BSEG_SIG')
    ij = next(i for i in range(iz, len(rows)) if rows[i].mnem == 'jsr'
              and norm(rows[i].oper) == 'KSEG_ONE')
    m = list(rows)
    m[iz], m[ij] = m[ij], m[iz]
    want('the poison after the load', analyze(m, syms, seg), True)
    bs = next(i for i, r in enumerate(rows) if r.label == 'BOOT_TAIL')
    lbl = next(r.label for r in rows[bs:] if r.label and
               K.is_global(r.label) and r.label != 'BOOT_TAIL')
    m = list(rows)
    m.insert(bs + 1, mkrow(proto, 'lda', '#<' + lbl))
    m.insert(bs + 2, mkrow(proto, 'sta', 'K_INTR_HOOK'))
    want('a hook store of a BSEG address', analyze(m, syms, seg), True)
    kr = next(i for i, r in enumerate(rows) if r.label == 'KSEG_RELOAD')
    m = list(rows)
    m.insert(kr + 1, mkrow(proto, 'lda', '#>BSEG_ORG'))
    want('BSEG named in KSEG_RELOAD', analyze(m, syms, seg), True)
    return ok


def add_decimals(syms):
    """The dump prints small equates in decimal (`BSEG_MAXPG = 20`);
    kledger's table only takes `$hex`."""
    pat = re.compile(r'^\s*(BSEG_MAXPG)\s*=\s*(\d+)\s*$', re.M)
    with open(LISTING, encoding='ascii', errors='replace') as fh:
        for m in pat.finditer(fh.read()):
            syms[m.group(1)] = int(m.group(2))


def static(verbose=True):
    if not os.path.exists(LISTING):
        print('[check-bseg] %s missing -- make play-image' % LISTING)
        return 2
    rows, syms = K.read_listing(LISTING)
    rows = enrich(rows)
    add_decimals(syms)
    seg = None
    if os.path.exists(BSEG_BIN):
        with open(BSEG_BIN, 'rb') as fh:
            seg = fh.read()
    else:
        print('[check-bseg] %s missing -- make play-image' % BSEG_BIN)
        return 2
    ok = teeth(rows, syms, seg)
    probs = analyze(rows, syms, seg)
    for q in probs:
        print('[check-bseg] FAIL: ' + q)
    if ok and not probs:
        print('[check-bseg] static PASS: S1 layout $%04X-$%04X, S2 only '
              'the five loader rows, S3 nothing reloads it; 5 built-in '
              'teeth refused, clean control passed' %
              (syms['BSEG_ORG'], syms['BSEG_END']))
        return 0
    return 1


# --------------------------------------------------------------------
# dynamic
# --------------------------------------------------------------------
def main():
    return static()


if __name__ == '__main__':
    sys.exit(main())
