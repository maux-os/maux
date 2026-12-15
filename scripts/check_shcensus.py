#!/usr/bin/env python3
"""check_shcensus.py -- SH-ARGCOPY R7: the low-window census
(docs/SH-ARGCOPY.md sec 2 precondition 1 and amendments A6, A10; called
from scripts/check_modules.py, so it runs in preflight and in every
sweep).

WHY. sh keeps its editor history ring in the low window at
$0600-$07FF (SH-ARGCOPY), which is where the kernel packed the
ENVIRONMENT's strings when sh was spawned. That is sound only while
nothing in sh reads those strings after ENV_IMPORT has copied them
into the variable table. env.s is linked whole, so GETENV and ENVPASS
sit in the image as dead code; the claim "nothing reaches them" is a
property of the code, and prose or a one-off grep does not keep it true.

WHAT IT CHECKS (review 2 of SH-ARGCOPY rebuilt this on ASSEMBLED
values; review 1's source-token census was escapable by evaluated
operands: `lda $100*6`, `:LOW equ $0200`, `LOW equ SOME_LABEL`, an
instruction in a `.equ` file, an arbitrary alias-pass cap). There is no
tokenizer and no evaluator here any more. sh.s is assembled by
merlin32 `-v1` in a PRIVATE tree (scripts/arena.py, the house
mechanism: nothing in the shared tree is written, and the listing cannot
be stale, because it is made from the sources on every run) and the
census reads the LISTING: every line merlin32 emitted bytes for, in the
sh.s closure AND its two LC segments, with the resolved object code.
Each instruction is decoded from its OPCODE BYTE (a 65C02 table), so the
operand is the value the assembler put in the image, however it was
spelled:

  * abs / abs,x / abs,y / jmp (abs) / jmp (abs,x): the 16-bit operand.
    A plain abs is flagged when it lies in $0200-$07FF; an INDEXED abs
    when base..base+255 can reach the window ($0101-$07FF), since
    `lda $01FF,y` is a window read for y >= 1; jmp (abs) from $01FF (it
    reads $01FF/$0200) and jmp (abs,x) from $0100 (x=$FF reaches +256). Zero-page operands are
    below $0100 by encoding and cannot be in the window.
  * DATA ROWS (review 3): `hex AD,00,06` executes as `lda $0600`, so
    every position of every hex/dfb/asc/str/ds row is tested for
    [abs-family opcode][lo][hi] with a target in the window (same opcode
    set and bounds as code rows), sliding across row boundaries inside one
    contiguous run. The bytes come from the private tree's sh.bin, which
    is cross-checked against the listing's printed bytes. Immediate forms
    are NOT tested in data (a text byte followed by a digit is noise).
  * ENTRY RULES (review 4), which close what a byte scan of code cannot:
    every DIRECT jsr/jmp abs and every relative branch (bra, bbr, bbs
    included) must land on the first byte of a listed Code row (or
    outside the image); and a Data row of ANY directive, da/dw/ddb
    included, that follows a Code row in the same contiguous run is a
    FALLTHROUGH and must be pinned unless that instruction ends flow
    (rts, rti, jmp, bra, brk, stp). So opcodes hidden in word directives
    or in the operand byte of another instruction are reachable only by
    an indirect or computed jump -- the declared run-time gap. Operand
    bytes of Code rows are NOT scanned at every offset: that would pin
    coincidences that shift on each rebuild.
  * `#>expr` immediates whose byte is $02-$07 (the high byte of an
    address in the window; the source column says `#>`, the byte says
    which page).
  * `da`/`dw` words in the window (an address stored in a table).
  * ANY operand (or `da` word, or `#<`/`#>` of a name) that denotes the
    address of the dead environment readers GETENV, ENVNTH or ENVPASS:
    a call or a jump to them reaches code that reads the window.

The census is a MULTISET keyed by (enclosing GLOBAL label, kind,
target): kind is the mnemonic and operand mode ("lda abs,y", "da"),
target the resolved base ("$0200") or the reader's name. Not by raw
code address, so it survives a rebuild that moves code; a second
identical reference under a rostered label still fails (count), and so
does a pin whose count fell (a stale pin hides the next addition).

INPUT GUARDS. FRESHNESS comes from the private fresh assembly (a new
empty build/ per run, arena.py private_tree): there is no cached listing
to be stale. On top of that, a gate that reads nothing must not pass:
merlin32 failing or absent; fewer than MIN_CODE instruction lines; ANY
closure file (a `.equ` included) with no row in the listing; ANY
code-bearing source line of a closure file with no listing row
(completeness); a listing line whose opcode differs from the source's at
that (file, line) (a sanity tie on the OPCODE only -- the listing prints
resolved operands, so operand text is not compared and is not claimed);
listing bytes that differ from the assembled sh.bin, or a byte total that
disagrees with it; a decoded length that disagrees with the Size column;
an unreadable multi-word `da`.

pathres.s (which calls GETENV) must not be in the closure either. Only
`put` and `use` are traversed for the file closure; any other inclusion
op (putbin, lnk, cat, ldr, sav) is refused, since its bytes would not be
decodable instructions.

ACCEPTED GAP (A6, trigger named there): a pointer built at RUN TIME from
plain immediates -- `lda #0 / sta zp / lda #2 / sta zp+1`, then
`lda (zp),y` -- and a `dfb`/`db` byte table of address halves. Neither
exposes an address to a static scan. Mitigations that remain: the `#>`
immediate form above, and the dynamic row lr_r6 (the first write to the
child's $0600 must come after ENV_IMPORT). Trigger: the first change
that gives sh a consumer of argv or environment STRINGS through a
pointer that is not loaded from ARGV/ARGC/GETARG (`set --`, a
`getopts` that walks the raw argv, an xargs-style spawn path).

ROSTER_BASE is the census of main 67bdf72d. ROSTER_ARGCOPY is what the
SH-ARGCOPY change adds, each line with its reason. The gate pins their
sum; `--base` pins ROSTER_BASE alone, which is how the script is shown
green on 67bdf72d (`--root DIR` points it at another checkout, which is
assembled in a private tree of its own).

REVIEW TRIGGER. A new reader or writer in sh of anything in the staged
window is allowed only after SH-ARGCOPY's rule is re-read: the ring owns
$0600-$07FF, and argv's strings are protected only by the ED_HOFF check at
entry. The same goes for a future `set --`, which must keep new
positional strings out of $0300-$07FF.
"""
import collections
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import arena  # noqa: E402 -- merlin32 -v1 private-tree assembly

