#!/usr/bin/env python3
r"""check_frozen_images.py -- the FROZEN images of a parallel sweep are exactly
the ones the sweep needs (SWEEP-PLAYSPLIT D1/D5, extended to awk-image).

scripts/sweep_par.sh freezes the PHONY base images (play.po, full.po,
awk.po, demo-*.po) for the length of a sweep: it builds them once, records
their sha256, and from then on the builder recipes are no-ops
(Makefile FROZEN_OR).  That is only sound if the SAME set is named in three
places, and nothing today makes them agree:

  closure    the *-image targets, of the FROZEN class (recipe is a
             FROZEN_OR call), in the TRANSITIVE prerequisite closure of the
             requested gates (what a gate's own `make` would rebuild)
  prebuilt   the *-image targets that are DIRECT prerequisites of a
             requested gate (what sweep_par.sh pre-builds; discovery is
             direct only, by design -- not changed here)
  recorded   the images whose output file sweep_par.sh records (its
             `record` argument list; a glob such as build/demo-*.po names
             every image whose file matches)

Rows (the day a gate reaches an image only through another image, or a
record entry is dropped, or an image nobody needs is recorded, one is red):

  R1  closure == prebuilt        an image reachable only transitively is not
                                 pre-built, so some gate's make rebuilds it
                                 under a sibling that is reading it
  R2  closure == recorded        a frozen-class image not recorded has no
                                 exit hash and no mount guard; an EXPLICIT
                                 record entry no gate needs is a stale name
  R3  every frozen-class recipe is exactly one `@$(call FROZEN_OR,
      $(BUILD)/<file>,<command>)` line, so the behavioural row below stands
      for it

and, per frozen-class image (B1), with a fixture Makefile that carries the
tree's own FROZEN_OR definition and a builder that writes a sentinel:
with MAUX_SWEEP_FROZEN=1 and the file listed in MAUX_FROZEN_IMAGES the file's
sha256 is unchanged after `make <image>`; with the freeze off it is rebuilt.

    check_frozen_images.py            the real tree, the real sweep list
    check_frozen_images.py --selftest hermetic fixtures + planted reds (a
                                      second R1, R2, R3 and B1 each made
                                      to fail)
Exit 0 green, 1 red, 2 rig problem.
"""
import fnmatch
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
ROOT = os.path.dirname(HERE)
SWEEP_PAR = os.path.join(HERE, 'sweep_par.sh')

FROZEN_RE = re.compile(
    r'^@\$\(call FROZEN_OR,\$\(BUILD\)/([A-Za-z0-9._-]+),(.+)\)$')
#: images the pre-build always builds, whatever the gates name
ALWAYS = ('play-image',)


def parse_db(text):
    """make -pn text -> {target: {'pre': [...], 'rec': [...]}}"""
    rules, cur = {}, None
    for line in text.split('\n'):
        if line.startswith('#') or not line.strip():
            continue
        m = re.match(r'^([^\t=:][^=]*?):($|[^=].*)$', line)
        if m and not line.startswith('\t'):
            for t in m.group(1).split():
                rules.setdefault(t, {'pre': [], 'rec': []})
                rules[t]['pre'].extend(m.group(2).split())
            cur = m.group(1).split()[0]
            continue
        if line.startswith('\t') and cur:
            rules[cur]['rec'].append(line.strip())
    return rules


def frozen_class(rules):
    """{image-target: output file such as build/awk.po} for every target
    whose recipe contains a FROZEN_OR call."""
    out = {}
    for t, r in rules.items():
        for ln in r['rec']:
            m = re.search(r'\$\(call FROZEN_OR,\$\(BUILD\)/([A-Za-z0-9._-]+),',
                          ln)
            if m:
                out[t] = 'build/' + m.group(1)
    return out


