#!/usr/bin/env python3
"""check_prebuild_j.py -- is sweep_par.sh's pre-build safe at -jN?

SWEEP-FAST F1 (docs/SWEEP-FAST.md). The sweep's serial pre-build
(`make -s image play-image $images $direct`, 112 direct prerequisites) was
208-270 s of an 845 s sweep. It runs at -j$PREBUILD_J (default 8) only
because this script is green. ON-DEMAND, not per sweep: it costs cold
builds (about 12 minutes on the box). `make check-prebuild-j`, on the BOX
(it drives the real emulator-backed builders). Nothing here is per-sweep.

Byte-identical output is NOT proof: a deterministic duplicate producer
races and still leaves identical bytes. So there are three independent
checks and a self-test:

  1. STRUCTURAL (the once-only oracle). Every recipe LINE of the pre-build
     closure is logged as it starts (scripts/prebuild_trace_sh.sh, installed
     as make's SHELL=). The closure is run cold at -j1 (the reference) and
     cold at -jN, three times. For each line (path-normalised, minus the
     idempotent mkdir/rm/test lines):
       * -jN must run it exactly as often as -j1 does; and
       * no line runs more than once unless ALLOWED_REPEATS names it, with
         the reason.
     A deterministic dry run (`make -n -B` over the same closure) is checked
     the same way: -B marks every target stale, so an UNGROUPED two-output
     rule prints its recipe once per output WHATEVER the timing, which the
     live trace can miss when the outputs happen to land one after the
     other.
  2. BYTE. The cold -j1 tree against each cold -jN tree, every file, with
     the exact NORMALISATION below and nothing else excluded.
  3. REBUILD MATRIX (named, below): the same mutation applied to a warm -j1
     tree and a warm -jN tree must rebuild the same set of recipe lines,
     once each, and leave the same bytes. (A SETTLE row runs twice and
     compares the sum: see the MATRIX comment for why.)
  A TWIN cold -j1 build finds the inherent wall-clock nondeterminism, so the
  byte comparison needs no guessed mask: see SOFT.
  --selftest: hermetic fixture Makefiles prove the oracles go red (a
     divergent two-producer race for the byte oracle, an ungrouped
     two-output rule for the structural one). No emulator; runs anywhere.

NORMALISATION MANIFEST (anything not listed is compared byte for byte):
  * build/checklogs/ and build/.m32locks/ are not compared: logs differ by
    design (interleaved), lock files are persistent, empty, and PID-free.
  * build/sweep_par.pid and the trace file are not compared (run state).
  * the tree's absolute path is replaced by <ROOT> in
    build/nas-librel-shards.json (it records checkout-absolute shard paths)
    and nowhere else.
  * ProDOS images (*.po) are compared with the catalog date/time fields
    MASKED: the volume and subdirectory header creation date/time, and each
    directory entry's creation and last-modification date/time. Nothing
    else in an image is masked, and images are never excluded wholesale.
  * NO PID temporary may SURVIVE a successful build: a surviving
    *.tmp.<pid> / *.<pid>.tmp / *.tmp<pid> file, or a _FileInformation.txt
    anywhere outside build/, FAILS the oracle. It is never "excluded".
"""
import argparse
import collections
import fnmatch
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# --------------------------------------------------------------------------
# The structural oracle's data
# --------------------------------------------------------------------------
# Recipe lines that are safe to run any number of times, and so are not
# "producers": directory creation, removal, preconditions, echoes.
IDEMPOTENT = re.compile(
    r'^(?:@?mkdir -p |@?rm -f |@?test -[a-z] |@?echo |@?true$|:$|'
    r'src/\S*_FileInformation\.txt$)')

# A line that legitimately runs more than once, with its count and why.
# (A continuation line of a multi-line recipe is a physical line of the
# dry-run output; the live trace sees whole lines.)
ALLOWED_REPEATS = {
    'python3 scripts/check_ascore.py --variant warm --build-image': (
        2, 'the warm .obj pair rule stages and boots its own work disk, and '
           'the PHONY ascore-warm-image re-stages a FRESH one for the gate '
           '(a write-through Merlin run leaves the volume dirtied); '
           'ascore-warm-image depends on the objects, so they never overlap'),
    'python3 scripts/check_ascore.py --variant warm': (
        1, 'once, by the .obj pair rule'),
}

TRACE_PID = re.compile(r'^\d+ ')
PID_TEMP = re.compile(r'(?:\.(?:tmp|part|new)\.\d+|\.\d+\.(?:tmp|part)|\.tmp\d+)$')


def norm_line(line, tree):
    line = TRACE_PID.sub('', line.rstrip('\n'))
    line = line.replace(tree, '<ROOT>')
    return re.sub(r'\s+', ' ', line).strip()


