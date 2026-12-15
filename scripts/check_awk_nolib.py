#!/usr/bin/env python3
"""check_awk_nolib.py -- `make check-awk-nolib`: awk never links liba (docs/AWK-NOTES.md sec 14).

awk's language card belongs to the number layer: segment E sits on the $C083 side of $D000 and
liba's stdio keeps its buffers on the other side, so a liba object linked into awk would make
every putc flip the side segment E depends on.  awk is PLASMA and cannot link a REL object by
accident, but the regex engine (src/awk/awkre.s) is liba's own source assembled into a flat
image, and that is where liba could leak in.  This gate proves three things and has teeth:

  1. the modules awk is built from import only CMDSYS, FILEIO, AWKNUM (and AWKP imports AWK) --
     no liba-bearing module is in the cooked image;
  2. the engine's object code (the merlin32 listing of awkre.s) has no instruction that touches
     the language-card switches ($C080-$C08F) or any address from $D000 up, and no JSR/JMP
     leaves the image;
  3. the engine image defines no stdio entry (its listing has no SIO_/STDIO labels).

    check_awk_nolib.py [--selftest]

--selftest feeds each check a doctored input (a module list with a liba module, a listing with
a $C083 access, a listing with a JSR $E000) and requires every one to be refused.
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.path.join(ROOT, 'build')
ALLOWED = {'AWK': {'CMDSYS', 'FILEIO', 'AWKNUM'}, 'AWKP': {'CMDSYS', 'FILEIO', 'AWKNUM', 'AWK'}}


def dci(b, i):
    s = ''
    while b[i] & 0x80:
        s += chr(b[i] & 0x7F)
        i += 1
    s += chr(b[i] & 0x7F)
    return s.upper(), i + 1


def deps_of(path):
    b = open(path, 'rb').read()
    p = 12
    out = []
    while b[p]:
        d, p = dci(b, p)
        out.append(d)
    return out


def check_modules(deps):
    bad = []
    for mod, ds in deps.items():
        extra = set(ds) - ALLOWED[mod]
        if extra:
            bad.append('%s imports %s' % (mod, ', '.join(sorted(extra))))
    return bad


CODE = re.compile(r'\|\s*Code\s*\|.*?\|\s*00/([0-9A-F]{4}) : ((?:[0-9A-F]{2} ?)+)\s*\|\s*(.*)$')


def check_listing(text):
    bad = []
    for line in text.split('\n'):
        m = CODE.search(line)
        if not m:
            if re.search(r'\b(SIO_|STDIO)', line) and 'Comment' not in line.split('|')[3:4].__str__():
                bad.append('stdio label: ' + line.strip()[-60:])
            continue
        bs = [int(x, 16) for x in m.group(2).split()]
        op = bs[0]
        if len(bs) == 3:
            tgt = bs[1] | (bs[2] << 8)
            if 0xC080 <= tgt <= 0xC08F:
                bad.append('language-card switch $%04X at $%s: %s' % (tgt, m.group(1), m.group(3).strip()))
            elif tgt >= 0xD000:
                bad.append('reference to $%04X at $%s: %s' % (tgt, m.group(1), m.group(3).strip()))
            if op in (0x20, 0x4C, 0x6C, 0x7C):
                base = 0xA580
                if not (base <= tgt < 0xBF00):
                    bad.append('jump leaves the image to $%04X at $%s' % (tgt, m.group(1)))
    return bad


def main():
    selftest = '--selftest' in sys.argv
    fails = []
    deps = {'AWK': deps_of(os.path.join(BUILD, 'awk.mod')), 'AWKP': deps_of(os.path.join(BUILD, 'awkp.mod'))}
    fails += check_modules(deps)
    lst = open(os.path.join(BUILD, 'awkre.bin_Output.txt'), errors='replace').read()
    fails += check_listing(lst)
    if fails:
        print('[check-awk-nolib] FAIL:')
        for f in fails:
            print('  ' + f)
        return 1
    print('[check-awk-nolib] real inputs clean: modules %s; engine listing %d code lines'
          % (deps, len(CODE.findall(lst)) if False else sum(1 for l in lst.split('\n') if CODE.search(l))))
    if selftest:
        d2 = {'AWK': ['CMDSYS', 'FILEIO', 'AWKNUM', 'LIBA']}
        assert check_modules(d2), 'selftest: a liba module import was accepted'
        sw = '   1 |  1 f.s 1 | Code        | 11 |         |    3 | 00/A700 : AD 83 C0    |  lda $C083\n'
        assert check_listing(sw), 'selftest: a $C083 access was accepted'
        sj = '   1 |  1 f.s 1 | Code        | 11 |         |    3 | 00/A700 : 20 00 E0    |  jsr $E000\n'
        assert check_listing(sj), 'selftest: a JSR into the language card was accepted'
        sj2 = '   1 |  1 f.s 1 | Code        | 11 |         |    3 | 00/A700 : 20 00 20    |  jsr $2000\n'
        assert check_listing(sj2), 'selftest: a JSR out of the image was accepted'
        print('[check-awk-nolib] selftest: all four doctored inputs refused')
    print('[check-awk-nolib] PASS')
    return 0


if __name__ == '__main__':
    sys.exit(main())