LO, HI = 0x0200, 0x07FF
LOAD_BASE = 0x0800              # sh.bin loads here (inc/mm.procbank.equ)
READERS = ('GETENV', 'ENVNTH', 'ENVPASS')
MIN_CODE = 5000                 # sh has ~15,000; a near-empty read fails

ENDS = {0x60, 0x40, 0x4C, 0x6C, 0x7C, 0x80, 0x00, 0xDB}   # rts rti jmp x3 bra brk stp
REL1 = {0x10, 0x30, 0x50, 0x70, 0x80, 0x90, 0xB0, 0xD0, 0xF0}

INCLUDE = {'put', 'use'}
OTHER_INCLUDE = {'putbin', 'lnk', 'cat', 'ldr', 'sav', 'save'}

# 65C02 opcodes whose operand is a 16-bit address (or an immediate).
_ABS = {0x0C: 'tsb', 0x0D: 'ora', 0x0E: 'asl', 0x1C: 'trb', 0x20: 'jsr',
        0x2C: 'bit', 0x2D: 'and', 0x2E: 'rol', 0x4C: 'jmp', 0x4D: 'eor',
        0x4E: 'lsr', 0x6D: 'adc', 0x6E: 'ror', 0x8C: 'sty', 0x8D: 'sta',
        0x8E: 'stx', 0x9C: 'stz', 0xAC: 'ldy', 0xAD: 'lda', 0xAE: 'ldx',
        0xCC: 'cpy', 0xCD: 'cmp', 0xCE: 'dec', 0xEC: 'cpx', 0xED: 'sbc',
        0xEE: 'inc'}
