#!/usr/bin/env python3
"""check_egrep_zp.py -- `check-egrep-zp`: the zero-page audit of the LINKED native egrep
(docs/EGREP-B1-DESIGN.md section 4; gate-writer G2).

The audit reads the assembled program, not the equate blocks: src/bin/egrep.s is assembled with
`merlin32 -v1` in a PRIVATE tree (scripts/arena.py private_tree; nothing in the shared build/ is written), the
`*_Output.txt` listing gives every source line's type, address and object bytes, and every line of type
`Code` is decoded with a 65C02 opcode table (opcode -> mnemonic, mode, length) written below.  Lines of
type Data / Directive / Dum / Equivalence are not instructions and are never decoded.

Every ZERO-PAGE operand of every instruction -- direct, indexed (,x ,y), indirect (zp), indexed
indirect (zp,x), indirect indexed (zp),y, RMB/SMB, TSB/TRB/STZ, and the zero-page operand of BBR/BBS --
must lie in
    $10-$7F   egrep's own (engine $10-$2F, compiler $40-$5F, body $60-$7F)
    $E0-$F1   liba (inc/zp.equ)
and never $FF (the kernel's K_LCBANK cell).  A (zp) / (zp),y pointer occupies TWO bytes: the byte after
the operand must lie in the same set.  The per-module partition of design section 4 is checked too.

The compiler is two files (egrepcomp.s parse half, egrepcomp2.s post-pass half); both belong to the
compiler region.

Rows (PASS name / FAIL name got .. want ..; verdict line `[check-egrep-zp] PASS|FAIL`):
  zp-assemble          merlin32 -v1 assembles src/bin/egrep.s clean and writes the listing
  zp-table-complete    the opcode table defines the 212 opcodes of the 65C02 (plus WAI/STP), no more
  zp-decode-complete   every `Code` line decodes: opcode defined, length == the listing's byte count,
                       mnemonic == the source's, '#' operand <=> immediate mode
  zp-seen              the audit saw instructions and ZP operands in every module (a parser that sees
                       nothing must not pass)
  zp-operands-allowed  every ZP operand is in $10-$7F or $E0-$F1
  zp-no-low            no ZP operand below $10
  zp-no-ff             no ZP operand $FF
  zp-pointer-pairs     the second byte of every (zp)/(zp),y pointer is allowed too
  zp-part-engine / -compiler / -body / -liba
                       engine, compiler, body modules touch only their own range (or liba's); the liba
                       modules touch only $E0-$F1
  zp-operand-XX        one FAIL row per offending operand value XX (hex), naming the first sites
Teeth: scripts/teeth_egrep_zp.py (`lda $05` and `sta $FF` planted in the source)."""
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import arena  # noqa: E402
from egrep_g2 import Gate  # noqa: E402

OWN_LO, OWN_HI = 0x10, 0x7F
LIBA_LO, LIBA_HI = 0xE0, 0xF1
MODULES = {                       # source file -> (module, allowed own range)
    'egrepeng.s': ('engine', (0x10, 0x2F)),
    'egrepcomp.s': ('compiler', (0x40, 0x5F)),
    'egrepcomp2.s': ('compiler', (0x40, 0x5F)),       # the compiler's post-pass half
    'egrepbody.s': ('body', (0x60, 0x7F)),
}
LIBA_FILES = ('string.s', 'mli.s', 'stdio.s', 'stdiofl.s', 'print.s', 'num.s', 'argv.s', 'getopt.s',
              'syscalls.s', 'libabss.s')

