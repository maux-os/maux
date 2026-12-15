#!/usr/bin/env python3
"""EGREP B1 design r2: the INDEPENDENT oracle (review item H3 / architect R3).

Shares NO code with egrep_ref.py: a different parser (tokenise first, then precedence-climb over the token list),
its own accept/refuse decisions written from the take/refuse table of EGREP-NOTES 5.1, an AST evaluated by
position sets (no backtracking, no program), and a translation of the accepted subset to Python `re`
(Boolean match existence is the same under leftmost-first and leftmost-longest for a regular language).
Booleans from here are the expected values of the gates; GNU/BSD are differential diagnostics only (R13)."""
import re
import signal
import sys

PY_VERSION = '%d.%d.%d' % sys.version_info[:3]


class Bad(Exception):
    pass


_ALPHA = set(range(65, 91)) | set(range(97, 123))
_DIGIT = set(range(48, 58))
POSIX = {
    'alpha': _ALPHA, 'digit': _DIGIT, 'alnum': _ALPHA | _DIGIT, 'lower': set(range(97, 123)),
    'upper': set(range(65, 91)), 'space': {9, 10, 11, 12, 13, 32}, 'blank': {9, 32},
    'cntrl': set(range(32)) | {127}, 'print': set(range(32, 127)), 'graph': set(range(33, 127)),
    'punct': {c for c in range(33, 127) if c not in _ALPHA and c not in _DIGIT},
    'xdigit': _DIGIT | set(range(65, 71)) | set(range(97, 103)),
}
EVERY = set(range(128))
WORDSET = _ALPHA | _DIGIT | {95}
SPACESET = POSIX['space']


def casefold_set(s):
    r = set(s)
    for c in s:
        if 65 <= c <= 90:
            r.add(c + 32)
        if 97 <= c <= 122:
            r.add(c - 32)
    return r


# ------------------------------------------------------------------ tokeniser
def tokenise(text, icase):
    s = [ord(c) & 0x7F for c in text]
    n = len(s)
    i = 0
    out = []

    def lit(c):
        if icase and (65 <= c <= 90 or 97 <= c <= 122):
            out.append(('set', frozenset(casefold_set({c}))))
        else:
            out.append(('lit', c))

    try:
        _tok_loop(s, n, out, lit, icase)
    except Bad as e:
        out.append(('err', str(e)))
    return out


