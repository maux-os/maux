#!/usr/bin/env python3
"""Build build/awknum.po -- the check-awknum gate image (docs/AWK-NOTES.md
sec 11): play.po (which already carries /usr/lib/SANE) plus

  /BIN/AWKNUMT      build/awknumt.cut -- the AWKNUM test driver, COOKED
                    by plascut with the small-symtbl rt (build/rt-awk.mod)
  /AWKN/            an empty work directory the gate fills with cases

The gate (check_awknum.py) copies this image per session, writes its
case files into /AWKN, boots, runs `awknumt IN OUT`, and reads OUT back.
"""
import os
import shutil
import sys

sys.path.insert(0, os.path.expanduser(os.environ.get('A2TIL', '~/src/a2til')))
from a2til import prodos  # noqa: E402
import vpath  # noqa: E402,F401  (docs/VROOT.md)
import imglock  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PLAY_IMG = os.path.join(ROOT, 'build', 'play.po')
OUT_IMG = os.path.join(ROOT, 'build', 'awknum.po')
CUT = os.path.join(ROOT, 'build', 'awknumt.cut')
VOL = 'MAUX'


def main():
    for p in (PLAY_IMG, CUT):
        if not os.path.exists(p):
            print(f'error: missing {p}', file=sys.stderr)
            return 2
    with open(CUT, 'rb') as f:
        cut = f.read()
    if cut[9:11] != b'CK' or cut[11] != 1:
        print('error: awknumt.cut is not a cooked image', file=sys.stderr)
        return 2
    # publish by rename under the lock: the long gate and every tooth copy
    # this image (scripts/imglock.py)
    with imglock.publish(OUT_IMG) as staged:
        shutil.copyfile(PLAY_IMG, staged)
        prodos.mount(staged)
        try:
            prodos.write(f'/mnt/{VOL}/BIN/AWKNUMT', cut, file_type=0x06,
                         aux_type=0x0800, overwrite=True)
            prodos.mkdir(f'/mnt/{VOL}/AWKN')
        finally:
            prodos.unmount(VOL)
    print(f'[build-awknum] {OUT_IMG} ready (awknumt {len(cut)} B cooked)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