_ABSX = {0x1D: 'ora', 0x1E: 'asl', 0x3C: 'bit', 0x3D: 'and', 0x3E: 'rol',
         0x5D: 'eor', 0x5E: 'lsr', 0x7D: 'adc', 0x7E: 'ror', 0x9D: 'sta',
         0x9E: 'stz', 0xBC: 'ldy', 0xBD: 'lda', 0xDD: 'cmp', 0xDE: 'dec',
         0xFD: 'sbc', 0xFE: 'inc'}
_ABSY = {0x19: 'ora', 0x39: 'and', 0x59: 'eor', 0x79: 'adc', 0x99: 'sta',
         0xB9: 'lda', 0xBE: 'ldx', 0xD9: 'cmp', 0xF9: 'sbc'}
_IND = {0x6C: 'jmp'}
_INDX = {0x7C: 'jmp'}
_IMM = {0x09: 'ora', 0x29: 'and', 0x49: 'eor', 0x69: 'adc', 0x89: 'bit',
        0xA0: 'ldy', 0xA2: 'ldx', 0xA9: 'lda', 0xC0: 'cpy', 0xC9: 'cmp',
        0xE0: 'cpx', 0xE9: 'sbc'}

# ---------------------------------------------------------------------
# (enclosing global label, kind, target) -> occurrences
# ---------------------------------------------------------------------
ROSTER_BASE = collections.Counter({
    # --- numeric DATA WORDS that merely equal addresses in the window.
    # `da 10000` is the power-of-ten table's 1000 ($03E8); `da 512` is
    # a read request count. Neither is dereferenced as an address.
    ('POW10', 'da', '$03E8'): 1,
    ('SH_GRPARM_REQ', 'da', '$0200'): 1,
    # --- BYTE COINCIDENCES in Data rows (the scan tests every position of
    # a hex/dfb/asc/ds row for [abs-family opcode][lo][hi] into the
    # window). All six are constant data that is never executed:
    # ED_CSIC is the ^P ^N ^F ^B key table ($0E,$06,$02 reads as
    # asl $0206 with the byte before it); RD_FN1..RD_FN4 are the
    # counted names "tty1".."tty4" ($79 'y', '1'..'4', then the next
    # name's length 4: adc $043n,y); RD_FN5 ends "ll" + the length 5 of
    # the next name: jmp ($056C). No code falls into any of them.
    ('ED_CSIC', 'data asl abs', '$0206'): 1,
    ('RD_FN1', 'data adc abs,y', '$0431'): 1,
    ('RD_FN2', 'data adc abs,y', '$0432'): 1,
    ('RD_FN3', 'data adc abs,y', '$0433'): 1,
    ('RD_FN4', 'data adc abs,y', '$0434'): 1,
    ('RD_FN5', 'data jmp (abs)', '$056C'): 1,
    # --- the ONE live call: ENV_IMPORT copies the environment into the
    # variable table, which is the point after which the strings are dead.
    ('ENV_IMPORT', 'jsr abs', 'ENVNTH'): 1,
    # --- liba/env.s bodies. GETENV and ENVPASS are DEAD code in sh's
    # image (nothing calls them; the jsr row above is the only call into
    # this file and the census fails on any other). ENVNTH is the
    # pre-import reader: ENV_IMPORT runs it before the ring is first
    # written (lr_r6 proves the order).
    ('GETENV', 'lda abs', '$0200'): 1,       # argc, to find envc
    ('GETENV', 'lda abs,y', '$0201'): 3,     # envc, envp[i] lo/hi
    ('ENVNTH', 'lda abs', '$0200'): 1,       # same, pre-import
    ('ENVNTH', 'lda abs,y', '$0201'): 3,
    ('ENVPASS', 'lda abs', '$0200'): 1,      # argc, dead
    ('ENVPASS', 'lda abs,y', '$0201'): 1,    # envc, dead
    ('ENVPASS', 'sta abs,y', '$0201'): 2,    # stages envp, dead
    ('ENVPASS', 'lda #>', '>$02'): 1,         # #>ARGV pointer high, dead
    # --- liba/argv.s GETARG: the positional reader. It may run after
    # the import, on argv's strings; that is safe because the ED_HOFF
    # check at START turns the ring off whenever argv ends above $0600.
    ('GETARG', 'cmp abs', '$0200'): 1,       # index vs argc
    ('GETARG', 'lda abs,x', '$0201'): 1,     # argv[i] pointer lo
    ('GETARG', 'lda abs,x', '$0202'): 1,     # argv[i] pointer hi
    # --- sh's own readers of argc ($0200: the header byte, never an
    # environment string): startup, $#, $*, shift.
    ('START', 'lda abs', '$0200'): 2,
    ('START', 'cmp abs', '$0200'): 1,
    ('EMITHASH', 'lda abs', '$0200'): 1,
    ('EMITSTAR', 'lda abs', '$0200'): 1,
    ('CHCK_SHIFT', 'lda abs', '$0200'): 1,
    # --- ED_HADD compares the history length with ED_RINGP1 (= 513, a
    # SIZE whose high byte happens to be 2): no address read.
    ('ED_HADD', 'cmp #>', '>$02'): 1,
})
# What the SH-ARGCOPY change adds, each with its reason: six references,
# the same six the review-1 token census pinned, now seen as operands.
ROSTER_ARGCOPY = collections.Counter({
    # the argv-end check at START: `lda ARGC` (the argc 0 test, then
    # GETARG) and the compare of the last NUL's page with >ED_HRING
    ('START', 'lda abs', '$0200'): 1,
    ('START', 'cmp #>', '>$06'): 1,
    # the ring is now a constant ($0600) rather than a dead-copy
    # symbol: ED_HADD's put (sta abs), its slide (sta abs,y) and its
    # `ora #>ED_HRING` page build, and ED_HFIND's `lda #>ED_HRING`.
    # Four pre-existing ring operations whose address moved INTO the
    # watched window, not four new instructions.
    ('ED_HADD', 'sta abs', '$0600'): 1,
    ('ED_HADD', 'sta abs,y', '$0600'): 1,
    ('ED_HADD', 'ora #>', '>$06'): 1,
    ('ED_HFIND', 'lda #>', '>$06'): 1,
})
ROSTER = ROSTER_BASE + ROSTER_ARGCOPY


