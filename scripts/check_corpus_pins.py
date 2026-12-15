#!/usr/bin/env python3
"""check-corpus-pins: the external test corpora are fetched at IMMUTABLE
commits and verified by content hash.

The Fowler/Spencer corpora (vendor/fowler) used to be fetched from the
tip of golang/go master and tcltk/tcl main. Tcl's reg.test moved five
times in five days, so a conformance score could change with no change
in this tree. dependencies.lock.json now carries a `corpora` table:
for each file the repository, the full 40-hex commit, the path in that
commit, the byte count and the sha256. This gate holds three things:

  1. the lock rows are well formed and IMMUTABLE: a 40-hex commit (never
     a branch name), a URL that is exactly the raw.githubusercontent.com
     URL of that commit and path, a 64-hex sha256;
  2. the Makefile fetches through this script (`--fetch`), so a recipe
     cannot quietly go back to `master`/`main` or skip the hash check;
  3. any vendored copy that is present has the pinned sha256 (a stale
     or edited corpus is red with the command that repairs it).

`--fetch PATH` downloads one row at its pinned commit and refuses to
leave a file whose hash differs. Host-only (no emulator, no network
unless --fetch). `--selftest` is part of the default run: each mutation
below must go red.
"""
import hashlib
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOCK = os.path.join(ROOT, 'dependencies.lock.json')
HEX40 = re.compile(r'^[0-9a-f]{40}$')
HEX64 = re.compile(r'^[0-9a-f]{64}$')
RAW = 'https://raw.githubusercontent.com/%s/%s/%s'
#: Branch-ish words that must never appear as the ref of a corpus URL.
MOVING = ('master', 'main', 'HEAD', 'trunk', 'latest')
#: The Makefile fetch rules must call this script, never curl a corpus.
RULE_MARK = 'check_corpus_pins.py --fetch'


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def rows_of(lock):
    c = lock.get('corpora')
    if not isinstance(c, dict) or not isinstance(c.get('files'), list):
        return None
    return c['files']


def lock_problems(lock):
    p = []
    rows = rows_of(lock)
    if not rows:
        return ['dependencies.lock.json: no `corpora.files` table']
    seen = set()
    for r in rows:
        name = r.get('path', '?')
        if name in seen:
            p.append('%s: listed twice' % name)
        seen.add(name)
        if not HEX40.match(str(r.get('commit', ''))):
            p.append('%s: commit %r is not a full 40-hex commit (a branch '
                     'or abbreviated name moves)' % (name, r.get('commit')))
        if not HEX64.match(str(r.get('sha256', ''))):
            p.append('%s: sha256 %r is not 64 hex' % (name, r.get('sha256')))
        if not isinstance(r.get('bytes'), int) or r['bytes'] <= 0:
            p.append('%s: bytes missing' % name)
        want = RAW % (r.get('repo', '?'), r.get('commit', '?'),
                      r.get('src', '?'))
        if r.get('url') != want:
            p.append('%s: url %r is not the raw URL of the pinned commit '
                     '(%s)' % (name, r.get('url'), want))
        ref = str(r.get('url', '')).split('/')
        if any(w in ref[5:6] for w in MOVING):
            p.append('%s: url names a moving ref' % name)
    return p


def makefile_problems(mk, lock):
    p = []
    m = re.search(r'^vendor-fowler:.*$', mk, re.M)
    if not m:
        p.append('Makefile: vendor-fowler target is gone')
    # Every recipe line that writes under $(FOWLER_DIR) must go through
    # the pinned fetcher; a raw curl of a corpus is the old defect.
    recipes = re.findall(r'^\$\(FOWLER_DIR\)/[^\n]*:\n((?:\t[^\n]*\n)+)',
                         mk, re.M)
    if not recipes:
        p.append('Makefile: no $(FOWLER_DIR) fetch recipes found')
    for body in recipes:
        if RULE_MARK not in body:
            p.append('Makefile: a $(FOWLER_DIR) recipe does not call '
                     '`%s`:\n%s' % (RULE_MARK, body.rstrip()))
        if re.search(r'curl[^\n]*(master|main|raw\.githubusercontent)', body):
            p.append('Makefile: a corpus recipe curls a moving ref')
    if re.search(r'^FOWLER_(GO|TCL)\s*:?=\s*https?://[^\n]*(master|main)',
                 mk, re.M):
        p.append('Makefile: FOWLER_GO/FOWLER_TCL still name a moving ref')
    # The roster is the Makefile's FOWLER_FILES, both directions: a file
    # the Makefile fetches must be pinned, a pin must be fetched.
    ff = re.search(r'^FOWLER_FILES\s*:=\s*((?:[^\n]*\\\n)*[^\n]*)', mk,
                   re.M)
    named = set()
    if ff:
        named = {w.replace('$(FOWLER_DIR)', 'vendor/fowler')
                 for w in ff.group(1).replace('\\', ' ').split()}
    else:
        p.append('Makefile: FOWLER_FILES not found')
    pinned = {r.get('path') for r in rows_of(lock) or []}
    for w in sorted(named - pinned):
        p.append('%s is fetched by the Makefile but has no pinned row' % w)
    for w in sorted(pinned - named):
        p.append('%s is pinned but not in FOWLER_FILES' % w)
    return p


