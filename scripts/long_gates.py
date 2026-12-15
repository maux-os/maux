#!/usr/bin/env python3
r"""long_gates.py -- gates too long for the sweep are DECLARED and GATED.

A gate that runs for the better part of an hour (check-awknum: about 50
minutes on one slot) cannot sit in `make check-all-box-par`, and a gate that
is in no sweep is a gate nobody runs.  scripts/long_gates.json is the
machine-read answer: one object per long, out-of-sweep gate --

    gate      the Makefile target
    script    the driver (its imports are the derived trigger set)
    reason    why it is out of the sweep, in words
    owned     trigger paths only THIS gate's work changes
    shared    trigger paths other work changes too (git pathspecs)
    evidence  scripts/long_gate_evidence/<gate>.json, or null (a gate that is
              declared but cannot carry evidence: it rewrites the tree)

and this tool holds the declaration to the facts:

  static     (in check-sweep-par; host-only, no .git needed)
             a  each manifest gate is a real Makefile target and in NO
                sweep list
             b  every `make check-*` gate RELEASE.md's qualification list
                names is in the sweep, in the manifest, or in the
                manifest's `elsewhere` list (run by its own release step)
             c  every manifest gate is named in RELEASE.md
             d  every scripts/ module the driver imports (transitively) is
                covered by a trigger path -- a new import in neither tier
                is red
             e  the manifest is well-formed: tiers disjoint, every trigger
                path exists
             r  the sweep-size RATCHET: |sweep + manifest| may rise, never
                fall (a gate dropped from the sweep without being declared
                is the only way it falls)
  preflight  (make preflight) per gate with evidence, the recorded SHA must
             be an ancestor of HEAD, and `git diff --name-only SHA HEAD` per
             tier:  OWNED changed or no evidence -> RED;  SHARED changed ->
             a loud `STALE:` line, still exit 0 (other streams touch those
             paths and must not be blocked behind a 50-minute run)
  release    (build_release.py; `make release-long-gates`) the same
             function, STRICT: any differing path, owned or shared, refuses
  record     write the evidence file from a retained log that holds the
             gate's PASS line (a human-run record: not unforgeable)

    long_gates.py static | preflight | release
    long_gates.py record GATE --log FILE [--wall SECONDS] [--sha TESTED]
    long_gates.py --selftest        hermetic fixtures, a planted red per row
Exit 0 green, 1 red, 2 rig problem.
"""
import ast
import fnmatch
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MANIFEST = os.path.join('scripts', 'long_gates.json')
EVID_DIR = os.path.join('scripts', 'long_gate_evidence')
TAG = '[long-gates]'
PASS_LINE = {'check-awknum': '[check-awknum] PASS'}


def say(msg, err=False):
    print('%s %s' % (TAG, msg), file=sys.stderr if err else sys.stdout)


# ---- the manifest ------------------------------------------------------
def load_manifest(root):
    path = os.path.join(root, MANIFEST)
    try:
        with open(path, encoding='ascii') as fh:
            doc = json.load(fh)
    except FileNotFoundError:
        return None, []
    except (OSError, ValueError) as e:
        return None, ['%s is unreadable: %s' % (MANIFEST, e)]
    return doc, []


def covers(spec, path):
    """Does the trigger pathspec `spec` cover the repo-relative `path`?"""
    return (spec == path or (spec.endswith('/') and path.startswith(spec))
            or fnmatch.fnmatch(path, spec))


def spec_exists(root, spec):
    p = os.path.join(root, spec)
    if spec.endswith('/'):
        return os.path.isdir(p)
    if any(c in spec for c in '*?['):
        return bool(glob.glob(p))
    return os.path.exists(p)