def load_trace(path, tree):
    c = collections.Counter()
    if not os.path.exists(path):
        return c
    with open(path, errors='replace') as f:
        for line in f:
            k = norm_line(line, tree)
            if k and not IDEMPOTENT.match(k):
                c[k] += 1
    return c


def structural(counter, label, allowed=None):
    """Messages for every producer line that ran more often than allowed."""
    allowed = ALLOWED_REPEATS if allowed is None else allowed
    bad = []
    for k, n in sorted(counter.items()):
        limit = allowed.get(k, (1, ''))[0]
        if n > limit:
            bad.append(f'{label}: producer ran {n} times (allowed {limit}): '
                       f'{k[:160]}')
    return bad


def compare_counts(ref, other, ref_label, other_label):
    bad = []
    for k in sorted(set(ref) | set(other)):
        if ref[k] != other[k]:
            bad.append(f'{other_label} ran it {other[k]}x, {ref_label} '
                       f'{ref[k]}x: {k[:160]}')
    return bad


def dry_lines(text, tree):
    """Recipe lines of a `make -n -B` plan, minus any line printed while a
    sub-make works in a directory outside the tree (verilogapple's own
    build, which -B drags in and which is not this closure)."""
    stack = [tree]
    c = collections.Counter()
    for raw in text.splitlines():
        m = re.match(r"make(?:\[\d+\])?: (Entering|Leaving) directory [`'](.*)'", raw)
        if m:
            if m.group(1) == 'Entering':
                stack.append(m.group(2))
            elif len(stack) > 1:
                stack.pop()
            continue
        if not stack[-1].startswith(tree):
            continue
        k = norm_line(raw, tree)
        if k and not k.startswith('make') and not IDEMPOTENT.match(k):
            c[k] += 1
    return c


# --------------------------------------------------------------------------
# The byte oracle
# --------------------------------------------------------------------------
SKIP_PREFIXES = ('build/checklogs/', 'build/.m32locks/')
SKIP_FILES = {'build/sweep_par.pid', 'trace.txt'}
PATH_BEARING = {'build/nas-librel-shards.json'}


def _mask(buf, off, n):
    buf[off:off + n] = b'\0' * n


def mask_prodos(data):
    """ProDOS image bytes with the catalog date/time fields zeroed. Returns
    the data unchanged if it does not look like a ProDOS volume."""
    if len(data) < 512 * 8 or len(data) % 512:
        return data
    nblk = len(data) // 512
    if data[2 * 512 + 4] >> 4 != 0xF:        # volume directory header
        return data
    buf = bytearray(data)
    seen = set()

    def walk(key):
        blk = key
        first = True
        while blk and blk < nblk and blk not in seen:
            seen.add(blk)
            base = blk * 512
            nxt = buf[base + 2] | (buf[base + 3] << 8)
            for i in range(13):
                e = base + 4 + i * 39
                if first and i == 0:
                    # volume / subdirectory header: creation date/time
                    _mask(buf, e + 0x18, 4)
                    continue
                st = buf[e] >> 4
                if st == 0:
                    continue
                _mask(buf, e + 0x18, 4)       # creation date/time
                _mask(buf, e + 0x21, 4)       # last modification
                if st == 0xD:                 # subdirectory
                    sub = buf[e + 0x11] | (buf[e + 0x12] << 8)
                    walk_dir(sub)
            first = False
            blk = nxt

    def walk_dir(key):
        walk(key)

    walk(2)
    return bytes(buf)


# WALL-CLOCK CONTENT, declared. Two images carry a FILE whose bytes embed the
# build's wall-clock time, which no catalog mask can reach: the volume
# header and catalog dates of a ProDOS volume stored AS a file, and a NuFX
# archive stamped to the second by the host archiver (plus its CRCs). Found
# by comparing two cold -j1 builds of one tree (the twin leg below), not by
# guesswork. 'volume' masks the inner volume's catalog dates exactly as for
# an outer image; 'nufx' zeroes exactly the NuFX fields that carry the build
# time -- the master header's CRC and two dates, and per record the header
# CRC and three dates -- and nothing else, so the archive's payload and
# thread headers are still compared byte for byte. The twin leg FAILS on any
# OTHER file that differs between two -j1 builds, so this list cannot grow
# silently, and FAILS on an entry that no longer differs (a stale exemption
# would go on masking a real corruption once the builder became
# deterministic).
SOFT = {
    'build/devfs.po': [('/DEMO/L.PO', 'volume',
                        'a loop-disk volume stored as a file: its header and '
                        'catalog dates are the build minute')],
    'build/textaudb.po': [('/NUFXIN', 'nufx',
                           'a NuFX archive stamped with the build time to '
                           'the second, and the header CRCs over the stamps')],
}


