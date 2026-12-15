#!/usr/bin/env python3
"""check_awknum.py -- the AWKNUM number layer gate (`make check-awknum`,
docs/AWK-NOTES.md sec 11, 11.10 for the gate as it stands).  Boots
build/awknum.po (play.po plus the cooked AWKNUMT driver) in verilogapple and
drives Apple's SANE, ON THE MACHINE, through the AWKNUM interface,
byte-comparing every formatted result against the host's IEEE binary64
(Python floats; C printf semantics, with /usr/bin/awk 20200816's rules for
%o %u %x %X, inf and NaN).  Parts:

  P0  /usr/lib/SANE on play.po (and full.po if built) is the 6,144-byte
      image scripts/sane_stage.py derives from PLASMA's pinned FP6502.CODE
  P1  fuzz, 22 classes: parse (plain, exponents past 16 bits, sticky digits
      above AND below a double midpoint), the int32 fast path (INT_MIN
      cells too), decimal and full-mantissa + - * /, double-rounding pairs,
      fmod, printf d i o u x X e E f F g G with flags/width/precision, the
      capacity boundary through every emitter, inf/NaN under every flag,
      exact digits past SANE's 28, refused conversions, number->string.
      ZERO divergences allowed.
  P2  the named expected-different rows, pinned to the machine's bytes
  P3  loader: /usr/lib/SANE missing is a clean diagnostic and status 3;
      a short, wrong or over-long file is status 4
  P4  warm respawn: the second run finds the card intact and does NOT
      re-read the file (the file is deleted between runs)
  P5  teeth: 28 deliberately broken builds (the low image and the language
      card glue), each run on the case sets that can see it, must turn red
  P6  a silent emulator and a driver that never finishes are bounded reds
  P7  the glue is a tail blob the heap grows over: structure, poisoning the
      dead copy (after: green, before: red), a stamp set in the file, a stamp
      inside the reclaimed copy, an allocation before numinit
  P8  the oracle replayed through /usr/bin/awk 20200816 (skipped elsewhere)

Per-class counts and divergence rates are printed.  Options:
  --scale N     N times the case counts (default 1)
  --seed S      random seed (default 20261021)
  --jobs N      teeth run N at a time, one process each (default 3,
                env AWKNUM_JOBS)
  --only p1,p5  just those parts
  --no-teeth    skip P5 and P7
  --teeth-only  only P5 and P7
"""
import argparse
import ast
import hashlib
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.expanduser(os.environ.get('A2TIL', '~/src/a2til')))
import awknum_cases as C  # noqa: E402
import awknum_session as S  # noqa: E402
from a2til import prodos  # noqa: E402
import vpath  # noqa: E402,F401
import sane_stage  # noqa: E402
from plascut import tail_sum  # noqa: E402


class HarnessError(Exception):
    """The harness failed (supervisor abort, MCP timeout, failed mount):
    NOT evidence about the build under test.  Never scored as red."""


def harness_retry(fn):
    """fn() with one retry.  A DriverHang (the emulator alive, the driver
    silent past the bound) is a verdict and propagates; anything else is
    the harness failing: retried once, then a HarnessError."""
    last = None
    for attempt in (1, 2):
        try:
            return fn()
        except S.DriverHang:
            raise
        except Exception as e:  # MCPError, MCPTimeout, OSError, ...
            last = e
            print('[check-awknum] harness error (attempt %d): %s' % (attempt, str(e)[:160]),
                  file=sys.stderr, flush=True)
    raise HarnessError('%s: %s' % (type(last).__name__, str(last)[:200]))

ROOT = os.path.dirname(HERE)
BUILD = os.path.join(ROOT, 'build')
PLASMA = os.path.expanduser(os.environ.get('PLASMA', '~/src/PLASMA'))
SANE_SHA = sane_stage.OUT_SHA256
FAILS = []


def fail(msg):
    FAILS.append(msg)
    print('  FAIL: ' + msg)


# ---------------------------------------------------------------------------
# cases
# ---------------------------------------------------------------------------

def pick_fmt(rnd, r, fmts):
    """A format for result r.  (It used to steer away from the 28-digit
    ceiling -- no %f past 1e26, no %d past int64; the exact-digits path and
    the oracle's int64 saturation made that steering unnecessary.)"""
    return rnd.choice(fmts)


def gen_dec(rnd, n):
    out = []
    ops = {'add': lambda a, b: a + b, 'sub': lambda a, b: a - b,
           'mul': lambda a, b: a * b, 'div': lambda a, b: a / b if b else 0.0}
    for _ in range(n):
        a = C.rand_double(rnd, rnd.choice(['int', 'money', 'dec']))
        b = C.rand_double(rnd, rnd.choice(['int', 'money', 'dec']))
        op = rnd.choice(list(ops))
        f = pick_fmt(rnd, ops[op](a, b), ('%d', '%.2f', '%.6g', '%.17g', '%.3f', '%10.4f'))
        out.append('%s %s %s %s' % (op, C.lit(a), C.lit(b), f))
    return out


def gen_full(rnd, n):
    out = []
    ops = {'add': lambda a, b: a + b, 'sub': lambda a, b: a - b,
           'mul': lambda a, b: a * b, 'div': lambda a, b: a / b if b else 0.0}
    for _ in range(n):
        a = C.rand_double(rnd, rnd.choice(['scaled', 'bits']))
        b = C.rand_double(rnd, rnd.choice(['scaled', 'bits', 'dec']))
        op = rnd.choice(list(ops))
        f = pick_fmt(rnd, ops[op](a, b), ('%.17g', '%.17g', '%.6g', '%e', '%.15e'))
        out.append('%s %s %s %s' % (op, C.lit(a), C.lit(b), f))
    return out


def gen_mod(rnd, n):
    out = []
    for _ in range(n):
        ka = rnd.choice(['int', 'money', 'dec', 'scaled'])
        kb = rnd.choice(['int', 'money', 'dec'])
        a, b = C.rand_double(rnd, ka), C.rand_double(rnd, kb)
        out.append('mod %s %s %s' % (C.lit(a), C.lit(b), rnd.choice(('%.17g', '%.6g', '%d'))))
    for a, b in ((5, 3), (-5, 3), (5, -3), (-5, -3), (7, 7), (-7, 7), (0, 5), (1.5, 1), (-1.5, 1),
                 (5.5, 2.5), (1e15, 7), (-1e15, 7), (0.3, 0.1), (100, 0.1), (2147483647, 2),
                 (-2147483648, 2), (-2147483648, -1), (3, 10), (-3, 10), (1e300, 3)):
        out.append('mod %s %s %%.17g' % (C.lit(a), C.lit(b)))
    return out