def local_problems(lock, root=ROOT, read=None):
    p = []
    for r in rows_of(lock) or []:
        path = os.path.join(root, r['path'])
        if read is not None:
            data = read(r['path'])
        else:
            data = open(path, 'rb').read() if os.path.exists(path) else None
        if data is None:
            continue                      # not fetched here: nothing to say
        if sha256(data) != r['sha256']:
            p.append('%s: sha256 %s, the lock pins %s -- stale or edited '
                     'copy; repair: rm %s && make vendor-fowler'
                     % (r['path'], sha256(data)[:12], r['sha256'][:12],
                        r['path']))
        elif len(data) != r['bytes']:
            p.append('%s: %d bytes, the lock says %d'
                     % (r['path'], len(data), r['bytes']))
    return p


def all_problems(lock, mk, root=ROOT, read=None):
    return (lock_problems(lock) + makefile_problems(mk, lock)
            + local_problems(lock, root, read))


def fetch(path):
    lock = json.load(open(LOCK))
    rows = [r for r in rows_of(lock) or [] if r['path'] == path]
    if len(rows) != 1:
        print('check-corpus-pins: %s is not a pinned corpus file' % path)
        return 1
    r = rows[0]
    os.makedirs(os.path.dirname(os.path.join(ROOT, path)), exist_ok=True)
    got = subprocess.run(['curl', '-sSfL', r['url']], capture_output=True)
    if got.returncode:
        print('check-corpus-pins: fetch failed for %s' % r['url'])
        return 1
    if sha256(got.stdout) != r['sha256']:
        print('check-corpus-pins: %s fetched at %s has sha256 %s, the lock '
              'pins %s -- refusing to keep it'
              % (path, r['commit'][:12], sha256(got.stdout), r['sha256']))
        return 1
    with open(os.path.join(ROOT, path), 'wb') as f:
        f.write(got.stdout)
    print('check-corpus-pins: %s <- %s (%d bytes, sha256 ok)'
          % (path, r['commit'][:12], len(got.stdout)))
    return 0


def selftest(lock, mk):
    """Each plant must make the gate red; the unplanted world is green."""
    import copy
    bad = 0

    def lk():
        return copy.deepcopy(lock)
    plants = []
    u = lk(); u['corpora']['files'][0]['commit'] = 'master'
    plants.append(('commit is a branch name', u, mk, None))
    u = lk(); u['corpora']['files'][0]['commit'] = u['corpora']['files'][0]['commit'][:12]
    plants.append(('abbreviated commit', u, mk, None))
    u = lk(); u['corpora']['files'][1]['sha256'] = '0' * 64
    plants.append(('sha256 does not match the vendored copy', u, mk, None))
    u = lk(); u['corpora']['files'][2]['url'] = u['corpora']['files'][2]['url'].replace(
        u['corpora']['files'][2]['commit'], 'master')
    plants.append(('url names master', u, mk, None))
    u = lk(); u['corpora']['files'].pop()
    plants.append(('a corpus row is dropped', u, mk, None))
    u = lk(); u['corpora']['files'].append(dict(u['corpora']['files'][0]))
    plants.append(('a row is listed twice', u, mk, None))
    plants.append(('the recipe curls a moving ref again', lock,
                   mk.replace(RULE_MARK, 'curl -sSfL -o $@ https://raw.'
                              'githubusercontent.com/x/y/master/z'), None))
    plants.append(('the recipe stops calling the pinned fetcher', lock,
                   mk.replace(RULE_MARK, 'true'), None))
    first = lock['corpora']['files'][0]
    plants.append(('a vendored copy is edited by one byte', lock, mk,
                   lambda rel: (b'x' + b'\0') if rel == first['path'] else None))
    for name, lkd, mkd, rd in plants:
        got = all_problems(lkd, mkd, read=rd)
        if got:
            print('[check-corpus-pins] selftest ok (red): %s' % name)
        else:
            print('[check-corpus-pins] SELFTEST FAIL (stayed green): %s'
                  % name)
            bad += 1
    return bad


def main():
    if len(sys.argv) == 3 and sys.argv[1] == '--fetch':
        return fetch(sys.argv[2])
    lock = json.load(open(LOCK))
    mk = open(os.path.join(ROOT, 'Makefile')).read()
    probs = all_problems(lock, mk)
    for x in probs:
        print('[check-corpus-pins] RED: ' + x)
    if probs:
        return 1
    bad = selftest(lock, mk)
    if bad:
        print('[check-corpus-pins] FAIL: %d mutation(s) not caught' % bad)
        return 1
    rows = rows_of(lock)
    have = sum(os.path.exists(os.path.join(ROOT, r['path'])) for r in rows)
    print('[check-corpus-pins] PASS: %d corpus file(s) pinned to full '
          'commits with sha256 (%d vendored copy/copies verified); '
          'recipes fetch through the pinned fetcher; %d mutations red'
          % (len(rows), have, 9))
    return 0


if __name__ == '__main__':
    sys.exit(main())