SYM_RE = re.compile(r'^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*\{*\$([0-9A-Fa-f]+)\}*\s*$')
BYTES_RE = re.compile(r'^\s*(?:[0-9A-Fa-f]{2})/([0-9A-Fa-f]{4})\s*'
                      r'(?::\s*((?:[0-9A-Fa-f]{2} ?)*))?\s*$')
FILE_RE = re.compile(r'^\s*(\d+)\s+(\S+)\s+(\d+)\s*$')
LOCAL_FIRST = (':', '_', ']')
WORD_OPS = {'da', 'dw', 'ddb'}
BAD_WORD_OPS = {'adr', 'adrl'}


def word_list(arg, syms, shown, op):
    """The bytes of `da A,B,C`: the listing shows only the first four, so
    each operand must be a plain symbol (its value is the assembler's own
    symbol table) or a number; the first words are checked against what
    the listing shows. None if anything else."""
    out = bytearray()
    for tok in arg.split(','):
        if re.fullmatch(r'\$[0-9A-Fa-f]+', tok):
            v = int(tok[1:], 16)
        elif tok.isdigit():
            v = int(tok)
        elif tok in syms:
            v = syms[tok]
        else:
            return None
        out += bytes([v >> 8, v & 255]) if op == 'ddb' \
            else bytes([v & 255, v >> 8])
    return bytes(out) if bytes(out[:len(shown)]) == shown else None


def listing_rows(lines):
    """merlin32 -v1 listing -> (rows, symbol lines).  A row is
    (type, basename, srcline, addr, size, bytes, source_text)."""
    rows, syms = [], {}
    for ln in lines:
        p = ln.rstrip('\n').split('|', 7)
        if len(p) == 8:
            fm = FILE_RE.match(p[1])
            if not fm:
                continue
            typ = p[2].strip()
            size = p[5].strip()
            bm = BYTES_RE.match(p[6])
            if not bm or not size.isdigit():
                continue
            bs = bytes.fromhex((bm.group(2) or '').replace(' ', ''))
            rows.append((typ, os.path.basename(fm.group(2)),
                         int(fm.group(3)), int(bm.group(1), 16),
                         int(size), bs, p[7][1:] if p[7][:1] == ' '
                         else p[7]))
            continue
        m = SYM_RE.match(ln)
        if m:
            syms[m.group(1)] = int(m.group(2), 16)
    return rows, syms