def _tok_loop(s, n, out, lit, icase):
    i = 0
    while i < n:
        c = s[i]
        i += 1
        ch = chr(c)
        if ch == '\\':
            if i >= n:
                raise Bad('trailing backslash')
            d = chr(s[i]); i += 1
            if d in '<>bB':
                out.append(('wb', d))
            elif d in 'wWsS':
                base = {'w': WORDSET, 'W': EVERY - WORDSET, 's': SPACESET, 'S': EVERY - SPACESET}[d]
                out.append(('set', frozenset(casefold_set(base) if icase else base)))
            elif d.isdigit():
                raise Bad('backreferences are not supported (use pcregrep)')
            elif d.isalpha():
                raise Bad('unknown escape')
            else:
                lit(ord(d))
        elif ch == '[':
            neg = i < n and s[i] == ord('^')
            if neg:
                i += 1
            members = set()
            first = True
            closed = False
            while i < n:
                x = s[i]; i += 1
                if x == ord(']') and not first:
                    closed = True
                    break
                first = False
                if x == ord('[') and i < n and chr(s[i]) in ':=.':
                    k = chr(s[i])
                    j = i + 1
                    while j + 1 < n and not (chr(s[j]) == k and chr(s[j + 1]) == ']'):
                        j += 1
                    if j + 1 >= n:
                        raise Bad('unterminated bracket expression')
                    name = ''.join(chr(t) for t in s[i + 1:j])
                    i = j + 2
                    if k == ':':
                        if name not in POSIX:
                            raise Bad('unknown character class')
                        members |= POSIX[name]
                    else:
                        if len(name) != 1:
                            raise Bad('invalid collating element')
                        members.add(ord(name))
                    continue
                if i + 1 < n and s[i] == ord('-') and s[i + 1] != ord(']'):
                    hi = s[i + 1]; i += 2
                    if hi < x:
                        raise Bad('invalid range in bracket expression')
                    members |= set(range(x, hi + 1))
                else:
                    members.add(x)
            if not closed:
                raise Bad('unterminated bracket expression')
            if icase:
                members = casefold_set(members)
            if neg:
                members = EVERY - members
            out.append(('set', frozenset(members)))
        elif ch == '{':
            if i < n and (chr(s[i]).isdigit() or s[i] == ord(',')):
                m = re.match(r'(\d*)(?:(,)(\d*))?', ''.join(chr(t) for t in s[i:]))
                lo_s, comma, hi_s = m.group(1), m.group(2), m.group(3)
                j = i + m.end()
                if lo_s == '':
                    raise Bad('invalid interval')
                if comma and hi_s == '' and j >= n:
                    raise Bad('interval not terminated')
                if j >= n:
                    raise Bad('interval not terminated')
                if s[j] != ord('}'):
                    raise Bad('invalid interval')
                lo = int(lo_s)
                hi = lo if not comma else (None if hi_s == '' else int(hi_s))
                if comma and hi_s == '' :
                    hi = None
                if lo > 255 or (hi is not None and hi > 255):
                    raise Bad('repeat count too large (max 255)')
                if hi is not None and hi < lo:
                    raise Bad('invalid interval')
                i = j + 1
                out.append(('rep', lo, hi))
            else:
                lit(c)
        elif ch == '*':
            out.append(('rep', 0, None))
        elif ch == '+':
            out.append(('rep', 1, None))
        elif ch == '?':
            out.append(('rep', 0, 1))
        elif ch == '|':
            out.append(('bar',))
        elif ch == '(':
            out.append(('lp',))
        elif ch == ')':
            out.append(('rp',))
        elif ch == '.':
            out.append(('any',))
        elif ch == '^':
            out.append(('as', 'bol'))
        elif ch == '$':
            out.append(('as', 'eol'))
        else:
            lit(c)


# ------------------------------------------------------------------ parser over the token list
def parse_tokens(toks, whole_empty, group_limit=12):
    pos = [0]

    def at(k=0):
        j = pos[0] + k
        return toks[j] if j < len(toks) else None

    def expr(depth, empty_ok):
        terms = []
        while True:
            t = term(depth)
            if t == ('empty',):                       # an empty branch, judged where it ends (left to right)
                if depth > 0 and at() is None:
                    raise Bad('unmatched (')
                if not (empty_ok and not terms and at() is None):
                    raise Bad('empty alternative')
            terms.append(t)
            if at() and at()[0] == 'bar':
                pos[0] += 1
                continue
            break
        if depth > 0 and at() is None:
            raise Bad('unmatched (')
        return terms[0] if len(terms) == 1 else ('alt', terms)

    def term(depth):
        items = []
        while True:
            t = at()
            if t is None or t[0] == 'bar' or (t[0] == 'rp' and depth > 0):
                break
            if t[0] == 'err':
                raise Bad(t[1])
            items.append(factor(depth))
        if not items:
            return ('empty',)
        return items[0] if len(items) == 1 else ('seq', items)

    def factor(depth):
        t = at()
        if t[0] == 'rep':
            raise Bad('repetition operator operand invalid')
        node, kind = primary(depth)
        n = at()
        if n and n[0] == 'err':
            raise Bad(n[1])
        if n and n[0] == 'rep':
            if kind == 'assert':
                raise Bad('repetition operator operand invalid')
            pos[0] += 1
            node = ('rep', node, n[1], n[2])
            n2 = at()
            if n2 and n2[0] == 'err':
                raise Bad(n2[1])
            if n2 and n2[0] == 'rep':
                raise Bad('nested repetition operators')
        return node

    def primary(depth):
        t = at()
        pos[0] += 1
        k = t[0]
        if k == 'lit':
            return ('set', frozenset([t[1]])), 'atom'
        if k == 'set':
            return ('set', t[1]), 'atom'
        if k == 'any':
            return ('set', frozenset(EVERY)), 'atom'
        if k == 'as':
            return ('assert', t[1]), 'assert'
        if k == 'wb':
            return ('assert', {'<': 'wbeg', '>': 'wend', 'b': 'wordb', 'B': 'nwordb'}[t[1]]), 'assert'
        if k == 'rp':                                   # lone ')' at depth 0 is an ordinary character
            return ('set', frozenset([ord(')')])), 'atom'
        if k == 'lp':
            if depth >= group_limit:
                raise Bad('groups nested too deeply')
            if at() and at()[0] == 'rp':
                pos[0] += 1
                return ('seq', []), 'group'
            e = expr(depth + 1, False)
            if not (at() and at()[0] == 'rp'):
                raise Bad('unmatched (')
            pos[0] += 1
            return e, 'group'
        raise AssertionError(t)

    e = expr(0, whole_empty)
    if pos[0] != len(toks):
        raise Bad('syntax')
    return e


