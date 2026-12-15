#!/usr/bin/env python3
"""sweep_freeze.py -- record and verify the sha256 of the images
scripts/sweep_par.sh freezes for the length of a sweep (SWEEP-PLAYSPLIT D1).

  sweep_freeze.py record LISTFILE PATH...   hash every PATH that exists as
                                            a file, write "sha256  realpath"
                                            lines to LISTFILE, and print the
                                            realpaths colon-separated (the
                                            value of MAUX_FROZEN_IMAGES)
  sweep_freeze.py verify LISTFILE           re-hash; exit 1 and name every
                                            image that changed or vanished

Python (not sha256sum/shasum) because the Mac and the Linux box spell the
tool differently and the sweep must be the same on both.
"""
import hashlib
import os
import sys


def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def record(listfile, paths):
    rows = []
    for p in paths:
        if os.path.isfile(p):
            rp = os.path.realpath(p)
            rows.append((sha(rp), rp))
    with open(listfile, 'w') as f:
        for h, rp in rows:
            f.write(f'{h}  {rp}\n')
    print(':'.join(rp for _, rp in rows))
    return 0


def verify(listfile):
    bad = []
    with open(listfile) as f:
        for line in f:
            h, _, rp = line.rstrip('\n').partition('  ')
            if not rp:
                continue
            if not os.path.isfile(rp):
                bad.append(f'{rp} (gone)')
            elif sha(rp) != h:
                bad.append(f'{rp} (sha256 differs)')
    for b in bad:
        print(f'sweep_freeze: CHANGED {b}')
    return 1 if bad else 0


def main():
    if len(sys.argv) >= 3 and sys.argv[1] == 'record':
        return record(sys.argv[2], sys.argv[3:])
    if len(sys.argv) == 3 and sys.argv[1] == 'verify':
        return verify(sys.argv[2])
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == '__main__':
    raise SystemExit(main())