def recorded_patterns(sweep_par_text):
    """The build/ arguments of sweep_par.sh's `record` call."""
    m = re.search(r'record\s+"\$FROZEN_LIST"\s*\\\n((?:.*\n)*?.*?)\)',
                  sweep_par_text)
    if not m:
        return None
    return [w for w in re.findall(r'build/[A-Za-z0-9._*?-]+', m.group(1))]


def closure(rules, gates):
    """Every target reachable from `gates` (order-only prerequisites after
    `|` are followed too: a rebuild reaches them)."""
    seen, todo = set(), list(gates)
    while todo:
        t = todo.pop()
        if t in seen:
            continue
        seen.add(t)
        for p in rules.get(t, {'pre': []})['pre']:
            if p != '|':
                todo.append(p)
    return seen


def judge(rules, gates, patterns):
    """-> list of problem strings (empty = green)."""
    fc = frozen_class(rules)
    bad = []
    reach = {t for t in closure(rules, gates) if t in fc}
    reach |= {t for t in ALWAYS if t in fc}
    direct = set()
    for g in gates:
        for p in rules.get(g, {'pre': []})['pre']:
            if p in fc:
                direct.add(p)
    direct |= {t for t in ALWAYS if t in fc}
    if reach != direct:
        only = sorted(reach - direct)
        extra = sorted(direct - reach)
        if only:
            bad.append('R1: frozen-class image(s) %s reachable only '
                       'transitively -- the pre-build (direct prerequisites '
                       'only) does not build them, so a gate\'s make '
                       'rebuilds them under its siblings'
                       % ', '.join(only))
        if extra:
            bad.append('R1: pre-built image(s) %s outside the closure'
                       % ', '.join(extra))
    if patterns is None:
        bad.append('R2: sweep_par.sh has no `record "$FROZEN_LIST"` call to '
                   'read')
        patterns = []
    rec = {t for t, f in fc.items()
           if any(fnmatch.fnmatch(f, p) for p in patterns)}
    miss = sorted(reach - rec)
    if miss:
        bad.append('R2: frozen-class image(s) %s not in sweep_par.sh\'s '
                   'record list -- no exit hash, no mount guard'
                   % ', '.join('%s (%s)' % (t, fc[t]) for t in miss))
    for p in patterns:
        if any(c in p for c in '*?['):
            continue
        owner = [t for t, f in fc.items() if f == p]
        if not owner:
            bad.append('R2: record entry %s names no frozen-class image'
                       % p)
        elif owner[0] not in reach:
            bad.append('R2: record entry %s (%s) is needed by no requested '
                       'gate' % (p, owner[0]))
    for t, r in sorted(rules.items()):
        if t not in fc:
            continue
        calls = [ln for ln in r['rec'] if 'FROZEN_OR' in ln]
        if len(calls) != 1 or not FROZEN_RE.match(calls[0]):
            bad.append('R3: %s: the FROZEN_OR recipe is not the single '
                       'form `@$(call FROZEN_OR,$(BUILD)/FILE,COMMAND)`' % t)
    return bad


# ---- behavioural row ---------------------------------------------------
def frozen_or_define(makefile_text):
    m = re.search(r'^define FROZEN_OR\n.*?^endef\n', makefile_text,
                  re.S | re.M)
    return m.group(0) if m else None