def parse(text, icase=False):
    toks = tokenise(text, icase)
    return parse_tokens(toks, whole_empty=(text == ''))


def parse_set(patterns, icase=False, x=False):
    asts = [parse(p, icase) for p in patterns]
    a = asts[0] if len(asts) == 1 else ('alt', asts)
    if x:
        a = ('seq', [('assert', 'bol'), a, ('assert', 'eol')])
    return a


# ------------------------------------------------------------------ evaluation (position sets)
def isword(c):
    return c in WORDSET


def matches(ast, line):
    """line: list of 7-bit ints. Search semantics: does any substring match?"""
    n = len(line)

    def ends(node, S):
        k = node[0]
        if k == 'empty':
            return set(S)
        if k == 'set':
            return {s + 1 for s in S if s < n and line[s] in node[1]}
        if k == 'assert':
            out = set()
            for s in S:
                b = s > 0 and isword(line[s - 1])
                a = s < n and isword(line[s])
                ok = {'bol': s == 0, 'eol': s == n, 'wordb': b != a, 'nwordb': b == a,
                      'wbeg': (not b) and a, 'wend': b and not a}[node[1]]
                if ok:
                    out.add(s)
            return out
        if k == 'seq':
            for x in node[1]:
                S = ends(x, S)
            return S
        if k == 'alt':
            out = set()
            for x in node[1]:
                out |= ends(x, S)
            return out
        if k == 'rep':
            _, x, lo, hi = node
            cur = set(S)
            for _ in range(lo):
                cur = ends(x, cur)
            acc = set(cur)
            if hi is None:
                fr = cur
                while fr:
                    nx = ends(x, fr) - acc
                    acc |= nx
                    fr = nx
            else:
                for _ in range(hi - lo):
                    cur = ends(x, cur)
                    acc |= cur
            return acc
        raise AssertionError(k)
    return bool(ends(ast, set(range(n + 1))))


# ------------------------------------------------------------------ translation to Python re
def to_re(node):
    k = node[0]
    if k == 'empty':
        return '(?:)'
    if k == 'set':
        m = sorted(node[1])
        if len(m) == 128:
            return '[\\x00-\\x7f]'
        if len(m) == 1:
            return re.escape(chr(m[0]))
        if not m:
            return '(?!)'
        return '[' + ''.join('\\x%02x' % c for c in m) + ']'
    if k == 'assert':
        return {'bol': '\\A', 'eol': '\\Z', 'wordb': '\\b', 'nwordb': '\\B',
                'wbeg': '(?<!\\w)(?=\\w)', 'wend': '(?<=\\w)(?!\\w)'}[node[1]]
    if k == 'seq':
        return '(?:' + ''.join(to_re(x) for x in node[1]) + ')'
    if k == 'alt':
        return '(?:' + '|'.join(to_re(x) for x in node[1]) + ')'
    if k == 'rep':
        _, x, lo, hi = node
        q = '{%d,%s}' % (lo, '' if hi is None else hi)
        return '(?:' + to_re(x) + ')' + q
    raise AssertionError(k)


class _T(Exception):
    pass


def _alarm(*a):
    raise _T()


def re_matches(ast, line, seconds=2):
    """-> True / False / None (Python re timed out: catastrophic nesting; the position-set oracle stands alone)."""
    text = ''.join(chr(c) for c in line)
    cre = re.compile(to_re(ast), re.ASCII)
    old = signal.signal(signal.SIGALRM, _alarm)
    signal.alarm(seconds)
    try:
        return cre.search(text) is not None
    except _T:
        return None
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old)
