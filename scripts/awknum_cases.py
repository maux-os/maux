"""awknum_cases.py -- case generators and the host oracle for check-awknum.

The oracle is the host's IEEE binary64 (Python floats, whose strtod and
printf are correctly rounded and C-compatible).  Every case is one line
of the AWKNUMT protocol (src/test/awk/awknumt.pla); `expect(line)`
returns the line the machine must print, or None for a case the oracle
does not model.

Operands are written as decimal strings, so the machine's parser is part
of every case.  The int-path probes (`xadd`...) predict whether the
result cell is a tagged int32 ("I") or an SANE extended number ("X").
"""
import math
import random
import re
import struct

INT_MIN, INT_MAX = -2**31, 2**31 - 1

NUM_RE = re.compile(r'^[ \t\n\v\f\r]*([+-]?)(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?')


def strtod(s):
    """awk's string->number, decimal only. Returns (value, consumed)."""
    m = NUM_RE.match(s)
    if not m:
        return 0.0, 0
    txt = m.group(0).strip(' \t\n\v\f\r')
    # a lone 'e' with no digits is not consumed by the regex already
    return float(txt), m.end()


def is_int_cell(tok):
    """Would the machine's parser make a tagged int32 of this token?"""
    if not re.fullmatch(r'[ ]*[+-]?\d+', tok):
        return False
    v = int(tok)
    if tok.strip().startswith('-') and v == 0:
        return False
    return -INT_MAX <= v <= INT_MAX


def sat64(n):
    return max(min(n, 2**63 - 1), -2**63)


_FLAGRE = re.compile(r'^%([-+ #0]*)(\d*)(?:\.(\d*))?([diouxXeEfFgG])$')


def fmt_int(spec, n):
    """C printf %d: Python's own % ignores C's rule that a precision
    cancels the 0 flag, so the integer conversion is spelled out."""
    m = _FLAGRE.match(spec)
    flags, width, prec = m.group(1), int(m.group(2) or 0), m.group(3)
    digits = str(abs(n))
    if prec is not None:
        p = int(prec or 0)
        digits = '' if (p == 0 and n == 0) else digits.zfill(p)
    sign = '-' if n < 0 else ('+' if '+' in flags else (' ' if ' ' in flags else ''))
    body = sign + digits
    if len(body) < width:
        pad = width - len(body)
        if '-' in flags:
            body += ' ' * pad
        elif '0' in flags and prec is None:
            body = sign + '0' * pad + digits
        else:
            body = ' ' * pad + body
    return body


VALID_CONV = 'diouxXeEfFgG'


def _spec(spec):
    m = _FLAGRE.match(spec)
    flags, width, prec = m.group(1), int(m.group(2) or 0), m.group(3)
    return flags, width, (None if prec is None else int(prec or 0)), spec[-1]


def finish(prefix, body, flags, width, zero_fill):
    """Pad prefix+body to the field width: left-justified, zero filled
    between prefix and body, or right-justified with spaces."""
    pad = width - len(prefix) - len(body)
    if pad <= 0:
        return prefix + body
    if '-' in flags:
        return prefix + body + ' ' * pad
    if zero_fill:
        return prefix + '0' * pad + body
    return ' ' * pad + prefix + body


def fmt_special(spec, v):
    """C printf of an infinity or NaN under e E f F g G.  The oracle is
    /usr/bin/awk 20200816 (docs/AWK.md): the '0' flag is ignored (Python's
    own % zero-fills '00inf'), a NaN never carries a sign (awk prints 'nan'
    for %+f and '% f'), an infinity takes '-', '+' or ' '.  glibc's
    printf differs on the NaN sign."""
    flags, width, _, conv = _spec(spec)
    if math.isnan(v):
        sign, body = '', 'nan'
    else:
        sign = '-' if v < 0 else ('+' if '+' in flags else (' ' if ' ' in flags else ''))
        body = 'inf'
    if conv in 'EFG':
        body = body.upper()
    return finish(sign, body, flags, width, False)


def to_u64(v):
    """awk's (uintmax_t) cast on the oracle machine (arm64 fcvtzu): NaN and
    every negative value are 0, a value past 2^64 saturates, a fraction
    truncates."""
    if math.isnan(v) or v < 0:
        return 0
    if v >= 2.0**64:
        return 2**64 - 1
    return int(v)


def fmt_uns(spec, n):
    """C printf %o %u %x %X of a uint64: '+' and ' ' are ignored, a
    precision is a minimum digit count (0 with value 0 prints nothing), '#'
    adds 0x/0X for a nonzero value or a leading 0 for %o."""
    flags, width, prec, conv = _spec(spec)
    digits = {'u': '%d', 'o': '%o', 'x': '%x', 'X': '%X'}[conv] % n
    if prec is not None:
        digits = '' if (prec == 0 and n == 0) else digits.zfill(prec)
    prefix = ''
    if '#' in flags:
        if conv in 'xX' and n != 0:
            prefix = '0' + conv
        elif conv == 'o' and not digits.startswith('0'):
            digits = '0' + digits
    return finish(prefix, digits, flags, width, '0' in flags and prec is None)