def src_fields(text):
    """(label or None, opcode lowercase or None, operand text)."""
    code = text.split(';')[0].rstrip()
    toks = code.split()
    if not toks:
        return None, None, ''
    label = None
    if code[0] not in ' \t':
        label = toks.pop(0)
    op = toks[0].lower() if toks else None
    return label, op, (toks[1] if len(toks) > 1 else '')


def is_local(label):
    # `:name` is rewritten by merlin32 to `ozunid_N` in the listing
    return label[0] in LOCAL_FIRST or label.startswith('ozunid_')


def strip(line):
    """Code part of a source line: no `*` comment lines, no `;` tail,
    no quoted strings."""
    if not line.strip() or line.lstrip().startswith('*'):
        return ''
    out = re.sub(r'"[^"]*"', '""', line)
    out = re.sub(r"'[^']*'", "''", out)
    return out.split(';')[0].rstrip()


def split(code):
    toks = code.split()
    if not toks:
        return None, None, ''
    label = None
    if code[0] not in ' \t':
        label = toks.pop(0)
    op = toks[0].lower() if toks else None
    return label, op, (toks[1] if len(toks) > 1 else '')


def closure(top, refused):
    """Every file reachable from `top` through put/use, in order."""
    seen, order = set(), []

    def walk(path):
        path = os.path.normpath(path)
        if path in seen or not os.path.exists(path):
            return
        seen.add(path)
        order.append(path)
        for line in open(path, errors='replace'):
            _, op, arg = split(strip(line))
            if op in INCLUDE and arg:
                walk(os.path.join(os.path.dirname(path), arg))
            elif op in OTHER_INCLUDE:
                refused.append((os.path.basename(path), op))

    walk(top)
    return order


def assemble(root):
    """merlin32 -v1 of <root>/src/bin/sh.s in a private tree (the
    freshness guarantee: a new empty build/ every run, nothing cached);
    returns (listing lines, the assembled sh.bin bytes).  RuntimeError
    (never a silent empty result) on any failure."""
    saved = arena.ROOT, arena.BUILD
    arena.ROOT, arena.BUILD = root, os.path.join(root, 'build')
    try:
        with arena.private_tree() as tmp:
            r = subprocess.run(
                [os.environ.get('MERLIN32', 'merlin32'), '-v1', 'sh.s'],
                cwd=os.path.join(tmp, 'src', 'bin'), stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True)
            out = os.path.join(tmp, 'build', 'sh.bin_Output.txt')
            binf = os.path.join(tmp, 'build', 'sh.bin')
            if r.returncode != 0 or not os.path.exists(out) \
                    or not os.path.exists(binf):
                raise RuntimeError(
                    f'merlin32 -v1 sh.s did not write sh.bin and its '
                    f'listing (exit {r.returncode}):\n{r.stdout[-2000:]}')
            with open(out, errors='replace') as fh:
                lines = fh.readlines()
            with open(binf, 'rb') as fh:
                return lines, fh.read()
    finally:
        arena.ROOT, arena.BUILD = saved


def classify(o):
    """(mnemonic, mode, lowest base that reaches the window) for an
    opcode with a 16-bit operand, else None.  abs: the operand itself;
    indexed abs: base+255 can reach; jmp (abs) reads base and base+1;
    jmp (abs,x) reads up to base+256."""
    for tab, mode, lo in ((_ABS, 'abs', LO), (_ABSX, 'abs,x', LO - 255),
                          (_ABSY, 'abs,y', LO - 255),
                          (_IND, '(abs)', LO - 1),
                          (_INDX, '(abs,x)', LO - 256)):
        if o in tab:
            return tab[o], mode, lo
    return None