def _file_blocks(buf, path):
    """(type, [data block numbers in file order, 0 for sparse], eof) of
    the file at `path` in a ProDOS volume held in `buf`, or None."""
    nblk = len(buf) // 512

    def rd(b):
        return buf[b * 512:(b + 1) * 512]

    def entries(key):
        seen, b, first = set(), key, True
        while b and b < nblk and b not in seen:
            seen.add(b)
            d = rd(b)
            for i in range(13):
                if first and i == 0:
                    continue
                e = d[4 + i * 39:4 + (i + 1) * 39]
                if e[0] >> 4:
                    yield e, e[1:1 + (e[0] & 15)].decode('latin-1')
            first = False
            b = d[2] | d[3] << 8

    key = 2
    parts = [p for p in path.split('/') if p]
    for n, part in enumerate(parts):
        for e, name in entries(key):
            if name.upper() != part.upper():
                continue
            kp = e[0x11] | e[0x12] << 8
            if n < len(parts) - 1:
                key = kp
                break
            st = e[0] >> 4
            eof = e[0x15] | e[0x16] << 8 | e[0x17] << 16
            if st == 1:
                return e[0x10], [kp], eof
            ix = rd(kp)
            if st == 2:
                return e[0x10], [ix[i] | ix[256 + i] << 8 for i in range(256)], eof
            if st == 3:
                out = []
                for i in range(256):
                    sub = ix[i] | ix[256 + i] << 8
                    s2 = rd(sub) if sub else bytes(512)
                    out += [s2[j] | s2[256 + j] << 8 for j in range(256)]
                return e[0x10], out, eof
            return None
        else:
            return None
    return None


NUFX_MASTER = b'\x4e\xf5\x46\xe9\x6c\xe5'
NUFX_RECORD = b'\x4e\xf5\x46\xd8'


def mask_nufx(data):
    """A NuFX archive with ONLY its build-time fields zeroed: master CRC
    (6-7) and the two master dates (12-27); and, in each record header, the
    header CRC (+4,+5) and the create/mod/archive dates (+0x20 .. +0x37).
    Offsets are those of the NuFX 3.x header, read off a real archive from
    this build. The records are WALKED, never searched for: master
    total_records (8-11), then per record attrib_count (+6) to the thread
    headers, total_threads (+10), and each thread's compressed length (+12 in
    its 16-byte header) to the next record. A payload that happens to contain
    the record magic is therefore not a record. Anything that does not walk
    cleanly stops the walk and leaves the rest unmasked, so a malformed
    archive shows up as a difference rather than hiding one."""
    if data[:6] != NUFX_MASTER or len(data) < 48:
        return data
    b = bytearray(data)
    u16 = lambda o: b[o] | b[o + 1] << 8
    u32 = lambda o: u16(o) | u16(o + 2) << 16
    nrec = u32(8)
    b[6:8] = bytes(2)
    b[12:28] = bytes(16)
    pos = 48
    for _ in range(nrec):
        if bytes(b[pos:pos + 4]) != NUFX_RECORD or pos + 0x38 > len(b):
            break
        attrib, nthr = u16(pos + 6), u32(pos + 10)
        tpos = pos + attrib
        if attrib < 0x38 or tpos + 16 * nthr > len(b):
            break
        total = sum(u32(tpos + 16 * i + 12) for i in range(nthr))
        b[pos + 4:pos + 6] = bytes(2)
        b[pos + 0x20:pos + 0x38] = bytes(24)
        pos = tpos + 16 * nthr + total
    return bytes(b)


def mask_image(rel, data):
    """The image with its catalog dates masked and any declared wall-clock
    file neutralised (see SOFT)."""
    out = mask_prodos(data)
    soft = SOFT.get(rel)
    if not soft or out is data:
        return out
    buf = bytearray(out)
    for path, how, _why in soft:
        fb = _file_blocks(bytes(buf), path)
        if not fb:
            continue
        _ft, blocks, eof = fb
        blocks = [b for b in blocks if b and b * 512 < len(buf)]
        if how == 'nufx':
            inner = b''.join(bytes(buf[b * 512:(b + 1) * 512]) for b in blocks)
            inner = mask_nufx(inner[:eof]) + inner[eof:]
            for k, b in enumerate(blocks):
                buf[b * 512:(b + 1) * 512] = inner[k * 512:(k + 1) * 512]
        elif how == 'volume':
            inner = b''.join(bytes(buf[b * 512:(b + 1) * 512]) for b in blocks)
            inner = mask_prodos(inner)
            for k, b in enumerate(blocks):
                buf[b * 512:(b + 1) * 512] = inner[k * 512:(k + 1) * 512]
    return bytes(buf)