# ---------------------------------------------------------------- the 65C02 opcode table
# modes: imp acc imm zp zpx zpy abs abx aby ind inx iny izp rel abi(= (abs,x)) zpr(= bbr/bbs: zp, rel)
_ROWS = """
BRK:imp ORA:inx -:imm - TSB:zp ORA:zp ASL:zp RMB0:zp PHP:imp ORA:imm ASL:acc - TSB:abs ORA:abs ASL:abs BBR0:zpr
BPL:rel ORA:iny ORA:izp - TRB:zp ORA:zpx ASL:zpx RMB1:zp CLC:imp ORA:aby INC:acc - TRB:abs ORA:abx ASL:abx BBR1:zpr
JSR:abs AND:inx - - BIT:zp AND:zp ROL:zp RMB2:zp PLP:imp AND:imm ROL:acc - BIT:abs AND:abs ROL:abs BBR2:zpr
BMI:rel AND:iny AND:izp - BIT:zpx AND:zpx ROL:zpx RMB3:zp SEC:imp AND:aby DEC:acc - BIT:abx AND:abx ROL:abx BBR3:zpr
RTI:imp EOR:inx - - - EOR:zp LSR:zp RMB4:zp PHA:imp EOR:imm LSR:acc - JMP:abs EOR:abs LSR:abs BBR4:zpr
BVC:rel EOR:iny EOR:izp - - EOR:zpx LSR:zpx RMB5:zp CLI:imp EOR:aby PHY:imp - - EOR:abx LSR:abx BBR5:zpr
RTS:imp ADC:inx - - STZ:zp ADC:zp ROR:zp RMB6:zp PLA:imp ADC:imm ROR:acc - JMP:ind ADC:abs ROR:abs BBR6:zpr
BVS:rel ADC:iny ADC:izp - STZ:zpx ADC:zpx ROR:zpx RMB7:zp SEI:imp ADC:aby PLY:imp - JMP:abi ADC:abx ROR:abx BBR7:zpr
BRA:rel STA:inx - - STY:zp STA:zp STX:zp SMB0:zp DEY:imp BIT:imm TXA:imp - STY:abs STA:abs STX:abs BBS0:zpr
BCC:rel STA:iny STA:izp - STY:zpx STA:zpx STX:zpy SMB1:zp TYA:imp STA:aby TXS:imp - STZ:abs STA:abx STZ:abx BBS1:zpr
LDY:imm LDA:inx LDX:imm - LDY:zp LDA:zp LDX:zp SMB2:zp TAY:imp LDA:imm TAX:imp - LDY:abs LDA:abs LDX:abs BBS2:zpr
BCS:rel LDA:iny LDA:izp - LDY:zpx LDA:zpx LDX:zpy SMB3:zp CLV:imp LDA:aby TSX:imp - LDY:abx LDA:abx LDX:aby BBS3:zpr
CPY:imm CMP:inx - - CPY:zp CMP:zp DEC:zp SMB4:zp INY:imp CMP:imm DEX:imp WAI:imp CPY:abs CMP:abs DEC:abs BBS4:zpr
BNE:rel CMP:iny CMP:izp - - CMP:zpx DEC:zpx SMB5:zp CLD:imp CMP:aby PHX:imp STP:imp - CMP:abx DEC:abx BBS5:zpr
CPX:imm SBC:inx - - CPX:zp SBC:zp INC:zp SMB6:zp INX:imp SBC:imm NOP:imp - CPX:abs SBC:abs INC:abs BBS6:zpr
BEQ:rel SBC:iny SBC:izp - - SBC:zpx INC:zpx SMB7:zp SED:imp SBC:aby PLX:imp - - SBC:abx INC:abx BBS7:zpr
"""
LEN = {'imp': 1, 'acc': 1, 'imm': 2, 'zp': 2, 'zpx': 2, 'zpy': 2, 'abs': 3, 'abx': 3, 'aby': 3, 'ind': 3,
       'inx': 2, 'iny': 2, 'izp': 2, 'rel': 2, 'abi': 3, 'zpr': 3}
ZPMODES = ('zp', 'zpx', 'zpy', 'inx', 'iny', 'izp', 'zpr')
POINTER_MODES = ('iny', 'izp')            # a two-byte pointer in zero page; (zp,x) depends on X


def build_table():
    toks = _ROWS.split()
    assert len(toks) == 256, len(toks)
    table = {}
    for op, t in enumerate(toks):
        if t.startswith('-') and ':' not in t:
            continue
        # '-:imm' marks the 2-byte NOPs; they are NOT defined 65C02 opcodes for this audit
        if t.startswith('-'):
            continue
        mn, mode = t.split(':')
        table[op] = (mn, mode, LEN[mode])
    return table


TABLE = build_table()

