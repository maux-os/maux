#!/usr/bin/env python3
"""split_kseg.py -- cut the kernel cold segment off a freshly assembled
kernel .SYSTEM image (docs/KSEG.md "The file").

WHY. A manifest that carries a segment (today: only src/test/playtest.s,
via inc/mm.hw.equ's `]KSEG_WANT` override) assembles the segment's
modules under `org KSEG_ORG` ($D400) as the LAST thing in the put chain,
after the label `KSEG_LOW` and before `KSEG_END`. merlin32 lays a
mid-file `org` block CONTIGUOUSLY in the flat output (measured,
learning:01M2MD0W7MY4V04SNT3E60WMHF), so the raw file merlin32 writes is
[flat part][segment part] back to back -- oversized by the segment's own
length. This script splits that raw file at the KSEG_LOW boundary: the
flat part becomes the real `.SYSTEM` (unchanged from a no-segment build,
same load window the harnesses' result cells sit above), and the segment
part becomes a sibling `_KSEG` file, staged separately by the per-image
build script (never `putbin`'d into the `.SYSTEM` -- that would let
ProDOS's own load overwrite the harness's poked result cells, exactly
the failure the parked /dev branch hit; see docs/KSEG.md "Why not a
separate file").

WHERE THE ADDRESSES COME FROM. merlin32 -v1 writes a `<name>_Output.txt`
symbol dump beside the binary (a plain `NAME = $HEXVALUE` table at the
end of the file, checked here rather than the manifest source: KSEG_LOW
and KSEG_END are LABELS, not `equ` constants, so they never appear as
`equ $XXXX` text in the source the way check_kernel_images.py's other
constants do -- their address only exists once the assembler resolves
it). A manifest with no segment never emits either symbol; that is the
assemble-time no-op case and this script is silent success on it (no
`_KSEG` file, `.SYSTEM` untouched).

USAGE. `split_kseg.py` with no arguments processes every kernel image
this tree knows about (derive_kernel_images(), the same derivation
check_kernel_images.py uses); `split_kseg.py NAME` processes one image
by its built basename (e.g. `MAUXPLAY.SYSTEM` or `MAUXPLAY`). Exits
nonzero -- a BUILD FAILURE, not a warning -- if a found segment is empty
or exceeds KSEG_MAXPG*256 (3072) bytes, or if the file's own length
disagrees with KSEG_LOW/KSEG_END's arithmetic (a programming error in
the manifest, not a normal outcome).
"""
import glob
import os
import re
import sys

import check_manifests as cm
import check_kernel_images as cki

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.path.join(ROOT, 'build')

SYM_RE_TEMPLATE = r'^\s*{name}\s*=\s*\$([0-9A-Fa-f]+)\s*$'
LSEG_MAXPG = 8   # inc/mm.lseg.equ LSEG_MAXPG -- $1300-$1AFF.
BSEG_MAXPG = 20  # inc/mm.bseg.equ BSEG_MAXPG -- $A400-$B7FF.
# The optional segments after KSEG, in raw-file order (the SEGMENT
# TABLE): name, page cap.  Each is <NAME>_ORG/<NAME>_END/<NAME>_MAXPG
# in the manifest's symbol dump.
OPTIONAL_SEGS = (('LSEG', LSEG_MAXPG), ('BSEG', BSEG_MAXPG))
KSEG_MAXPG = 12  # inc/mm.hw.equ KSEG_MAXPG -- 3072 B, the hardware
                 # ceiling ($D400-$DFFF).


def _read_symbol(output_txt, name):
    regex = re.compile(SYM_RE_TEMPLATE.format(name=re.escape(name)),
                        re.MULTILINE)
    with open(output_txt, encoding='ascii', errors='replace') as fh:
        text = fh.read()
    m = regex.search(text)
    return int(m.group(1), 16) if m else None


def _read_decimal(output_txt, name):
    """merlin32 -v1 prints a small equate in DECIMAL (`NAME = 20`);
    _read_symbol only takes `$hex`."""
    with open(output_txt, encoding='ascii', errors='replace') as fh:
        m = re.search(r'^\s*' + re.escape(name) + r'\s*=\s*(\d+)\s*$',
                      fh.read(), re.MULTILINE)
    return int(m.group(1)) if m else None