def digest_tree(tree):
    """{relpath: sha256 of the normalised bytes} for every file in the tree."""
    out = {}
    for dp, dns, fns in os.walk(tree):
        dns[:] = [d for d in dns if d not in ('__pycache__', '.git')]
        for fn in fns:
            p = os.path.join(dp, fn)
            rel = os.path.relpath(p, tree)
            if rel in SKIP_FILES or rel.startswith(SKIP_PREFIXES):
                continue
            if os.path.islink(p):
                out[rel] = 'symlink:' + os.readlink(p)
                continue
            with open(p, 'rb') as f:
                data = f.read()
            if rel in PATH_BEARING:
                data = data.replace(tree.encode(), b'<ROOT>')
            elif fn.endswith('.po'):
                data = mask_image(rel, data)
            out[rel] = hashlib.sha256(data).hexdigest()
    return out


def compare_trees(ref, other, ref_label, other_label):
    bad = []
    for rel in sorted(set(ref) | set(other)):
        if rel not in ref:
            bad.append(f'only in {other_label}: {rel}')
        elif rel not in other:
            bad.append(f'only in {ref_label}: {rel}')
        elif ref[rel] != other[rel]:
            bad.append(f'bytes differ: {rel}')
    return bad


def survivors(tree):
    bad = []
    for dp, dns, fns in os.walk(tree):
        dns[:] = [d for d in dns if d not in ('__pycache__', '.git', 'checklogs')]
        for fn in fns:
            rel = os.path.relpath(os.path.join(dp, fn), tree)
            if PID_TEMP.search(fn):
                bad.append(f'PID temporary survived the build: {rel}')
            if fn == '_FileInformation.txt' and not rel.startswith('build/'):
                bad.append(f'merlin32 sidecar survived the build: {rel}')
    return bad


# --------------------------------------------------------------------------
# Running the real closure
# --------------------------------------------------------------------------
def make_env(tree, j, trace):
    env = dict(os.environ)
    for k in ('MAKEFLAGS', 'MFLAGS', 'MAKELEVEL', 'MAUX_SWEEP_FROZEN',
              'MAUX_FROZEN_IMAGES'):
        env.pop(k, None)
    env['PREBUILD_J'] = str(j)
    env['PREBUILD_TRACE'] = trace
    env['PREBUILD_MAKE_ARGS'] = f'SHELL={tree}/scripts/prebuild_trace_sh.sh'
    env['SWEEP_PREBUILD_ONLY'] = '1'
    return env


def run_prebuild(tree, j, label, log):
    trace = os.path.join(tree, 'trace.txt')
    if os.path.exists(trace):
        os.remove(trace)
    t0 = time.time()
    with open(log, 'w') as lf:
        r = subprocess.run(
            ['make', 'check-all-box-par', 'CHECKLOGDIR=build/checklogs'],
            cwd=tree, env=make_env(tree, j, trace), stdout=lf,
            stderr=subprocess.STDOUT)
    dt = time.time() - t0
    print(f'[check-prebuild-j] {label}: -j{j} pre-build exit {r.returncode} '
          f'in {dt:.0f}s (log {log})', flush=True)
    return r.returncode, dt, load_trace(trace, tree)


def plan_targets(tree):
    env = make_env(tree, 1, '')
    env['SWEEP_PREBUILD_ONLY'] = 'list'
    env.pop('PREBUILD_TRACE')
    subprocess.run(['make', 'check-all-box-par', 'CHECKLOGDIR=build/checklogs'],
                   cwd=tree, env=env, stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)
    with open(os.path.join(tree, 'build/checklogs/prebuild.targets')) as f:
        return f.read().split()


