#!/usr/bin/env python3
"""egrep_compiler_dev.py -- acceptance driver of the native egrep COMPILER (src/bin/egrepcomp.s).

It builds the compile cases of the B1 acceptance (EGREP stream, compiler engineer), runs them through the test
harness src/test/egcomp.s on the box emulator (verilogapple), and diffs the harness output against
scripts/egrep_vec.compile_expect() -- the model's own text -- EXACTLY.  Exit 0 only when every case set is
identical.

Case sets (EVERY set is checked; the model is the oracle, never a hand-written expectation):
  vectors   every entry of scripts/egrep_data/vectors.json (patterns + flags)
  syntax    the 125 rows of scripts/egrep_syntax_cases.py
  reloc     the RELOC patterns of check_egrep_ref.py (x flags '', 'i', 'x', 'ix') and the boundary witnesses: the
            four families of check_egrep_ref.boundary_witnesses() at the committed edges of
            scripts/egrep_data/boundary.json (largest accepted k, first refused k), the 255-word list and lists of 256,
            257 and 300 words (grouped into <=255-byte patterns: a case file carries at most 255 patterns)
  fuzz      check_egrep_ref.rand_pattern()/garbage() with the fuzz_gate seeds (1,2,3 x 500) and its i/x flags
  bytes     bytes >= $80 and 7-bit text in patterns (the compiler masks every pattern byte to 7 bits), the empty
            patterns ([''] and ['', 'a']), NUL-adjacent edges

Usage (on the box, in a tree built with `sh scripts/box_gate.sh play-image`; see docs/EGREP-B1-DESIGN.md):
  export PATH=$HOME/bin:$PATH MAUX_SUPERVISOR=... VERILOGAPPLE=... PLASMA=...
  python3 -I scripts/egrep_compiler_dev.py            # all sets
  python3 -I scripts/egrep_compiler_dev.py reloc fuzz # some sets
  python3 -I scripts/egrep_compiler_dev.py --list     # sets and case counts, no emulator
  python3 -I scripts/egrep_compiler_dev.py --time     # emulator cycles of the two biggest compiles
"""
import json
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import egrep_vec as V  # noqa: E402
import egrep_ref as ref  # noqa: E402
import egrep_syntax_cases as SC  # noqa: E402
import check_egrep_ref as CK  # noqa: E402

DATA = os.path.join(HERE, 'egrep_data')
SETS = ('vectors', 'syntax', 'reloc', 'fuzz', 'bytes')
SKIPPED_LONG = []              # (family, k) edge patterns over 255 bytes that cannot be sent
CHUNK = 450                    # cases per case file (one emulator session each file is a session of its own)


# ------------------------------------------------------------------ case sets
def set_vectors():
    out = []
    for e in json.load(open(os.path.join(DATA, 'vectors.json'))):
        out.append((e['patterns'], e['flags']))
    return out


def set_syntax():
    return [(pats, flags) for pats, flags, _ in SC.CASES]


def loop_fam(k):
    return ['(' + '|'.join('w%03d' % i for i in range(k)) + ')+x']


def opt_fam(n):
    return ['(' + '(a*|b)' * n + ')+x']


def runs_fam(n):
    return ['a*' * n + 'b']


def words_fam(k):
    return ['w%03d' % i for i in range(k)]


def grouped_words(k, per=40):
    """k one-word alternatives packed into patterns of `per` words each ('w000|w001|...')."""
    ws = ['w%03d' % i for i in range(k)]
    return ['|'.join(ws[i:i + per]) for i in range(0, k, per)]