def split_one(sys_path, manifest_path):
    """sys_path: build/<NAME>.SYSTEM (already built by merlin32 -v1).
    manifest_path: the top-level .s manifest that produced it. Returns
    True if a segment was cut, False if this image carries none (both
    are success -- see module docstring)."""
    output_txt = sys_path + '_Output.txt'
    if not os.path.exists(sys_path):
        print(f'[split-kseg] SKIP {os.path.basename(sys_path)}: not built')
        return False
    if not os.path.exists(output_txt):
        print(f'[split-kseg] FAIL {os.path.basename(sys_path)}: no '
              f'{os.path.basename(output_txt)} -- build with `merlin32 -v1`')
        sys.exit(1)

    low = _read_symbol(output_txt, 'KSEG_LOW')
    end = _read_symbol(output_txt, 'KSEG_END')
    if low is None and end is None:
        return False  # no segment in this image -- the assemble-time
                       # no-op case, nothing to do
    if low is None or end is None:
        print(f'[split-kseg] FAIL {os.path.basename(sys_path)}: '
              f'KSEG_LOW={low} KSEG_END={end} -- one label exists '
              f'without the other, which the manifest should never '
              f'produce (both are written together)')
        sys.exit(1)

    org = cki.get_manifest_org(manifest_path)
    if org is None:
        print(f'[split-kseg] FAIL {os.path.basename(sys_path)}: no `org` '
              f'found in {manifest_path}')
        sys.exit(1)

    # KSEG_LOW is in the FLAT ($2000-ish) address space -- the point in
    # the manifest right before `org KSEG_ORG` switches to the segment's
    # OWN ($D400) address space, where KSEG_END is resolved. The two are
    # NOT in the same address space, so the segment's length is
    # KSEG_END - KSEG_ORG (both $D400-based), never KSEG_END - KSEG_LOW.
    kseg_org = _read_symbol(output_txt, 'KSEG_ORG')
    if kseg_org is None:
        print(f'[split-kseg] FAIL {os.path.basename(sys_path)}: no '
              f'KSEG_ORG symbol in {output_txt} (inc/mm.hw.equ)')
        sys.exit(1)

    seg_len = end - kseg_org
    if seg_len <= 0 or seg_len > KSEG_MAXPG * 256:
        print(f'[split-kseg] FAIL {os.path.basename(sys_path)}: segment '
              f'is {seg_len} B (KSEG_ORG=${kseg_org:04X} '
              f'KSEG_END=${end:04X}) '
              f'-- must be > 0 and <= {KSEG_MAXPG * 256} B ($D400-$DFFF); '
              f'a segment that crosses $E000 is a build failure, not a '
              f'warning (docs/KSEG.md)')
        sys.exit(1)

    with open(sys_path, 'rb') as fh:
        raw = fh.read()

    # `.full`: the RAW, UNSPLIT, UNPADDED output -- flat part and
    # segment CONTIGUOUS, exactly as merlin32 emitted it, before this
    # function cuts and pads. check_nas_librel.py's own comparison
    # needs THIS, not the split .SYSTEM: nas+ld links a segment-
    # bearing manifest's flat part and cold segment as one contiguous
    # $2000-based image too (an `-s KSEG_ORG` override, not a separate
    # file the way merlin32's own build gets split afterward), so the
    # byte-identity reference for THAT comparison is this file, not
    # the post-split `.SYSTEM` the boot-time harnesses load.
    with open(sys_path + '.full', 'wb') as fh:
        fh.write(raw)

    cut = low - org
    if cut < 0 or cut > len(raw):
        print(f'[split-kseg] FAIL {os.path.basename(sys_path)}: computed '
              f'flat-part length {cut} is outside the built file '
              f'({len(raw)} B) -- org=${org:04X} KSEG_LOW=${low:04X}')
        sys.exit(1)

    # -- the segment TABLE, in RAW-FILE ORDER (KSPACE3 step B): KSEG
    # -- first (above), then the play-only LOW segment LSEG
    # -- (docs/LOOP-S1.md) and the play-only boot-once segment BSEG
    # -- (docs/KSPACE3.md), each laid down contiguously after the one
    # -- before. Absent = a manifest without it (every image but the
    # -- play image). Each is cut to <NAME>_<X>SEG, padded to 256.
    segs = [('KSEG', seg_len, kseg_org)]
    for name, cap in OPTIONAL_SEGS:
        s_org = _read_symbol(output_txt, name + '_ORG')
        s_end = _read_symbol(output_txt, name + '_END')
        if s_org is None or s_end is None:
            continue
        s_len = s_end - s_org
        decl = _read_decimal(output_txt, name + '_MAXPG')
        if decl is None:
            print(f'[split-kseg] FAIL {os.path.basename(sys_path)}: '
                  f'{name}_MAXPG is not in the symbol dump -- the cap '
                  f'in this script (SEGMENT TABLE) cannot be '
                  f'cross-checked against the manifest')
            sys.exit(1)
        if decl != cap:
            print(f'[split-kseg] FAIL {os.path.basename(sys_path)}: '
                  f'{name}_MAXPG is {decl} in the manifest but {cap} in '
                  f'this script (SEGMENT TABLE) -- keep them equal')
            sys.exit(1)
        if s_len <= 0 or s_len > cap * 256:
            print(f'[split-kseg] FAIL {os.path.basename(sys_path)}: '
                  f'{name} is {s_len} B ({name}_ORG=${s_org:04X} '
                  f'{name}_END=${s_end:04X}) -- must be > 0 and <= '
                  f'{cap * 256} B')
            sys.exit(1)
        segs.append((name, s_len, s_org))
    total = cut + sum(l for _, l, _ in segs)
    if len(raw) != total:
        desc = ' + '.join(f'{n} {l}' for n, l, _ in segs)
        print(f'[split-kseg] FAIL {os.path.basename(sys_path)}: built '
              f'file is {len(raw)} B, expected flat {cut} + {desc} = '
              f'{total} -- something followed the segments in the '
              f'manifest (docs/KSEG.md: the segments must be the LAST '
              f'things put)')
        sys.exit(1)

    flat_bytes = raw[:cut]
    slices = []
    off = cut
    for name, l, _ in segs:
        slices.append((name, raw[off:off + l]))
        off += l
    # reconstruction: flat + the UNPADDED slices are the raw file.
    if flat_bytes + b''.join(b for _, b in slices) != raw:
        print(f'[split-kseg] FAIL {os.path.basename(sys_path)}: flat + '
              f'segments do not concatenate back to the raw file')
        sys.exit(1)

    # PAD to a 256-byte boundary (docs/KSEG.md "The loader", coordinator
    # review 2026-09-27 "ONE loader"): KSEG_LOAD's read loop assumes every
    # KSEG-family file is a whole number of 256-byte pages, exactly like
    # byeres.bin's own long-standing padded convention -- a real 1916 B
    # segment (7 full pages + a 124-byte tail) fed to that loop UNPADDED
    # made the final short-but-nonzero read look like a genuine I/O
    # error (trans_count=124, neither 0 nor 256) instead of the clean
    # EOF it actually is. MEASURED as a real boot hang (K_HALT_MARK=$7C,
    # 124 decimal -- the tail length itself, read back as the "error"),
    # 2026-09-27, before this padding was added.
    with open(sys_path, 'wb') as fh:
        fh.write(flat_bytes)
    base = sys_path[:-len('.SYSTEM')] if sys_path.endswith('.SYSTEM') \
        else sys_path
    for name, body in slices:
        pad = (-len(body)) % 256
        body_p = body + b'\x00' * pad
        path = f'{base}_{name}'
        with open(path, 'wb') as fh:
            fh.write(body_p)
        if name == 'KSEG':
            kseg_path, kseg_pad, kseg_bytes = path, pad, body_p
        else:
            print(f'[split-kseg] {os.path.basename(path)}: '
                  f'{"low " if name == "LSEG" else ""}segment '
                  f'{len(body)} B (+{pad} B pad) = {len(body_p)} B')
    print(f'[split-kseg] {os.path.basename(sys_path)}: cut at ${low:04X} '
          f'(file offset {cut}) -- flat {len(flat_bytes)} B, segment '
          f'{len(kseg_bytes)} B (padded +{kseg_pad} B to a 256-byte '
          f'boundary) -> {os.path.basename(kseg_path)}')
    return True


def main(argv):
    graph, _put_targets = cm.build_graph()
    images, _process_bearing = cki.derive_kernel_images(graph)
    # images: {manifest_path: {set of .SYSTEM target paths}}
    pairs = []
    for manifest_path, targets in images.items():
        for t in targets:
            pairs.append((t, manifest_path))

    if argv:
        want = {argv[0], argv[0] + '.SYSTEM'} if not argv[0].endswith(
            '.SYSTEM') else {argv[0]}
        pairs = [(t, m) for t, m in pairs
                 if os.path.basename(t) in want]
        if not pairs:
            print(f'[split-kseg] no kernel image matches {argv[0]!r}')
            return 1

    any_seg = False
    for sys_path, manifest_path in sorted(pairs):
        if split_one(sys_path, manifest_path):
            any_seg = True
    if not any_seg:
        print('[split-kseg] no image in this run carries a KSEG segment '
              '(expected unless the segment-bearing manifest was just '
              'rebuilt)')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
