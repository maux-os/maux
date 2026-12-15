#!/usr/bin/env python3
"""sane_stage.py -- derive /usr/lib/SANE, Apple's FP6502 relocated for
the process language card ($E000), from PLASMA's pinned FP6502.CODE.

    sane_stage.py [-o build/SANE.bin] [--plasma DIR]

Input : $PLASMA/sysfiles/FP6502.CODE#060000 (8,704 B), sha256-locked
        below.  It is byte-identical to Apple's A2.AFP.CODE (24-May-84,
        "6502 Assembly Language SANE", Apple part 680-0274/0275,
        (c) 1984 Apple Computer); learning:01M5DS5HX4SCPTAZJET5W5V4W0
        records the hash comparison.  Apple's terms are NOT a grant: the
        operator ruled 2026-10-21 that SANE ships on the release disk
        anyway (docs/AWK-NOTES.md sec 11; docs/DEPENDENCIES.md
        "Third-party code on the disk").
Output: the 6,144-byte code image with its self references pointed at
        $E000 and every absolute address rebased there.  Deterministic.

The relocation is a port of PLASMA's sane.pla loadcode()/fixup(); the
file layout is in the docstring of spikes/awk-phase0/sane_link.py.
"""
import argparse
import hashlib
import os
import struct
import sys

BASE = 0xE000
IN_NAME = 'FP6502.CODE#060000'
IN_LEN = 8704
IN_SHA256 = 'ab8f9d4c62385dd378d4a47373d9a77d31a1291028ae4fccd776220188fd55c7'
OUT_LEN = 6144
OUT_SHA256 = '916e4fdd4c63c475159e035a2a0305e1d2d252d0dd8b4fad12b3f37e4d34b035'


def link(data, base=BASE):
    if len(data) != IN_LEN:
        raise SystemExit('sane_stage: input is %d B, want %d' % (len(data), IN_LEN))
    got = hashlib.sha256(data).hexdigest()
    if got != IN_SHA256:
        raise SystemExit('sane_stage: input sha256 %s != locked %s' % (got, IN_SHA256))
    seglen = struct.unpack_from('<H', data, 6)[0]
    seg = bytearray(data[512:512 + seglen])
    lp = seglen - 2
    if struct.unpack_from('<H', seg, lp)[0] != 0x0101:
        raise SystemExit('sane_stage: no relocation list marker')
    lp -= 10
    n1 = struct.unpack_from('<H', seg, lp)[0]
    lp -= 2
    for _ in range(n1):
        off = struct.unpack_from('<H', seg, lp)[0]
        struct.pack_into('<H', seg, lp - off, base)
        lp -= 2
    n2 = struct.unpack_from('<H', seg, lp)[0]
    lp -= 2
    for _ in range(n2):
        off = struct.unpack_from('<H', seg, lp)[0]
        v = struct.unpack_from('<H', seg, lp - off)[0]
        struct.pack_into('<H', seg, lp - off, (v + base) & 0xFFFF)
        lp -= 2
    code = bytes(seg[:lp + 2])
    if len(code) != OUT_LEN:
        raise SystemExit('sane_stage: code is %d B, want %d' % (len(code), OUT_LEN))
    if hashlib.sha256(code).hexdigest() != OUT_SHA256:
        raise SystemExit('sane_stage: derived image differs from the pinned one')
    return code


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('-o', '--out', default=None)
    ap.add_argument('--plasma', default=os.path.expanduser(
        os.environ.get('PLASMA', '~/src/PLASMA')))
    a = ap.parse_args()
    with open(os.path.join(a.plasma, 'sysfiles', IN_NAME), 'rb') as f:
        code = link(f.read())
    if a.out:
        tmp = a.out + '.tmp'
        with open(tmp, 'wb') as f:
            f.write(code)
        os.replace(tmp, a.out)
    print('[sane-stage] %d B, sha256 %s' % (len(code), hashlib.sha256(code).hexdigest()))
    return 0


if __name__ == '__main__':
    sys.exit(main())