# ---------------------------------------------------------------- the listing
def parse_listing(lines):
    """-> list of dict(file, line, typ, addr, bytes, src) for every listing row that has a type."""
    out = []
    for ln in lines:
        f = ln.rstrip('\n').split('|', 7)
        if len(f) < 8:
            continue
        head = f[1].split()
        if len(head) < 3 or not f[0].strip().isdigit():
            continue
        m = re.match(r'\s*00/([0-9A-Fa-f]{4})\s*(?::\s*((?:[0-9A-Fa-f]{2}\s*)+))?', f[6])
        if not m:
            continue
        out.append({'file': os.path.basename(head[1]), 'line': int(head[2]), 'typ': f[2].strip(), 'addr': int(m.group(1), 16),
                    'size': int(f[5].strip() or 0),
                    'bytes': bytes(int(x, 16) for x in m.group(2).split()) if m.group(2) else b'',
                    'src': f[7][1:].rstrip()})
    return out


def assemble():
    """-> (ok, listing lines, merlin stdout). Private tree: the shared build/ is not touched."""
    with arena.private_tree() as tmp:
        r = subprocess.run([os.environ.get('MERLIN32', 'merlin32'), '-v1', 'egrep.s'],
                           cwd=os.path.join(tmp, 'src', 'bin'), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True)
        out = os.path.join(tmp, 'build', 'egrep.bin_Output.txt')
        lst = []
        if os.path.exists(out):
            with open(out, errors='replace') as fh:
                lst = fh.readlines()
        bad = [x for x in r.stdout.splitlines() if re.search(r'\bError\b|\berror\b', x) and 'Check for Err' not in x]
        ok = r.returncode == 0 and bool(lst) and not bad
        return ok, lst, r.stdout, bad


def src_mnemonic(src):
    """(mnemonic, operand text) of a Code line's source column: `LABEL  mnem  operand ;comment`."""
    s = src.split(';', 1)[0]
    toks = s.split()
    if s[:1] not in ('', ' ', '\t') and toks:   # a label in column 1
        toks = toks[1:]
    if not toks:
        return '', ''
    return toks[0].upper(), ' '.join(toks[1:])


def decode(rows):
    """-> (instrs, problems). instr = dict(file,line,addr,mn,mode,zp:[operands], ptr:[...], src)."""
    instrs, probs = [], []
    for r in rows:
        if r['typ'] != 'Code':
            continue
        b = r['bytes']
        where = '%s:%d $%04X' % (r['file'], r['line'], r['addr'])
        if not b:
            probs.append('%s: Code line with no object bytes: %s' % (where, r['src'].strip()))
            continue
        ent = TABLE.get(b[0])
        if ent is None:
            probs.append('%s: opcode $%02X is not a defined 65C02 opcode' % (where, b[0]))
            continue
        mn, mode, ln = ent
        if mn == 'BRK':
            ln = len(b)                      # an assembler may emit BRK with or without a signature byte
        if len(b) != ln or r['size'] != ln:
            probs.append('%s: %s %s is %d bytes, the listing has %d (size column %d)'
                         % (where, mn, mode, ln, len(b), r['size']))
            continue
        smn, sop = src_mnemonic(r['src'])
        if smn[:3] != mn[:3] and smn[:3] not in ('BLT', 'BGE'):
            probs.append('%s: the source says %s, the opcode is %s' % (where, smn, mn))
            continue
        if (sop.startswith('#')) != (mode == 'imm'):
            probs.append('%s: operand %r vs mode %s' % (where, sop, mode))
            continue
        zp, ptr = [], []
        if mode in ZPMODES:
            zp.append(b[1])
            if mode in POINTER_MODES:
                ptr.append((b[1] + 1) & 0xFF)
        instrs.append({'file': r['file'], 'line': r['line'], 'addr': r['addr'], 'mn': mn, 'mode': mode,
                       'zp': zp, 'ptr': ptr, 'src': r['src'].strip()})
    return instrs, probs


def in_union(a):
    return OWN_LO <= a <= OWN_HI or LIBA_LO <= a <= LIBA_HI