def gen_str(rnd, n):
    out = []
    for k in ('int', 'money', 'dec', 'scaled', 'bits'):
        for _ in range(n // 5):
            out.append('str ' + C.lit(C.rand_double(rnd, k)))
    out += ['str 0', 'str -0', 'str 1e6', 'str 1e15', 'str 1e16', 'str 1e17', 'str 123456789',
            'str 1234567.5', 'str 0.000001', 'str 0.0000001', 'str 100000', 'str 1e5', 'str 3.0',
            'str 2147483648', 'str -2147483648', 'str 4294967296', 'str 0.1', 'str 1e22',
            'str 12345678901234567', 'str 0.30000000000000004']
    return out


def gen_misc(rnd, n):
    out = []
    vals = [0, -0.0, 1, -1, 0.5, -0.5, 2.5, -2.5, 1e10, -1e10, 3.999999, -3.999999,
            2147483647, -2147483648, 2147483648, 4e9, 1e-10, 123456789.987654321]
    for v in vals:
        for w in vals[:9]:
            out.append('cmp %s %s' % (C.lit(v), C.lit(w)))
    for v in vals:
        out.append('trunc %s %%.17g' % C.lit(v))
        out.append('neg %s %%.17g' % C.lit(v))
        out.append('toi %s' % C.lit(v))
        if v >= 0:
            out.append('sqrt %s %%.17g' % C.lit(v))
    # equal values in different representations, and int32-boundary truncations
    for a, b in (('1', '1.0'), ('3', '3.00'), ('-0', '0'), ('0', '-0.0'), ('2147483648', '2147483648.0'),
                 ('-2147483648', '-2147483648.0'), ('1e3', '1000'), ('0.1', '0.1000000000000000055511151231'),
                 ('2147483647', '2147483647.5'), ('4294967296', '4294967296.0'), ('9', '9.0000000000000001')):
        out.append('cmp %s %s' % (a, b))
        out.append('cmp %s %s' % (b, a))
    for v in ('2147483647.9', '-2147483648.9', '2147483648.1', '-2147483649.1', '4294967296.5',
              '0.9999999999999999', '-0.9999999999999999', '1000000000000000.5', '3.0', '-3.0', '65535.5',
              '-65536.5', '1e-300', '-1e-300', '123456789012345678'):
        out.append('trunc %s %%.17g' % v)
        out.append('toi %s' % v)
        out.append('rtrip %s' % v)
        out.append('str %s' % v)
    for _ in range(n):
        k = rnd.choice(['int', 'money', 'dec', 'scaled', 'bits'])
        v = C.rand_double(rnd, k)
        out.append('trunc %s %%.17g' % C.lit(v))
        out.append('neg %s %%.17g' % C.lit(v))
        out.append('toi %s' % C.lit(v))
        out.append('sqrt %s %%.17g' % C.lit(abs(v)))
        w = C.rand_double(rnd, k)
        out.append('cmp %s %s' % (C.lit(v), C.lit(w)))
    return out


def gen_parse_hard(rnd, n):
    """Decimal literals of 15-22 significant digits (the correct-rounding
    stress for FOD2B) with random decimal exponents, plus fractions k/2^j
    written exactly (decimal expansions that end on a rounding tie)."""
    out = []
    for _ in range(n):
        nd = rnd.randint(15, 22)
        digs = str(rnd.randint(1, 9)) + ''.join(rnd.choice('0123456789') for _ in range(nd - 1))
        if rnd.random() < 0.5:
            pt = rnd.randint(1, nd)
            digs = digs[:pt] + '.' + digs[pt:]
        e = rnd.randint(-40, 40)
        sign = rnd.choice(['', '-', '+'])
        out.append('parse %s%se%d' % (sign, digs, e) if rnd.random() < 0.6 else 'parse %s%s' % (sign, digs))
    from fractions import Fraction
    for _ in range(n // 4):
        j = rnd.randint(1, 60)
        k = rnd.randint(1, 2**rnd.randint(1, 40) | 1)
        fr = Fraction(k, 2**j)
        s_ = ('%.*f' % (j, float(fr))) if j < 40 else repr(float(fr))
        if '.' in s_ and len(s_.replace('.', '').lstrip('0')) <= 24:
            out.append('parse ' + s_)
    return out


def gen_ties(rnd, n):
    """printf rounding ties and near-ties: x.5, k/8, k/16, decimals that
    are just below/above a tie in binary."""
    out = []
    for _ in range(n):
        j = rnd.choice([1, 2, 3, 4, 5, 6, 7, 8, 10])
        k = rnd.randint(1, 2000)
        v = k / 2.0**j
        if rnd.random() < 0.3:
            v = round(rnd.uniform(0, 100), rnd.randint(1, 4)) + rnd.choice([0, 5e-3, 5e-2, 5e-1, 5e-4])
        sgn = rnd.choice(['', '-'])
        conv = rnd.choice(['f', 'f', 'e', 'g', 'g'])
        prec = rnd.randint(0, 5)
        out.append('fmt %s%s %%.%d%s' % (sgn, C.lit(v), prec, conv))
    return out


RANGE_OPERANDS = ['0', '-0', '1', '-1', '3', '0.5', '1e10', '-1e10', '1e-10', '1e300', '-1e300',
                  '1e308', '-1e308', '1.7976931348623157e308', '-1.7976931348623157e308',
                  '1e5000', '-1e5000', '5e-324', '-5e-324', '2.2250738585072014e-308',
                  '1e-300', '1e-320', '2147483647', '-2147483648', '4294967296']


def gen_range():
    """The edges of the double range: overflow to +-inf, +-inf as an
    operand, underflow to 0 and to denormals, signed zeros."""
    out = []
    for a in RANGE_OPERANDS:
        for b in RANGE_OPERANDS:
            for op in ('add', 'sub', 'mul', 'div', 'mod'):
                out.append('%s %s %s %%g' % (op, a, b))
            out.append('cmp %s %s' % (a, b))
        for f in ('%g', '%.17g', '%e', '%+g', '%12.4g'):
            out.append('neg %s %s' % (a, f))
            out.append('trunc %s %s' % (a, f))
            out.append('fmt %s %s' % (a, f))
        if not ('e30' in a or 'e308' in a):    # 301 digits: past the 255-digit array (P2's)
            out.append('str %s' % a)
        out.append('toi %s' % a)
        out.append('parse %s' % a)
    return out


def gen_iface(rnd, n):
    """Interface members the arithmetic classes do not reach: numset via the
    numtoi round trip, and numparse over HIGH-bit text (maux's polarity)."""
    out = []
    for v in ('0', '1', '-1', '65535', '65536', '-65536', '32767', '32768', '-32768', '-32769',
              '2147483647', '-2147483648', '2147483648', '-2147483649', '1e10', '-1e10', '3.99', '-3.99',
              '0.5', '-0.5', '1e5000', '-1e5000'):
        out.append('rtrip ' + v)
    for _ in range(n):
        out.append('rtrip ' + C.lit(C.rand_double(rnd, rnd.choice(['int', 'dec', 'scaled']))))
        out.append('rtrip %d' % rnd.randint(-2**31, 2**31 - 1))
    for sx in C.PARSE_STRINGS:
        if sx != '' and sx.strip() == sx and ' ' not in sx:
            out.append('hparse ' + C.enc(sx))
    for _ in range(n):
        out.append('hparse ' + C.lit(C.rand_double(rnd, rnd.choice(['int', 'money', 'dec', 'scaled', 'bits']))))
    return out


def gen_qint(rnd, n):
    """Operands that are int32 CELLS (numtoi -> numset), INT_MIN included:
    the cross product of the int32 edges under every binary operator, and
    the unary ones under several formats."""
    edges = [-2**31, -2**31 + 1, -2**31 + 2, -65537, -65536, -46341, -1, 0, 1, 2, 3, 10, 46340,
             46341, 65535, 65536, 2**31 - 2, 2**31 - 1]
    out = []
    for a in edges:
        for b in edges:
            for op in ('qadd', 'qsub', 'qmul', 'qdiv', 'qmod'):
                out.append('%s %d %d %s' % (op, a, b, rnd.choice(('%d', '%.17g', '%.6g'))))
            out.append('qcmp %d %d' % (a, b))
        for f in ('%d', '%.17g', '%e', '%+d', '%012d', '%.3d', '%g', '%x_d'.replace('_', '')):
            if f == '%xd':
                continue
            out.append('qneg %d %s' % (a, f))
            out.append('qtrunc %d %s' % (a, f))
            out.append('qfmt %d %s' % (a, f))
    for _ in range(n):
        a, b = rnd.randint(-2**31, 2**31 - 1), rnd.choice(edges)
        out.append('%s %d %d %%d' % (rnd.choice(('qadd', 'qsub', 'qmul', 'qdiv', 'qmod')), a, b))
    return out


EXP_BASES = ['1', '1.5', '123.456', '0', '0.5', '9', '12345678901234567890']
EXP_TAILS = ['5', '05', '00000000005', '32', '308', '309', '400', '1000', '999', '1001', '4932', '4933',
             '32767', '32768', '32769', '65535', '65536', '65537', '50000', '99999', '100000', '123456',
             '1000000', '9999999999', '00000099999', '324', '325', '330']


def gen_parse_exp():
    """Exponents past 16 bits, both signs, leading zeros, e/E, + sign."""
    out = []
    for b in EXP_BASES:
        for t in EXP_TAILS:
            for pre in ('e', 'E', 'e+', 'e-'):
                out.append('parse %s%s%s' % (b, pre, t))
    out += ['parse 1e', 'parse 1e+', 'parse 1e-', 'parse 1ex', 'parse 1e+x', 'parse 1e5x', 'parse 1e00000000000000000000',
            'parse 1e-00000000000000000000', 'parse 0e99999', 'parse 0.0e-99999']
    return out


def midpoints():
    """Exact midpoints between adjacent doubles that have at most 28
    significant decimal digits: (digits, j) with value digits/10^j."""
    from fractions import Fraction
    out = []
    for e in range(-17, 41):
        for m in (2**52, 2**52 + 1, 2**52 + 2, 2**53 - 1, 2**53 - 2, 0x1A2B3C4D5E6F7, 0x10000000000003, 0x1FFFFFFFFFFFFD):
            num = Fraction(2 * m + 1) * Fraction(2) ** (e - 1)
            for j in range(0, 30):
                x = num * 10 ** j
                if x.denominator == 1:
                    N = x.numerator
                    break
            else:
                continue
            ds = str(N)
            if len(ds.lstrip('0')) - (0 if j == 0 else 0) > 28:
                continue
            out.append((ds, j))
    return out


MID_MANTS = (2**52, 2**52 + 1, 2**52 + 2, 2**53 - 1, 2**53 - 2, 0x1A2B3C4D5E6F7, 0x10000000000003,
             0x1FFFFFFFFFFFFD, 0x1000000000000D, 0x18F5C28F5C28F5)


def big_midpoints(rnd, n, maxdig=250):
    """Exact midpoints between adjacent doubles of ANY digit count the exact
    engine can hold: (digit string, k) with value int(ds) * 10^k, ds without
    trailing zeros, at most `maxdig` digits (a midpoint (2m+1)*2^(e-1) has
    about 17 + 0.7*|e| digits, so |e| up to about 330: the range is the
    exponent of the double, about 1e-92 .. 1e250, BOTH signs of the binary
    exponent).  The 28-digit ones are `midpoints()`; these are the longer
    ones the parser has to compare digit by digit."""
    out = []
    seen = set()
    while len(out) < n:
        e = rnd.randint(-330, 800)
        m = rnd.choice(MID_MANTS) if rnd.random() < 0.5 else rnd.randrange(2**52, 2**53)
        odd = 2 * m + 1
        if e - 1 >= 0:
            N, k = odd << (e - 1), 0
        else:
            N, k = odd * 5 ** (1 - e), -(1 - e)
        ds = str(N)
        if len(ds) > maxdig or (e, m) in seen:   # the engine's array counts the trailing zeros too
            continue
        stripped = ds.rstrip('0')
        k += len(ds) - len(stripped)
        ds = stripped
        seen.add((e, m))
        out.append((ds, k))
    return out


def lit_of(ds, k, rnd):
    """The decimal literal int(ds) * 10^k, in one of several spellings."""
    form = rnd.randrange(3)
    if form == 0:
        return '%s.%se%+d' % (ds[0], ds[1:] or '0', k + len(ds) - 1)
    if form == 1:
        return '%se%d' % (ds, k)
    # plain: point inside or after the digits (the driver's line holds 290
    # characters: a long plain spelling becomes the exponent form)
    if len(ds) + abs(k) > 260:
        return '%s.%se%+d' % (ds[0], ds[1:] or '0', k + len(ds) - 1)
    if k >= 0:
        return ds + '0' * k
    if -k >= len(ds):
        return '0.' + '0' * (-k - len(ds)) + ds
    return ds[:k] + '.' + ds[k:]


def gen_parse_big(rnd, n):
    """Literals longer than 28 digits around the double midpoints that have
    MORE than 28 digits: the exact midpoint (ties to even), the midpoint plus
    a tail (above), the midpoint minus one unit in its last place (below),
    its truncations to 29-60 digits (below) and the same rounded UP (above)."""
    out = []
    for ds, k in big_midpoints(rnd, n):
        out.append(lit_of(ds, k, rnd))                              # exactly M
        z = rnd.randint(0, min(40, 268 - len(ds)))
        out.append(lit_of(ds + '0' * z + '1', k - z - 1, rnd))      # above
        z = rnd.randint(1, min(40, 268 - len(ds)))
        out.append(lit_of(ds[:-1] + str(int(ds[-1]) - 1) + '9' * z, k - z, rnd))   # below
        for cut in rnd.sample((29, 30, 31, 33, 36, 40, 45, 50, 55, 60), 3):
            if cut < len(ds):
                out.append(lit_of(ds[:cut], k + len(ds) - cut, rnd))                   # below
                up = str(int(ds[:cut]) + 1)
                out.append(lit_of(up, k + len(ds) - cut, rnd))                           # above
    # SHORT literals next to a midpoint (20-28 digits): FOD2B's extended result is
    # inexact past 10^27, so these misround without the window compare
    for ds, k in big_midpoints(rnd, 80):
        for cut in rnd.sample((20, 22, 24, 26, 27, 28), 3):
            if cut < len(ds):
                out.append(lit_of(ds[:cut], k + len(ds) - cut, rnd))
                out.append(lit_of(str(int(ds[:cut]) + 1), k + len(ds) - cut, rnd))
    out = ['parse ' + ('-' if rnd.random() < 0.15 else '') + l for l in out]
    rnd.shuffle(out)
    fixed = REVIEW_PROBES + SHORT_PROBES + long_probes() + hand_rows()
    return fixed + out[:max(0, n - len(fixed))]


def hand_rows():
    """The N0d review's hand-picked hard parse cases (scripts/awknum_hand_cases.txt): the overflow
    edge, the smallest subnormal, the DBL_MIN edge, classic strtod hard cases, and truncations and
    bumps of the three boundary midpoints (1.797693134862315807937289714e308 -> DBL_MAX,
    2.4703282292062327208828439644e-324 -> 4.94e-324, 2.2250738585072011360574097968e-308 ->
    DBL_MIN)."""
    out = []
    for name in ('awknum_hand_cases.txt', 'awknum_hand2_cases.txt'):    # round 1, round 2
        with open(os.path.join(HERE, name)) as f:
            out += [l.strip() for l in f if l.strip()]
    return out


def long_probes():
    """Midpoints of 200-250 digits with the literal's 250 stored digits equal to
    M's and something nonzero after them (the PST2 flag: above), and with only
    zeros after (a tie).  Fixed, so the tooth that forgets the flag always sees them."""
    rnd = random.Random(0xBEEF)
    out = []
    for ds, k in [(ds, k) for ds, k in big_midpoints(rnd, 500) if len(ds) >= 200][:8]:
        pad = 250 - len(ds)
        out.append(lit_of(ds + '0' * pad + '1', k - pad - 1, rnd))        # above, by the 251st digit
        out.append(lit_of(ds + '0' * (pad + 5) + '1', k - pad - 6, rnd))  # above, by the 256th
        out.append(lit_of(ds + '0' * (pad + 6), k - pad - 6, rnd))        # equal: ties to even
    return ['parse ' + l for l in out]


# literals of 24-28 digits next to a midpoint that FOD2B misrounds by itself (its extended
# result is inexact past 10^27): found by fuzzing the short truncations of big midpoints
SHORT_PROBES = ['parse ' + x for x in (
    '78535562705326649222740765540e57', '-3.1555677859469598681497714470e+136',
    '8057951753249655276636918089e167', '4010163045820466264395859044e221',
    '8026330416180996086407140003e178', '2503937415800790748787086645e31',
    '8607389194859685578259548574e193', '117990932003668401597177606e223',
    '1179909320036684015971776060e222', '956577079599334241592977293e209',
    '655529251365264802835544e36', '65552925136526480283554313e34',
    '655529251365264802835543125e33', '238525643191202985624095355e138',
    '4168946681311322694022757018e221')]


# the N0c review's probes (an exact midpoint with no tail, just below one,
# just above one with a tail, in three spellings each), as fixed rows
REVIEW_PROBES = ['fmt ' + x + ' %.17g' for x in (
    # 1e23 is itself an exact midpoint (5^23 has 54 bits): neighbours whose leading
    # digit sits one decimal place away from M's
    '1e23', '99999999999999999999999.99999', '99999999999999999999999.9999999999999999999999',
    '9.99999999999999999999999999999e22', '100000000000000000000000.00000001',
    '1.0000000000000000000000000001e23', '0.99999999999999999999999999999e23',
    '1.00000000000000011102230246251565404236316680908203125',
    '1.0000000000000001110223024625156540423631668090820312499',
    '1.00000000000000033306690738754696212708950042724609375',
    '1.0000000000000003330669073875469621270895004272460937499',
    '1.0000000000000003330669073875469621270895004272460937501',
    '0.500000000000000055511151231257827021181583404541015625',
    '0.5000000000000000555111512312578270211815834045410156251',
    '0.50000000000000016653345369377348106354475021362304687499',
    '9007199254740993.000000000000000000000001',
    '9007199254740992.999999999999999999999999',
    '633825300114114771117095780352', '6338253001141147711170957803520000e-4',
    '633825300114114771117095780351.9999', '633825300114114771117095780351.99999999999999999999',
    '633825300114114771117095780352.0000001', '633825300114114771117095780352.00000000000000000001',
    '6338253001141147711170957803519e-1', '6338253001141147711170957803521e-1',
    '633825300114114911854584135680', '6338253001141149118545841356800000e-4',
    '633825300114114911854584135679.9999', '633825300114114911854584135679.99999999999999999999',
    '633825300114114911854584135680.0000001', '633825300114114911854584135680.00000000000000000001',
    '6338253001141149118545841356799e-1', '6338253001141149118545841356801e-1',
    '5192296858534831663755762453184512', '51922968585348316637557624531845120000e-4',
    '5192296858534831663755762453184511.9999', '5192296858534831663755762453184511.99999999999999999999',
    '5192296858534831663755762453184512.0000001', '5192296858534831663755762453184512.00000000000000000001',
    '51922968585348316637557624531845119e-1', '51922968585348316637557624531845121e-1')]


def below_literal(ds, j):
    """The literal just BELOW the midpoint ds/10^j: its 28-digit window is the
    midpoint minus one unit in the 28th place, and '999' follows.  The value
    rounds down; a parser that bumps the window (an 'always add the sticky
    digit' policy) lands exactly on the midpoint and rounds half-even."""
    sig = len(ds.lstrip('0'))
    pad = 28 - sig
    k = j + pad
    w = str(int(ds) * 10 ** pad - 1).rjust(k + 1, '0')
    lit = (w[:-k] + '.' + w[-k:]) if k else w + '.'
    return lit + '999'


def gen_parse_sticky(rnd):
    """Literals longer than 28 digits near an exact double midpoint of at
    most 28 digits: the 28-digit prefix IS the midpoint and a tail follows
    (the value is just ABOVE it and must round up), and the mirror family
    just BELOW it (must round down)."""
    out = []
    for ds, j in midpoints():
        sig = len(ds.lstrip('0'))
        pad = 28 - sig
        body = ds if j == 0 else ds.rjust(j + 1, '0')
        lit = body[:-j] + '.' + body[-j:] if j else body + '.'
        for tail in ('1', '000000001', '9', '5', '00000000000000000000001'):
            out.append('parse %s%s%s' % (lit, '0' * pad, tail))
        out.append('parse ' + below_literal(ds, j))
        out.append('parse -' + below_literal(ds, j))
    rnd.shuffle(out)
    return out[:1400]


def gen_capacity():
    return ['fmt 1.5 %.330f', 'fmt 12345 %500d', 'fmt 12345 %2000d', 'fmt 1.5 %2000.3f', 'fmt 1.5 %-1100d',
            'fmt 1.5 %1100d', 'fmt 1.5 %1101d', 'fmt 1.5 %1100.3f', 'fmt 0.5 %.1097f', 'fmt 0.5 %.1098f',
            'fmt 12345.5 %+.600e', 'fmt 3 %.1200g', 'fmt -7 %-1099d', 'fmt -7 %1100d', 'fmt -7 %1101d',
            # the 16-bit signed precision: the top of the contract (slice 1's parser clamps at 32767)
            'fmt 0.1 %.32767g', 'fmt 0.1 %.32767f', 'fmt 1e22 %.32767g', 'fmt 5e-324 %.32767g',
            'fmt 0.1 %.32767e']


ALLFLAGS = [''.join(c for c, on in zip('-+ 0#', bits) if on)
            for bits in __import__('itertools').product((0, 1), repeat=5)]


def gen_special():
    """+-inf and NaN under every flag combination, width and conversion.
    The oracle is /usr/bin/awk 20200816: '0' never zero-fills them (Python's
    own % does), a NaN never carries a sign."""
    out = []
    srcs = ('fmt 1e5000', 'neg 1e5000', 'sub 1e5000 1e5000')
    for conv in 'eEfFgGdi':
        for fl in ALLFLAGS:
            for w in ('', '3', '4', '5', '9'):
                spec = C.enc('%' + fl + w + conv)
                for src in srcs:
                    out.append('%s %s' % (src, spec))
    for spec in ('%.0f', '%.3e', '%10.2g', '%-10.2f', '%+.5d', '%08.3d'):
        for src in srcs:
            out.append('%s %s' % (src, spec))
    return out


def gen_boundary():
    """Output exactly at the capacity: text lengths cap-3 .. cap+1 through
    EVERY emitter path (s_emit by digits/precision, s_pad by width left,
    right and zero filled, s_exp, the inf/NaN spelling, the %d paths of an
    int cell, an extended and an infinity).  Length cap fits; cap+1 must be
    refused, nothing written past the buffer."""
    cap = C.FBCAP
    fams = []

    def width(fl, c):
        return lambda p: '%' + fl + str(p) + c

    def prec(fl, c):
        return lambda p: '%' + fl + '.' + str(p) + c
    for fl in ('', '-', '+', '0', ' '):
        for src in ('fmt 12345', 'fmt -7', 'fmt 3.5', 'fmt -3.5', 'fmt 1e5000', 'neg 1e5000',
                    'sub 1e5000 1e5000'):
            fams.append((src, width(fl, 'd')))
        for src in ('fmt 1.5', 'fmt -1.5', 'fmt 1e100', 'fmt 12345.5', 'fmt 1e5000', 'neg 1e5000',
                    'sub 1e5000 1e5000'):
            for c in 'efg':
                if c == 'f' and src == 'fmt 1e100':
                    continue                  # 101 integer digits: past the record
                fams.append((src, width(fl, c)))
        for src in ('fmt 5', 'fmt -5', 'fmt 3.5', 'fmt 1e5000'):
            fams.append((src, prec(fl, 'd')))
        # precision families need values whose exact expansion fits SANE's 28
        # digits (1e100 does not); 3-digit exponents ride the width families
        for src in ('fmt 1.5', 'fmt -1.5', 'fmt 1e22', 'fmt -0.0625', 'fmt 12345.5', 'fmt 0.5'):
            fams.append((src, prec(fl, 'f')))
            fams.append((src, prec(fl, 'e')))
            fams.append((src, prec('#' + fl, 'g')))
    out = []
    for src, fn in fams:
        first = None
        for p in range(cap - 40, cap + 40):
            line = '%s %s' % (src, C.enc(fn(p)))
            if C.expect(line) == 'E 9':
                first = p
                break
        if first is None:
            continue
        for p in range(first - 4, first + 2):
            out.append('%s %s' % (src, C.enc(fn(p))))
    return out


def gen_unsupported():
    """Conversions numfmt must refuse (status -2, E 10) and never guess."""
    out = []
    for conv in 'csSpnaAbBDUOCmqhljztwyZ%':
        for src in ('fmt 65', 'fmt 3.5'):
            out.append('%s %s' % (src, C.enc('%' + conv)))
    out += ['fmt 65 %5c', 'fmt 65 %-3c', 'fmt 65 %.2s', 'fmt 3.5 %10p']
    return out


UNS_SRCS = ['fmt 0', 'fmt 1', 'fmt 7', 'fmt 8', 'fmt 255', 'fmt 4096', 'fmt 65535', 'fmt 2147483647',
            'fmt -1', 'fmt -2147483648', 'qfmt -2147483648', 'qfmt 2147483647', 'qfmt -5', 'fmt 3.5',
            'fmt -3.5', 'fmt 0.5', 'fmt -0.5', 'fmt 0.999999', 'fmt 1.999', 'fmt 2147483648',
            'fmt 4294967295', 'fmt 4294967296', 'fmt 9007199254740992', 'fmt 9007199254740993',
            'fmt 9223372036854775807', 'fmt 9223372036854775808', 'fmt 9223372036854777856',
            'fmt 18446744073709549568', 'fmt 18446744073709551615', 'fmt 18446744073709551616',
            'fmt 1e19', 'fmt 1e30', 'fmt -1e30', 'fmt 123456789012', 'fmt 1e5000', 'neg 1e5000',
            'sub 1e5000 1e5000', 'fmt 5e-324', 'fmt -0', 'fmt 1e15', 'fmt 3e9', 'fmt 77777777777']


def gen_unsigned(rnd, n):
    """%o %u %x %X over int32 cells, fractions, the 2^63 and 2^64 edges,
    negatives, infinities and NaN, every flag combination, widths and
    precisions.  The oracle is /usr/bin/awk 20200816 on arm64: a negative
    value is 0, a value past 2^64 saturates (docs/AWK-NOTES.md sec 11.10)."""
    out = []
    for conv in 'ouxXd':                 # every source under a plain spec
        for src in UNS_SRCS:
            out.append('%s %%%s' % (src, conv))
            out.append('%s %s' % (src, C.enc('%#' + conv)))
    for _ in range(n):
        src = rnd.choice(UNS_SRCS)
        spec = '%' + rnd.choice(ALLFLAGS) + rnd.choice(['', '', '5', '12', '24']) + \
            rnd.choice(['', '', '.0', '.1', '.3', '.12', '.30']) + rnd.choice('ouxXuxd')
        out.append('%s %s' % (src, C.enc(spec)))
    return out


EXACT_VALS = ['0.1', '0.3', '123456789.123', '1e22', '1e23', '6.651131166650342e28', '1e30', '1e100',
              '1.7976931348623157e30', '4.35e-5', '5e-70', '1e-15', '2.5', '0.5', '1e200', '1.5e230',
              '9007199254740993', '123456789012345678', '0.000123456789', '33.333333333333336',
              '-0.1', '-1e30', '1e28', '1e27', '4.9e-5', '2e-30', '0.015625', '1e240', '1e-80',
              '1e-82']


# always in the exact teeth set: the rounding digit deep in the array (the BMI bug's rows),
# the digits-asked rows, and a value only the stripped significand fits (1e-85)
EXACT_TOOTH_ROWS = (['fmt 1e-80 %%.%df' % d for d in range(96, 104)]
                    + ['fmt 1e-80 %.300f', 'fmt 0.1 %.300f', 'fmt 1e-85 %.45g', 'fmt 1e-85 %.20e',
                       'fmt 1e-30 %.40f', 'fmt 0.1 %.30f', 'fmt 2.5e-81 %.30e'])


def exact_fits(v):
    """Does the exact decimal expansion of the double v fit the engine (at
    most 250 digits; the array holds 255 and the record 250)?  A double is
    n / 2^t with n odd: its digits are those of n * 5^t (t > 0), or of n."""
    from fractions import Fraction
    f = Fraction(abs(v))
    if f == 0:
        return True
    if f.denominator == 1:
        return len(str(f.numerator)) <= 250
    t = f.denominator.bit_length() - 1
    return len(str(f.numerator * 5 ** t)) <= 250


def gen_exact(rnd, n):
    """Requests past SANE's 28 significant digits -- %f %e %g (and %#g) at
    long precisions (to 700 digits), the integers whose exact expansion is
    longer than 28 digits, and plain number->string of them -- over EVERY
    finite double, 5e-324 to 1.8e308 (the engine of segment E has no range
    limit).  The oracle is Python's correctly rounded (exact) printf."""
    out = []
    for v in EXACT_VALS:
        for f in ('%.30f', '%.40f', '%.60f', '%.20f', '%f', '%.30e', '%.40e', '%.30g', '%.45g', '%#.35g',
                  '%.100f', '%.28f', '%.27e', '%.29g', '%10.35f', '%+.32e', '%-60.31f', '%.0f', '%.2f'):
            out.append('fmt %s %s' % (v, f))
    for _ in range(n):
        k = rnd.choice(['scaled', 'bits', 'dec', 'money'])
        v = C.rand_double(rnd, k)
        if k == 'scaled':
            v = v * 10 ** rnd.randint(-320, 300)
        if v == 0 or abs(v) > 1.7e308:
            v = 1.5
        conv = rnd.choice('feg')
        prec = rnd.randint(20, 70) if rnd.random() < 0.7 else rnd.randint(70, 340)
        if conv == 'f' and abs(v) > 1e200:
            prec = min(prec, 60)         # 300 integer digits + the precision stay in the 1,100 B buffer
        flags = rnd.choice(['', '', '+', '#', '-'])
        out.append('fmt %s %%%s.%d%s' % (C.lit(v), flags, prec, conv))
    from decimal import Decimal, getcontext
    getcontext().prec = 80
    for k in (31, 33, 36, 40, 45, 52):         # exact ties: 2^-k ends in a 5
        lit = str(Decimal(2) ** -k)
        if 'E' in lit.upper():
            lit = '%.*f' % (k, Decimal(2) ** -k)
        for prec in (k - 1, k - 2, k - 3):
            out.append('fmt %s %%.%df' % (lit, prec))
            out.append('fmt -%s %%.%df' % (lit, prec))
    for _ in range(n // 3):                  # the rounding digit deep in the digit array
        v = rnd.uniform(1, 10) * 10.0 ** rnd.randint(-320, -40)
        out.append('fmt %s %%.%df' % (C.lit(v), rnd.randint(60, 700)))
    out += ['str 1e22', 'str 1e23', 'str 123456789012345678901234567890', 'str 1e200', 'str -1e100',
            'str 1.7976931348623157e100', 'str 1e28', 'str 1e30', 'str 2e30', 'str 1267650600228229401496703205376',
            'str -1267650600228229401496703205376', 'str 12345678901234567890123', 'str 1e29',
            'fmt 1e250 %.45g', 'fmt 1e255 %.45g', 'fmt 1e255 %.200e', 'fmt 1e-82 %.100e',
            'fmt 1e249 %f', 'fmt 1e249 %.3f',
            # the N0c review: the digits asked are not the digits produced
            'fmt 1e-80 %.300f', 'fmt 0.1 %.300f', 'fmt 1e-30 %.40f', 'fmt 1e-85 %.45g',
            'fmt 1e-85 %.20e', 'fmt 1e-80 %.250f', 'fmt 1e-80 %.251f', 'fmt 0.1 %.250f',
            'fmt 0.1 %.250e', 'fmt 0.1 %.251e', 'fmt 0.1 %.249e', 'fmt 1e-300 %.10f',
            'fmt 1e-82 %.100e', 'fmt 1e-83 %.100e', 'fmt 1e-80 %.100f', 'fmt 3 %.340f',
            'fmt 0 %.30f', 'fmt -0 %.30f', 'fmt 0 %.30e', 'fmt 0 %.40g', 'fmt 1 %.40f', 'fmt 3 %.35e']
    return out + ENG_FIXED


# The N0d review's wrong answers, each a row: str of the factorials, powers of two and 1e300 (28
# digits then zeros before segment E), %f of 1e308, the tiny doubles at any precision, the
# 1e250 / 1e-85 edges of the old engine's range, and the old GOLD rows that were not limits.
import math as _math
ENG_FIXED = (['str %r' % float(_math.factorial(150)), 'str %r' % float(_math.factorial(170)),
              'str %r' % float(2 ** 848), 'str %r' % float(2 ** 1023), 'str 1e300', 'str 1e260', 'str 1e250',
              'str 7.257415615307994e+306', 'str 1.7976931348623157e308', 'str 1.7976931348623157e308',
              'fmt 1e308 %.0f', 'fmt 1e300 %.30g', 'fmt 1e300 %f', 'fmt 1e255 %f', 'fmt 1e256 %f',
              'fmt 1.7976931348623157e308 %.30g', 'fmt 1.7976931348623157e308 %f', 'fmt 1e300 %.40e',
              'fmt 1e256 %.45g', 'fmt 2^1023 %.5g'.replace('2^1023', '8.98846567431158e+307')]
             + ['fmt %s %s' % (v, f) for v in ('5e-324', '1e-300', '1e-320', '2.2250738585072014e-308',
                                                '1e-90', '3e-200', '4.9406564584124654e-324')
                for f in ('%.30g', '%.40e', '%.330f', '%.30e', '%.700f', '%.17g')]
             + ['fmt 1e-85 %.45g', 'fmt 1e-90 %.300f', 'fmt 1.7e255 %.30e', 'fmt 1e-100 %.30g', 'fmt 1e-90 %.40e',
                'fmt 1e250 %.45g', 'fmt 1.0000000000000002e250 %.30g', 'fmt 9.999999999999999e249 %.30g',
                'fmt 1e-85 %.20e', 'fmt 9.999999999999999e-86 %.30g', 'fmt 1.0000000000000002e-85 %.30g']
             # ties and the sticky digit, carries and leading zeros of the exact rounding
             + ['fmt 2.5 %.0f', 'fmt 3.5 %.0f', 'fmt 0.5 %.0f', 'fmt 1.5 %.0f', 'fmt 0.125 %.2f', 'fmt 0.375 %.2f',
                'fmt 0.625 %.2f', 'fmt 2.5 %.1g', 'fmt 3.5 %.1g', 'fmt 0.5000000000000001 %.0f',
                'fmt 2.5000000000000004 %.0f', 'fmt 0.12500000000000003 %.2f', 'fmt 9.9996 %.3f', 'fmt 99999 %.3g',
                'fmt 0.99999 %.2f', 'fmt 9.5 %.0f', 'fmt 99.5 %.0f', 'fmt 999.9999 %.2f', 'fmt 0.0004 %.3f',
                'fmt 0.0006 %.3f', 'fmt 1e-5 %.10f', 'fmt 0.00049 %.3f', 'fmt 1e-10 %.5f', 'fmt 0.0005 %.3f',
                'fmt 3.14159 %.6g', 'fmt 1234.5678 %.2f', 'fmt 100 %e', 'fmt 99.99 %.3g', 'fmt 0.0001 %g'])


def gen_printhard(rnd, n):
    """Doubles whose exact value lies extremely close to a P-digit rounding tie (the N0d review's
    gen_printhard.py, in scripts/awknum_printhard.py), P = 15, 16, 17, over every magnitude: FOB2D
    alone rounded these wrongly above ~1e190."""
    global _PH_CACHE
    if _PH_CACHE is None:
        import awknum_printhard as PH
        _PH_CACHE = []
        for P in (15, 16, 17):
            for k0 in range(-1070, 960, 120):
                _PH_CACHE += PH.lines(P, k0, k0 + 120, 1)
    out = list(_PH_CACHE)
    rnd.shuffle(out)
    return out[:max(60, n)]


_PH_CACHE = None


def eng_rows(rnd):
    """The fixed engine rows (ENG_FIXED) and a sample of the near-tie and random rows: what the
    engine teeth run."""
    return ENG_FIXED + rnd.sample(gen_printhard(rnd, 400), 40) + rnd.sample(gen_exact(rnd, 100), 60)


def dr_lines():
    path = os.path.join(HERE, 'awknum_dr_cases.txt')
    with open(path) as f:
        return [l.strip() for l in f if l.strip() and not l.startswith('#')]


def sections(seed, scale):
    rnd = random.Random(seed)
    return [
        ('parse', C.gen_parse()),
        ('int32', C.gen_int32(rnd, 700 * scale)),
        ('decimal', gen_dec(rnd, 2500 * scale)),
        ('full-mantissa', gen_full(rnd, 4000 * scale)),
        ('double-rounding', dr_lines()),
        ('int32 cells (INT_MIN)', gen_qint(rnd, 200 * scale)),
        ('parse-exponent', gen_parse_exp()),
        ('parse-sticky (>28 digits)', gen_parse_sticky(rnd)),
        ('parse-big-midpoints', gen_parse_big(rnd, 400 * scale)),
        ('capacity (numfmt cap)', gen_capacity()),
        ('capacity boundary', gen_boundary()),
        ('inf and NaN (flags x width)', gen_special()),
        ('exact digits (> 28)', gen_exact(rnd, 500 * scale)),
        ('printf near-ties (15-17 digits, all magnitudes)', gen_printhard(rnd, 150 * scale)),
        ('unsigned (o u x X)', gen_unsigned(rnd, 1500 * scale)),
        ('unsupported conversions', gen_unsupported()),
        ('fmod', gen_mod(rnd, 600 * scale)),
        ('printf', C.gen_format(rnd, 2500 * scale)),
        ('parse-hard', gen_parse_hard(rnd, 1200 * scale)),
        ('printf-ties', gen_ties(rnd, 1200 * scale)),
        ('range (inf, denormal, zero)', gen_range()),
        ('interface (numset, high-bit text)', gen_iface(rnd, 200 * scale)),
        ('number->string', gen_str(rnd, 500 * scale)),
        ('compare/trunc/neg/sqrt/toi', gen_misc(rnd, 120 * scale)),
    ]


# named expected-different rows: line -> (exact machine output, reason)
def _gold251():
    from fractions import Fraction
    from decimal import Decimal, getcontext
    getcontext().prec = 1500
    d = Decimal(1) / Decimal(2 ** 1075)
    t = format(d, 'e')
    ds = t.split('e')[0].replace('.', '')
    ex = int(t.split('e')[1])
    lit = ds[:250] + str(9 if int(ds[250]) < 9 else 0)
    return '%s.%se%d' % (lit[0], lit[1:], ex)


GOLD = [
    ('parse 0x1A', 'R 1 0', 'decimal-only: "0x1A"+0 is 0 (libc atof reads 26)'),
    ('parse 0X1a', 'R 1 0', 'decimal-only'),
    ('parse inf', 'R 0 0', 'decimal-only: inf/nan strings are not numbers'),
    ('parse -infinity', 'R 0 0', 'decimal-only'),
    ('parse nan', 'R 0 0', 'decimal-only'),
    # The one thing that is not a limit of the number layer but of the parser's record: a literal of
    # MORE than 250 significant digits keeps only 250 (DDIG).  This one is 2^-1075 (half the smallest
    # subnormal, 751 digits) to 250 digits plus a 251st that puts it ABOVE the midpoint: the truth is
    # 4.94e-324, the machine cannot tell and keeps FOD2B's reading of the first 28 digits (0).
    ('parse ' + _gold251(), 'R 257 0',
     'a 251-digit literal at a 751-digit midpoint: past the 250 digits it keeps, the comparison is undecided'),
]


# ---------------------------------------------------------------------------
# P0
# ---------------------------------------------------------------------------

def part0():
    print('[check-awknum] P0 /usr/lib/SANE on the disks')
    with open(os.path.join(BUILD, 'SANE.bin'), 'rb') as f:
        built = f.read()
    if hashlib.sha256(built).hexdigest() != SANE_SHA:
        fail('build/SANE.bin sha256 is not the pinned image')
    # play.po ONLY, and it must exist: it is a prerequisite of awknum-image.  This part used to
    # read build/full.po too "if built" -- an opportunistic read of a frozen image (and a silent
    # skip when absent).  SANE on full.po is a declared row of check-full now (scripts/check_full.py).
    img = 'play.po'
    path = os.path.join(BUILD, img)
    if not os.path.exists(path):
        fail('%s is not built (make play-image): P0 reads it and a missing image is a failure, '
             'not a skip' % img)
        return
    vol = prodos.mount(path, replace=True, readonly=True)
    try:
        data = prodos.read('/mnt/%s/USR/LIB/SANE' % vol)
        ent = [e for e in prodos.scandir('/mnt/%s/USR/LIB' % vol) if e.name.upper() == 'SANE'][0]
    finally:
        prodos.unmount(vol)
    ok = hashlib.sha256(data).hexdigest() == SANE_SHA and len(data) == 6144
    print('  %-8s /usr/lib/SANE %d B type $%02X aux $%04X sha256 %s' % (
        img, len(data), ent.type, ent.aux_type, 'ok' if ok else 'WRONG'))
    if not ok:
        fail('%s: /usr/lib/SANE is not the staged FP6502 image' % img)


# ---------------------------------------------------------------------------
# P1/P2
# ---------------------------------------------------------------------------

BATCH = 9000      # lines per boot: IN + OUT must fit play.po's ~3 MB free


def run_cases(lines, img=S.IMG, label='cases'):
    """Run `lines` through the driver on the machine, in boots of at most
    BATCH lines (IN and OUT share the 4 MB play.po with everything else).
    Returns (rows of the last batch, its `echo NC=$?` rows, the output
    lines for every case in order, total cycles)."""
    got, cyc_total = [], 0
    rows = status = None
    for i in range(0, len(lines), BATCH):
        part = lines[i:i + BATCH]
        scr, cyc, out = S.session(['awknumt IN OUT', 'echo NC=$?'],
                                  {'IN': ('\n'.join(part) + '\n').encode()}, ['OUT'],
                                  img=img, chunk=4_000_000, max_steps=2500 + len(part) // 2)
        rows, status = scr[0], scr[1]
        ok = any(r.startswith('awknumt: done') for r in rows) and 'NC=0' in ' '.join(status)
        g = (out['OUT'] or b'').decode().split('\n')
        if not ok or len(g) < len(part):
            return rows, status, got + g, cyc_total + cyc[0]
        got += g[:len(part)]
        cyc_total += cyc[0]
    return rows, status, got, cyc_total


def part1(seed, scale):
    print('[check-awknum] P1 fuzz against host IEEE binary64 (seed %d, scale %d)' % (seed, scale))
    secs = sections(seed, scale)
    lines = []
    owner = []
    for name, ls in secs:
        for l in ls:
            lines.append(l)
            owner.append(name)
    gold_lines = [g[0] for g in GOLD]
    t0 = time.time()
    rows, status, got, cyc = run_cases(lines + gold_lines)
    dt = time.time() - t0
    done = [r for r in rows if r.startswith('awknumt: done')]
    if not done or 'NC=0' not in ' '.join(status):
        fail('driver did not finish cleanly: %s %s' % (rows[-4:], status[-2:]))
        return
    print('  ran %d cases in %.1f M cycles (%.1f s wall, ~%d cycles/case incl. boot)' % (
        len(lines) + len(gold_lines), cyc / 1e6, dt, cyc // max(1, len(lines))))
    stats = {}
    shown = {}
    for i, l in enumerate(lines):
        want = C.expect(l)
        st = stats.setdefault(owner[i], [0, 0, 0])
        if want is None:
            st[2] += 1
            continue
        st[0] += 1
        have = got[i] if i < len(got) else '<missing>'
        if have != want:
            st[1] += 1
            shown[owner[i]] = shown.get(owner[i], 0) + 1
            if shown[owner[i]] <= 6:
                print('  DIVERGES [%s] %s\n      machine %r\n      host    %r' % (owner[i], l, have, want))
    tot = [0, 0]
    print('  %-30s %8s %10s %12s' % ('class', 'cases', 'diverge', 'rate'))
    for name, _ in secs:
        n, d, skip = stats.get(name, [0, 0, 0])
        tot[0] += n
        tot[1] += d
        print('  %-30s %8d %10d %12s%s' % (name, n, d, ('%.4f%%' % (100.0 * d / n)) if n else '-',
                                            ('  (%d unmodelled)' % skip) if skip else ''))
        if d:
            fail('class %s: %d of %d cases diverge from IEEE binary64' % (name, d, n))
    print('  %-30s %8d %10d' % ('TOTAL', tot[0], tot[1]))
    print('[check-awknum] P2 named expected-different rows (pinned to the machine\'s exact output)')
    base = len(lines)
    for j, (l, want, why) in enumerate(GOLD):
        have = got[base + j] if base + j < len(got) else '<missing>'
        ok = have == want
        print('  %s %-62s %s' % ('ok  ' if ok else 'FAIL', l[:62], why[:60]))
        if not ok:
            fail('named row %r: machine %r, pinned %r' % (l, have, want))
    return secs


# ---------------------------------------------------------------------------
# P3/P4
# ---------------------------------------------------------------------------

def part3():
    print('[check-awknum] P3 loader diagnostics')

    def removed(p):
        prodos.remove('/mnt/MAUX/USR/LIB/SANE')

    def short(p):
        p.write('/mnt/MAUX/USR/LIB/SANE', open(os.path.join(BUILD, 'SANE.bin'), 'rb').read()[:6000],
                file_type=6, aux_type=0xE000, overwrite=True)

    def wrong(p):
        d = bytearray(open(os.path.join(BUILD, 'SANE.bin'), 'rb').read())
        d[0] ^= 0xFF
        p.write('/mnt/MAUX/USR/LIB/SANE', bytes(d), file_type=6, aux_type=0xE000, overwrite=True)

    def long_(p):
        d = open(os.path.join(BUILD, 'SANE.bin'), 'rb').read() + bytes(300)
        p.write('/mnt/MAUX/USR/LIB/SANE', d, file_type=6, aux_type=0xE000, overwrite=True)

    for name, prep, want_nc, want_msg in (
            ('missing', removed, 'NC=3', 'cannot open'),
            ('short (6000 B)', short, 'NC=4', 'not the FP6502 image'),
            ('wrong header', wrong, 'NC=4', 'not the FP6502 image'),
            ('long (+300 B)', long_, 'NC=4', 'not the FP6502 image')):
        scr, cyc, out = S.session(['awknumt IN OUT', 'echo NC=$?'], {'IN': b'warm\n'}, [], prep=prep,
                                  chunk=2_000_000)
        text = ''.join(r.ljust(40) for r in scr[0]) + ''.join(r.ljust(40) for r in scr[1])
        ok = want_msg in text and want_nc in text and 'Trace' not in text
        print('  %-16s %s' % (name, 'ok: "%s", %s' % (want_msg, want_nc) if ok else 'FAIL: ' + text[-200:]))
        if not ok:
            fail('loader %s: expected %r and %s, saw %s' % (name, want_msg, want_nc, text[-200:]))


def part4(img=S.IMG, label='P4', expect_pass=True):
    print('[check-awknum] %s warm respawn skips the file' % label)

    def prep(p):
        pass

    scr, cyc, out = S.session(
        ['awknumt IN OUT', 'echo NC=$?', 'rm /usr/lib/SANE', 'awknumt IN OUT', 'echo NC=$?',
         'awknumt IN OUT', 'echo NC=$?'],
        {'IN': b'warm\nadd 0.1 0.2 %.17g\n'}, [], img=img, chunk=100_000)
    first = ' | '.join(scr[0]) + ' ' + ' | '.join(scr[1])
    second = ' | '.join(scr[3]) + ' ' + ' | '.join(scr[4])
    third = ' | '.join(scr[5]) + ' ' + ' | '.join(scr[6])
    c1 = 'done 2 warm=0' in first and 'NC=0' in first and ' rel=1' in first
    c2 = 'done 2 warm=1' in second and 'NC=0' in second
    c3 = 'done 2 warm=1' in third and 'NC=0' in third
    bad = 'ok' if expect_pass else 'red as intended'
    print('  run 1 (cold, reads the file):          %s' % ('ok' if c1 else 'FAIL ' + first[-120:]))
    print('  run 2 (warm, file deleted):            %s' % ('ok' if c2 else bad + ': ' + second[-90:]))
    print('  run 3 (warm again):                    %s' % ('ok' if c3 else bad + ': ' + third[-90:]))
    print('  cycles: cold run %.2f M, warm run %.2f M (chunk-granular)' % (cyc[0] / 1e6, cyc[3] / 1e6))
    if expect_pass and not (c1 and c2 and c3):
        fail('warm respawn: cold=%s warm=%s warm2=%s' % (c1, c2, c3))
    return c1 and c2 and c3


# ---------------------------------------------------------------------------
# P5 teeth
# ---------------------------------------------------------------------------

def sh(cmd, cwd):
    subprocess.run(cmd, cwd=cwd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)


def apply_edits(name, src, edits):
    for e in edits:
        old, new = e[0], e[1]
        n = src.count(old)
        if n == 0:
            raise RuntimeError('teeth %s: edit target not found: %r' % (name, old))
        src = src.replace(old, new) if (len(e) > 2 and e[2] == 'all') else src.replace(old, new, 1)
    return src


def build_variant(name, edits, driver_edits=(), glue_edits=()):
    """Rebuild AWKNUM with `edits` ((old, new[, 'all'])) applied to its
    low source, the language-card glue with `glue_edits`, and AWKNUMT with
    `driver_edits` applied to the driver, cook them (the glue as the tail
    blob) and make a gate image. Returns the image path."""
    d = os.path.join(BUILD, 'awknum-teeth', name)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(os.path.join(d, 'inc'))
    os.makedirs(os.path.join(d, 'vmsrc'))
    for f in ('cmdsys.plh', 'fileio.plh', 'args.plh'):
        shutil.copy(os.path.join(ROOT, 'src', 'plasma', 'inc', f), os.path.join(d, 'inc'))
    for f in ('awknum.plh', 'awknummap.inc'):
        shutil.copy(os.path.join(ROOT, 'src', 'awk', 'inc', f), os.path.join(d, 'inc'))
    shutil.copy(os.path.join(BUILD, 'vmsrc', 'plvmzp.inc'), os.path.join(d, 'vmsrc'))
    xplasm = os.path.join(PLASMA, 'src', 'xplasm')
    for mod, rel, ed in (('awknum', ('src', 'awk', 'awknum.pla'), edits),
                         ('awknumt', ('src', 'test', 'awk', 'awknumt.pla'), driver_edits)):
        src = apply_edits(name, open(os.path.join(ROOT, *rel)).read(), ed)
        with open(os.path.join(d, mod + '.pla'), 'w') as f:
            f.write(src)
        sh([xplasm, '-AMOW', mod + '.pla'], d)
        sh(['acme', '--setpc', '8190', '-o', mod + '.mod', mod + '.a'], d)
    # AWKNUM_LC_SRC: a development hook -- build the variant from another glue source
    gpath = os.environ.get('AWKNUM_LC_SRC') or os.path.join(ROOT, 'src', 'awk', 'awknumlc.acme')
    gsrc = apply_edits(name, open(gpath).read(), glue_edits)
    with open(os.path.join(d, 'awknumlc.acme'), 'w') as f:
        f.write(gsrc)
    sh(['acme', '-f', 'plain', '-o', 'awknumlc.bin', 'awknumlc.acme'], d)
    cut = os.path.join(d, 'awknumt.cut')
    sh([sys.executable, os.path.join(HERE, 'plascut.py'), '-q', '-L', d, '-L', BUILD,
        '--seed', os.path.join(BUILD, 'awkseed', 'build', 'plasma.bin'), '--rt-addr', '0x1800',
        '--rt', os.path.join(BUILD, 'rt-awk.mod'), '--immutable-native', 'AWKNUM',
        '--tail-blob', 'AWKNUM:LCBLOB=' + os.path.join(d, 'awknumlc.bin'),
        '-o', cut, 'AWKNUMT'], ROOT)
    img = os.path.join(d, 'awknum.po')
    shutil.copyfile(os.path.join(BUILD, 'play.po'), img)
    prodos.mount(img)
    try:
        prodos.write('/mnt/MAUX/BIN/AWKNUMT', open(cut, 'rb').read(), file_type=6,
                     aux_type=0x0800, overwrite=True)
        prodos.mkdir('/mnt/MAUX/AWKN')
    finally:
        prodos.unmount('MAUX')
    return img


def teeth_sets(seed):
    """The case sets the teeth run on, each small enough that a broken build
    is judged in a minute or two; a tooth names the sets that can see it."""
    rnd = random.Random(seed ^ 0x5A5A)
    ints = C.gen_int32(rnd, 250)
    dr = dr_lines()
    neg = ['add -12 5 %d', 'sub -46340 38314 %.17g', 'mul 5981 -1404422503 %.6g',
           'div 76812 -77334 %.6g', 'add -0.5 -692848 %.6g']
    dec = [l for l in gen_dec(rnd, 200) if l.split()[-1] in ('%d', '%.2f')]
    return {
        'core': (dr + ints + neg + dec + rnd.sample(gen_range(), 400) + C.gen_format(rnd, 300)
                 + rnd.sample(gen_misc(rnd, 60), 100) + gen_capacity()),
        'parse': rnd.sample(gen_parse_exp(), 150) + rnd.sample(gen_parse_sticky(rnd), 300),
        'big': gen_parse_big(rnd, 160),
        'eng': eng_rows(rnd),
        'edge': (rnd.sample(gen_boundary(), 250) + rnd.sample(gen_special(), 300)
                 + gen_unsupported()[:20]),
        'uns': rnd.sample(gen_unsigned(rnd, 400), 260),
        'exact': EXACT_TOOTH_ROWS + rnd.sample(gen_exact(rnd, 200), 160),
        'dr': dr[:60],
    }


def teeth_lines(seed, which):
    sets = teeth_sets(seed)
    out = []
    for k in which:
        out += sets[k]
    return out


# (name, low-source edits, what the gate must then see, glue-source edits).
# A tooth is a deliberately broken build; the gate must go RED on it.
TEETH = [
    ('rounding-precision', [('const ENVDBL  = $0040', 'const ENVDBL  = $0000')],
     'double-rounding regression pairs diverge', []),
    ('int32-overflow-check', [('        BVS     IAOV\n        LDA     #$01\n        BNE     IARET',
                               '        NOP\n        NOP\n        LDA     #$01\n        BNE     IARET')],
     'int32 add overflow wraps', []),
    ('sign-extension', [('memset(@icomp + 4, $FFFF, 4)', 'memset(@icomp + 4, $00FF, 4)')],
     'negative int cells convert wrongly', []),
    ('int-tag-is-minus-inf',
     [('#$FE', '#$FF', 'all'), ('^(c + 8) == $FE and', '^(c + 8) == $FF and'),
      ('^(d + 8) = $FE', '^(d + 8) = $FF', 'all')],
     "the old tag $FFFF IS SANE's -infinity: -inf reads as int 0",
     [('#$FE', '#$FF', 'all')]),
    ('zero-test-by-mantissa-only',
     [('    return ^(c + 7) == 0 and ^(c + 8) == 0 and (^(c + 9) & $7F) == 0', '    return ^(c + 7) == 0')],
     'a division by +-inf is a division by zero', []),
    ('truncate-clears-nothing', [],
     '%d / int() / number->string of non-integers',
     [('        sbc     T2\n        sta     T3\n        ldx     #0\n',
       '        sbc     T2\n        lda     #0\n        sta     T3\n        ldx     #0\n')]),
    # ---- the glue ----
    ('glue: %g exponent threshold', [],
     '%g switches to e-style at 1e-5 instead of 1e-4',
     [('        cmp     #$FC\n        lda     FXX+1\n        sbc     #$FF\n',
       '        cmp     #$FB\n        lda     FXX+1\n        sbc     #$FF\n')]),
    ('glue: parse sticky digit', [],
     'a literal just above a midpoint, longer than 28 digits, rounds down',
     [('        lda     #1                  ; (a flag, not a count: 256\n        sta     PSTK                ; digits must not wrap it)\n',
       '        nop\n        nop\n        nop\n        nop\n        nop\n')]),
    ('glue: exponent saturation', [],
     'exponents of 5+ digits wrap instead of saturating',
     [('@sat    lda     #<9999\n        sta     PEX\n        lda     #>9999\n',
       '@sat    lda     #<1\n        sta     PEX\n        lda     #0\n')]),
    ('glue: zero padding after the sign', [],
     '%+08.3f puts the zeros before the sign',
     [("        ldy     FST                 ; zeros go after the sign\n",
       "        ldy     #0                  ; zeros go after the sign\n")]),
    ('glue: output capacity check', [],
     'numfmt writes past cap instead of refusing',
     [('@limit  jsr     print\n', '@limit  lda     #$FF\n        sta     LIM\n        sta     LIM+1\n        jsr     print\n')]),
    ('glue: NaN prints a sign', [],
     'a NaN with the sign bit set prints -nan',
     [('        bne     @flags\n        stz     FNEG\n', '        bne     @flags\n        nop\n        nop\n        nop\n')]),
    ('glue: put_ch may write AT out+cap', [],
     "text of length cap+1 is written instead of refused (the reviewer's sabotage)",
     [('        lda     WP\n        cmp     LIM\n        bcs     @full\n',
       '        lda     WP\n        cmp     LIM\n        beq     @room\n        bcs     @full\n')]),
    ('glue: inf and NaN keep the 0 flag', [],
     '%05f of inf zero-fills',
     [('@flags  lda     FFL                 ; no zero fill for either\n        and     #$EF\n',
       '@flags  lda     FFL                 ; no zero fill for either\n        and     #$FF\n')]),
    ('glue: NaN keeps + and space', [],
     '%+f of NaN prints +nan',
     [("        lda     FFL                 ; NaN: no '+' and no space\n        and     #$F9\n",
       "        lda     FFL                 ; NaN: no '+' and no space\n        and     #$FF\n")]),
    ('glue: unsigned keeps + and space', [],
     '%+x prints a sign',
     [("print_uns\n        lda     FFL\n        and     #$F9\n", "print_uns\n        lda     FFL\n        and     #$FF\n")]),
    ('glue: %#x prefixes a zero', [],
     '%#x of 0 prints 0x0',
     [("; zero has no prefix\n        beq     @done\n", "; zero has no prefix\n        nop\n        nop\n")]),
    ('glue: a negative value is not zero for %u', [],
     '%u of -1 prints 1',
     [("; a negative value is 0\n        beq     @digits\n", "; a negative value is 0\n        bra     @digits\n")]),
    ('glue: infinity is not saturated', [],
     '%u / %d of inf print 0',
     [("; inf: sign, 2^64-1\n        bra     @ones\n", "; inf: sign, 2^64-1\n        bra     @done\n")]),
    ('glue: long division stops at 63 bits', [],
     'values with bit 63 set print wrongly',
     [("        ldy     #64\n@bit    asl     UV\n", "        ldy     #63\n@bit    asl     UV\n")]),
    ('glue: an unknown conversion is not refused', [],
     '%c prints nothing instead of being refused',
     [("        inc     FBAD                ; no: refuse, never guess\n", "        nop\n        nop\n        nop\n")]),
    ('glue: %d is not clamped to int64', [],
     '%d of 1e30 prints a wrong number',
     [("        bpl     @done               ; below 2^63: as it is\n", "        bra     @done\n")]),
    # ---- the exact engine (segment E) ----
    ('glue: an exact tie rounds up', [],
     'a printed tie (2.5 %.0f, 0.125 %.2f, 2^-k at k digits) rounds up whatever the digit before it',
     [("        lda     ESTY\n        bne     @up\n        lda     ERK                 ; a tie: up if the last kept digit is odd\n",
       "        lda     ESTY\n        bra     @up\n        lda     ERK                 ; a tie: up if the last kept digit is odd\n")]),
    ('glue: the digits after the rounding digit are not scanned', [],
     'a rounding digit of 5 with nonzero digits after it is taken for a tie',
     [("@scan   lda     EJC\n        ora     EJC+1\n        beq     @sd\n",
       "@scan   bra     @sd\n        ora     EJC+1\n        beq     @sd\n")]),
    ('glue: a carry out of the top digit is lost', [],
     '9.9996 %.3f and 99999 %.3g lose their leading 1',
     [("        lda     #'1'                ; carried out of the top\n", "        lda     #'0'                ; carried out of the top\n")]),
    ('glue: a zero before the first fraction digit is stored', [],
     '0.0004 %.3f and 1e-5 %.10f print their leading fraction zeros as digits',
     [("        ldx     ESTRT               ; a zero before the first digit\n        beq     @loop               ; is counted, not stored\n",
       "        nop\n        nop\n        nop\n        nop\n        nop\n")]),
    ('glue: BCD to ASCII stops past 127 bytes', [],
     'an integer of 255+ digits (1e260, 2^1023) loses its digits (BMI on an index above 127)',
     [("        cpx     #$FF                ; (not BMI: X passes 127)\n        beq     @done\n",
       "        nop\n        nop\n        bmi     @done\n")]),
    ('glue: digits asked are 8 bits', [],
     '%.300f is rounded as if 44 digits were asked',
     [("@fx     lda     EFG                 ; fixed: stop once EFG >= EGK\n        cmp     EGK\n        lda     EFG+1\n        sbc     EGK+1\n",
       "@fx     lda     EFG                 ; fixed: stop once EFG >= EGK\n        cmp     EGK\n        lda     EFG+1\n        sbc     #0\n")]),
    ('glue: the exact store holds 255 digits', [],
     'an integer of 256+ digits prints from a store that wraps its count',
     [("@n      inc     EEN\n        bne     @e\n        inc     EEN+1\n", "@n      inc     EEN\n        nop\n        nop\n")]),
    # ---- parse: the midpoint ----
    ('glue: the big comparison is dropped', [],
     'a literal of 29+ digits next to a midpoint rounds by FOD2B on its first 28 digits (the N0c review)',
     [("        jsr     ex_cmp_call         ; D is a midpoint: compare\n",
       "        sec                         ; D is a midpoint: compare\n        nop\n        nop\n")]),
    ('glue: the midpoint test accepts every value', [],
     'the literal is compared with a value that is no midpoint',
     [("        lda     XV+7                ; normalised\n        bmi     @norm\n",
       "        sec\n        rts\n        nop\n        nop\n        nop\n")]),
    ('glue: subnormal midpoints are not modelled', [],
     'g stays 10 below 2^-1022: the three boundary midpoints (and every subnormal one) fall to FOD2B',
     [("        lda     T2                  ; normal range ($3C01 up): g = 10\n        cmp     #$3C\n        bcc     @low\n",
       "        lda     T2                  ; normal range ($3C01 up): g = 10\n        cmp     #$00\n        bcc     @low\n")]),
    ('glue: an exact parse tie rounds up', [],
     'a literal that IS a midpoint is not rounded to even',
     [("@tbd    and     #1\n        beq     @down\n", "@tbd    and     #1\n        nop\n        nop\n")]),
    ('glue: an exact parse tie rounds down', [],
     'a literal that IS a midpoint is not rounded to even',
     [("@tbd    and     #1\n        beq     @down\n", "@tbd    and     #1\n        bra     @down\n")]),
    ('glue: digits past the 250th are forgotten', [],
     'a literal equal to a midpoint in its first 250 digits and nonzero after them is taken for equal',
     [("@t      lda     PST2\n        bne     @above\n", "@t      nop\n        nop\n        nop\n        nop\n        nop\n"),
      ("@beyond lda     PST2\n        beq     @zero\n", "@beyond nop\n        nop\n        nop\n        bra     @zero\n")]),
    ('glue: the literal is compared from the wrong place', [],
     'the literal and the midpoint are lined up by their first digits, not their positions',
     [("        sta     NA1\n        lda     NA0\n        cmp     NT0\n        bne     @tops\n",
       "        sta     NA1\n        clc\n        rts\n        lda     NA0\n        cmp     NT0\n        bne     @tops\n")]),
    ('glue: the digit compare is inverted', [],
     'a literal whose digit differs from the midpoint\'s is rounded to the wrong side',
     [("        bcs     @below              ; M's digit is larger: the literal is below\n",
       "        bcc     @below              ; M's digit is larger: the literal is below\n")]),
    ('glue: the first fraction digit is placed one off', [],
     'a tiny midpoint literal is lined up one decade away (the early-exit top position)',
     [("        lda     #1                  ; position is 1 - EFG\n", "        lda     #2                  ; position is 1 - EFG\n")]),
    ('glue: a 28-digit literal is not compared unless digits were dropped', [],
     'a 24-28 digit literal next to a midpoint is left to FOD2B',
     [("        lda     PND\n        cmp     #20\n        bcc     @strip\n@near\n",
       "        lda     PND\n        cmp     #29\n        bcc     @strip\n@near\n")]),
    ('glue: the midpoint test leaves SANE extended', [],
     'arithmetic after a long literal rounds twice',
     [("        lda     #$40                ; environment: double again\n",
       "        lda     #$00                ; environment: double again\n")]),
]


# the case sets each tooth runs on (teeth_sets)
TOOTH_SETS = {
    'rounding-precision': ('core',),
    'int32-overflow-check': ('core',),
    'sign-extension': ('core',),
    'int-tag-is-minus-inf': ('core', 'uns'),
    'zero-test-by-mantissa-only': ('core',),
    'truncate-clears-nothing': ('core', 'uns'),
    'glue: %g exponent threshold': ('core',),
    'glue: parse sticky digit': ('parse',),
    'glue: exponent saturation': ('parse',),
    'glue: zero padding after the sign': ('core', 'edge'),
    'glue: output capacity check': ('edge',),
    'glue: NaN prints a sign': ('edge',),
    'glue: put_ch may write AT out+cap': ('edge',),
    'glue: inf and NaN keep the 0 flag': ('edge',),
    'glue: NaN keeps + and space': ('edge',),
    'glue: unsigned keeps + and space': ('uns',),
    'glue: %#x prefixes a zero': ('uns',),
    'glue: a negative value is not zero for %u': ('uns',),
    'glue: infinity is not saturated': ('uns', 'edge'),
    'glue: long division stops at 63 bits': ('uns',),
    'glue: an unknown conversion is not refused': ('edge',),
    'glue: %d is not clamped to int64': ('uns',),
    'glue: an exact tie rounds up': ('eng',),
    'glue: the digits after the rounding digit are not scanned': ('eng',),
    'glue: a carry out of the top digit is lost': ('eng',),
    'glue: a zero before the first fraction digit is stored': ('eng',),
    'glue: BCD to ASCII stops past 127 bytes': ('eng',),
    'glue: digits asked are 8 bits': ('eng',),
    'glue: the exact store holds 255 digits': ('eng',),
    'glue: the digit compare is inverted': ('big',),
    'glue: the first fraction digit is placed one off': ('big',),
    'glue: the big comparison is dropped': ('big',),
    'glue: the midpoint test accepts every value': ('big', 'parse'),
    'glue: subnormal midpoints are not modelled': ('big',),
    'glue: an exact parse tie rounds up': ('big',),
    'glue: an exact parse tie rounds down': ('big',),
    'glue: digits past the 250th are forgotten': ('big',),
    'glue: the literal is compared from the wrong place': ('big',),
    'glue: a 28-digit literal is not compared unless digits were dropped': ('big',),
    'glue: the midpoint test leaves SANE extended': ('parse', 'dr'),
}


def run_tooth(seed, name):
    """Build one broken variant and run it on its case sets; returns
    (red, diverging cases, cases, crashed)."""
    for tname, edits, what, gedits in TEETH:
        if tname == name:
            break
    else:
        raise SystemExit('no tooth %r' % name)
    lines = teeth_lines(seed, TOOTH_SETS[name])
    img = build_variant(name, edits, glue_edits=gedits)
    try:
        rows, status, got, cyc = harness_retry(lambda: run_cases(lines, img=img))
    except S.DriverHang:
        # the emulator answered and the driver did not: a deliberate verdict
        return True, len(lines), len(lines), True
    bad = sum(1 for i, l in enumerate(lines)
              if C.expect(l) is not None and (got[i] if i < len(got) else None) != C.expect(l))
    crashed = not any(r.startswith('awknumt: done') for r in rows)
    return (bad > 0 or crashed), bad, len(lines), crashed


def part5(seed, jobs=1):
    print('[check-awknum] P5 teeth (each broken build must go red)')
    results = {}
    if jobs > 1:
        # one process per tooth: a2til's mounts are process-global, so threads would collide
        from concurrent.futures import ThreadPoolExecutor

        def one(name):
            r = subprocess.run([sys.executable, os.path.abspath(__file__), '--tooth', name,
                                '--seed', str(seed)], capture_output=True, text=True)
            for line in r.stdout.split('\n'):
                if line.startswith('TOOTH\t'):
                    f = line.split('\t')
                    if f[2] == 'ERROR':
                        return name, None
                    return name, (f[2] == 'RED', int(f[3]), int(f[4]), f[5] == '1')
            return name, None
        with ThreadPoolExecutor(max_workers=jobs) as ex:
            for name, r in ex.map(one, [t[0] for t in TEETH]):
                results[name] = r
    else:
        for t in TEETH:
            try:
                results[t[0]] = run_tooth(seed, t[0])
            except HarnessError:
                results[t[0]] = None
    for name, edits, what, gedits in TEETH:
        if results[name] is None:
            print('  %-36s ERROR (the harness failed twice; not a verdict)' % name)
            fail('teeth %s: harness error, no verdict' % name)
            continue
        red, bad, n, crashed = results[name]
        print('  %-36s %s: %d of %d cases diverge%s   [%s]' % (
            name, 'RED  ok' if red else 'GREEN  (teeth missing)', bad, n,
            ', driver crashed' if crashed else '', what))
        if not red:
            fail('teeth %s did not turn the gate red' % name)
    # the warm stamp
    img = build_variant('warm-stamp', [('        ^stampad = WARMMAGIC\n', '        ^stampad = 0\n')])
    ok = part4(img=img, label='P5 warm-stamp teeth', expect_pass=False)
    print('  %-36s %s' % ('warm-stamp', 'GREEN  (teeth missing)' if ok else 'RED  ok (second run re-reads the deleted file)'))
    if ok:
        fail('teeth warm-stamp did not turn the warm test red')


def part6():
    """A silent emulator or a driver that never finishes is a RED with a
    message within a bound -- not an idle hang (a first gate run once sat
    16 minutes with an idle harness: mcp_drive's readline had no timeout)."""
    print('[check-awknum] P6 a silent emulator is a red, not a hang')
    from mcp_drive import MCPClient, MCPTimeout
    env = dict(os.environ)
    t0 = time.time()
    c = MCPClient([sys.executable, '-c', 'import time; time.sleep(120)'], env, read_timeout=3)
    try:
        c.request('initialize')
        ok = False
    except MCPTimeout as e:
        ok = time.time() - t0 < 10
        msg = str(e)[:70]
    finally:
        c.close()
    print('  supervisor that never answers: %s' % ('RED within %.1f s (%s...)' % (time.time() - t0, msg) if ok else 'NO TIMEOUT'))
    if not ok:
        fail('MCPClient read_timeout did not fire on a silent supervisor')
    c = MCPClient([sys.executable, '-u', '-c',
                   'import sys,json,time\nsys.stdin.readline()\ntime.sleep(1)\n'
                   'print(json.dumps({"jsonrpc":"2.0","id":1,"result":{"ok":1}}))'], env, read_timeout=10)
    try:
        good = c.request('x') == {'ok': 1}
    finally:
        c.close()
    print('  slow but alive supervisor (control): %s' % ('answered' if good else 'WRONG'))
    if not good:
        fail('MCPClient read_timeout broke a slow-but-alive answer')
    # a driver that spins forever: run_cases' step bound makes it a red
    img = build_variant('driver-spin', [], driver_edits=[('def run()#1\n    word arg, n, r\n',
                                                          'def run()#1\n    word arg, n, r\n\n    while TRUE\n    loop\n')])
    t0 = time.time()
    try:
        S.session(['awknumt IN OUT'], {'IN': b'warm\n'}, [], img=img, chunk=1_000_000, max_steps=30)
        spun = False
    except S.DriverHang as e:
        spun = 'timed out' in str(e)
    print('  driver that never finishes: %s (%.0f s)' % ('RED (timed out, message names the command)' if spun else 'NO TIMEOUT',
                                                         time.time() - t0))
    if not spun:
        fail('a spinning driver did not turn into a bounded red')
    # the argument index: argFirst is the program's OWN NAME (PLASM-FIX, learning:01M5HHJ8MD2VKN4GQSFPYRX8Z7),
    # the first real argument is argNext(argFirst).  One step short and the driver opens its own name as
    # the input: the session must not print `awknumt: done`, and must say why.  (AWK-LAND review F7.)
    img = build_variant('argv-skip', [], driver_edits=[(
        "    arg = argNext(argFirst)         // argFirst is the program's own name (PLASM-FIX)\n",
        "    arg = argFirst                  // argFirst is the program's own name (PLASM-FIX)\n")])
    scr, cyc, out = S.session(['awknumt IN OUT', 'echo NC=$?'], {'IN': b'warm\n'}, [], img=img,
                              chunk=1_000_000, max_steps=30)
    shown = ' '.join(scr[0])
    argv_red = 'awknumt: cannot open input' in shown and not any(r.startswith('awknumt: done') for r in scr[0])
    print('  %-36s %s' % ('argv-skip', 'RED  ok (the program name was opened as the input)' if argv_red
                          else 'GREEN  (teeth missing)'))
    if not argv_red:
        fail('teeth argv-skip: reading argFirst as the first argument did not turn the driver red')
    # the scoring rule itself: a harness failure is NOT a red.  Three rig
    # failures are injected THROUGH THE REAL SESSION PATH (not by replacing
    # S.session) on the GOOD image -- the emulator worker killed mid-command
    # (the supervisor silently respawns a cold, diskless one), mount_disk
    # answering ok=false, a2til unable to read the result back -- and judge()
    # must end in a HarnessError (after one retry), never a red.  A driver
    # that really spins is the one thing that scores red.
    import mcp_drive
    good_lines = ['add 0.1 0.2 %.17g', 'parse 12345']
    real_call, real_read = mcp_drive.MCPClient.call_tool, S.prodos.read

    def call_kill(self, name, arguments=None):
        if name == 'type' and 'awknumt' in (arguments or {}).get('text', ''):
            real_call(self, 'instance_kill', {})
        return real_call(self, name, arguments)

    def call_mount(self, name, arguments=None):
        # the tool is picked by prefix, not spelled: check_mount_route R1 allows the mount tool's
        # name only as call_tool's first argument; this wrapper forwards everything to the real one
        if name.startswith('mount_'):
            arguments = {'path': arguments['path'] + '.not-there'}
        return real_call(self, name, arguments)

    def bad_read(path, *a, **k):
        if 'OUT' in str(path):
            raise OSError('injected a2til read failure')
        return real_read(path, *a, **k)
    try:
        for what, patch in (('worker killed mid-command', ('call', call_kill)),
                            ('mount_disk ok=false', ('call', call_mount)),
                            ('result file unreadable', ('read', bad_read))):
            if patch[0] == 'call':
                mcp_drive.MCPClient.call_tool = patch[1]
            else:
                S.prodos.read = patch[1]
            try:
                r = judge(good_lines, S.IMG)
                verdict = 'RED' if r[1] or r[0] else 'green'
            except HarnessError:
                verdict = 'harness error'
            finally:
                mcp_drive.MCPClient.call_tool, S.prodos.read = real_call, real_read
            print('  injected %-27s -> %-13s %s' % (what, verdict, 'ok' if verdict == 'harness error' else 'WRONG'))
            if verdict != 'harness error':
                fail('a rig failure (%s) was scored %s' % (what, verdict))
    finally:
        mcp_drive.MCPClient.call_tool, S.prodos.read = real_call, real_read
    r = judge(good_lines, img)          # img: the spinning driver of the check above
    print('  a driver that really spins          -> %-13s %s' % ('RED' if r[1] else 'green', 'ok' if r[1] else 'WRONG'))
    if not r[1]:
        fail('a spinning driver was not scored red')


# the cost ratchet (P9): the dearest parse and the dearest print the exact engine can be asked for,
# measured per call; a limit that only ever moves down
COST_PARSE_MAX = 9_000_000      # the overflow midpoint 1.797693134862315807937289714e308: 7.0 M measured
COST_PRINT_MAX = 4_500_000      # 5e-324 / 1e-300 at 30 digits, 2^1023 as an integer: 3.4 M and 2.5 M measured
# the dearest of all (N0f, measured after ex_cmp learned to stop at the first digit that decides):
# 250-digit literals at the sub/normal midpoint and at half the smallest subnormal are 16.8 M -- 3 M of
# it is SANE's own FOD2B at exponent -308 (p_mid), the rest the numerator's digit steps (~110
# cycles a byte, up to 135 bytes); a full 767-digit print at 2.2e-308 is 15.6 M
COST_PARSE_HARD = 18_000_000    # 16.8 M measured
COST_PRINT_HARD = 17_000_000    # %.766e of 2.2250738585072009e-308: 15.6 M measured
COST_PRINT_F = 12_000_000       # %.767f of the same and of 5e-324: 11.0 M and 10.7 M measured


def part9():
    """No call costs more than a bounded number of cycles.  The binary engine's work is the
    expansion itself (751 digits for 5e-324; 1,023 BCD doublings for 2^1023), so the worst case is
    a fixed, bounded number of seconds on a 1 MHz machine -- and a regression (a pass that runs
    again, a stripped-bit loop that does not) shows here before anywhere else."""
    print('[check-awknum] P9 the dearest calls stay bounded (cycles per call, 3 repetitions)')
    reps = 3
    from fractions import Fraction as Fr
    from decimal import Decimal, getcontext
    getcontext().prec = 1500
    d = Decimal(1) / Decimal(2 ** 1075)
    digs = format(d, 'e').split('e')[0].replace('.', '')
    ex = int(format(d, 'e').split('e')[1])
    cases = [('parse the overflow midpoint', 'parse 1.797693134862315807937289714e308', COST_PARSE_MAX),
             ('parse a window hit at 2^-1075', 'parse ' + digs[:30] + '1e%d' % (ex - 29), COST_PARSE_MAX),
             ('str 2^1023', 'str 8.98846567431158e+307', COST_PRINT_MAX),
             ('str 1e300', 'str 1e300', COST_PRINT_MAX),
             ('fmt 5e-324 %.330f', 'fmt 5e-324 %.330f', COST_PRINT_MAX),
             ('fmt 1e-300 %.30g', 'fmt 1e-300 %.30g', COST_PRINT_MAX)]
    h2 = open(os.path.join(HERE, 'awknum_hand2_cases.txt')).read().split('\n')
    for what, k in (('parse 255 digits at half the smallest subnormal', 19),
                    ('parse 255 digits at the sub/normal midpoint', 28),
                    ('parse 255 digits at the sub/normal midpoint, 2', 29)):
        assert len(h2[k]) > 250, what
        cases.append((what, h2[k], COST_PARSE_HARD))
    cases += [('fmt 2.2250738585072009e-308 %.766e', 'fmt 2.2250738585072009e-308 %.766e', COST_PRINT_HARD),
              ('fmt 2.2250738585072009e-308 %.767f', 'fmt 2.2250738585072009e-308 %.767f', COST_PRINT_F),
              ('fmt 5e-324 %.767f', 'fmt 5e-324 %.767f', COST_PRINT_F)]

    def run(lines):
        scr, cyc, out = harness_retry(lambda: S.session(
            ['awknumt IN OUT'], {'IN': ('\n'.join(lines) + '\n').encode()}, ['OUT'],
            chunk=100_000, max_steps=400000))
        return cyc[0]
    base = run(['parse 1'] * reps)
    for what, line, limit in cases:
        per = (run([line] * reps) - base) / reps
        good = per <= limit
        print('  %-34s %6.2f M cycles (limit %.1f M): %s' % (what, per / 1e6, limit / 1e6, 'ok' if good else 'OVER'))
        if not good:
            fail('%s costs %.2f M cycles, over %.1f M' % (what, per / 1e6, limit / 1e6))


def part8(seed):
    """The oracle is only as good as its claim to be /usr/bin/awk 20200816
    (docs/AWK.md).  Where that awk is present, replay a sample of the cases
    through it and require the oracle's text to match, byte for byte: the
    unsigned casts, inf and NaN under every flag, %d saturation, the rest of
    printf.  (glibc's printf differs on a NaN's sign and the arm64 casts of
    a negative value to unsigned; that is what the 20200816 awk does on the
    machine the oracle models.)"""
    print('[check-awknum] P8 the oracle against /usr/bin/awk')
    awk = '/usr/bin/awk'
    try:
        ver = subprocess.run([awk, '--version'], capture_output=True, text=True, timeout=20).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        ver = ''
    if '20200816' not in ver:
        print('  P8 SKIPPED: /usr/bin/awk here is %r, not the 20200816 awk the oracle models.' % (ver[:40] or 'absent'))
        print('  The oracle\'s awk-specific rules (unsigned casts, inf/NaN under flags, saturation, %F,')
        print('  number->string) are NOT checked against a real awk on this machine; this is not a pass.')
        return
    rnd = random.Random(seed ^ 0xA77)
    pool = []
    pools = {'fmt': [], 'str': [], 'parse': []}
    for name, ls in sections(seed, 1):
        if name in ('unsigned (o u x X)', 'inf and NaN (flags x width)', 'printf', 'decimal',
                    'printf-ties', 'int32', 'exact digits (> 28)', 'capacity (numfmt cap)',
                    'capacity boundary'):
            pool += [l for l in ls if l.split(' ')[0] in ('fmt', 'neg', 'sub', 'add', 'mul')]
        if name in ('exact digits (> 28)', 'number->string'):
            pools['str'] += [l for l in ls if l.startswith('str ')]
        if name in ('parse-sticky (>28 digits)', 'parse-big-midpoints', 'parse-hard'):
            pools['parse'] += [l for l in ls if l.startswith('parse ')]
    rnd.shuffle(pool)
    for k in pools:
        rnd.shuffle(pools[k])
    prog, want = [], []
    # number->string and the long literals first (they are the new rows): `print x` is awk's
    # CONVFMT/integer rule, `printf %.17g` of the literal read through strtod is our parse
    for l in pools['str'][:300]:
        t = C.toks(l)
        exp = C.expect(l)
        if exp is None or not exp.startswith('R '):
            continue
        if exp[2:] == '-0':
            continue                 # a negative zero: this awk never makes one by arithmetic (11.10)
        prog.append('print ((\"%s\")*1)' % t[1])
        want.append(exp[2:])
    for l in pools['parse'][:900]:
        t = C.toks(l)
        exp = C.expect(l)
        if exp is None or not exp.startswith('R ') or len(t) != 2:
            continue
        if not re.fullmatch(r'[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?', t[1]):
            continue                     # the consumed count is not expressible in awk
        parts = exp[2:].split(' ')
        if len(parts) != 2 or int(parts[0]) != len(t[1]) or parts[1].startswith('-0'):
            continue
        prog.append('printf(\"%%.17g\\n\", ((\"%s\")*1))' % t[1])
        want.append(parts[1])
    n_pre = len(prog)
    for l in pool:
        t = C.toks(l)
        op = t[0]
        conv = t[-1][-1]
        if conv not in 'diouxXeEfgG' or len(t[-1]) > 40:
            continue
        exp = C.expect(l)
        if exp is None or not exp.startswith('R '):
            continue
        mant = re.split('[eE]', exp[2:])[0]
        if '-' in mant and not re.search('[1-9]', mant):
            continue         # a negative zero: this awk build never makes one by arithmetic
        spec = t[-1].replace('\\', '\\\\').replace('"', '\\"')
        def num(x):          # the text through strtod, as our parser reads it
            return '((\"%s\")*1)' % x
        if op == 'fmt':
            expr = num(t[1])
        elif op == 'neg':
            expr = '-' + num(t[1])
        else:
            expr = '%s%s%s' % (num(t[1]), {'sub': '-', 'add': '+', 'mul': '*'}[op], num(t[2]))
            spec = t[3].replace('"', '\\"')
        prog.append('printf("%s\\n", %s)' % (spec, expr))
        want.append(exp[2:])
        if len(prog) >= 3500:
            break
    src = 'BEGIN {\n' + '\n'.join(prog) + '\n}\n'
    path = os.path.join(BUILD, 'awknum-oracle.awk')
    with open(path, 'w') as f:
        f.write(src)
    r = subprocess.run([awk, '-f', path], capture_output=True, text=True, timeout=300)
    got = r.stdout.split('\n')[:-1]
    bad = 0
    for i, w in enumerate(want):
        if i >= len(got) or got[i] != w:
            bad += 1
            if bad <= 8:
                print('  ORACLE DIFFERS: %s\n      awk    %r\n      oracle %r' % (
                    prog[i], got[i] if i < len(got) else '<missing>', w))
    print('  %d cases replayed through %s: %d differ (%d of them number->string and long literals)' % (
        len(want), ver, bad, n_pre))
    if bad or len(got) != len(want):
        fail('the oracle disagrees with /usr/bin/awk on %d of %d cases' % (bad, len(want)))
    # %F: C99, but this awk calls it a weird conversion; numfmt does the C99 thing by ruling
    r = subprocess.run([awk, 'BEGIN{printf("%F\\n", 1.5)}'], capture_output=True, text=True, timeout=20)
    weird = 'weird printf conversion' in (r.stderr + r.stdout)
    print('  %%F: awk says %r -- numfmt prints C99 %%F by ruling: %s' % (
        (r.stderr + r.stdout).strip()[:50], 'as recorded' if weird else 'CHANGED (this awk does %F now)'))
    if not weird:
        fail('/usr/bin/awk now supports %F: the %F ruling (AWK-NOTES 11.11) needs a look')


def judge(lines, img):
    """Run `lines` on `img`; (diverging cases, driver crashed)."""
    try:
        rows, status, got, cyc = harness_retry(lambda: run_cases(lines, img=img))
    except S.DriverHang:
        return len(lines), True
    bad = sum(1 for i, l in enumerate(lines)
              if C.expect(l) is not None and (got[i] if i < len(got) else None) != C.expect(l))
    crashed = not any(r.startswith('awknumt: done') for r in rows)
    return bad, crashed


def part7(seed):
    """The glue travels as a TAIL BLOB: appended after the restore table, the
    cooked heap starting over it, numinit() copying it into the card on a cold
    start only.  Structure first, then the proofs that nothing reads the dead
    copy and that the warm stamp can be neither falsely set nor falsely lost
    (the sh addendum's three parts: one reader; untouched until the copy;
    poison after the copy changes nothing, poison before it breaks)."""
    print('[check-awknum] P7 the glue is a tail blob the heap grows over')
    cut = open(os.path.join(BUILD, 'awknumt.cut'), 'rb').read()
    glue = open(os.path.join(BUILD, 'awknumlc.bin'), 'rb').read()
    ok = True
    if cut[9:11] != b'CK' or cut[11] != 1:
        fail('the cooked image has no CK header')
        return
    ckend = cut[12] | (cut[13] << 8)
    rows = [
        ('glue is whole pages, 1..28 of them', len(glue) % 256 == 0 and 256 <= len(glue) <= 28 * 256),
        ('the blob is the file tail', cut[-len(glue):] == glue),
        ('the heap (CKEND) starts PAST the blob', ckend == 0x0800 + len(cut)),
        ('lcblob holds (address, length, checksum), exactly once',
         cut.count(struct.pack('<HHH', ckend - len(glue), len(glue), tail_sum(glue))) == 1),
        ('segment A: its entry table is five JMPs', all(glue[3 * k] == 0x4C for k in range(5))),
        ('segment E starts on page 20 with two JMPs',
         len(glue) > 20 * 256 and glue[20 * 256] == 0x4C and glue[20 * 256 + 3] == 0x4C),
    ]
    for what, good in rows:
        print('  %-52s %s' % (what, 'ok' if good else 'FAIL'))
        if not good:
            fail('tail blob: ' + what)
    lines = random.Random(seed ^ 0xD17).sample(teeth_lines(seed, ('core', 'parse', 'uns')), 500)
    # the control and its twin: poison the dead copy AFTER the copy (changes
    # nothing: no reader) and BEFORE it (the glue is junk: red)
    # (the open site is openx(...) since the OPEN-intent work; the line after the copy loop)
    poison_after = ('        ref = openx("/usr/lib/SANE", $83)',
                    '        memset(src, $A5A5, len)\n        ref = openx("/usr/lib/SANE", $83)')
    poison_before = ('        for i = 0 to (len >> 8) - 1\n',
                     '        memset(src, $A5A5, len)\n        for i = 0 to (len >> 8) - 1\n')
    img = build_variant('poison-after', [poison_after])
    bad, crashed = judge(lines, img)
    good = not bad and not crashed
    print('  poison the dead copy AFTER the copy: %s (%d of %d cases diverge)' % (
        'green, as it must be' if good else 'RED (something reads the dead copy)', bad, len(lines)))
    if not good:
        fail('the dead low copy is read after the copy')
    warm_ok = part4(img=img, label='P7 warm respawn with a poisoned dead copy', expect_pass=True)
    if not warm_ok:
        fail('warm respawn broke when the dead copy was poisoned')
    img = build_variant('poison-before', [poison_before])
    bad, crashed = judge(lines[:60], img)
    red = bad > 0 or crashed
    print('  poison the dead copy BEFORE the copy: %s' % ('RED ok' if red else 'GREEN (teeth missing)'))
    if not red:
        fail('poisoning the blob before the copy did not turn the gate red')
    # the heap starts PAST the blob: an allocation before numinit() lands above it and cannot
    # touch it (the N0d review's memset(heapalloc(3066) + 3059, 0, 7) and the like used to run
    # over the blob).  numinit() then declines to release the heap (it would free the
    # allocation) and the blob's pages stay reserved: the run is simply correct.
    ok_lines = ['warm', 'add 0.1 0.2 %.17g', 'parse 12345', 'fmt 0.1 %.30f', 'str 1e30', 'fmt 255 %x',
                'fmt 3.25 %e', 'str 1e300']
    for vname, hit, where in (
            ('alloc-first-bytes', 'memset(heapalloc(64), 0, 64)', 'the first 64 bytes'),
            ('alloc-mid-zeros', 'memset(heapalloc(512) + 256, 0, 256)', 'bytes 256-511 zeroed'),
            ('alloc-review-1', 'memset(heapalloc(3066) + 3059, 0, 7)', 'the review: 7 zero bytes at 3059'),
            ('alloc-review-2', 'memset(heapalloc(125) + 92, 0, 33)', 'the review: 33 zero bytes at 92'),
            ('alloc-one-byte', 'memset(heapalloc(4096) + 4095, $A5, 1)', 'one byte at offset 4095')):
        img = build_variant(vname, [], driver_edits=[
            ('    r = numinit()\n', '    %s\n    r = numinit()\n' % hit)])
        bad, crashed = judge(ok_lines, img)
        scr, cyc, out = harness_retry(lambda: S.session(
            ['awknumt IN OUT'], {'IN': b'warm\n'}, [], img=img, chunk=2_000_000))
        unreleased = ' rel=0' in ' '.join(scr[0])     # numreleased(): the blob stays reserved
        good = not bad and not crashed and unreleased
        print('  an allocation before numinit() (%s): %s' % (
            where, 'above the blob, the run is right, numreleased() = 0' if good
            else 'FAIL: %d diverge, crashed=%s, unreleased=%s' % (bad, crashed, unreleased)))
        if not good:
            fail('an allocation before numinit() (%s) damaged the run' % where)
    # damage that DOES reach the blob (a stray write inside numinit, before the check) must be
    # refused by the checksum, status 6, including the damage the old mod-256 sum could not see:
    # zero-fills whose contribution cancelled, and a +d/-d pair 256 bytes apart
    stray = '        if blobsum(src, len) <> sum     // damaged (or never patched): junk, not code\n'
    damages = (
        ('zero7-3059', 'memset(src + 3059, 0, 7)'), ('zero33-92', 'memset(src + 92, 0, 33)'),
        ('zero256-256', 'memset(src + 256, 0, 256)'), ('byte-4095', '^(src + 4095) = $A5'),
        ('pair-256', '^(src + 300) = ^(src + 300) + 1\n        ^(src + 556) = ^(src + 556) - 1'),
        ('zero2-6000', 'memset(src + 6000, 0, 2)'))
    for dname, hit in damages:
        img = build_variant('stray-' + dname, [(stray, '        %s\n' % hit + stray)])
        scr, cyc, out = harness_retry(lambda: S.session(
            ['awknumt IN OUT', 'echo NC=$?'], {'IN': b'warm\n'}, [], img=img, chunk=2_000_000))
        text = ''.join(r.ljust(40) for r in scr[0]) + ''.join(r.ljust(40) for r in scr[1])
        good = 'glue missing or overwritten' in text and 'NC=6' in text
        print('  a stray write into the blob (%s): %s' % (dname, 'refused cleanly (status 6)' if good else 'FAIL: ' + text[-140:]))
        if not good:
            fail('numinit() did not refuse a damaged blob (%s)' % dname)
    # ... and without the checksum the same damage goes through: the row depends on it
    img = build_variant('no-checksum', [(stray, '        memset(src, 0, 64)\n        if 0\n')])
    try:
        scr, cyc, out = harness_retry(lambda: S.session(
            ['awknumt IN OUT', 'echo NC=$?'], {'IN': b'warm\n'}, [], img=img, chunk=2_000_000))
        text = ''.join(r.ljust(40) for r in scr[0]) + ''.join(r.ljust(40) for r in scr[1])
        refused = 'glue missing or overwritten' in text and 'NC=6' in text
    except S.DriverHang:
        refused = False
    print('  the damage with the checksum removed: %s' % (
        'GREEN (teeth missing)' if refused else 'RED ok (numinit no longer notices)'))
    if refused:
        fail('the stray-write rows do not depend on the checksum')
    # two engines at once: a tick that lands while segment E's bank is selected must come back to
    # it (K_LCBANK, docs/LANGUAGE-CARD.md; the kernel's own gate is check-lcbank).  Two awknumt
    # runs, one in the background, each minutes of exact digits, results identical to each
    # other and to the oracle.
    base = ['fmt 5e-324 %.330f', 'fmt 1e300 %.40e', 'str 8.98846567431158e+307', 'fmt 1e-300 %.330f',
            'fmt 7.257415615307994e+306 %f']
    clines = base * 12
    data = ('\n'.join(clines) + '\n').encode()
    scr, cyc, out = harness_retry(lambda: S.session(
        ['awknumt IN1 OA > /dev/null &', 'awknumt IN2 OB', 'wait', 'cmp OA OB', 'echo CMP=$?'],
        {'IN1': data, 'IN2': data}, ['OB'], chunk=2_000_000, max_steps=3000))
    got = (out['OB'] or b'').decode().split('\n')
    wrong = sum(1 for i, l in enumerate(clines) if i >= len(got) or got[i] != C.expect(l))
    cmp_ok = 'CMP=0' in ' '.join(scr[4])
    print('  two processes in the exact engine at once (ticks switch banks mid-digits): %s (%d wrong, cmp %s, %.0f M cycles)' % (
        'ok' if not wrong and cmp_ok else 'FAIL', wrong, 'identical' if cmp_ok else 'DIFFERS', sum(cyc) / 1e6))
    if wrong or not cmp_ok:
        fail('a context switch inside segment E changed the digits')
    # a false warm start: the stamp arrives set in the file image
    img = build_variant('false-warm', [('asm stampcell()#0\n        !BYTE   $00\n',
                                         'asm stampcell()#0\n        !BYTE   $5A\n')])
    bad, crashed = judge(lines[:60], img)
    red = bad > 0 or crashed
    print('  stamp already $5A in the file (a false warm start): %s' % ('RED ok' if red else 'GREEN (teeth missing)'))
    if not red:
        fail('a pre-set stamp did not turn the gate red')
    # a false cold start: the stamp lives in the copy the heap reuses
    # (the driver allocates nothing, so the variant plays the heap itself:
    # it scribbles over the dead copy once the stamp is written)
    img = build_variant('stamp-in-heap', [('    if ^stampad == WARMMAGIC\n        warmflag = 1\n',
                                           '    stampad = src\n'
                                           '    if ^stampad == WARMMAGIC\n        warmflag = 1\n'),
                                          ('        ^stampad = WARMMAGIC\n    fin\n',
                                           '        ^stampad = WARMMAGIC\n'
                                           '        memset(src, $A5A5, 64)\n    fin\n')])
    still = part4(img=img, label='P7 stamp in the reclaimed copy', expect_pass=False)
    print('  stamp inside the reclaimed copy (a false cold start): %s' % (
        'GREEN (teeth missing)' if still else 'RED ok (the scribbled copy fails its checksum: status 6)'))
    if still:
        fail('a stamp in the heap-reused copy did not turn the warm test red')


# ---------------------------------------------------------------------------
# --lint: the teeth and variants build ONLY into private directories
# ---------------------------------------------------------------------------
# build/awknum.po is a single-consumer image built by `make awknum-image` (atomically, imglock).
# A tooth or a variant that built itself through that target, or wrote onto the good image, would
# change it under every reader.  Static, host-only; it is half of `make check-awknum-static`.
# the target name, spelled so this file's own code does not contain it
_IMAGE_TARGET = 'awknum' + '-image'
LINT_FILES = ('check_awknum.py', 'awknum_session.py', 'awknum_classes.py', 'awknum_bench.py')
_WRITE_CALLS = {  # call name -> index of the DESTINATION argument
    'open': 0, 'shutil.copy': 1, 'shutil.copyfile': 1, 'shutil.copy2': 1, 'shutil.move': 1,
    'os.replace': 1, 'os.rename': 1, 'prodos.mount': 0, 'shutil.rmtree': 0,
}


def _call_name(node):
    f = node.func
    if isinstance(f, ast.Name):
        return f.id
    if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name):
        return f.value.id + '.' + f.attr
    return ''


def _names(node):
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def _consts(node):
    return {n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)}


def _writes(call):
    """The destination expression if `call` writes, else None."""
    name = _call_name(call)
    if name not in _WRITE_CALLS or len(call.args) <= _WRITE_CALLS[name]:
        return None
    if name == 'open':
        mode = call.args[1] if len(call.args) > 1 else None
        for kw in call.keywords:
            if kw.arg == 'mode':
                mode = kw.value
        if not (isinstance(mode, ast.Constant) and isinstance(mode.value, str)
                and set(mode.value) & set('wa+x')):
            return None
    if name == 'prodos.mount' and any(kw.arg == 'readonly' and isinstance(kw.value, ast.Constant)
                                      and kw.value.value is True for kw in call.keywords):
        return None
    return call.args[_WRITE_CALLS[name]]


def _is_good_image(dest):
    """Does the destination name the good image: S.IMG / IMG, or build/awknum.po?"""
    if any(isinstance(n, ast.Attribute) and n.attr == 'IMG' for n in ast.walk(dest)):
        return True
    names = _names(dest)
    if 'IMG' in names:
        return True
    return 'awknum.po' in _consts(dest) and bool(names & {'BUILD', 'ROOT'} or 'build' in _consts(dest))


def lint_source(fname, src):
    """-> problems for one file's source text."""
    bad = []
    tree = ast.parse(src)
    doc_ids = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef)) and n.body \
                and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant):
            doc_ids.add(id(n.body[0].value))
    for n in ast.walk(tree):
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in doc_ids \
                and _IMAGE_TARGET in n.value:
            bad.append('%s:%d names the shared image target in code (a tooth or variant must not build '
                       'through the shared image target)' % (fname, n.lineno))
        if isinstance(n, ast.Call):
            dest = _writes(n)
            if dest is not None and _is_good_image(dest):
                bad.append('%s:%d writes to the good image (%s): %s' % (
                    fname, n.lineno, _call_name(n), ast.unparse(dest)))
    for fn in [x for x in ast.walk(tree) if isinstance(x, ast.FunctionDef)
               and x.name == 'build_variant']:
        taint = set()
        for st in ast.walk(fn):
            if isinstance(st, ast.Assign) and len(st.targets) == 1 \
                    and isinstance(st.targets[0], ast.Name) and st.targets[0].id == 'd':
                if 'awknum-teeth' not in _consts(st.value):
                    bad.append("%s:%d build_variant's directory is not under build/awknum-teeth"
                               % (fname, st.lineno))
                taint.add('d')
        grew = True
        while grew:
            grew = False
            for st in ast.walk(fn):
                if isinstance(st, ast.Assign) and len(st.targets) == 1 \
                        and isinstance(st.targets[0], ast.Name) and st.targets[0].id not in taint \
                        and _names(st.value) & taint:
                    taint.add(st.targets[0].id)
                    grew = True
        if 'd' not in taint:
            bad.append('%s: build_variant has no private directory `d`' % fname)
        for c in ast.walk(fn):
            if isinstance(c, ast.Call):
                dest = _writes(c)
                if dest is not None and not (_names(dest) & taint):
                    bad.append('%s:%d build_variant writes outside its private directory (%s): %s'
                               % (fname, c.lineno, _call_name(c), ast.unparse(dest)))
    return bad


# Two of the linted files are development tools the published tree does not carry.  There, and
# only there, their absence is not a finding: the published tree is the one with no gates.mk
# beside the Makefile (`make public-tree` refuses to leave one), so in the tree that has it a
# missing file is still red.
LINT_UNPUBLISHED = ('awknum_classes.py', 'awknum_bench.py')
_PUBLISHED = not os.path.exists(os.path.join(os.path.dirname(HERE), 'gates.mk'))


def lint_files():
    return [f for f in LINT_FILES
            if not (_PUBLISHED and f in LINT_UNPUBLISHED
                    and not os.path.exists(os.path.join(HERE, f)))]


def lint():
    bad = []
    for f in lint_files():
        path = os.path.join(HERE, f)
        try:
            bad += lint_source(f, open(path).read())
        except (OSError, SyntaxError) as e:
            bad.append('%s: %s' % (f, e))
    return bad


_LINT_GOOD = (
    "import shutil, os\n"
    "def build_variant(name):\n"
    "    d = os.path.join(BUILD, 'awknum-teeth', name)\n"
    "    img = os.path.join(d, 'awknum.po')\n"
    "    shutil.copyfile(os.path.join(BUILD, 'play.po'), img)\n"
    "    prodos.mount(img)\n"
    "    return img\n"
    "def read_good():\n"
    "    prodos.mount(S.IMG, readonly=True)\n"
    "    return open(S.IMG, 'rb').read()\n")
_LINT_PLANTS = (
    ('a variant built via make on the shared image target',
     _LINT_GOOD + "def v():\n    sh(['make', '" + _IMAGE_TARGET + "'])\n"),
    ('a copy onto S.IMG', _LINT_GOOD + "def v():\n    shutil.copyfile(x, S.IMG)\n"),
    ('open(S.IMG, "wb")', _LINT_GOOD + "def v():\n    open(S.IMG, 'wb').write(b'')\n"),
    ('a writable mount of the good image', _LINT_GOOD + "def v():\n    prodos.mount(S.IMG)\n"),
    ('build_variant copying onto build/awknum.po',
     _LINT_GOOD.replace("shutil.copyfile(os.path.join(BUILD, 'play.po'), img)",
                        "shutil.copyfile(os.path.join(BUILD, 'play.po'), "
                        "os.path.join(BUILD, 'awknum.po'))")),
    ('build_variant writing outside its directory',
     _LINT_GOOD.replace("prodos.mount(img)", "prodos.mount(os.path.join(BUILD, 'x.po'))")),
    ('build_variant with a directory outside awknum-teeth',
     _LINT_GOOD.replace("'awknum-teeth'", "'elsewhere'")),
)


def lint_selftest():
    bad = []
    if lint_source('control', _LINT_GOOD):
        bad.append('the control source is red: %s' % lint_source('control', _LINT_GOOD))
    for label, src in _LINT_PLANTS:
        if not lint_source('plant', src):
            bad.append('planted red not caught: %s' % label)
    return bad


def timed(label, fn, *args):
    t0 = time.time()
    try:
        return fn(*args)
    finally:
        print('[check-awknum] %s wall %ds' % (label, round(time.time() - t0)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--scale', type=int, default=1)
    ap.add_argument('--seed', type=int, default=20261021)
    ap.add_argument('--no-teeth', action='store_true')
    ap.add_argument('--teeth-only', action='store_true')
    ap.add_argument('--only', default='')
    ap.add_argument('--lint', action='store_true',
                    help='static: teeth and variants build only into private directories')
    ap.add_argument('--jobs', type=int, default=int(os.environ.get('AWKNUM_JOBS', '3')),
                    help='teeth run this many at a time (separate processes)')
    ap.add_argument('--tooth', default='', help=argparse.SUPPRESS)
    a = ap.parse_args()
    if a.tooth:
        try:
            red, bad, n, crashed = run_tooth(a.seed, a.tooth)
        except HarnessError as e:
            print('TOOTH\t%s\tERROR\t0\t0\t0\t%s' % (a.tooth, e))
            return 2
        print('TOOTH\t%s\t%s\t%d\t%d\t%d' % (a.tooth, 'RED' if red else 'GREEN', bad, n, int(crashed)))
        return 0
    if a.lint:
        bad = lint_selftest() + lint()
        for b in bad:
            print('[check-awknum] LINT FAIL: %s' % b)
        if bad:
            return 1
        print('[check-awknum] LINT PASS: %d files; %d planted reds caught (a variant via the '
              'shared image target, writes onto the good image, build_variant outside its directory)'
              % (len(lint_files()), len(_LINT_PLANTS)))
        return 0
    only = set(a.only.split(',')) if a.only else None
    t_start = time.time()

    def want(p):
        return only is None or p in only

    if not a.teeth_only:
        if want('p0'):
            timed('P0', part0)
        if want('p1'):
            timed('P1', part1, a.seed, a.scale)
        if want('p3'):
            timed('P3', part3)
        if want('p4'):
            timed('P4', part4)
    if not a.no_teeth and want('p5'):
        timed('P5', part5, a.seed, a.jobs)
    if not a.teeth_only and want('p6'):
        timed('P6', part6)
    if not a.no_teeth and want('p7'):
        timed('P7', part7, a.seed)
    if not a.teeth_only and want('p8'):
        timed('P8', part8, a.seed)
    if not a.teeth_only and want('p9'):
        timed('P9', part9)
    print('[check-awknum] total wall %ds' % round(time.time() - t_start))
    if FAILS:
        print('[check-awknum] FAIL (%d)' % len(FAILS))
        for f in FAILS:
            print('  - ' + f)
        return 1
    print('[check-awknum] PASS')
    return 0


if __name__ == '__main__':
    sys.exit(main())