def validate(doc, root):
    """Shape, disjoint tiers, every trigger path exists, evidence path."""
    bad = []
    if not isinstance(doc, dict) or doc.get('schema') != 1 \
            or not isinstance(doc.get('gates'), list):
        return ['%s: not {"schema": 1, "gates": [...]}' % MANIFEST]
    seen = set()
    for g in doc['gates']:
        name = g.get('gate') if isinstance(g, dict) else None
        if not name or not re.fullmatch(r'check-[a-z0-9-]+', name):
            bad.append('manifest entry without a check-* gate name: %r'
                       % (g,))
            continue
        if name in seen:
            bad.append('%s: listed twice' % name)
        seen.add(name)
        for key in ('reason', 'script'):
            if not isinstance(g.get(key), str) or not g[key].strip():
                bad.append('%s: no %s' % (name, key))
        for tier in ('owned', 'shared'):
            if not isinstance(g.get(tier), list) \
                    or not all(isinstance(s, str) for s in g[tier]):
                bad.append('%s: %s is not a list of paths' % (name, tier))
                g[tier] = []
        for s in set(g['owned']) & set(g['shared']):
            bad.append('%s: %s is listed in BOTH tiers' % (name, s))
        for tier in ('owned', 'shared'):
            for s in g[tier]:
                if not spec_exists(root, s):
                    bad.append('%s: %s path %s matches nothing (a typo '
                               'would never fire)' % (name, tier, s))
        ev = g.get('evidence')
        if ev is not None:
            if g['owned'] == [] and g['shared'] == []:
                bad.append('%s: has an evidence file but no trigger paths'
                           % name)
            if ev != '%s/%s.json' % (EVID_DIR.replace(os.sep, '/'), name):
                bad.append('%s: evidence must be %s/%s.json, not %r'
                           % (name, EVID_DIR, name, ev))
        elif g['owned'] or g['shared']:
            bad.append('%s: trigger paths but evidence null' % name)
    if not isinstance(doc.get('ratchet'), int) or doc['ratchet'] < 1:
        bad.append('%s: "ratchet" (the sweep-size floor) is not a positive '
                   'integer' % MANIFEST)
    if not isinstance(doc.get('elsewhere', []), list):
        bad.append('%s: "elsewhere" is not a list' % MANIFEST)
    return bad


# ---- derived trigger set -----------------------------------------------
def imports_of(path):
    tree = ast.parse(open(path, encoding='utf-8').read())
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            out.update(a.name.split('.')[0] for a in n.names)
        elif isinstance(n, ast.ImportFrom) and n.module and not n.level:
            out.add(n.module.split('.')[0])
    return out


def import_closure(root, script):
    """The scripts/*.py modules `script` imports, transitively (not the
    script itself)."""
    sdir = os.path.join(root, 'scripts')
    start = os.path.splitext(os.path.basename(script))[0]
    seen, todo = set(), [start]
    while todo:
        m = todo.pop()
        f = os.path.join(sdir, m + '.py')
        if m in seen or not os.path.exists(f):
            continue
        seen.add(m)
        todo.extend(imports_of(f))
    seen.discard(start)
    return sorted(seen)


def derived_problems(entry, root):
    specs = entry['owned'] + entry['shared']
    bad = []
    script = entry['script']
    if not os.path.exists(os.path.join(root, script)):
        return ['%s: script %s does not exist' % (entry['gate'], script)]
    if not any(covers(s, script) for s in entry['owned']):
        bad.append('%s: its own driver %s is not an OWNED trigger path'
                   % (entry['gate'], script))
    for m in import_closure(root, script):
        p = 'scripts/%s.py' % m
        if not any(covers(s, p) for s in specs):
            bad.append('%s: %s is imported by %s and is in neither tier '
                       '-- add it to "owned" or "shared"'
                       % (entry['gate'], p, script))
    return bad


