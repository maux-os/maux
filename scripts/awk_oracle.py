"""awk_oracle.py -- which awk the awk gates compare against (check_awk.py,
check_posixawk.py, check_awk_fowler.py).  No imports beyond the standard
library, so every gate and its offline self-test can use it.

The oracle is a SPECIFIC awk, not "whatever /usr/bin/awk is": Kernighan's
awk 20200816, as macOS ships it.  The Linux box ships mawk 1.3.4, which
differs in output formats, uninitialised values, getline and regex corners,
so a run against it would report hundreds of "divergences" that are the
oracle's.  A wrong oracle is a rig problem (status 2, said in words), never
a verdict.
"""
import base64
import hashlib
import json
import os
import subprocess
import sys
import tempfile

HOST_AWK = os.environ.get('HOST_AWK', '/usr/bin/awk')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ORACLE_BANNER = 'awk version 20200816'


def oracle_problem(host_awk=None, banner=None):
    """None when the oracle is the awk the corpus was written against, else
    why not.  `banner` (the text `awk --version` prints) is for the
    self-tests; normally it is asked of the binary."""
    host_awk = host_awk or HOST_AWK
    if banner is None:
        try:
            r = subprocess.run([host_awk, '--version'], capture_output=True,
                               text=True, timeout=20,
                               stdin=subprocess.DEVNULL)
            banner = (r.stdout + r.stderr).strip()
        except (OSError, subprocess.SubprocessError) as e:
            return 'cannot run the oracle %s (%s)' % (host_awk, e)
    first = (banner.splitlines() or [''])[0]
    if first != ORACLE_BANNER:
        return ('the oracle %s is %r, not %r (Kernighan\'s awk, as macOS '
                'ships it): this corpus is compared byte for byte against '
                'that awk and against no other -- set HOST_AWK to one'
                % (host_awk, first[:60], ORACLE_BANNER))
    return None


# ---------------------------------------------------------------------------
# THE RECORDED ORACLE.  The Linux box has no Kernighan awk, so a gate that
# finds the live oracle wrong falls back to the BYTES that awk produced on
# the Mac, recorded by scripts/awk_oracle_record.py into CACHE.  It is the
# same oracle, frozen: each entry is the host awk's stdout, status and result
# files for one case, keyed by a hash of everything that went into the run
# (program, input, options, operands, extra files).  A case that was edited
# since the recording misses and is a loud error (re-record on the Mac); it
# is never silently compared against something else.  When the live oracle IS
# the right awk (the Mac), the cache is ignored.
# ---------------------------------------------------------------------------
CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                     'awk_oracle_cache.json')
RUN_FIELDS = ('prog', 'inp', 'args', 'files', 'results', 'argv', 'noinput')


def case_key(case):
    """Everything the host run depends on, hashed.  Order-insensitive for
    the extra files; the group/name are NOT part of it (a rename is not a
    new run)."""
    blob = json.dumps([case[f] if f != 'files' else sorted(case[f].items())
                       for f in RUN_FIELDS], ensure_ascii=True,
                      sort_keys=True)
    return hashlib.sha1(blob.encode('ascii')).hexdigest()


def pack(res):
    return {'stdout': base64.b64encode(res['stdout']).decode('ascii'),
            'rc': res['rc'],
            'files': {t: (None if v is None else
                          base64.b64encode(v).decode('ascii'))
                      for t, v in sorted(res['files'].items())}}


def unpack(d):
    return {'stdout': base64.b64decode(d['stdout']), 'rc': d['rc'],
            'files': {t: (None if v is None else base64.b64decode(v))
                      for t, v in d['files'].items()}}


def load_cache(path=None):
    """{key: packed result} or None when no cache exists."""
    path = path or CACHE
    if not os.path.exists(path):
        return None
    doc = json.load(open(path, encoding='ascii'))
    if doc.get('oracle') != ORACLE_BANNER:
        raise ValueError('%s was recorded from %r, not %r'
                         % (path, doc.get('oracle'), ORACLE_BANNER))
    return doc['entries']


def save_cache(entries, path=None):
    path = path or CACHE
    with open(path, 'w', encoding='ascii') as fh:
        json.dump({'oracle': ORACLE_BANNER, 'entries': entries}, fh,
                  sort_keys=True, indent=0)
        fh.write('\n')


def recorded(entries, case):
    """The recorded result for a case, or a RuntimeError saying to
    re-record (never a guess)."""
    k = case_key(case)
    if k not in entries:
        raise RuntimeError('no recorded oracle for %s/%s (edited since the '
                           'recording?): re-record on the Mac with '
                           'python3 scripts/awk_oracle_record.py'
                           % (case.get('group'), case.get('name')))
    return unpack(entries[k])