def site(i, a):
    return '%s:%d $%04X %s (%s)' % (i['file'], i['line'], i['addr'], i['src'][:40], '$%02X' % a)


def main():
    g = Gate('check-egrep-zp')
    ok, lst, out, bad = assemble()
    g.row('zp-assemble', ok, got=('merlin32 failed or errors: %s' % ' / '.join(bad[:3]) if not ok else None),
          want='clean merlin32 -v1 run and a listing')
    if not ok:
        return g.finish()
    g.row('zp-table-complete', len(TABLE) == 212 and TABLE[0xCB][0] == 'WAI' and TABLE[0xDB][0] == 'STP',
          got=len(TABLE), want=212)
    rows = parse_listing(lst)
    instrs, probs = decode(rows)
    nraw = sum(1 for ln in lst if re.match(r'^\s*\d+\s*\|[^|]*\|\s*Code\s*\|', ln))
    g.row('zp-decode-complete', not probs and len(instrs) > 1000 and len(instrs) == nraw,
          got='%d problems; %d instructions decoded of %d Code lines' % (len(probs), len(instrs), nraw),
          want='0 problems, every Code line decoded', detail='; '.join(probs[:4]))
    mods = {}
    for i in instrs:
        key = i['file']
        mods.setdefault(key, [0, 0])
        mods[key][0] += 1
        mods[key][1] += len(i['zp'])
    need = list(MODULES) + ['string.s', 'stdio.s', 'mli.s', 'num.s']
    miss = [m for m in need if mods.get(m, [0, 0])[1] == 0]
    g.row('zp-seen', not miss, got='no ZP operand seen in %s' % miss, want='ZP operands in every module',
          detail=', '.join('%s=%d/%d' % (k, v[0], v[1]) for k, v in sorted(mods.items())))
    zp_ops = [(i, a) for i in instrs for a in i['zp']]
    badop = [(i, a) for i, a in zp_ops if not in_union(a)]
    g.row('zp-operands-allowed', not badop, got=['%s' % site(i, a) for i, a in badop[:4]],
          want='only $10-$7F and $E0-$F1')
    low = [(i, a) for i, a in zp_ops if a < OWN_LO]
    g.row('zp-no-low', not low, got=[site(i, a) for i, a in low[:4]], want='no operand below $10')
    ff = [(i, a) for i, a in zp_ops if a == 0xFF]
    g.row('zp-no-ff', not ff, got=[site(i, a) for i, a in ff[:4]], want='no operand $FF')
    pp = [(i, p) for i in instrs for p in i['ptr'] if not in_union(p)]
    g.row('zp-pointer-pairs', not pp, got=[site(i, p) + ' (high byte of the pointer)' for i, p in pp[:4]],
          want='pointer high bytes allowed')
    for mname in dict.fromkeys(m for m, _ in MODULES.values()):
        viol = [(i, a) for i, a in zp_ops if i['file'] in MODULES and MODULES[i['file']][0] == mname
                and not (MODULES[i['file']][1][0] <= a <= MODULES[i['file']][1][1] or LIBA_LO <= a <= LIBA_HI)]
        rng = [r for m, r in MODULES.values() if m == mname][0]
        g.row('zp-part-' + mname, not viol, got=[site(i, a) for i, a in viol[:4]],
              want='only $%02X-$%02X (own) and $E0-$F1 (liba)' % rng)
    viol = [(i, a) for i, a in zp_ops if i['file'] in LIBA_FILES and not (LIBA_LO <= a <= LIBA_HI)]
    g.row('zp-part-liba', not viol, got=[site(i, a) for i, a in viol[:4]], want='only $E0-$F1')
    # one FAIL row per offending operand value, named for the address
    by = {}
    for i, a in badop:
        by.setdefault(a, []).append(i)
    for a in sorted(by):
        g.row('zp-operand-%02X' % a, False, got='$%02X used at %s' % (a, '; '.join(site(i, a) for i in by[a][:3])),
              want='an operand in $10-$7F or $E0-$F1')
    print('note: %d instructions decoded, %d zero-page operands, %d modules' % (len(instrs), len(zp_ops), len(mods)))
    return g.finish()


if __name__ == '__main__':
    sys.exit(main())