# ---- freshness (preflight, release) ------------------------------------
def git(root, *args):
    r = subprocess.run(['git', *args], cwd=root, text=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def has_git(root):
    return git(root, 'rev-parse', '--git-dir')[0] == 0


def freshness(root, entry):
    """-> (red [str], stale [str]) for one manifest entry that has
    evidence.  red: owned changed, or no usable record.  stale: only shared
    paths changed."""
    name = entry['gate']
    cmd = 'rerun `make %s` on the box and `python3 scripts/long_gates.py ' \
          'record %s --log LOG`, commit the record' % (name, name)
    path = os.path.join(root, entry['evidence'])
    if not os.path.exists(path):
        return ['%s: no evidence record %s -- %s' % (name, entry['evidence'],
                                                      cmd)], []
    try:
        with open(path, encoding='ascii') as fh:
            rec = json.load(fh)
        sha = rec['sha']
        if rec.get('gate') != name or not re.fullmatch(r'[0-9a-f]{40}', sha):
            raise ValueError('gate/sha fields')
    except (OSError, ValueError, KeyError, TypeError) as e:
        return ['%s: evidence record %s is unparseable (%s)'
                % (name, entry['evidence'], e)], []
    rc, _, _ = git(root, 'cat-file', '-e', sha + '^{commit}')
    if rc:
        return ['%s: evidence sha %s is not a commit of this repository'
                % (name, sha[:7])], []
    if git(root, 'merge-base', '--is-ancestor', sha, 'HEAD')[0]:
        return ['%s: evidence sha %s is not an ancestor of HEAD'
                % (name, sha[:7])], []

    def changed(specs):
        if not specs:
            return []
        rc, out, err = git(root, 'diff', '--name-only', sha, 'HEAD', '--',
                           *specs)
        if rc:
            raise RuntimeError('git diff failed: %s' % err)
        return out.split()
    owned, shared = changed(entry['owned']), changed(entry['shared'])
    red, stale = [], []
    if owned:
        red.append('%s: owned path(s) changed since the evidence at %s: %s '
                   '-- %s' % (name, sha[:7], ' '.join(owned), cmd))
    if shared:
        stale.append('STALE: %s evidence %s predates changes to %s'
                     % (name, sha[:7], ' '.join(shared)))
    return red, stale


def evaluate(root, strict=False):
    """-> (red [str], stale [str], note).  strict (release): STALE is red."""
    doc, bad = load_manifest(root)
    if bad:
        return bad, [], ''
    if doc is None:
        return [], [], 'no %s here' % MANIFEST
    if not has_git(root):
        return [], [], 'no .git here (the box or the published tree): ' \
                       'evidence freshness skipped'
    red = validate(doc, root)
    if red:
        return red, [], ''
    stale = []
    for g in doc['gates']:
        if g.get('evidence'):
            red += derived_problems(g, root)
            r, s = freshness(root, g)
            red += r
            stale += s
    if strict:
        red, stale = red + stale, []
    return red, stale, ''


def cmd_preflight(root):
    red, stale, note = evaluate(root)
    if note:
        say('preflight: ' + note)
    for s in stale:
        say(s)
    if stale:
        say('preflight: %d STALE line(s) above -- shared paths changed '
            'since the long gate last passed; the RELEASE refuses until it '
            'is re-run' % len(stale))
    for r in red:
        say('RED: ' + r, err=True)
    if red:
        return 1
    if not note:
        say('preflight: PASS (every long gate\'s evidence is current for its '
            'owned paths%s)' % ('; %d STALE' % len(stale) if stale else ''))
    return 0


def cmd_release(root):
    red, _, note = evaluate(root, strict=True)
    if note:
        say('release: ' + note)
    for r in red:
        say('REFUSED: ' + r, err=True)
    if red:
        say('release: a long out-of-sweep gate has no current evidence '
            '(scripts/long_gates.json); nothing is packaged', err=True)
        return 1
    if not note:
        say('release: PASS (every long gate\'s evidence is current)')
    return 0


# ---- recording ---------------------------------------------------------
def cmd_record(root, gate, log, wall=None, sha=None):
    doc, bad = load_manifest(root)
    ent = next((g for g in (doc or {}).get('gates', [])
                if g.get('gate') == gate and g.get('evidence')), None)
    if not ent:
        say('record: %s is not a manifest gate with an evidence file' % gate,
            err=True)
        return 2
    want = PASS_LINE.get(gate, '[%s] PASS' % gate)
    try:
        data = open(log, 'rb').read()
    except OSError as e:
        say('record: %s' % e, err=True)
        return 2
    text = data.decode('ascii', 'replace')
    lines = [ln for ln in text.splitlines() if ln.startswith(want)]
    if not lines:
        say('record: %s holds no %r line -- the gate did not pass; nothing '
            'recorded' % (log, want), err=True)
        return 1
    if git(root, 'status', '--porcelain')[1]:
        say('record: the working tree is not clean; the record names the '
            'tree that was tested', err=True)
        return 2
    m = re.findall(r'wall (\d+)s', text)
    secs = wall if wall is not None else (int(m[-1]) if m else None)
    if secs is None:
        say('record: no `wall Ns` in the log; pass --wall SECONDS',
            err=True)
        return 2
    head = git(root, 'rev-parse', 'HEAD')[1]
    if sha:
        # the revision the box was given; HEAD may be later by commits that
        # touch no trigger path (the Fowler ledger), and must descend from it
        rc, full, _ = git(root, 'rev-parse', '--verify', sha + '^{commit}')
        if rc or git(root, 'merge-base', '--is-ancestor', full, 'HEAD')[0]:
            say('record: --sha %s is not a commit that HEAD descends from'
                % sha, err=True)
            return 2
        sha = full
    rec = {'gate': gate, 'sha': sha or head,
           'date': git(root, 'show', '-s', '--format=%cs', 'HEAD')[1],
           'wall_seconds': secs, 'summary': lines[-1].strip(),
           'log_sha256': hashlib.sha256(data).hexdigest(),
           'recorded_by': 'human-run record of a retained log; not '
                          'unforgeable'}
    out = os.path.join(root, ent['evidence'])
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, 'w', encoding='ascii') as fh:
        json.dump(rec, fh, indent=2, sort_keys=True)
        fh.write('\n')
    say('record: wrote %s (sha %s, %ds); commit it in a commit that '
        'changes no trigger path' % (ent['evidence'], rec['sha'][:7], secs))
    return 0


