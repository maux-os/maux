#!/usr/bin/env python3
"""Build build/awk.po -- the check-awk image (docs/AWK-NOTES.md sec 14): play.po (which
carries /usr/lib/SANE) plus

  /BIN/AWK           build/awk.cut -- awk, cooked by plascut
  /USR/LIB/AWKP      build/awkp.ovl -- its parser overlay (plascut --overlay)
  /USR/LIB/AWKRE     build/awkre.bin -- the regex engine (src/awk/awkre.s)
  /AWKN/             a work directory the gate fills with programs and inputs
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
OUT_IMG = os.path.join(ROOT, 'build', 'awk.po')
VOL = 'MAUX'


def main():
    need = {'cut': os.path.join(ROOT, 'build', 'awk.cut'),
            'ovl': os.path.join(ROOT, 'build', 'awkp.ovl'),
            're': os.path.join(ROOT, 'build', 'awkre.bin')}
    for p in [PLAY_IMG] + list(need.values()):
        if not os.path.exists(p):
            print(f'error: missing {p}', file=sys.stderr)
            return 2
    data = {k: open(v, 'rb').read() for k, v in need.items()}
    if data['cut'][9:11] != b'CK' or data['cut'][11] != 1:
        print('error: awk.cut is not a cooked image', file=sys.stderr)
        return 2
    # awk-image is PHONY and four sweep gates reach it, each copying
    # build/awk.po into a private image (check_awk.py `shutil.copy(DISK,
    # img)`): build into a temp file under the lock and publish by rename so
    # a reader sees only a whole image (scripts/imglock.py; PLAYSPLIT D1)
    with imglock.publish(OUT_IMG) as staged:
        shutil.copyfile(PLAY_IMG, staged)
        prodos.mount(staged)
        try:
            prodos.write(f'/mnt/{VOL}/BIN/AWK', data['cut'], file_type=0x06,
                         aux_type=0x0800, overwrite=True)
            prodos.write(f'/mnt/{VOL}/USR/LIB/AWKP', data['ovl'],
                         file_type=0x06, aux_type=0, overwrite=True)
            prodos.write(f'/mnt/{VOL}/USR/LIB/AWKRE', data['re'],
                         file_type=0x06, aux_type=0, overwrite=True)
            prodos.mkdir(f'/mnt/{VOL}/AWKN')
        finally:
            prodos.unmount(VOL)
    print(f'[build-awk] {OUT_IMG} ready (awk {len(data["cut"])} B cooked, overlay '
          f'{len(data["ovl"])} B, engine {len(data["re"])} B)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
