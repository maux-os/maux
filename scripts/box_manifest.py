#!/usr/bin/env python3
"""box_manifest.py -- the identity of the tree box_gate.sh ships (SWEEP-FAST F3).

  box_manifest.py record FILE [DIR]   sha256 of every file rsync would ship
                                      from DIR (default: the repo root), one
                                      "sha256:mode  path" line each, into FILE (a
                                      directory symlink is recorded by its
                                      target)
  box_manifest.py --selftest          the identity check's own teeth
  box_manifest.py verify FILE [DIR]   re-hash; print every path that was
                                      added, removed or changed since FILE
                                      and exit 1 if there is one

The shipped set is box_gate.sh's rsync with its excludes, spelled out here
and kept in step with it: no directory named build/, .git/, .claude/ or
__pycache__/ at any depth, no .DS_Store, no merlin32 _FileInformation.txt
sidecar (generated, transient, and excluded from the rsync too). A `.git`
FILE (a worktree's pointer) IS shipped, exactly as rsync's `.git/` pattern
leaves it.

box_gate.sh records H0 BEFORE the rsync and verifies H1 after the overlapped
`make preflight`: preflight writes tracked files (kledger.py --write rewrites
docs/KLEDGER-TABLE.md), so a green preflight beside a sweep proves nothing
about the tree the box is sweeping unless the tree did not move.
"""
import hashlib
import os
import sys

SKIP_DIRS = {'build/', '.git/', '.claude/', '__pycache__/'}
SKIP_FILES = {'.DS_Store', '_FileInformation.txt'}


def default_root():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def scan(root):
    out = {'./': f'dir:{os.lstat(root).st_mode & 0o7777:04o}'}
    for dp, dns, fns in os.walk(root):
        dns[:] = sorted(d for d in dns if d + '/' not in SKIP_DIRS)
        # a REAL directory's mode is shipped by rsync -a too (a chmod of a
        # directory during preflight is a change in what the box holds)
        for d in dns:
            p = os.path.join(dp, d)
            if not os.path.islink(p):
                out[os.path.relpath(p, root) + '/'] = \
                    f'dir:{os.lstat(p).st_mode & 0o7777:04o}'
        # a symlink to a directory is listed with the directories and never
        # followed or hashed: record it, or a new one is invisible
        for d in dns:
            p = os.path.join(dp, d)
            if os.path.islink(p):
                out[os.path.relpath(p, root)] = 'dirlink:' + os.readlink(p)
        for fn in sorted(fns):
            if fn in SKIP_FILES:
                continue
            p = os.path.join(dp, fn)
            rel = os.path.relpath(p, root)
            if os.path.islink(p):
                out[rel] = 'link:' + os.readlink(p)
                continue
            h = hashlib.sha256()
            mode = os.lstat(p).st_mode & 0o7777     # rsync -a ships the mode
            try:
                with open(p, 'rb') as f:
                    for chunk in iter(lambda: f.read(1 << 20), b''):
                        h.update(chunk)
            except OSError as e:
                out[rel] = f'unreadable:{e.errno}'
                continue
            out[rel] = f'{h.hexdigest()}:{mode:04o}'
    return out


def record(path, root):
    m = scan(root)
    with open(path, 'w') as f:
        for rel in sorted(m):
            f.write(f'{m[rel]}  {rel}\n')
    print(f'box_manifest: {len(m)} files recorded')
    return 0


def verify(path, root):
    old = {}
    with open(path) as f:
        for line in f:
            h, _, rel = line.rstrip('\n').partition('  ')
            if rel:
                old[rel] = h
    new = scan(root)
    bad = []
    for rel in sorted(set(old) | set(new)):
        if rel not in old:
            bad.append(f'added   {rel}')
        elif rel not in new:
            bad.append(f'removed {rel}')
        elif old[rel] != new[rel]:
            bad.append(f'changed {rel}')
    for b in bad:
        print(f'box_manifest: {b}')
    return 1 if bad else 0


def selftest():
    import shutil
    import stat
    import tempfile
    bad = []

    def row(name, ok):
        print(f'[box_manifest selftest] {"ok  " if ok else "FAIL"} {name}')
        if not ok:
            bad.append(name)

    with tempfile.TemporaryDirectory(prefix='box-manifest-') as d:
        root = os.path.join(d, 'tree')
        os.makedirs(os.path.join(root, 'docs'))
        os.makedirs(os.path.join(root, 'build'))
        os.makedirs(os.path.join(root, 'src'))
        for rel, txt in (('docs/T.md', 'table\n'), ('src/a.s', 'nop\n'),
                         ('build/x.po', 'generated\n')):
            with open(os.path.join(root, rel), 'w') as f:
                f.write(txt)
        os.makedirs(os.path.join(root, 'realdir'))
        mf = os.path.join(d, 'm')

        def verify():
            return subprocess.run([sys.executable, __file__, 'verify', mf, root],
                                  stdout=subprocess.PIPE, text=True).returncode

        import subprocess
        subprocess.run([sys.executable, __file__, 'record', mf, root],
                       stdout=subprocess.DEVNULL, check=True)
        row('untouched tree: H1 == H0', verify() == 0)
        with open(os.path.join(root, 'build', 'x.po'), 'w') as f:
            f.write('changed\n')
        open(os.path.join(root, 'src', '_FileInformation.txt'), 'w').close()
        row('build/ and a merlin32 sidecar are not part of the identity',
            verify() == 0)
        a = os.path.join(root, 'src', 'a.s')
        os.chmod(a, os.stat(a).st_mode | stat.S_IXUSR)
        row('a chmod +x changes H1', verify() == 1)
        os.chmod(a, os.stat(a).st_mode & ~stat.S_IXUSR)
        row('...and restoring it restores H1 == H0', verify() == 0)
        os.chmod(os.path.join(root, 'src'), 0o700)
        row('a directory chmod changes H1', verify() == 1)
        os.chmod(os.path.join(root, 'src'), 0o755)
        row('...and restoring it restores H1 == H0', verify() == 0)
        os.symlink('realdir', os.path.join(root, 'newlink'))
        row('a new directory symlink changes H1', verify() == 1)
        os.remove(os.path.join(root, 'newlink'))
        with open(os.path.join(root, 'docs', 'T.md'), 'w') as f:
            f.write('rewritten\n')
        row('a rewritten tracked file changes H1', verify() == 1)
    if bad:
        print('[box_manifest selftest] FAIL')
        return 1
    print('[box_manifest selftest] PASS')
    return 0


def main(argv):
    if len(argv) == 2 and argv[1] == '--selftest':
        return selftest()
    if len(argv) >= 3 and argv[1] in ('record', 'verify'):
        root = argv[3] if len(argv) > 3 else default_root()
        return (record if argv[1] == 'record' else verify)(argv[2], root)
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv))