# ---- static rows --------------------------------------------------------
def release_gates(text):
    """`make check-*` gates the qualification list (everything before the
    candidate-packaging section) names."""
    head = text.split('## Package a release CANDIDATE')[0]
    return set(re.findall(r'make (check-[a-z0-9-]+)', head))


def static_problems(doc, rules, sweeps, release_text, root):
    """Rows a-e and r.  rules: make's rule database {target: ...};
    sweeps: {list-name: [gate, ...]} including 'CHECK_ALL_SEQ'."""
    bad = validate(doc, root)
    names = [g['gate'] for g in doc['gates'] if isinstance(g, dict)
             and 'gate' in g]
    insweep = set()
    for lst in sweeps.values():
        insweep.update(lst)
    for n in names:
        if n not in rules:
            bad.append('a: manifest gate %s is not a Makefile target' % n)
        for lname, lst in sweeps.items():
            if n in lst:
                bad.append('a: manifest gate %s is in %s -- a gate is in '
                           'the sweep or in the manifest, never both'
                           % (n, lname))
    named = release_gates(release_text)
    elsewhere = set(doc.get('elsewhere', []))
    for g in sorted(named):
        if g not in sweeps['CHECK_ALL_SEQ'] and g not in names \
                and g not in elsewhere:
            bad.append('b: RELEASE.md names `make %s`, which is in no sweep, '
                       'not in the manifest and not in its "elsewhere" '
                       'list' % g)
    for g in sorted(elsewhere):
        if g not in rules:
            bad.append('b: "elsewhere" names %s, which is not a Makefile '
                       'target' % g)
    for n in names:
        if n not in named:
            bad.append('c: manifest gate %s is not named in RELEASE.md\'s '
                       'qualification list (`make %s`)' % (n, n))
    for g in doc['gates']:
        if isinstance(g, dict) and g.get('evidence') and 'script' in g:
            bad += ['d: ' + p for p in derived_problems(g, root)]
    universe = set(sweeps['CHECK_ALL_SEQ']) | set(names)
    if isinstance(doc.get('ratchet'), int) and len(universe) < doc['ratchet']:
        bad.append('r: the sweep plus the manifest names %d gates, the '
                   'ratchet says %d -- a gate left the sweep without being '
                   'declared (add it to scripts/long_gates.json, or lower '
                   '"ratchet" in a commit that says why)'
                   % (len(universe), doc['ratchet']))
    return bad