# ---------------------------------------------------------------------------
# SCRATCH ROOTS.  check_awk.py names its boot images grp_N.po under one fixed
# directory, and check_posixawk / check_awk_fowler reuse that staging, so two
# checkouts (two worktrees, or the box tree beside the Mac's) running at once
# overwrote each other's grp_0.po mid-boot.  Every awk gate now takes a
# directory keyed by the CHECKOUT, the way check_posixutil.py does, through
# this one function.  An explicit AWK_SCRATCH still wins (the caller chose).
# ---------------------------------------------------------------------------
def scratch_root(gate, root=None, environ=None):
    """The scratch directory of `gate` ('checkawk', 'posixawk', ...) for the
    checkout at `root`: <tmp>/maux-<gate>-<sha1(root)[:10]>."""
    environ = os.environ if environ is None else environ
    if environ.get('AWK_SCRATCH'):
        return environ['AWK_SCRATCH']
    root = ROOT if root is None else root
    return os.path.join(tempfile.gettempdir(), 'maux-%s-%s' % (
        gate, hashlib.sha1(root.encode('utf-8')).hexdigest()[:10]))


def _scratch_root_ignoring_root(gate, root=None, environ=None):
    """Test-only: the defect the self-test must catch."""
    return os.path.join(tempfile.gettempdir(), 'maux-%s' % gate)


#: run in a child: stage a grp_0.po of this root's own bytes, repeatedly,
#: and report whether every read-back was still one's own
_CHILD = r"""
import os, sys, time
sys.path.insert(0, %(here)r)
import awk_oracle
fn = getattr(awk_oracle, sys.argv[1])
root, mark, go = sys.argv[2], sys.argv[3].encode(), float(sys.argv[4])
d = fn('checkawk', root, environ={})
os.makedirs(d, exist_ok=True)
path = os.path.join(d, 'grp_0.po')
while time.time() < go:
    pass
own = mark * 4096
for i in range(300):
    with open(path, 'wb') as fh:
        fh.write(own)
    time.sleep(0.001)
    if open(path, 'rb').read() != own:
        print('CLOBBERED'); sys.exit(0)
print('OK')
"""


def scratch_selftest(helper='scratch_root'):
    """-> list of problems.  Different roots -> different directories for
    every gate; the same root -> the same; an explicit AWK_SCRATCH wins; and
    two roots staging a grp_0.po AT ONCE do not clobber each other."""
    bad = []
    fn = globals()[helper]
    gates = ('checkawk', 'posixawk', 'awkfowler', 'awkoracle')
    for g in gates:
        a, b = fn(g, '/r/one', {}), fn(g, '/r/two', {})
        if a == b:
            bad.append('scratch_root(%s): two roots share %s' % (g, a))
        if fn(g, '/r/one', {}) != a:
            bad.append('scratch_root(%s): one root, two directories' % g)
    if len({fn(g, '/r/one', {}) for g in gates}) != len(gates):
        bad.append('scratch_root: two gates share a directory')
    if scratch_root('checkawk', '/r/one', {'AWK_SCRATCH': '/x/y'}) \
            != '/x/y':
        bad.append('scratch_root: an explicit AWK_SCRATCH did not win')
    with tempfile.TemporaryDirectory() as tmp:
        import time
        go = time.time() + 1.0
        code = _CHILD % {'here': os.path.dirname(os.path.abspath(__file__))}
        env = dict(os.environ, TMPDIR=tmp)
        env.pop('AWK_SCRATCH', None)
        procs = [subprocess.Popen(
            [sys.executable, '-c', code, helper, root, mark, repr(go)],
            stdout=subprocess.PIPE, text=True, env=env)
            for root, mark in (('/r/one', 'A'), ('/r/two', 'B'))]
        outs = [p.communicate(timeout=120)[0].strip() for p in procs]
    if outs != ['OK', 'OK']:
        bad.append('two roots staging grp_0.po at once clobbered each '
                   'other: %s' % outs)
    return bad


def scratch_selftest_ok(tag):
    """The selftest as the gates call it: the real helper is green, the
    helper that ignores ROOT is red.  -> list of problems."""
    bad = scratch_selftest()
    if not scratch_selftest('_scratch_root_ignoring_root'):
        bad.append('the planted scratch_root that ignores ROOT was not '
                   'caught')
    return bad