def set_reloc():
    out = []
    for pats in CK.RELOC:
        for flags in ('', 'i', 'x', 'ix'):
            out.append((pats, flags))
    b = json.load(open(os.path.join(DATA, 'boundary.json')))
    fam = {'loop_ordinals': loop_fam, 'opt_arena': opt_fam, 'runs_steps': runs_fam, 'words_prog': words_fam}
    for name, f in fam.items():
        ok, bad, _why = b[name]
        for k in (ok[0] - 1, ok[0], bad, bad + 1):
            if name == 'words_prog' and k > 255:
                out.append((grouped_words(k), ''))         # 256 and 257 words do not fit the count byte
            elif max(len(p) for p in f(k)) > 255:
                SKIPPED_LONG.append((name, k))             # a pattern text over 255 bytes: not a legal operand
            else:
                out.append((f(k), ''))
    # substitutes for the two committed families whose edge patterns exceed 255 bytes (the case file's length byte
    # and the tool's own limit): same limits, same arithmetic, shorter text -- found by scanning the model
    for n in (166, 167, 168, 169):
        out.append((['(a*b){%d}' % n], ''))                # step-bound edge (a*b){167}: 16,738,176 <= 2^24-1
    for n in (124, 125, 126, 127):
        out.append((['(a*b*){%d}' % n], ''))
    for n in (4, 5, 6):
        out.append((['(' + '|'.join(['a'] * 52) + '){%d}' % n], ''))   # ordinal edge: n=5 -> 255 memo points
    out.append((['(' + '|'.join(['a'] * 52) + '){5}(a|b)'], ''))        # 256th memo point: refused
    for j in (63, 64, 65):
        out.append((['((' + '|'.join(['a'] * j) + '){4})+x'], ''))        # looped ordinal edge
    out.append((words_fam(255), ''))
    for k in (255, 256, 257, 300):
        out.append((grouped_words(k), ''))
        out.append((grouped_words(k, 17), 'ix'))
    # program-full and class-limit edges that are not in the committed families
    out.append((['(abcdefghij){255}'], ''))
    out.append((['(abcdefghij){204}'], ''))
    out.append((['(abcdefghij){205}'], ''))
    out.append((['[%c]' % chr(97 + i) for i in range(16)], ''))
    out.append((['[%c]' % chr(97 + i) for i in range(17)], ''))
    out.append((['[ab]', '[ba]', '[a-b]', '[[:alpha:]]', '[^a]', '[^[:alpha:]]', '\\w', '\\W', '\\s', '\\S'], ''))
    out.append((['[%c%c]' % (chr(97 + i), chr(65 + i)) for i in range(16)], 'i'))
    out.append((['a{255}'], ''))
    out.append((['a{255,}'], ''))
    out.append((['a{0,255}'], ''))
    out.append((['(ab){100}'], ''))
    out.append((['(a*)*' * 6], ''))
    out.append((['((((((((((((a*)*)*)*)*)*)*)*)*)*)*)*)*'], ''))
    return out


def set_fuzz():
    """The fuzz_gate sequence of check_egrep_ref.py, seed for seed (the line generation is replayed so the
    random stream stays identical to the model's gate)."""
    out = []
    for seed in (1, 2, 3):
        rs = random.Random(seed)
        for _ in range(500):
            pat = CK.rand_pattern(rs) if rs.random() < 0.8 else CK.garbage(rs)
            flags = ''.join(f for f in 'ix' if rs.random() < 0.15)
            for _l in range(30):
                for _c in range(rs.randint(0, 8)):
                    rs.choice('abc')
            out.append(([pat], flags))
    return out


def set_bytes():
    out = [([''], ''), (['', 'a'], ''), (['a', ''], ''), ([''], 'x'), (['', ''], ''), (['', '', 'a'], 'ix')]
    # chars >= $80 as typed (the case file ORs bit 7 onto every byte; the compiler masks it back)
    for s in ('caf\xe9', '\xc1\xe2c', 'a\x80b', '[\xe1-\xe3]x', '\xe1*', '(\xe1|\xe2)+', '\\\xe1', '\xe1{2,3}', '[[:alpha:]\xe9]'):
        for flags in ('', 'i'):
            out.append(([s], flags))
    # a literal that is not a letter in the 7-bit space but is one with bit 7 set, and the reverse
    # an EMPTY bracket class (compiles to FAIL) under every repetition form (spec S6: lo == 0 deletes the atom,
    # lo >= 1 leaves ONE FAIL; never RSTAR/RPLUS over FAIL), alone, in groups, with -i and -x
    e = '[^[:print:][:cntrl:]]'
    for rep in ('', '*', '+', '?', '{0}', '{0,3}', '{1}', '{2}', '{1,3}', '{2,}', '{0,}', '{3,5}'):
        for pre, post in (('', 'x'), ('a', ''), ('(', ')b'), ('(a|', ')c'), ('(a|', ')*c')):
            out.append(([pre + e + rep + post], ''))
    out.append(([e + '*', 'x'], 'ix'))
    out.append((['(' + e + '*)*x', '(' + e + '+)?y'], ''))
    out.append((['[^[:print:][:cntrl:]]{2,}x', '[^\\x01-\\x7f]+'], 'i'))
    out.append((['\xc1'], 'i'))
    out.append((['\xe1\xe2\xe3'], 'x'))
    return out


BUILD = {'vectors': set_vectors, 'syntax': set_syntax, 'reloc': set_reloc, 'fuzz': set_fuzz, 'bytes': set_bytes}


def encode_raw(cases):
    """Like egrep_vec.compile_case_file but the pattern bytes are SEVEN-BIT (no bit 7): the compiler must give the
    same answer for text typed as 7-bit ASCII (the model masks both)."""
    out = bytearray()
    for pats, flags in cases:
        out.append((1 if 'i' in flags else 0) | (2 if 'x' in flags else 0))
        out.append(len(pats))
        for p in pats:
            b = p.encode('latin-1')
            out.append(len(b))
            out += bytes(c & 0x7F for c in b)
    out.append(0xFF)
    return bytes(out)