def cmd_static(root):
    sys.path.insert(0, HERE)
    import check_host_sweep as H
    doc, bad = load_manifest(root)
    if bad or doc is None:
        say('static: %s' % (bad or ['%s is missing' % MANIFEST])[0], err=True)
        return 1
    rules = H.database()
    sweeps = {n: H.value(n) for n in ('CHECK_ALL_SEQ', 'CHECK_ALL_TARGETS',
                                      'CHECK_BOX_TARGETS',
                                      'CHECK_HOST_TARGETS')}
    if not sweeps['CHECK_ALL_SEQ']:
        say('static: CHECK_ALL_SEQ is empty', err=True)
        return 2
    try:
        text = open(os.path.join(root, 'docs', 'RELEASE.md'),
                    encoding='utf-8').read()
    except OSError as e:
        say('static: %s' % e, err=True)
        return 2
    bad = static_problems(doc, rules, sweeps, text, root)
    for b in bad:
        say('FAIL ' + b, err=True)
    if bad:
        return 1
    n = len(set(sweeps['CHECK_ALL_SEQ']) | {g['gate'] for g in doc['gates']})
    say('static: PASS (%d manifest gate(s) declared; sweep plus manifest '
        '%d >= ratchet %d)' % (len(doc['gates']), n, doc['ratchet']))
    return 0