def sha(path):
    with open(path, 'rb') as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def behaviour(define, images):
    """For each (image-target, build/file): the fixture Makefile uses the
    tree's own FROZEN_OR; frozen -> unchanged, unfrozen -> rebuilt."""
    bad = []
    d = tempfile.mkdtemp(prefix='maux-frozenimg.')
    try:
        os.makedirs(os.path.join(d, 'build'))
        mk = ['BUILD = build', define]
        for t, f in images:
            mk.append('%s:\n\t@$(call FROZEN_OR,$(BUILD)/%s,'
                      'echo rebuilt > %s)\n'
                      % (t, os.path.basename(f), f))
        with open(os.path.join(d, 'Makefile'), 'w') as fh:
            fh.write('\n'.join(mk) + '\n')
        for t, f in images:
            path = os.path.join(d, f)
            with open(path, 'w') as fh:
                fh.write('base image\n')
            before = sha(path)
            real = os.path.realpath(path)
            env = dict(os.environ, MAUX_SWEEP_FROZEN='1',
                       MAUX_FROZEN_IMAGES=real)
            r = subprocess.run(['make', '-s', t], cwd=d, env=env,
                               capture_output=True, text=True)
            if r.returncode != 0 or sha(path) != before:
                bad.append('B1: %s: frozen (MAUX_SWEEP_FROZEN=1, %s listed) '
                           'but `make %s` changed it (rc %d)'
                           % (t, f, t, r.returncode))
            env = {k: v for k, v in os.environ.items()
                   if k not in ('MAUX_SWEEP_FROZEN', 'MAUX_FROZEN_IMAGES')}
            subprocess.run(['make', '-s', t], cwd=d, env=env,
                           capture_output=True, text=True)
            if sha(path) == before:
                bad.append('B1: %s: not frozen but `make %s` did not '
                           'rebuild it -- the fixture cannot tell' % (t, t))
    finally:
        shutil.rmtree(d, ignore_errors=True)
    return bad


# ---- self-test ---------------------------------------------------------
FIXTURE = '''
check-a: a-image play-image
check-b: b-image play-image
check-c: c-image
c-image: d-image
play-image:
\t@$(call FROZEN_OR,$(BUILD)/play.po,python3 p.py)
a-image:
\t@$(call FROZEN_OR,$(BUILD)/a.po,python3 a.py)
b-image:
\t@$(call FROZEN_OR,$(BUILD)/b.po,python3 b.py)
c-image:
\t@$(call FROZEN_OR,$(BUILD)/c.po,python3 c.py)
d-image:
\t@$(call FROZEN_OR,$(BUILD)/d.po,python3 d.py)
e-image:
\t@$(call FROZEN_OR,$(BUILD)/e.po,python3 e.py)
plain-image:
\tpython3 plain.py
'''
SWEEP_TEXT = '''frozen=$(python3 "$FREEZE_PY" record "$FROZEN_LIST" \\
  build/play.po build/a.po build/b.po build/c.po build/d.po) \\
  || exit 1
'''