def dry_plan(tree):
    targets = plan_targets(tree)
    env = make_env(tree, 1, '')
    r = subprocess.run(['make', '-n', '-B'] + targets, cwd=tree, env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    return dry_lines(r.stdout, tree), len(targets), r.returncode


def copy_tree(dst):
    os.makedirs(dst, exist_ok=True)
    subprocess.run(['rsync', '-a', '--exclude', 'build/', '--exclude', '.git/',
                    '--exclude', '.claude/', '--exclude', '__pycache__/',
                    '--exclude', 'trace.txt', ROOT + '/', dst + '/'],
                   check=True)


# The named rebuild matrix: (name, op, path). 'touch' makes a source newer;
# 'rm' deletes a build output. One row per producer class, then the
# byproduct rows. Each is applied to the warm -j1 tree and the warm -jN tree
# alike, and -j1 and -jN must rebuild the same set, once each.
MATRIX = [
    # (name, op, path, settle)
    ('warm re-run, nothing touched', 'none', None, False),
    ('merlin32 unit touched', 'touch', 'src/bin/cmprpt.s', False),
    ('PLASMA unit touched', 'touch', 'src/plasma/fileio.pla', False),
    ('image builder touched', 'touch', 'scripts/build_multiblock_image.py',
     False),
    ('missing primary (plasma.bin)', 'rm', 'build/plasma.bin', False),
    # SETTLE rows. Regenerating a byproduct rewrites the primary as a side
    # effect, AFTER make may already have found some dependents of the
    # primary (the plascut cuts) current; which ones depends on the order
    # make walks the graph, so -j1 and -jN leave DIFFERENT cuts one run
    # behind and catch up on the next (measured: -j1 re-cut COOKT, -jN
    # re-cut HELLO, then the reverse). The invariant is the UNION over two
    # runs, so these rows run twice and compare the sum.
    ('missing byproduct: listing (plasma.bin_Output.txt)', 'rm',
     'build/plasma.bin_Output.txt', True),
    ('missing follower: KSEG (MAUXPLAY_KSEG)', 'rm', 'build/MAUXPLAY_KSEG',
     False),
    ('missing follower: warm obj pair member (bank1)', 'rm',
     'build/ascore-warm-bank1.obj', False),
]


def apply_mutation(tree, op, rel):
    if op == 'none':
        return
    p = os.path.join(tree, rel)
    if op == 'touch':
        os.utime(p, None)
    elif op == 'rm':
        os.remove(p)
    else:
        raise ValueError(op)


def dry_only(args):
    """The deterministic half alone (about a minute): a forced dry run of the
    pre-build closure, no builds. A tooth for the structural oracle."""
    work = args.work or tempfile.mkdtemp(prefix='prebuild-j-dry-')
    tree = os.path.join(work, 'dry')
    copy_tree(tree)
    dry, ntargets, drc = dry_plan(tree)
    print(f'[check-prebuild-j] dry run (make -n -B) over {ntargets} targets, '
          f'exit {drc}: {sum(dry.values())} producer lines', flush=True)
    problems = structural(dry, 'dry-run plan')
    if drc:
        problems.append(f'the dry run (make -n -B) exited {drc}: its plan is '
                        f'not evidence')
    shutil.rmtree(work, ignore_errors=True)
    return report(problems)


def real_closure(args):
    work = args.work or tempfile.mkdtemp(prefix='prebuild-j-')
    os.makedirs(work, exist_ok=True)
    problems = []
    ref = os.path.join(work, 'ref-j1')
    print(f'[check-prebuild-j] work dir {work}', flush=True)
    copy_tree(ref)
    rc, t_ref, ref_trace = run_prebuild(ref, 1, 'cold reference',
                                        os.path.join(work, 'ref-j1.log'))
    if rc:
        print('[check-prebuild-j] FAIL: the -j1 reference build failed')
        return 1
    problems += structural(ref_trace, 'cold -j1')
    ref_dig = digest_tree(ref)
    problems += survivors(ref)

    # the TWIN leg: a second cold -j1 build of the same tree. -j1 has no
    # races, so any file that differs between two of them is inherent
    # nondeterminism (wall-clock content), not a -jN finding. Every such file
    # must be declared in SOFT; an undeclared one fails here and not
    # confusingly three runs later.
    if args.twin:
        twin = os.path.join(work, 'ref-j1-twin')
        copy_tree(twin)
        rc, _dt, twin_trace = run_prebuild(twin, 1, 'cold -j1 twin',
                                           os.path.join(work, 'ref-j1-twin.log'))
        if rc:
            problems.append('the -j1 twin build FAILED')
        else:
            problems += compare_counts(ref_trace, twin_trace, 'cold -j1',
                                       'cold -j1 twin')
            problems += ['twin: undeclared nondeterminism between two -j1 '
                         'builds (declare it in SOFT with a reason, or fix '
                         'the builder): ' + m for m in
                         compare_trees(ref_dig, digest_tree(twin),
                                       'cold -j1', 'cold -j1 twin')]
            for rel, ents in sorted(SOFT.items()):
                a_ = open(os.path.join(ref, rel), 'rb').read()
                b_ = open(os.path.join(twin, rel), 'rb').read()
                for path, how, why in ents:
                    differs = mask_prodos(a_) != mask_prodos(b_)
                    state = ('still differs between two -j1 builds' if differs
                             else 'IDENTICAL in two -j1 builds')
                    print(f'[check-prebuild-j] declared wall-clock content '
                          f'{rel}:{path} ({how}): {why}; {state}', flush=True)
                    if not differs:
                        problems.append(
                            f'stale SOFT exemption {rel}:{path}: the file no '
                            f'longer differs between two -j1 builds, so the '
                            f'mask only hides corruption -- remove the entry')
        shutil.rmtree(twin, ignore_errors=True)

    # deterministic dry-run leg
    dry, ntargets, drc = dry_plan(ref)
    print(f'[check-prebuild-j] dry run (make -n -B) over {ntargets} targets, '
          f'exit {drc}: {sum(dry.values())} producer lines', flush=True)
    problems += structural(dry, 'dry-run plan')
    if drc:
        problems.append(f'the dry run (make -n -B) exited {drc}: its plan is '
                        f'not evidence')

    last = None
    times = []
    for i in range(args.cold_runs):
        t = os.path.join(work, f'cold-j{args.jobs}-{i + 1}')
        copy_tree(t)
        rc, dt, tr = run_prebuild(t, args.jobs, f'cold run {i + 1}',
                                  t + '.log')
        times.append(dt)
        if rc:
            problems.append(f'cold -j{args.jobs} run {i + 1}: pre-build FAILED')
            continue
        problems += structural(tr, f'cold -j{args.jobs} run {i + 1}')
        problems += compare_counts(ref_trace, tr, 'cold -j1',
                                   f'cold -j{args.jobs} run {i + 1}')
        problems += [f'run {i + 1}: ' + m for m in
                     compare_trees(ref_dig, digest_tree(t), 'cold -j1',
                                   f'cold -j{args.jobs}')]
        problems += [f'run {i + 1}: ' + m for m in survivors(t)]
        if last and not args.keep:
            shutil.rmtree(last, ignore_errors=True)
        last = t
    print(f'[check-prebuild-j] cold -j1 {t_ref:.0f}s; cold -j{args.jobs} '
          + ', '.join(f'{x:.0f}s' for x in times), flush=True)

    # rebuild matrix: warm -j1 (ref) against warm -jN (last)
    if last and not args.skip_matrix:
        for name, op, rel, settle in MATRIX:
            if rel and not all(os.path.exists(os.path.join(t, rel))
                               for t in (ref, last)):
                problems.append(f'matrix "{name}": {rel} missing in a tree')
                continue
            for t in (ref, last):
                apply_mutation(t, op, rel)
            rc1, d1, t1 = run_prebuild(ref, 1, f'matrix [{name}]',
                                       os.path.join(work, 'm-j1.log'))
            rcn, dn, tn = run_prebuild(last, args.jobs, f'matrix [{name}]',
                                       os.path.join(work, 'm-jn.log'))
            if rc1 or rcn:
                problems.append(f'matrix "{name}": build failed '
                                f'(-j1 {rc1}, -j{args.jobs} {rcn})')
                continue
            msgs = structural(tn, f'matrix "{name}" -j{args.jobs}')
            tot1, totn = collections.Counter(t1), collections.Counter(tn)
            if settle:
                # bytes are compared after the FIRST run too: a parallel
                # first run that wrote wrong bytes and healed on the second
                # must not pass on the strength of the second
                msgs += [f'matrix "{name}" after the first run: ' + m for m in
                         compare_trees(digest_tree(ref), digest_tree(last),
                                       '-j1', f'-j{args.jobs}')]
                # the second run: whatever the first left one run behind
                rc1b, _d, t1b = run_prebuild(ref, 1, f'matrix [{name}] settle',
                                             os.path.join(work, 'm-j1.log'))
                rcnb, _d, tnb = run_prebuild(last, args.jobs,
                                             f'matrix [{name}] settle',
                                             os.path.join(work, 'm-jn.log'))
                if rc1b or rcnb:
                    problems.append(f'matrix "{name}": settle run failed')
                    continue
                msgs += structural(tnb, f'matrix "{name}" settle -j{args.jobs}')
                tot1.update(t1b)
                totn.update(tnb)
                msgs += compare_counts(tot1, totn, '-j1 (two runs)',
                                       f'-j{args.jobs} (two runs)')
            else:
                msgs += compare_counts(t1, tn, '-j1', f'-j{args.jobs}')
            msgs += [f'matrix "{name}": ' + m for m in
                     compare_trees(digest_tree(ref), digest_tree(last),
                                   '-j1', f'-j{args.jobs}')]
            if op == 'rm' and not sum(tn.values()):
                msgs.append(f'matrix "{name}": nothing was rebuilt after '
                            f'removing {rel}')
            print(f'[check-prebuild-j] matrix [{name}]: -j1 reran '
                  f'{sum(tot1.values())} lines, -j{args.jobs} '
                  f'{sum(totn.values())}{" (two runs)" if settle else ""}; '
                  f'{"ok" if not msgs else str(len(msgs)) + " problem(s)"}',
                  flush=True)
            problems += msgs
    if not args.keep:
        shutil.rmtree(work, ignore_errors=True)
    return report(problems)


def report(problems):
    if problems:
        print('[check-prebuild-j] FAIL:')
        for p in problems:
            print('  - ' + p)
        return 1
    print('[check-prebuild-j] PASS')
    return 0


# --------------------------------------------------------------------------
# Self-test: the oracles must be able to go red
# --------------------------------------------------------------------------
def selftest():
    fails = []

    def row(name, ok):
        print(f'[check-prebuild-j selftest] {"ok  " if ok else "FAIL"} {name}',
              flush=True)
        if not ok:
            fails.append(name)

    # unit rows on the pure functions
    c = collections.Counter({'merlin32 -v1 a.s': 2, 'cc b.c': 1})
    row('structural: a producer line run twice is reported',
        len(structural(c, 'x', {})) == 1)
    row('structural: an allowed repeat is not reported',
        not structural(c, 'x', {'merlin32 -v1 a.s': (2, 'why')}))
    row('structural: mkdir/rm/test lines are not producers',
        all(IDEMPOTENT.match(s) for s in
            ('mkdir -p build/inc', 'rm -f src/bin/_FileInformation.txt',
             'test -f build/x || { echo gone; exit 1; }')))
    row('counts: a differing count is reported',
        len(compare_counts(collections.Counter(a=1), collections.Counter(a=2),
                           'j1', 'jN')) == 1)
    def nufx(stamp, crc, payload):
        # a real-shaped archive: master (48 B, one record), one record header
        # (attrib_count 60) with ONE thread whose compressed length is the
        # payload's, then the payload
        m = bytearray(NUFX_MASTER + crc[:2] + (1).to_bytes(4, 'little')
                      + stamp * 2)
        m = m.ljust(48, b'\0')
        r = bytearray(NUFX_RECORD + crc[2:4] + (60).to_bytes(2, 'little')
                      + bytes(2) + (1).to_bytes(4, 'little') + bytes(18)
                      + stamp * 3).ljust(60, b'\0')
        th = bytes(8) + len(payload).to_bytes(4, 'little') \
            + len(payload).to_bytes(4, 'little')
        return bytes(m + r + th + payload)
    a_ = nufx(b'\x21\x17\x09\x7e\x06\x0a\x00\x07', b'\x0d\x96\x2b\xc3', b'PAYLOAD')
    b_ = nufx(b'\x22\x17\x09\x7e\x06\x0a\x00\x07', b'\x09\x0e\x97\xae', b'PAYLOAD')
    c_ = nufx(b'\x22\x17\x09\x7e\x06\x0a\x00\x07', b'\x09\x0e\x97\xae', b'PAYLOAdD'[:7])
    row('nufx: stamps and the CRCs over them are masked',
        a_ != b_ and mask_nufx(a_) == mask_nufx(b_))
    row('nufx: a same-length PAYLOAD difference is still seen',
        mask_nufx(b_) != mask_nufx(c_))
    row('nufx: a non-NuFX blob is left alone', mask_nufx(b'abc') == b'abc')
    # a payload that CONTAINS the record magic: what follows it is not a
    # record header, so corruption in the +0x20..+0x37 range stays visible
    trap = NUFX_RECORD + bytes(0x20) + b'ABCDEFGH' + bytes(20)
    bad = bytearray(trap)
    bad[4 + 0x20 + 3] ^= 0xff
    t1 = nufx(b'\x21\x17\x09\x7e\x06\x0a\x00\x07', b'\x0d\x96\x2b\xc3', trap)
    t2 = nufx(b'\x21\x17\x09\x7e\x06\x0a\x00\x07', b'\x0d\x96\x2b\xc3', bytes(bad))
    row('nufx: corruption after a record magic INSIDE a payload stays visible',
        mask_nufx(t1) != mask_nufx(t2))
    blk = bytearray(512 * 16)
    blk[2 * 512 + 4] = 0xF5
    for i in range(0x18, 0x1C):
        blk[2 * 512 + 4 + i] = 0x77
    other = bytearray(blk)
    for i in range(0x18, 0x1C):
        other[2 * 512 + 4 + i] = 0x11
    row('byte: ProDOS catalog dates are masked (so a date alone is no diff)',
        mask_prodos(bytes(blk)) == mask_prodos(bytes(other)))
    other[5 * 512 + 3] = 0x42
    row('byte: a data-block difference is still a difference',
        mask_prodos(bytes(blk)) != mask_prodos(bytes(other)))

    # hermetic fixtures: real make, real -j, no emulator
    with tempfile.TemporaryDirectory(prefix='prebuild-j-selftest-') as d:
        def make(j, extra=()):
            return subprocess.run(['make', f'-j{j}', '-s'] + list(extra),
                                  cwd=d, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True)

        def fixture(text):
            with open(os.path.join(d, 'Makefile'), 'w') as f:
                f.write(text)
            for fn in os.listdir(d):
                if fn != 'Makefile':
                    q = os.path.join(d, fn)
                    shutil.rmtree(q) if os.path.isdir(q) else os.remove(q)

        shell = os.path.join(ROOT, 'scripts', 'prebuild_trace_sh.sh')

        def traced(j, goals):
            trace = os.path.join(d, 'trace.txt')
            if os.path.exists(trace):
                os.remove(trace)
            env = dict(os.environ, PREBUILD_TRACE=trace)
            subprocess.run(['make', f'-j{j}', '-s', f'SHELL={shell}'] + goals,
                           cwd=d, env=env, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
            return load_trace(trace, d)

        # T1b: a DIVERGENT race -- two producers writing different bytes to
        # one file. -j1 ends with b's bytes (b runs last); at -j2 a sleeps
        # longer, so a's bytes land last. The byte oracle's OWN comparison
        # (digest_tree + compare_trees, the functions the real run uses)
        # must see it; and must be quiet on two identical trees.
        divergent = (
            'all: a b\n'
            'a:\n\t@sleep 1; echo from-a > shared; echo a > a\n'
            'b:\n\t@echo from-b > shared; echo b > b\n')
        trees = []
        for jj in (1, 2, 1):
            t = tempfile.mkdtemp(prefix='fx-', dir=d)
            with open(os.path.join(t, 'Makefile'), 'w') as f:
                f.write(divergent)
            subprocess.run(['make', f'-j{jj}', '-s', 'all'], cwd=t,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            trees.append(digest_tree(t))
        diff12 = compare_trees(trees[0], trees[1], 'j1', 'j2')
        row('T1b: the byte oracle sees a divergent two-producer race '
            f'({diff12})', any('shared' in m for m in diff12))
        row('T1b: ...and is quiet on two -j1 trees of the same fixture',
            not compare_trees(trees[0], trees[2], 'j1', 'j1b'))
        # T1: an UNGROUPED two-output rule -- same recipe line twice at -j2,
        # once at -j1, identical bytes either way. Only the structural
        # oracle can see it.
        ungrouped = (
            'all: x y\n'
            'x y:\n\t@sleep 1; echo built-xy; echo out > x; echo out > y\n')
        fixture(ungrouped)
        t1 = traced(1, ['all'])
        fixture(ungrouped)
        t2 = traced(2, ['all'])
        row('T1: structural oracle: ungrouped two-output rule runs once at '
            '-j1', not structural(t1, 'j1', {}))
        row('T1: structural oracle: ...and TWICE at -j2 (reported, bytes '
            'identical)', bool(structural(t2, 'j2', {})))
        row('T1: counts differ between -j1 and -j2',
            bool(compare_counts(t1, t2, 'j1', 'j2')))

        # the cure, in the spelling the real Makefile uses (multi-target
        # pattern rule, stem b): once at -j2, and a missing second output
        # reruns it once.
        grouped = (
            'all: x.bin x.bin_lst\n'
            'x.%in x.%in_lst:\n'
            '\t@test "$*" = b\n'
            '\t@sleep 1; echo built-xy; echo out > x.bin; echo out > x.bin_lst\n')
        fixture(grouped)
        t3 = traced(2, ['all'])
        built = lambda t: sum(n for k, n in t.items() if 'built-xy' in k)
        row('cure: the grouped pattern rule runs once at -j2',
            built(t3) == 1)
        os.remove(os.path.join(d, 'x.bin_lst'))
        t4 = traced(2, ['all'])
        row('cure: a missing second output reruns it once',
            built(t4) == 1)

        # sidecar and PID-temp survivors
        os.makedirs(os.path.join(d, 'src'), exist_ok=True)
        open(os.path.join(d, 'src', '_FileInformation.txt'), 'w').close()
        open(os.path.join(d, 'x.bin.tmp.4242'), 'w').close()
        sv = survivors(d)
        row('survivors: a stray sidecar and a PID temp are both reported',
            len(sv) == 2)

    return report([f'selftest row failed: {n}' for n in fails])


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--selftest', action='store_true')
    ap.add_argument('--jobs', type=int, default=8)
    ap.add_argument('--cold-runs', type=int, default=3)
    ap.add_argument('--skip-matrix', action='store_true')
    ap.add_argument('--no-twin', dest='twin', action='store_false',
                    help='skip the second cold -j1 build that finds inherent '
                         'nondeterminism (saves ~5 minutes)')
    ap.add_argument('--dry-only', action='store_true',
                    help='only the forced dry-run structural check (fast)')
    ap.add_argument('--keep', action='store_true',
                    help='keep the work trees (they are 600 MB each)')
    ap.add_argument('--work', help='work directory (default: a fresh tmp dir)')
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    if args.dry_only:
        return dry_only(args)
    return real_closure(args)


if __name__ == '__main__':
    sys.exit(main())