# ---- self-test ----------------------------------------------------------
ENV = dict(os.environ, GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_NOSYSTEM='1',
           GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t',
           GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@t')


_TMP = []


def _g(repo, *a):
    r = subprocess.run(['git', *a], cwd=repo, env=ENV, text=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if r.returncode:
        raise RuntimeError('git %s: %s' % (a, r.stderr))
    return r.stdout.strip()


def _fixture(d):
    """A scratch repo: a driver importing one owned and one shared module,
    a manifest, a first commit.  -> manifest dict."""
    os.makedirs(os.path.join(d, 'scripts'))
    os.makedirs(os.path.join(d, 'src', 'own'))
    os.makedirs(os.path.join(d, 'src', 'shr'))
    w = lambda p, t: open(os.path.join(d, p), 'w').write(t)   # noqa: E731
    w('scripts/drv.py', 'import ownmod\nimport shrmod\n')
    w('scripts/ownmod.py', 'X = 1\n')
    w('scripts/shrmod.py', 'X = 1\n')
    w('src/own/a.txt', 'a\n')
    w('src/shr/b.txt', 'b\n')
    w('README', 'r\n')
    doc = {'schema': 1, 'ratchet': 3, 'elsewhere': [], 'gates': [{
        'gate': 'check-long', 'script': 'scripts/drv.py',
        'reason': 'fixture',
        'owned': ['src/own/', 'scripts/drv.py', 'scripts/ownmod.py',
                  'scripts/long_gates.json'],
        'shared': ['src/shr/', 'scripts/shrmod.py'],
        'evidence': 'scripts/long_gate_evidence/check-long.json'}]}
    w('scripts/long_gates.json', json.dumps(doc, indent=1))
    _g(d, 'init', '-q')
    _g(d, 'add', '-A')
    _g(d, 'commit', '-q', '-m', 'c1')
    return doc


def _evidence(d, sha, gate='check-long'):
    os.makedirs(os.path.join(d, EVID_DIR), exist_ok=True)
    with open(os.path.join(d, EVID_DIR, gate + '.json'), 'w') as fh:
        json.dump({'gate': gate, 'sha': sha}, fh)
    _g(d, 'add', '-A')
    _g(d, 'commit', '-q', '-m', 'evidence')


def _touch(d, path, msg):
    with open(os.path.join(d, path), 'a') as fh:
        fh.write(msg + '\n')
    _g(d, 'add', '-A')
    _g(d, 'commit', '-q', '-m', msg)


def selftest():
    import shutil
    try:
        return _selftest()
    finally:
        for t in _TMP:
            shutil.rmtree(t, ignore_errors=True)


def _selftest():
    bad = []

    def expect(label, got, want):
        if got != want:
            bad.append('%s: got %r, want %r' % (label, got, want))

    def run(d, strict=False):
        red, stale, note = evaluate(d, strict=strict)
        return (1 if red else 0), bool(stale), red, stale

    # -- freshness, per tier, in a scratch repo each time ------------------
    def repo():
        d = tempfile.mkdtemp(prefix='maux-longgates.')
        _TMP.append(d)
        _fixture(d)
        return d, _g(d, 'rev-parse', 'HEAD')

    d, sha = repo()
    _evidence(d, sha)
    rc, st, _, _ = run(d)
    expect('control: fresh evidence', (rc, st), (0, False))
    d, sha = repo()
    rc, st, red, _ = run(d)
    expect('planted: no evidence file is RED', (rc, st), (1, False))
    d, sha = repo()
    _evidence(d, sha)
    _touch(d, 'src/own/a.txt', 'owned change')
    rc, st, red, _ = run(d)
    expect('planted: an owned path changed is RED', (rc, st), (1, False))
    if not any('src/own/a.txt' in r for r in red):
        bad.append('the owned red does not name the path')
    d, sha = repo()
    _evidence(d, sha)
    _touch(d, 'src/shr/b.txt', 'shared change')
    rc, st, red, stale = run(d)
    expect('planted: a shared path changed is STALE and exit 0',
           (rc, st), (0, True))
    if not any(s.startswith('STALE: check-long evidence ' + sha[:7])
               and 'src/shr/b.txt' in s for s in stale):
        bad.append('the STALE line is missing or names no path: %r' % stale)
    rc, st, red, _ = run(d, strict=True)
    expect('planted: the same shared change REFUSES the release',
           (rc, st), (1, False))
    d, sha = repo()
    _evidence(d, sha)
    _touch(d, 'src/shr/b.txt', 's')
    _touch(d, 'src/own/a.txt', 'o')
    rc, st, _, _ = run(d)
    expect('planted: both tiers changed is RED (and says STALE too)',
           (rc, st), (1, True))
    d, sha = repo()
    _evidence(d, 'f' * 40)
    expect('planted: a sha that is no commit is RED', run(d)[0], 1)
    d, sha = repo()
    other = tempfile.mkdtemp(prefix='maux-longgates.')
    _TMP.append(other)
    _g(other, 'init', '-q')
    open(os.path.join(other, 'x'), 'w').write('x')
    _g(other, 'add', '-A')
    _g(other, 'commit', '-q', '-m', 'x')
    # a commit that exists but is not an ancestor: a sibling branch
    _g(d, 'checkout', '-q', '-b', 'side')
    _touch(d, 'README', 'side')
    side = _g(d, 'rev-parse', 'HEAD')
    _g(d, 'checkout', '-q', '-')
    _evidence(d, side)
    expect('planted: a sha that is not an ancestor is RED', run(d)[0], 1)
    d, sha = repo()
    os.makedirs(os.path.join(d, EVID_DIR))
    open(os.path.join(d, EVID_DIR, 'check-long.json'), 'w').write('{nope')
    _g(d, 'add', '-A')
    _g(d, 'commit', '-q', '-m', 'junk')
    expect('planted: an unparseable record is RED', run(d)[0], 1)
    # manifest validation planted reds
    d, sha = repo()
    base = json.load(open(os.path.join(d, 'scripts', 'long_gates.json')))
    expect('control: the fixture manifest validates', validate(base, d), [])
    typo = json.loads(json.dumps(base))
    typo['gates'][0]['shared'] = ['src/shrr/']
    expect('planted: a typo\'d trigger path',
           any('matches nothing' in b for b in validate(typo, d)), True)
    both = json.loads(json.dumps(base))
    both['gates'][0]['shared'] = ['src/own/']
    expect('planted: a path in both tiers',
           any('BOTH tiers' in b for b in validate(both, d)), True)
    badev = json.loads(json.dumps(base))
    badev['gates'][0]['evidence'] = 'elsewhere.json'
    expect('planted: an evidence path outside the directory',
           any('evidence must be' in b for b in validate(badev, d)), True)
    # derived rule: a driver importing a module in neither tier
    open(os.path.join(d, 'scripts', 'drv.py'), 'a').write('import newmod\n')
    open(os.path.join(d, 'scripts', 'newmod.py'), 'w').write('Y = 1\n')
    miss = derived_problems(base['gates'][0], d)
    expect('planted: a new import in neither tier is red',
           any('newmod' in m for m in miss), True)
    expect('control: the imports already covered are not',
           any('ownmod' in m or 'shrmod' in m for m in miss), False)

    # -- the static rows, on synthetic inputs -------------------------------
    d, sha = repo()
    doc = json.loads(json.dumps(base))
    doc['ratchet'] = 4
    rules = {'check-long': {}, 'check-s1': {}, 'check-s2': {}, 'check-s3': {}}
    sweeps = {'CHECK_ALL_SEQ': ['check-s1', 'check-s2', 'check-s3'],
              'CHECK_ALL_TARGETS': ['check-s1', 'check-s2', 'check-s3'],
              'CHECK_BOX_TARGETS': ['check-s1'],
              'CHECK_HOST_TARGETS': ['check-s1']}
    rel = 'Run `make check-s1`. Run `make check-long`.\n' \
          '## Package a release CANDIDATE\n`make check-zz` is later.\n'
    expect('control: the static rows are green',
           static_problems(doc, rules, sweeps, rel, d), [])

    def has(tag, probs):
        return any(p.startswith(tag + ':') for p in probs)
    s2 = json.loads(json.dumps(sweeps))
    s2['CHECK_ALL_SEQ'].append('check-long')
    s2['CHECK_ALL_TARGETS'].append('check-long')
    expect('planted a: the long gate put back in the sweep',
           has('a', static_problems(doc, rules, s2, rel, d)), True)
    r2 = dict(rules)
    del r2['check-long']
    expect('planted a: a manifest name that is no target',
           has('a', static_problems(doc, r2, sweeps, rel, d)), True)
    s3 = json.loads(json.dumps(sweeps))
    s3['CHECK_ALL_SEQ'].remove('check-s3')
    rel3 = rel.replace('Run `make check-long`.',
                       'Run `make check-long`. Run `make check-s3`.')
    expect('planted b: a RELEASE.md gate in no sweep and no manifest',
           has('b', static_problems(doc, rules, s3, rel3, d)), True)
    d2 = json.loads(json.dumps(doc))
    d2['elsewhere'] = ['check-s3']
    expect('control b: the same gate declared "elsewhere"',
           has('b', static_problems(d2, rules, s3, rel3, d)), False)
    expect('planted c: the manifest gate not named in RELEASE.md',
           has('c', static_problems(
               doc, rules, sweeps,
               rel.replace('Run `make check-long`.', ''), d)), True)
    s4 = json.loads(json.dumps(sweeps))
    s4['CHECK_ALL_SEQ'].remove('check-s2')
    expect('planted r: a gate dropped from the sweep without being declared',
           has('r', static_problems(doc, rules, s4, rel, d)), True)
    s5 = json.loads(json.dumps(sweeps))
    s5['CHECK_ALL_SEQ'].append('check-s9')
    expect('control r: the count may rise',
           has('r', static_problems(doc, rules, s5, rel, d)), False)
    # moving a gate from the sweep to the manifest keeps the count
    s6 = json.loads(json.dumps(sweeps))
    s6['CHECK_ALL_SEQ'].append('check-moved')
    doc6 = json.loads(json.dumps(doc))
    doc6['ratchet'] = 5
    s7 = json.loads(json.dumps(s6))
    s7['CHECK_ALL_SEQ'].remove('check-moved')
    doc6['gates'].append({'gate': 'check-moved', 'script': 'scripts/drv.py',
                          'reason': 'moved', 'owned': [], 'shared': [],
                          'evidence': None})
    r6 = dict(rules, **{'check-moved': {}})
    rel6 = rel.replace('Run `make check-long`.',
                       'Run `make check-long`. Run `make check-moved`.')
    expect('control r: moving a gate to the manifest keeps the count',
           has('r', static_problems(doc6, r6, s7, rel6, d)), False)

    # -- record -------------------------------------------------------------
    d, sha = repo()
    log = os.path.join(d, '..', 'run.log')
    open(log, 'w').write('[check-long] P1 wall 3s\n[check-long] wall 42s\n')
    expect('planted: a log without PASS records nothing',
           cmd_record(d, 'check-long', log), 1)
    open(log, 'w').write('[check-long] wall 42s\n[check-long] PASS: ok\n')
    expect('control: a log with PASS records', cmd_record(d, 'check-long',
                                                           log), 0)
    rec = json.load(open(os.path.join(d, EVID_DIR, 'check-long.json')))
    expect('the record names the HEAD it was run at', rec['sha'], sha)
    expect('the record keeps the wall time', rec['wall_seconds'], 42)
    _g(d, 'add', '-A')
    _g(d, 'commit', '-q', '-m', 'record')
    expect('planted: --sha that is not a commit is refused',
           cmd_record(d, 'check-long', log, sha='f' * 40), 2)
    expect('control: --sha an ancestor of HEAD is recorded',
           cmd_record(d, 'check-long', log, sha=sha), 0)
    rec = json.load(open(os.path.join(d, EVID_DIR, 'check-long.json')))
    expect('--sha names the tested revision, not HEAD', rec['sha'], sha)
    for b in bad:
        say('SELFTEST FAIL: %s' % b, err=True)
    if not bad:
        say('selftest ok: owned/shared/both/missing/not-ancestor/'
            'unparseable/typo/both-tiers/new-import freshness plants, '
            'rows a b c r, the record')
    return not bad


def main(argv):
    if '--selftest' in argv:
        return 0 if selftest() else 1
    if not argv:
        print(__doc__)
        return 2
    cmd = argv[0]
    root = os.environ.get('LONG_GATES_ROOT', ROOT)
    if cmd == 'static':
        if not selftest():
            return 1
        return cmd_static(root)
    if cmd == 'preflight':
        return cmd_preflight(root)
    if cmd == 'release':
        return cmd_release(root)
    if cmd == 'record' and len(argv) >= 4 and argv[2] == '--log':
        wall = int(argv[argv.index('--wall') + 1]) if '--wall' in argv \
            else None
        sha = argv[argv.index('--sha') + 1] if '--sha' in argv else None
        return cmd_record(root, argv[1], argv[3], wall, sha)
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