def fmt(spec, v):
    """C printf of one double: d/i via the int64 cast (saturated), o u x X
    via the uint64 cast, inf and NaN by hand, the rest through Python's %
    (correctly rounded, C-compatible).  None: an unsupported conversion
    (numfmt refuses it)."""
    conv = spec[-1]
    if conv not in VALID_CONV:
        return None
    if conv in 'di':
        if math.isnan(v):
            return fmt_int(spec, 0)
        if math.isinf(v):
            return fmt_int(spec, 2**63 - 1 if v > 0 else -2**63)
        return fmt_int(spec, sat64(int(v)))
    if conv in 'ouxX':
        return fmt_uns(spec, to_u64(v))
    if math.isnan(v) or math.isinf(v):
        return fmt_special(spec, v)
    return spec % v


def trunc(v):
    if math.isinf(v) or math.isnan(v):
        return v
    t = float(int(v))
    if t == 0 and math.copysign(1.0, v) < 0:
        return -0.0
    return t


def clamp32(v):
    if math.isnan(v):
        return 0
    if math.isinf(v):
        return INT_MAX if v > 0 else INT_MIN
    n = int(v)
    return max(min(n, INT_MAX), INT_MIN)


def s16(x):
    x &= 0xFFFF
    return x - 65536 if x >= 32768 else x


def numstr(v):
    return fmt('%.30g', v) if math.modf(v)[0] == 0 else fmt('%.6g', v)


def enc(s):
    """Encode one protocol token: space -> _, tab -> ~, empty -> @."""
    if s == '':
        return '@'
    return s.replace(' ', '_').replace('\t', '~')


def dec(s):
    if s == '@':
        return ''
    return s.replace('_', ' ').replace('~', '\t')


def toks(line):
    return [dec(x) for x in line.split(' ')]


def expect(line):
    try:
        return _expect(line)
    except (OverflowError, ValueError):
        return None          # inf/nan into an integer conversion, fmod(inf, x)


def capped(text):
    """The driver's buffer holds FBCAP bytes; numfmt refuses (-1) a longer
    result and the driver prints E 9; an unsupported conversion is -2, E 10."""
    if text is None:
        return 'E 10'
    return 'E 9' if len(text) > FBCAP else 'R ' + text


def fmod(a, b):
    try:
        return math.fmod(a, b)
    except ValueError:
        return float('nan')


def sqrt(a):
    return math.sqrt(a) if a >= 0 else float('nan')


FBCAP = 1100          # the driver's output buffer (awknumt.pla FBCAP)


def _expect(line):
    t = toks(line)
    op = t[0]
    if op[0] == 'q' and op[1:] in ('add', 'sub', 'mul', 'div', 'mod', 'cmp', 'neg', 'trunc', 'fmt'):
        # operands forced to int32 cells (numtoi -> numset): their value is
        # the truncated, clamped int
        n = 3 if op[1:] in ('add', 'sub', 'mul', 'div', 'mod', 'cmp') else 2
        for i in range(1, n):
            t[i] = str(clamp32(strtod(t[i])[0]))
        return _expect(' '.join([op[1:]] + [enc(x) for x in t[1:]]))
    if op in ('add', 'sub', 'mul', 'div', 'mod'):
        a, _ = strtod(t[1])
        b, _ = strtod(t[2])
        if op == 'div' or op == 'mod':
            if b == 0:
                return 'E 1'
        r = {'add': lambda: a + b, 'sub': lambda: a - b, 'mul': lambda: a * b,
             'div': lambda: a / b, 'mod': lambda: fmod(a, b)}[op]()
        return capped(fmt(t[3], r))
    if op in ('neg', 'trunc', 'sqrt', 'fmt'):
        a, _ = strtod(t[1])
        r = {'neg': lambda: -a, 'trunc': lambda: trunc(a),
             'sqrt': lambda: sqrt(a), 'fmt': lambda: a}[op]()
        return capped(fmt(t[2], r))
    if op == 'str':
        a, _ = strtod(t[1])
        return 'R ' + numstr(a)
    if op == 'cmp':
        a, _ = strtod(t[1])
        b, _ = strtod(t[2])
        return 'R %d' % ((a > b) - (a < b))
    if op == 'rtrip':
        a, _ = strtod(t[1])
        return 'R %d' % clamp32(a)
    if op in ('parse', 'hparse'):
        a, n = strtod(t[1])
        return 'R %d %s' % (n, fmt('%.17g', a))
    if op == 'toi':
        a, _ = strtod(t[1])
        n = clamp32(a)
        return 'R %d %d' % (s16(n >> 16), s16(n))
    if op in ('xadd', 'xsub', 'xmul', 'xdiv', 'xmod'):
        if not (is_int_cell(t[1]) and is_int_cell(t[2])):
            return 'R X'
        a, b = int(t[1]), int(t[2])
        if op == 'xadd':
            r = a + b
        elif op == 'xsub':
            r = a - b
        elif op == 'xmul':
            r = a * b
            if r == 0 and (a < 0 or b < 0):
                return 'R X'
        elif op == 'xdiv':
            if b == 0:
                return 'R E'
            if a % b != 0:
                return 'R X'
            r = a // b
            if r == 0 and b < 0:
                return 'R X'
        else:
            if b == 0:
                return 'R E'
            r = int(math.fmod(a, b))
            if r == 0 and a < 0:
                return 'R X'
        return 'R I' if INT_MIN <= r <= INT_MAX else 'R X'
    return None