def chunks(cases, n=CHUNK):
    return [cases[i:i + n] for i in range(0, len(cases), n)]


def expect_text(cases):
    return V.compile_expect(cases)


def parse_out(raw):
    """Harness output (maux text: high-bit bytes, $8D line ends) -> '\n' text."""
    return ''.join('\n' if (b & 0x7F) == 0x0D else chr(b & 0x7F) for b in raw)


# ------------------------------------------------------------------ the emulator side
def run_box(files_by_name, img, chunk=1_000_000):
    """One session per case file; returns {file: (text, cycles)}.  Each session writes ONE output file."""
    import awknum_session as S  # noqa: E402
    res = {}
    for name, data in files_by_name.items():
        out = 'O' + name[1:]
        scr, cyc, got = S.session(['egcomp %s > %s' % (name, out)], {}, [out], img=img, chunk=chunk,
                                  max_steps=20000, prep=lambda prodos, n=name, d=data: prep_image(prodos, n, d))
        raw = got.get(out)
        res[name] = (parse_out(raw) if raw is not None else None, cyc[0], scr)
    return res


def prep_image(prodos, name, data):
    """Stage the harness as /BIN/EGCOMP (type $06 aux $0800) and the case file as /AWKN/<name> (type TXT)."""
    prodos.write('/mnt/MAUX/BIN/EGCOMP', open(os.path.join(ROOT, 'build', 'egcomp.bin'), 'rb').read(),
                 file_type=0x06, aux_type=0x0800, overwrite=True)
    try:
        prodos.mkdir('/mnt/MAUX/AWKN')
    except Exception:  # noqa: BLE001 -- exists
        pass
    prodos.write('/mnt/MAUX/AWKN/' + name, data, file_type=0x04, aux_type=0, overwrite=True)


def timing(img):
    """Cycles of the biggest compiles: one session per case file (egcomp CASE > OUT), the same command on a
    trivial one-pattern case subtracted as the spawn/open/write baseline.  Granularity is the session chunk."""
    big = {'T204': [(['(abcdefghij){204}'], '')], 'T255W': [(words_fam(255), '')], 'TBASE': [(['a'], '')]}
    files = {k: V.compile_case_file(v) for k, v in big.items()}
    res = run_box(files, img, chunk=100_000)
    base = res['TBASE'][1]
    for k in ('T204', 'T255W'):
        ok = res[k][0] == expect_text(big[k])
        print('%-6s %9d cycles total, %9d minus the baseline %d (granularity 100000)%s'
              % (k, res[k][1], res[k][1] - base, base, '' if ok else '  OUTPUT DIFFERS'))
    return 0


def main(argv):
    if '--time' in argv:
        return timing(os.path.join(ROOT, 'build', 'play.po'))
    want = [a for a in argv if a in SETS] or list(SETS)
    cases = {s: BUILD[s]() for s in want}
    if SKIPPED_LONG:
        print('note: %d committed boundary patterns exceed 255 bytes and are replaced by shorter equivalents: %s'
              % (len(SKIPPED_LONG), SKIPPED_LONG))
    if '--list' in argv:
        for s in want:
            print('%-8s %5d cases' % (s, len(cases[s])))
        return 0
    files, expects, order = {}, {}, []
    for s in want:
        for i, part in enumerate(chunks(cases[s])):
            name = 'C%s%d' % (s[:3].upper(), i)
            files[name] = V.compile_case_file(part)
            expects[name] = expect_text(part)
            order.append((s, name, part))
    if 'bytes' in want:
        # a byte that is $00 after masking would end the pattern in PATAREA: those cases are high-bit only
        part = [c for c in cases['bytes'] if all(ord(ch) & 0x7F for p in c[0] for ch in p)]
        files['CRAW0'] = encode_raw(part)
        expects['CRAW0'] = expect_text(part)
        order.append(('bytes7', 'CRAW0', part))
    img = os.path.join(ROOT, 'build', 'play.po')
    res = run_box(files, img)
    bad = 0
    for s, name, part in order:
        text, cyc, scr = res[name]
        exp = expects[name]
        if text == exp:
            print('PASS %-7s %-8s %5d cases, %d expected lines, %d cycles' % (s, name, len(part), exp.count('\n'), cyc))
            continue
        bad += 1
        print('FAIL %-7s %-8s' % (s, name))
        if text is None:
            print('   no output file; screen: %r' % (scr,))
            continue
        a, b = exp.split('\n'), text.split('\n')
        for i in range(max(len(a), len(b))):
            x = a[i] if i < len(a) else '<eof>'
            y = b[i] if i < len(b) else '<eof>'
            if x != y:
                print('   first difference at line %d\n     want %s\n     got  %s' % (i + 1, x[:160], y[:160]))
                break
    print('RED' if bad else 'GREEN', bad)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
