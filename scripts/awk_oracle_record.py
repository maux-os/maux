#!/usr/bin/env python3
r"""awk_oracle_record.py -- record Kernighan's awk's answers, on the Mac, so
the box can run the awk gates without having that awk.

`make check-awk`, `check-posixawk` and `check-awk-fowler` byte-compare maux's
awk with Kernighan's awk 20200816 (macOS /usr/bin/awk).  The Linux box has
mawk only.  Rather than compare against mawk (wrong) or fail (useless), the
gates fall back to the bytes THIS script recorded from the real thing into
scripts/awk_oracle_cache.json (awk_oracle.py explains the keying).  Host
only; no emulator; seconds.

    awk_oracle_record.py             run every corpus case through the live
                                     oracle (twice each, as the gates do) and
                                     write the cache.  Needs the real awk.
    awk_oracle_record.py --verify    recompute and require the committed
                                     cache to be exactly that: nothing stale,
                                     nothing missing, nothing extra.  Skips
                                     (says so) where the live awk is wrong.
    awk_oracle_record.py --selftest  offline: the key, the round trip, a
                                     miss, a stale entry -- each made to fail.

The corpus: awk_cases.CASES (the 703 rows of check-awk, minus refusal rows,
whose answer is the maux refusal and have no oracle), posixawk_cases (the
controls and the gaps), and the Fowler ERE rows of check_awk_fowler (needs
vendor/fowler; `make vendor-fowler`).  Re-record after ANY edit to a case, to
a vendor refresh, or to the host awk.
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import awk_oracle  # noqa: E402


def corpus():
    """Every case a gate asks the oracle about."""
    import awk_cases
    import posixawk_cases as PC
    import check_awk_fowler as W
    cases = [c for c in awk_cases.CASES
             if not c['refuse'] and c.get('hand') is None]
    cases += PC.CONTROLS + PC.GAPS
    fowler, _ = W.load_rows()
    return cases + fowler


def compute(cases, A):
    entries = {}
    for c in cases:
        entries[awk_oracle.case_key(c)] = awk_oracle.pack(A.oracle(c))
    return entries


def selftest():
    bad = []
    base = dict(group='g', name='n', prog='BEGIN{print 1}', inp='',
                args=[], files={'A': 'x'}, results=[], argv=[],
                noinput=True)
    k = awk_oracle.case_key(base)
    for field, val in (('prog', 'BEGIN{print 2}'), ('inp', 'x\n'),
                       ('args', ['-F:']), ('files', {'A': 'y'}),
                       ('results', ['W']), ('argv', ['v=1']),
                       ('noinput', False)):
        if awk_oracle.case_key(dict(base, **{field: val})) == k:
            bad.append('the key ignores %s' % field)
    if awk_oracle.case_key(dict(base, group='h', name='m')) != k:
        bad.append('the key depends on the row name')
    res = {'stdout': b'\x00\xff\n', 'rc': 2, 'files': {'W': b'a\r\n',
                                                        'X': None}}
    if awk_oracle.unpack(awk_oracle.pack(res)) != res:
        bad.append('pack/unpack does not round-trip')
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, 'c.json')
        awk_oracle.save_cache({k: awk_oracle.pack(res)}, path)
        ent = awk_oracle.load_cache(path)
        if awk_oracle.recorded(ent, base) != res:
            bad.append('a saved result is not read back')
        try:
            awk_oracle.recorded(ent, dict(base, prog='BEGIN{print 3}'))
            bad.append('an edited case did not miss')
        except RuntimeError:
            pass
        if awk_oracle.load_cache(os.path.join(d, 'none')) is not None:
            bad.append('a missing cache must read as None')
        with open(path, 'w') as fh:
            fh.write('{"oracle": "mawk", "entries": {}}')
        try:
            awk_oracle.load_cache(path)
            bad.append('a cache recorded from another awk was accepted')
        except ValueError:
            pass
    bad += awk_oracle.scratch_selftest_ok('awkoracle')
    for b in bad:
        print('[awk-oracle] SELFTEST FAIL: %s' % b, file=sys.stderr)
    if not bad:
        print('[awk-oracle] selftest ok: the key covers 7 inputs and no '
              'name, the round trip, a miss, a foreign cache')
    return not bad


def main(argv):
    if '--selftest' in argv:
        return 0 if selftest() else 1
    if not selftest():
        return 1
    prob = awk_oracle.oracle_problem()
    if prob:
        if '--verify' in argv:
            print('[awk-oracle] verify skipped: %s' % prob)
            return 0
        print('[awk-oracle] ERROR: %s' % prob, file=sys.stderr)
        return 2
    os.environ.setdefault('AWK_SCRATCH',
                          awk_oracle.scratch_root('awkoracle', environ={}))
    try:
        import check_awk as A
        cases = corpus()
    except FileNotFoundError as e:
        print('[awk-oracle] ERROR: %s missing -- make vendor-fowler' % e,
              file=sys.stderr)
        return 2
    os.makedirs(A.SCRATCH, exist_ok=True)
    entries = compute(cases, A)
    if '--verify' in argv:
        have = awk_oracle.load_cache()
        if have is None:
            print('[awk-oracle] FAIL: scripts/awk_oracle_cache.json does '
                  'not exist -- record it', file=sys.stderr)
            return 1
        miss = sorted(set(entries) - set(have))
        extra = sorted(set(have) - set(entries))
        diff = sorted(k for k in set(entries) & set(have)
                      if entries[k] != have[k])
        if miss or extra or diff:
            print('[awk-oracle] FAIL: the recorded oracle is stale: %d '
                  'case(s) missing, %d no longer in the corpus, %d differ '
                  '-- re-record' % (len(miss), len(extra), len(diff)),
                  file=sys.stderr)
            return 1
        print('[awk-oracle] PASS: scripts/awk_oracle_cache.json is exactly '
              'the live oracle\'s answers for %d cases' % len(entries))
        return 0
    awk_oracle.save_cache(entries)
    print('[awk-oracle] recorded %d case(s) from %s into %s'
          % (len(entries), awk_oracle.ORACLE_BANNER, awk_oracle.CACHE))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