def selftest():
    bad = []
    rules = parse_db(FIXTURE)
    pats = recorded_patterns(SWEEP_TEXT)
    if pats != ['build/play.po', 'build/a.po', 'build/b.po', 'build/c.po',
                'build/d.po']:
        bad.append('recorded_patterns misparses the record call: %r' % pats)
    if frozen_class(rules).get('a-image') != 'build/a.po' \
            or 'plain-image' in frozen_class(rules):
        bad.append('frozen_class misreads the recipes')

    def run(gates, pats_=None, rules_=None):
        return judge(rules_ or rules, gates, pats if pats_ is None
                     else pats_)

    # control: gates a and b, pre-built = {play, a, b}; c/d unreachable
    ctl = ['check-a', 'check-b']
    ok_pats = ['build/play.po', 'build/a.po', 'build/b.po']
    if run(ctl, ok_pats):
        bad.append('control is red: %s' % run(ctl, ok_pats))
    # R1: c reaches d-image only through c-image
    got = run(['check-c'], ['build/play.po', 'build/c.po', 'build/d.po'])
    if not any(g.startswith('R1') and 'd-image' in g for g in got):
        bad.append('R1 plant (image reachable only through another image) '
                   'not reported: %s' % got)
    # R2 missing: an image dropped from the record list
    got = run(ctl, ['build/play.po', 'build/a.po'])
    if not any(g.startswith('R2') and 'b-image' in g for g in got):
        bad.append('R2 plant (image dropped from the record list) not '
                   'reported: %s' % got)
    # R2 extra: an explicit entry no gate needs
    got = run(ctl, ok_pats + ['build/e.po'])
    if not any(g.startswith('R2') and 'build/e.po' in g and 'no requested'
               in g for g in got):
        bad.append('R2 plant (recorded image no gate needs) not reported: '
                   '%s' % got)
    # R2 stale: an entry naming nothing
    got = run(ctl, ok_pats + ['build/zz.po'])
    if not any('names no frozen-class image' in g for g in got):
        bad.append('R2 plant (record entry naming no image) not reported')
    # R3: a frozen-class recipe in another shape
    odd = parse_db(FIXTURE.replace(
        '\t@$(call FROZEN_OR,$(BUILD)/a.po,python3 a.py)',
        '\t@$(call FROZEN_OR,$(BUILD)/a.po,python3 a.py) && touch x'))
    got = run(ctl, ok_pats, odd)
    if not any(g.startswith('R3') and 'a-image' in g for g in got):
        bad.append('R3 plant (recipe not the single form) not reported: %s'
                   % got)
    # a glob entry covers every matching image
    if run(ctl, ['build/play.po', 'build/[ab].po']):
        bad.append('a glob record entry was not honoured')
    # B1: the real FROZEN_OR passes; a broken one (never freezes) is red
    try:
        define = frozen_or_define(open(os.path.join(ROOT, 'Makefile')).read())
    except OSError:
        define = None
    if not define:
        bad.append('the Makefile has no FROZEN_OR define to test')
    else:
        good = behaviour(define, [('a-image', 'build/a.po')])
        if good:
            bad.append('B1 control is red: %s' % good)
        never = re.sub(r'if \[ "\$\$MAUX_SWEEP_FROZEN" = 1 \]',
                       'if false', define, count=1)
        if never == define:
            bad.append('B1 plant could not be built: FROZEN_OR changed '
                       'shape, update this selftest')
        elif not behaviour(never, [('a-image', 'build/a.po')]):
            bad.append('B1 plant (FROZEN_OR that never freezes) not '
                       'reported')
        always = re.sub(r'if \[ "\$\$MAUX_SWEEP_FROZEN" = 1 \].*?; then',
                        'if [ -f $(1) ]; then', define, count=1, flags=re.S)
        if always == define or not behaviour(always,
                                             [('a-image', 'build/a.po')]):
            bad.append('B1 plant (FROZEN_OR that freezes any existing file, sweep or not) not '
                       'reported')
    for b in bad:
        print('[check-frozen-images] SELFTEST FAIL: %s' % b,
              file=sys.stderr)
    if not bad:
        print('[check-frozen-images] selftest ok: R1, R2 (dropped, extra, '
              'stale), R3 and B1 (never/always freezes) each made to fail')
    return not bad


def main(argv):
    if '--selftest' in argv:
        return 0 if selftest() else 1
    if not selftest():
        return 1
    import check_host_sweep as H
    rules = parse_db(subprocess.run(['make', '-pn'], cwd=ROOT,
                                    capture_output=True,
                                    text=True).stdout)
    gates = H.value('CHECK_BOX_TARGETS')
    if not gates:
        print('[check-frozen-images] ERROR: CHECK_BOX_TARGETS is empty',
              file=sys.stderr)
        return 2
    pats = recorded_patterns(open(SWEEP_PAR).read())
    fc = frozen_class(rules)
    bad = judge(rules, gates, pats)
    mk = open(os.path.join(ROOT, 'Makefile')).read()
    define = frozen_or_define(mk)
    if not define:
        bad.append('B1: the Makefile has no FROZEN_OR define')
    else:
        bad += behaviour(define, sorted(fc.items()))
    for b in bad:
        print('[check-frozen-images] FAIL: %s' % b, file=sys.stderr)
    if bad:
        return 1
    print('[check-frozen-images] PASS: %d frozen-class images (%s) == '
          'closure == pre-built == recorded for %d gates; each frozen/'
          'unfrozen'
          % (len(fc), ', '.join(sorted(fc)), len(gates)))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