# ---------------------------------------------------------------- generators

def rand_double(rnd, kind):
    if kind == 'int':
        return float(rnd.randint(-10**6, 10**6))
    if kind == 'money':
        return round(rnd.uniform(-1e4, 1e4), 2)
    if kind == 'dec':
        return round(rnd.uniform(-1e4, 1e4), rnd.randint(0, 6))
    if kind == 'scaled':
        return rnd.uniform(-1, 1) * 10 ** rnd.randint(-12, 15)
    if kind == 'bits':
        return struct.unpack('<d', struct.pack(
            '<Q', rnd.getrandbits(64) & ~(0x7FF << 52) | (rnd.randint(1000, 1100) << 52)))[0]
    raise ValueError(kind)


def lit(v):
    """A decimal literal for the double v that round-trips (repr)."""
    s = repr(float(v))
    if s.endswith('.0'):
        s = s[:-2]
    return s


def gen_arith(rnd, n, kinds, ops=('add', 'sub', 'mul', 'div'), fmts=('%.17g',)):
    out = []
    for _ in range(n):
        ka, kb = rnd.choice(kinds), rnd.choice(kinds)
        a, b = rand_double(rnd, ka), rand_double(rnd, kb)
        op = rnd.choice(ops)
        out.append('%s %s %s %s' % (op, lit(a), lit(b), rnd.choice(fmts)))
    return out


def gen_int32(rnd, n):
    """Int-cell operands incl. the int32 edges, every operator."""
    edges = [0, 1, -1, 2, -2, 3, 7, 10, 255, 65535, 65536, 46340, 46341,
             -46340, -46341, 2**31 - 1, -2**31 + 1, 2**31 - 2, 1000000,
             -1000000, 99999, 2**30, -2**30, 1073741823, 2147483646]
    out = []
    for _ in range(n):
        def pick():
            r = rnd.random()
            if r < 0.4:
                return rnd.choice(edges)
            if r < 0.7:
                return rnd.randint(-2**31 + 1, 2**31 - 1)
            return rnd.randint(-100000, 100000)
        a, b = pick(), pick()
        op = rnd.choice(('add', 'sub', 'mul', 'div', 'mod'))
        out.append('%s %d %d %s' % (op, a, b, rnd.choice(('%d', '%.17g', '%.6g'))))
        out.append('x%s %d %d' % ({'add': 'add', 'sub': 'sub', 'mul': 'mul',
                                   'div': 'div', 'mod': 'mod'}[op], a, b))
    return out


FLAGS = ['', '-', '+', ' ', '0', '#', '-+', '+0', ' 0', '#0', '-#']


def gen_format(rnd, n):
    out = []
    for _ in range(n):
        kind = rnd.choice(('int', 'money', 'dec', 'scaled', 'bits', 'edge'))
        if kind == 'edge':
            v = rnd.choice([0.0, -0.0, 0.5, -0.5, 1.5, 2.5, 0.05, 0.005, 9.995,
                            99999.95, 999999.5, 0.0001, 0.00001234, 1e15, 1e16,
                            123456789.0, 1e-5, 5e-5, 0.1, 100.0, 1e21 / 7])
        else:
            v = rand_double(rnd, kind)
        conv = rnd.choice('dfeEgGdfeg')
        flags = rnd.choice(FLAGS)
        width = rnd.choice(['', '', '5', '10', '14', '24'])
        prec = rnd.choice(['', '', '.0', '.1', '.2', '.3', '.6', '.10', '.15', '.17'])
        spec = '%' + flags + width + prec + conv
        out.append('fmt %s %s' % (lit(v), enc(spec)))
    return out


PARSE_STRINGS = [
    '0', '-0', '+0', '00', '007', '12', '-12', '+12', '2147483647', '2147483648',
    '-2147483647', '-2147483648', '4294967296', '9999999999', '12345678901',
    '1.', '.5', '-.5', '+.5', '0.', '.', '-', '+', 'e5', '.e5', '1e', '1e+', '1e5',
    '1E5', '1e+5', '1e-5', '1.5e3', '1.5E+3x', '12abc', 'abc', '', '  42', '\t7',
    '   -3.25  ', '3.14159', '0.1', '0.5', '1e300', '1e-300', '123456789012345678',
    '1234567890123456789012345678', '0.000001', '100000000000000000000',
    '1.7976931348623157e308', '2.2250738585072014e-308', '5e-324', '4.9e-324',
    '1e22', '1e23', '9007199254740993', '0.30000000000000004', '--5', '+-5', '1..2',
    '1.2.3', '1e5e5', '-0.0', '-0e0', '1e0', '000.000', '00012.5000',
]


def gen_parse():
    return ['parse ' + enc(s) for s in PARSE_STRINGS]