def census(lines, files, failures, binary=None):
    """The assembled census: Counter of (label, kind, target)."""
    rows, syms = listing_rows(lines)
    found = collections.Counter()
    code = [r for r in rows if r[0] == 'Code' and r[4] > 0]
    if len(code) < MIN_CODE:
        failures.append(f'shcensus: the listing holds {len(code)} '
                        f'instruction lines (< {MIN_CODE}) -- it was not '
                        f'read; a census over nothing proves nothing')
        return found
    missing = [r for r in READERS if r not in syms]
    if missing:
        failures.append(f'shcensus: reader symbol(s) {missing} absent from '
                        f'the listing\'s symbol table')
        return found
    bybase = {}
    for f in files:
        bybase.setdefault(os.path.basename(f), []).append(f)
    # COMPLETENESS: every closure file (a .equ included) must appear, and
    # every code-bearing source line of it must have a listing row.
    listed = collections.defaultdict(set)
    for r in rows:
        listed[r[1]].add(r[2])
    for base, paths in bybase.items():
        if base not in listed:
            failures.append(f'shcensus: closure file {base} has no line in '
                            f'the listing -- not assembled, or the listing '
                            f'is not of this source')
            continue
        if len(paths) != 1:
            continue
        gone = [i + 1 for i, ln in enumerate(
            open(paths[0], errors='replace').read().split('\n'))
            if strip(ln).strip() and i + 1 not in listed[base]]
        if gone:
            failures.append(f'shcensus: {base} line(s) {gone[:5]} have no '
                            f'row in the listing -- a partial or stale '
                            f'listing')
    srccache = {}

    def srcline(base, n):
        paths = bybase.get(base)
        if not paths or len(paths) != 1:
            return None
        if base not in srccache:
            srccache[base] = open(paths[0], errors='replace').read(
            ).split('\n')
        s = srccache[base]
        return s[n - 1] if 0 < n <= len(s) else ''

    # pass 1: reader spans (label -> [start, end))
    label, span = '<top>', {r: [syms[r], syms[r]] for r in READERS}
    for typ, base, n, addr, size, bs, text in rows:
        if typ not in ('Code', 'Data', 'Empty'):
            continue
        lab, op, arg = src_fields(text)
        if lab and not is_local(lab):
            label = lab
        if label in span and size:
            span[label][1] = max(span[label][1], addr + size)

    def reader_at(v):
        for r, (a, b) in span.items():
            if a <= v < b:
                return r if v == a else f'{r}+{v - a}'
        return None

    label, tied, bad_tie = '<top>', 0, 0
    stream, off, prev, dataop = [], 0, None, {}
    for typ, base, n, addr, size, bs, text in rows:
        if typ in ('Code', 'Data', 'Empty'):
            lab, op, arg = src_fields(text)
            if lab and not is_local(lab):
                label = lab
        if typ not in ('Code', 'Data') or not size:
            continue
        if binary is None or binary[off:off + len(bs)] != bs:
            failures.append(f'shcensus: {base}:{n} listing bytes differ '
                            f'from the assembled sh.bin at offset {off}')
            return found
        if prev is None or addr != prev:
            seg_id = len(stream)
        stream.append((off, size, seg_id, label, base, n, typ, bs[0], op,
                       addr))
        prev, off = addr + size, off + size
        # the listing must be of THIS source: same opcode on that line
        sl = srcline(base, n)
        if sl is not None:
            _, sop, _ = split(strip(sl))
            tied += 1
            if sop != op:
                bad_tie += 1
                if bad_tie <= 3:
                    failures.append(
                        f'shcensus: listing line {base}:{n} says '
                        f'`{op}`, the source says `{sop}` -- the listing '
                        f'is not of this source')
        if typ == 'Data':
            dataop[(base, n)] = op
            if op in BAD_WORD_OPS:
                failures.append(f'shcensus: {base}:{n} uses `{op}`, a word '
                                f'directive the census cannot read')
                continue
            if op not in WORD_OPS:
                continue                # text, bytes, ds: not an address
            if len(bs) != size:
                bs = word_list(arg, syms, bs, op)
                if bs is None:
                    failures.append(
                        f'shcensus: {base}:{n} `{op}` emits {size} bytes '
                        f'but the listing shows fewer, and its operands '
                        f'are not plain symbols/numbers -- a word list '
                        f'the census cannot read')
                    continue
            for i in range(0, size - 1, 2):
                w = (bs[i] << 8 | bs[i + 1]) if op == 'ddb' \
                    else (bs[i + 1] << 8 | bs[i])
                r = reader_at(w)
                if r:
                    found[(label, op, r)] += 1
                elif LO <= w <= HI:
                    found[(label, op, '$%04X' % w)] += 1
            continue
        # an instruction: decode from the opcode byte
        if len(bs) != size or not bs:
            failures.append(f'shcensus: {base}:{n} lists {len(bs)} object '
                            f'bytes for size {size}')
            continue
        o = bs[0]
        if o in _IMM:
            if size != 2:
                failures.append(f'shcensus: {base}:{n} immediate size {size}')
                continue
            half = arg[:2]
            if half == '#>' and 2 <= bs[1] <= 7:
                found[(label, _IMM[o] + ' #>', '>$%02X' % bs[1])] += 1
            for r in READERS:
                if half in ('#<', '#>') and r in arg and \
                        bs[1] == ((syms[r] if half == '#<'
                                   else syms[r] >> 8) & 0xFF):
                    found[(label, _IMM[o] + ' ' + half, r)] += 1
            continue
        cl = classify(o)
        if cl is None:
            continue                    # zp, implied, relative: no window
        mn, mode, lo = cl
        if size != 3:
            failures.append(f'shcensus: {base}:{n} `{mn} {mode}` has size '
                            f'{size}, not 3')
            continue
        v = bs[1] | bs[2] << 8
        kind = f'{mn} {mode}'
        r = reader_at(v)
        if r:
            found[(label, kind, r)] += 1
        if lo <= v <= HI:
            found[(label, kind, '$%04X' % v)] += 1
    if binary is None or off != len(binary):
        failures.append(f'shcensus: the listing accounts for {off} bytes, '
                        f'sh.bin has {len(binary or b"")}')
        return found
    # DATA ROWS THAT EXECUTE. hex/dfb/asc/str/ds bytes are not decoded
    # as code (high-bit text is full of opcode-looking bytes) but every
    # position in a Data row is tested for [abs-family opcode][lo][hi]
    # whose target is in the window, across row boundaries within one
    # contiguous run (the next two bytes may belong to the next row).
    # da/dw/ddb rows are skipped as window STARTS: they are read as
    # words above, and their bytes are addresses that move on every
    # rebuild, so a coincidence there would break the roster for no reason.
    seg = []
    for ent in stream:
        seg += [ent[2]] * ent[1]
    # FALLTHROUGH: a Data row (any directive, da/dw/ddb too) that follows a
    # Code row in the same contiguous run is executed by falling off that
    # instruction unless it ends flow unconditionally.
    for prev_e, ent in zip(stream, stream[1:]):
        if ent[6] == 'Data' and prev_e[6] == 'Code' and ent[2] == prev_e[2] \
                and prev_e[7] not in ENDS:
            found[(prev_e[3], f'falls into {ent[8]}',
                   '%s:%d' % (ent[4], ent[5]))] += 1
    # DIRECT TRANSFERS: jsr/jmp abs and every relative branch must land
    # on the first byte of a Code row at its RUN address, or outside the
    # image altogether. The image is the whole loaded interval
    # [LOAD_BASE, LOAD_BASE+len(sh.bin)), so the LC segments' dead low
    # copies (flat from SH_SEG_LOW) count as in-image and are NOT added
    # to `starts`: a jump into one fails.
    starts = {e[9] for e in stream if e[6] == 'Code'}
    covered = set()
    for e in stream:
        covered.update(range(e[9], e[9] + e[1]))
    for e in stream:
        if e[6] != 'Code':
            continue
        o = e[7]
        eoff, esize = e[0], e[1]
        if o in (0x20, 0x4C):
            t = binary[eoff + 1] | binary[eoff + 2] << 8
        elif o in REL1 or (o & 0x0F) == 0x0F:
            rel = binary[eoff + esize - 1]
            t = (e[9] + esize + (rel - 256 if rel > 127 else rel)) & 0xFFFF
        else:
            continue
        if (t in covered or LOAD_BASE <= t < LOAD_BASE + len(binary)) \
                and t not in starts:
            found[(e[3], 'enters mid-instruction/data',
                   '%s:%d' % (e[4], e[5]))] += 1
    for off0, size, sid, lab, base, n, typ, _b, _o, _a in stream:
        if typ != 'Data' or dataop.get((base, n)) in WORD_OPS:
            continue
        for i in range(off0, off0 + size):
            if i + 2 >= len(binary) or seg[i + 2] != sid:
                continue
            cl = classify(binary[i])
            if cl is None:
                continue
            mn, mode, lo = cl
            v = binary[i + 1] | binary[i + 2] << 8
            r = reader_at(v)
            if r:
                found[(lab, f'data {mn} {mode}', r)] += 1
            if lo <= v <= HI:
                found[(lab, f'data {mn} {mode}', '$%04X' % v)] += 1
    if tied < MIN_CODE:
        failures.append(f'shcensus: only {tied} listing lines could be tied '
                        f'to source text (< {MIN_CODE})')
    return found


def run_all(root=ROOT, roster=None, listing=None, binary=None):
    roster = ROSTER if roster is None else roster
    failures = []
    refused = []
    top = os.path.join(root, 'src', 'bin', 'sh.s')
    files = closure(top, refused)
    if not files:
        return [f'check-shcensus: {top} not readable']
    for base, op in refused:
        failures.append(f'shcensus: {base} uses `{op}`, an inclusion form '
                        f'the census does not traverse')
    names = {os.path.basename(f) for f in files}
    if 'pathres.s' in names:
        failures.append('shcensus: pathres.s is linked into sh -- it '
                        'calls GETENV, which reads the environment strings '
                        'SH-ARGCOPY overwrites after ENV_IMPORT')
    try:
        if listing is not None:
            lines = listing
        else:
            lines, binary = assemble(root)
    except Exception as exc:                        # noqa: BLE001
        failures.append(f'shcensus: could not assemble sh.s for the census '
                        f'({exc}) -- no listing, no census; this is a '
                        f'failure, not a skip')
        return failures
    got = census(lines, files, failures, binary)
    for key in sorted(set(got) | set(roster)):
        have, want = got.get(key, 0), roster.get(key, 0)
        if have == want:
            continue
        lab, kind, tgt = key
        if have > want:
            failures.append(
                f'shcensus: {have - want} NEW reference(s) to {tgt} '
                f'({kind}) under {lab} (pinned {want}, found {have}): '
                f'after ENV_IMPORT the environment strings are dead '
                f'(SH-ARGCOPY puts the history ring on them); re-read '
                f'docs/SH-ARGCOPY.md before adding this to the roster in '
                f'scripts/check_shcensus.py')
        else:
            failures.append(
                f'shcensus: the pinned roster entry ({lab}, {kind}, {tgt})'
                f' x{want} is now x{have} -- update the roster so a stale '
                f'pin cannot hide the next addition')
    return failures


def main():
    args = sys.argv[1:]
    root = ROOT
    if '--root' in args:
        root = os.path.abspath(args[args.index('--root') + 1])
    roster = ROSTER_BASE if '--base' in args else ROSTER
    if '--print' in args:
        fails = []
        lines, binary = assemble(root)
        got = census(lines, closure(
            os.path.join(root, 'src', 'bin', 'sh.s'), []), fails, binary)
        for k in sorted(got):
            print(k, got[k])
        for f in fails:
            print('FAIL', f)
        print('references:', sum(got.values()))
        return 1 if fails else 0
    fails = run_all(root, roster)
    for f in fails:
        print(f'[check-shcensus] FAIL: {f}', file=sys.stderr)
    if fails:
        return 1
    print(f'[check-shcensus] PASS: {sum(roster.values())} pinned '
          f'reference(s)' + (' (base roster)' if '--base' in args else ''))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
