#!/usr/bin/env python3
"""EGREP B1 design r2: the REFERENCE MODEL is the SPEC of the native egrep (EGREP-B1-DESIGN r2).

It is COMPLETE in the sense review item H3 asked for:
  * every accepted/refused syntax of EGREP-NOTES 5.1 (whole-empty pattern, lone ')', -i, -x, multi-pattern,
    word boundaries, intervals, brackets), with the exact diagnostic text;
  * the EXACT BYTE EMITTER the native compiler must reproduce: single pass, insert-at-atom, copy for counts,
    relative signed 16-bit offsets, post-pass ordinals / mark slots / bounds;
  * the INVARIANT that makes 'relative offsets need no patching' true (R2) ASSERTED on every insertion;
  * an interpreter over the BYTES: plain mode (marks active), memo redo (marks inert, run rules R1/R2,
    one map for all starts), K trigger, plain stack-full trigger, memo-mode assertions for stack height and steps.
It does NOT import egrep_oracle.py: the independent oracle shares no code with this file."""
import sys

# ------------------------------------------------------------------ program format
MATCH, CHAR, CHARI, ANY, CLASS, SPLIT, SPLITB, JMP, BOL, EOL, WORDB, NWORDB, WBEG, WEND, MARK, LOOP, \
    RSTAR, RPLUS, FAIL = range(19)
NAMES = 'MATCH CHAR CHARI ANY CLASS SPLIT SPLITB JMP BOL EOL WORDB NWORDB WBEG WEND MARK LOOP RSTAR RPLUS FAIL'.split()
LEN = {MATCH: 1, CHAR: 2, CHARI: 2, ANY: 1, CLASS: 2, SPLIT: 4, SPLITB: 4, JMP: 3, BOL: 1, EOL: 1, WORDB: 1,
       NWORDB: 1, WBEG: 1, WEND: 1, MARK: 2, LOOP: 5, RSTAR: 2, RPLUS: 2, FAIL: 1}
ATOMS = (CHAR, CHARI, ANY, CLASS)
MEMO_OPS = (SPLIT, SPLITB, LOOP, RSTAR, RPLUS)

PROGMAX = 4096
CLASSMAX = 16
NESTMAX = 12
MARKMAX = 16
ORDMAX = 255
K_STEPS = 2000
STEP_LIMIT = 1 << 24
REC = 5                      # bytes per backtrack record
LINEMAX = 255


class Refuse(Exception):
    """A pattern the tool refuses: .args[0] is the exact text after 'egrep: '."""


def ilen(p, a):
    op = p[a]
    return LEN[op] + (LEN[p[a + LEN[op]]] if op in (RSTAR, RPLUS) else 0)


def insns(p):
    a = 0
    while a < len(p):
        yield a
        a += ilen(p, a)


def s16(p, a):
    v = p[a] | (p[a + 1] << 8)
    return v - 65536 if v & 0x8000 else v


def offpos(op):
    return 2 if op == LOOP else 1


def fmt(p, classes=()):
    out = []
    for a in insns(p):
        op = p[a]
        t = NAMES[op]
        if op in (SPLIT, SPLITB, JMP):
            t += ' ->%d' % (a + s16(p, a + 1))
            if op != JMP:
                t += ' ord%d' % p[a + 3]
        elif op == LOOP:
            t += ' k%d ->%d ord%d' % (p[a + 1], a + s16(p, a + 2), p[a + 4])
        elif op == MARK:
            t += ' k%d' % p[a + 1]
        elif op in (RSTAR, RPLUS):
            t += ' ord%d' % p[a + 1]
        elif op in (CHAR, CHARI):
            t += ' %r' % chr(p[a + 1])
        elif op == CLASS:
            t += ' #%d' % p[a + 1]
        out.append('%4d  %s' % (a, t))
    return '\n'.join(out)


# ------------------------------------------------------------------ emitter (single pass)
class Em:
    def __init__(self):
        self.p = bytearray()
        self.pending = set()      # opcode addresses whose offset field is not yet resolved
        self.classes = []         # list of frozenset(int)
        self.nesting = 0

    # -- offsets
    def put_off(self, a, target):
        op = self.p[a]
        off = target - a
        assert -32768 <= off < 32768
        self.p[a + offpos(op)] = off & 255
        self.p[a + offpos(op) + 1] = (off >> 8) & 255
        self.pending.discard(a)

    def emit(self, *bs):
        a = len(self.p)
        self.p.extend(bs)
        if len(self.p) > PROGMAX:
            raise Refuse('pattern too complex (program full)')
        return a

    def emit_branch(self, op, target=None):
        """SPLIT/SPLITB/JMP with a placeholder ordinal; target None = pending."""
        a = self.emit(op, 0, 0, 0) if op != JMP else self.emit(op, 0, 0)
        if target is None:
            self.pending.add(a)
        else:
            self.put_off(a, target)
        return a

    def check_insert_invariant(self, at):
        """R2: with relative offsets an insertion of n bytes at `at` preserves every offset iff
        (1) no RESOLVED branch whose opcode is before `at` has a target beyond `at`
            (target == at is intended: the inserted instruction is the new start of the atom);
        (2) every RESOLVED branch whose opcode is at/after `at` targets into [at, len(p)];
        (3) every PENDING fixup address lies before `at`."""
        n = len(self.p)
        for a in insns(self.p):
            op = self.p[a]
            if op not in (SPLIT, SPLITB, JMP, LOOP):
                continue
            if a in self.pending:
                assert a < at, 'pending fixup at %d is not before insertion point %d' % (a, at)
                continue
            t = a + s16(self.p, a + offpos(op))
            if a < at:
                assert t <= at, 'branch %d -> %d crosses insertion point %d' % (a, t, at)
            else:
                assert at <= t <= n, 'tail branch %d -> %d leaves the moved tail [%d,%d]' % (a, t, at, n)

    def insert(self, at, data):
        self.check_insert_invariant(at)
        self.p[at:at] = bytes(data)
        self.pending = {x + len(data) if x >= at else x for x in self.pending}
        if len(self.p) > PROGMAX:
            raise Refuse('pattern too complex (program full)')

    def cls_index(self, bits):
        bits = frozenset(bits)
        if bits not in self.classes:
            if len(self.classes) >= CLASSMAX:
                raise Refuse('too many bracket classes')
            self.classes.append(bits)
        return self.classes.index(bits)


# ------------------------------------------------------------------ parser/compiler
CLASSES = {
    'alpha': set(range(65, 91)) | set(range(97, 123)), 'digit': set(range(48, 58)),
    'lower': set(range(97, 123)), 'upper': set(range(65, 91)),
    'alnum': set(range(65, 91)) | set(range(97, 123)) | set(range(48, 58)),
    'space': {32, 9, 10, 11, 12, 13}, 'blank': {32, 9}, 'cntrl': set(range(0, 32)) | {127},
    'print': set(range(32, 127)), 'graph': set(range(33, 127)),
    'punct': {c for c in range(33, 127) if not chr(c).isalnum()}, 'xdigit': set(range(48, 58)) | set(range(65, 71)) | set(range(97, 103)),
}
WORD = CLASSES['alnum'] | {95}
ALL = set(range(128))


def fold(bits):
    out = set(bits)
    for c in bits:
        if 65 <= c <= 90:
            out.add(c + 32)
        elif 97 <= c <= 122:
            out.add(c - 32)
    return out


class Comp:
    def __init__(self, patterns, icase=False, xwhole=False):
        self.em = Em()
        self.icase = icase
        self.x = xwhole
        self.patterns = [[ord(ch) & 0x7F for ch in p] for p in patterns]
        self.src = None
        self.i = 0

    # -- lexing helpers (the pattern is a list of 7-bit ints)
    def peek(self, k=0):
        j = self.i + k
        return self.src[j] if 0 <= j < len(self.src) else None

    def nxt(self):
        c = self.src[self.i]
        self.i += 1
        return c

    # -- top level: all patterns are branches of ONE alternation
    def compile(self):
        em = self.em
        if self.x:
            em.emit(BOL)
        fr = self.new_frame()
        for pi, pat in enumerate(self.patterns):
            self.src, self.i = pat, 0
            self.branches(fr, 0, whole_empty=(len(pat) == 0))
            if pi < len(self.patterns) - 1:
                self.close_branch(fr)
        self.finish_alt(fr)
        if self.x:
            em.emit(EOL)
        em.emit(MATCH)
        return self.post()

    # -- alternation frame
    def new_frame(self):
        return {'bstart': len(self.em.p), 'jmps': [], 'null': False}

    def close_branch(self, fr):
        """between two branches: insert `SPLIT next-branch` before this branch, append `JMP end` (pending)."""
        em = self.em
        sp = fr['bstart']
        em.insert(sp, bytes([SPLIT, 0, 0, 0]))
        em.pending.add(sp)
        j = em.emit_branch(JMP)
        fr['jmps'].append(j)
        em.put_off(sp, len(em.p))              # alternative = start of the NEXT branch (== current end)
        fr['bstart'] = len(em.p)

    def finish_alt(self, fr):
        for j in fr['jmps']:
            self.em.put_off(j, len(self.em.p))

    def branches(self, fr, depth, whole_empty=False):
        """`seq ( '|' seq )*`; an empty branch is refused unless the WHOLE pattern text is empty."""
        while True:
            nullable, count = self.seq(depth)
            if depth > 0 and self.peek() is None:
                raise Refuse('unmatched (')
            if count == 0 and not whole_empty:
                raise Refuse('empty alternative')
            fr['null'] = fr['null'] or nullable
            if self.peek() == ord('|'):
                self.i += 1
                self.close_branch(fr)
                continue
            return

    def seq(self, depth):
        null, count = True, 0
        while True:
            c = self.peek()
            if c is None or c == ord('|') or (c == ord(')') and depth > 0):
                return null, count
            n = self.rep(depth)
            null = null and n
            count += 1

    def rep_check(self, msg):
        """a repetition operator where none may be: lexical errors inside an interval win (left to right)."""
        if self.is_rep_char():
            if self.peek() == ord('{'):
                self.interval()
            raise Refuse(msg)

    def is_rep_char(self):
        c = self.peek()
        return c in (ord('*'), ord('+'), ord('?')) or (c == ord('{') and self.valid_interval_start())

    def rep(self, depth):
        em = self.em
        self.rep_check('repetition operator operand invalid')
        at = len(em.p)
        kind, null = self.atom(depth)           # kind: 'byte' single-byte atom | 'group' | 'anchor'
        c = self.peek()
        if not self.is_rep_char():
            return null
        if kind == 'anchor':
            if c == ord('{'):
                self.interval()
            raise Refuse('repetition operator operand invalid')
        if c == ord('*'):
            self.i += 1; spec = (0, None)
        elif c == ord('+'):
            self.i += 1; spec = (1, None)
        elif c == ord('?'):
            self.i += 1; spec = (0, 1)
        else:
            spec = self.interval()
        self.rep_check('nested repetition operators')
        return self.apply_rep(at, kind, null, spec)

    def valid_interval_start(self):
        c = self.peek(1)
        return c is not None and (48 <= c <= 57 or c == ord(','))

    def interval(self):
        self.i += 1                              # {
        def num():
            v, n = 0, 0
            while self.peek() is not None and 48 <= self.peek() <= 57:
                v = min(v * 10 + self.nxt() - 48, 999)
                n += 1
            return v if n else None
        lo = num()
        if lo is None:
            raise Refuse('invalid interval')
        hi = lo
        if self.peek() == ord(','):
            self.i += 1
            if self.peek() == ord('}'):
                hi = None
            else:
                hi = num()
                if hi is None:
                    raise Refuse('invalid interval' if self.peek() is not None else 'interval not terminated')
        if self.peek() is None:
            raise Refuse('interval not terminated')
        if self.peek() != ord('}'):
            raise Refuse('invalid interval')
        self.i += 1
        if lo > 255 or (hi is not None and hi > 255):
            raise Refuse('repeat count too large (max 255)')
        if hi is not None and hi < lo:
            raise Refuse('invalid interval')
        return (lo, hi)

    # -- apply a repetition to the atom emitted at [at, end)
    def extend(self, body):
        self.em.p.extend(body)
        if len(self.em.p) > PROGMAX:
            raise Refuse('pattern too complex (program full)')

    def star_copy(self, start, kind, null):
        """x* applied to the copy of the atom at [start, end)."""
        if kind == 'byte':
            self.em.insert(start, bytes([RSTAR, 0]))
        else:
            self.star_at(start, null)

    def apply_rep(self, at, kind, null, spec):
        em = self.em
        lo, hi = spec
        if kind == 'fail':
            # (S6, found by the native compiler's fuzz) an empty class never matches: a repeat that allows zero
            # copies is the EMPTY match (the atom disappears); one that requires a copy stays a single FAIL.
            # Never RSTAR/RPLUS over FAIL: RUN is permanently restricted to CHAR CHARI ANY CLASS (design 7.5).
            if lo == 0:
                del em.p[at:]
                return True
            del em.p[at:]
            em.emit(FAIL)
            return False
        if lo == 0 and hi == 0:
            del em.p[at:]
            return True
        body = bytes(em.p[at:])
        if hi is None:
            if lo == 0:
                self.star_copy(at, kind, null)
                return True
            if lo == 1 and kind == 'byte':
                em.insert(at, bytes([RPLUS, 0]))
                return null
            for _ in range(lo - 1):              # lo mandatory copies in all (the original is the first)
                self.extend(body)
            start = len(em.p)
            self.extend(body)                    # the copy that is starred: x{lo,} == x^lo x*
            self.star_copy(start, kind, null)
            return null
        if lo == 0:
            self.optional_chain([at] , hi, body)
            return True
        for _ in range(lo - 1):
            self.extend(body)
        if hi > lo:
            start = len(em.p)
            self.extend(body)
            self.optional_chain([start], hi - lo, body, extra_copies_done=False)
        return null

    def star_at(self, at, null):
        """`SPLIT out ; L: [MARK] x [LOOP | SPLITB L] ; out`  for the atom whose code is [at, end)."""
        em = self.em
        if null:
            em.insert(at, bytes([SPLIT, 0, 0, 0, MARK, 0]))
            em.pending.add(at)
            lp = em.emit(LOOP, 0, 0, 0, 0)
            em.put_off(lp, at + 4)               # LOOP -> its MARK
        else:
            em.insert(at, bytes([SPLIT, 0, 0, 0]))
            em.pending.add(at)
            em.emit_branch(SPLITB, at + 4)
        em.put_off(at, len(em.p))

    def optional_chain(self, firsts, count, body, extra_copies_done=False):
        """`count` nested optionals of the atom at firsts[0]: SPLIT out; x; SPLIT out; x; ... out: (every
        alternative is the common end). The atom at firsts[0] is the first optional copy; count-1 more are appended."""
        em = self.em
        starts = [firsts[0]]
        for _ in range(count - 1):
            starts.append(len(em.p))
            self.extend(body)
        sps = []
        for idx, s in enumerate(starts):         # first to last: pending fixups always lie BEFORE the insertion point
            at = s + 4 * idx
            em.insert(at, bytes([SPLIT, 0, 0, 0]))
            em.pending.add(at)
            sps.append(at)
        for a in sps:
            em.put_off(a, len(em.p))

    # -- atoms
    def atom(self, depth):
        em = self.em
        c = self.nxt()
        if c == ord('('):
            if depth >= NESTMAX:
                raise Refuse('groups nested too deeply')
            if self.peek() == ord(')'):          # '()': a single EMPTY branch is allowed
                self.i += 1
                return 'group', True
            fr = self.new_frame()
            self.branches(fr, depth + 1)
            if self.peek() != ord(')'):
                raise Refuse('unmatched (')
            self.i += 1
            self.finish_alt(fr)
            return 'group', fr['null']
        if c == ord('.'):
            em.emit(ANY)
            return 'byte', False
        if c == ord('^'):
            em.emit(BOL)
            return 'anchor', True
        if c == ord('$'):
            em.emit(EOL)
            return 'anchor', True
        if c == ord('['):
            k = self.emit_class(self.bracket())
            return k, False
        if c == ord('\\'):
            d = self.peek()
            if d is None:
                raise Refuse('trailing backslash')
            self.i += 1
            ch = chr(d)
            if ch in '<>bB':
                em.emit({'<': WBEG, '>': WEND, 'b': WORDB, 'B': NWORDB}[ch])
                return 'anchor', True
            if ch in 'wWsS':
                bits = {'w': WORD, 'W': ALL - WORD, 's': CLASSES['space'], 'S': ALL - CLASSES['space']}[ch]
                return self.emit_class(set(bits)), False
            if ch.isdigit():
                raise Refuse('backreferences are not supported (use pcregrep)')
            if ch.isalpha():
                raise Refuse('unknown escape')
            return self.emit_char(d), False
        return self.emit_char(c), False

    def emit_char(self, c):
        if self.icase and chr(c).isalpha():
            self.em.emit(CHARI, ord(chr(c).lower()))
        else:
            self.em.emit(CHAR, c)
        return 'byte'

    def emit_class(self, bits):
        bits = set(bits)
        if self.icase:
            bits = fold(bits)
        if not bits:
            self.em.emit(FAIL)
            return 'fail'
        self.em.emit(CLASS, self.em.cls_index(bits))
        return 'byte'

    def bracket(self):
        neg = False
        if self.peek() == ord('^'):
            neg = True
            self.i += 1
        bits = set()
        first = True
        while True:
            c = self.peek()
            if c is None:
                raise Refuse('unterminated bracket expression')
            self.i += 1
            if c == ord(']') and not first:
                break
            first = False
            if c == ord('[') and self.peek() in (ord(':'), ord('='), ord('.')):
                kind = self.nxt()
                j = self.i
                end = None
                while j + 1 < len(self.src):
                    if self.src[j] == kind and self.src[j + 1] == ord(']'):
                        end = j
                        break
                    j += 1
                if end is None:
                    raise Refuse('unterminated bracket expression')
                name = ''.join(chr(x) for x in self.src[self.i:end])
                self.i = end + 2
                if kind == ord(':'):
                    if name not in CLASSES:
                        raise Refuse('unknown character class')
                    bits |= CLASSES[name]
                else:
                    if len(name) != 1:
                        raise Refuse('invalid collating element')
                    bits.add(ord(name))
                continue
            lo = c
            if self.peek() == ord('-') and self.peek(1) is not None and self.peek(1) != ord(']'):
                self.i += 1
                hi = self.nxt()
                if hi < lo:
                    raise Refuse('invalid range in bracket expression')
                bits |= set(range(lo, hi + 1))
            else:
                bits.add(lo)
        if self.icase:
            bits = fold(bits)
        if neg:
            bits = ALL - bits
        return bits

    # -- post pass: ordinals, mark slots, bounds
    def post(self):
        em = self.em
        p = em.p
        assert not em.pending, 'unresolved fixups %r' % sorted(em.pending)
        starts = list(insns(p))
        n = 0
        for a in starts:
            if p[a] in MEMO_OPS:
                if n >= ORDMAX:
                    raise Refuse('pattern too complex (too many alternatives)')
                p[a + {SPLIT: 3, SPLITB: 3, LOOP: 4, RSTAR: 1, RPLUS: 1}[p[a]]] = n
                n += 1
        nmemo = n
        depth, maxd, stack = 0, 0, []
        for a in starts:
            if p[a] == MARK:
                p[a + 1] = depth
                stack.append(a)
                depth += 1
                maxd = max(maxd, depth)
            elif p[a] == LOOP:
                m = stack.pop()
                assert a + s16(p, a + 2) == m, 'LOOP must target its MARK'
                p[a + 1] = p[m + 1]
                depth -= 1
        if maxd > MARKMAX:
            raise Refuse('too many nullable repeated groups')
        looped = any(p[a] in (SPLITB, LOOP) for a in starts)
        # g: longest chain of non-memo instructions (memo points cut it; their dispatch is the +1 of the step bound)
        g = {}
        for a in reversed(starts):
            op = p[a]
            nx = a + ilen(p, a)
            if op in (CHAR, CHARI, ANY, CLASS, BOL, EOL, WORDB, NWORDB, WBEG, WEND, MARK):
                g[a] = 1 + g.get(nx, 0)
            elif op in (MATCH, FAIL):
                g[a] = 1
            elif op == JMP:
                g[a] = 1 + g.get(a + s16(p, a + 1), 0)
            else:
                g[a] = 0
        L = max(g.values()) if g else 1
        # f: records pending at once, added between two consuming ops. A memo point is visited at most once per
        # position per path, so back edges are followed at most once each: iterate the sweep to a fixpoint (<= B+1
        # rounds, B = number of back-edge instructions).
        nback = sum(1 for a in starts if p[a] in (SPLITB, LOOP))
        # A real epsilon path follows each back-edge instruction at most once (a memo point runs at most once per
        # position), so nback+1 sweeps bound every real path; and the true count is <= nmemo, so values are clipped
        # there, which makes the iteration monotone and bounded: it STOPS EARLY at a fixpoint. Both stops are sound
        # (see the design, section 7.4a: Lemmas 1-3). No fallback to the trivial bound (S3).
        f = {}
        rounds = 0
        for _round in range(nback + 1):
            rounds += 1
            changed = False
            for a in reversed(starts):
                op = p[a]
                nx = a + ilen(p, a)
                Fv = lambda x: f.get(x, 0)
                if op in (CHAR, CHARI, ANY, CLASS, MATCH, FAIL):
                    v = 0
                elif op in (BOL, EOL, WORDB, NWORDB, WBEG, WEND, MARK):
                    v = Fv(nx)
                elif op == JMP:
                    v = Fv(a + s16(p, a + 1))
                elif op == SPLIT:
                    v = max(1 + Fv(nx), Fv(a + s16(p, a + 1)))
                elif op in (SPLITB, LOOP):
                    v = max(1 + Fv(a + s16(p, a + (2 if op == LOOP else 1))), Fv(nx))
                else:                                   # RSTAR / RPLUS
                    v = 1 + Fv(nx)
                v = min(v, nmemo)
                if f.get(a, -1) != v:
                    changed = True
                    f[a] = v
            if not changed:
                break
        self.sweeps = rounds
        ftot = {}
        if not looped:
            for a in reversed(starts):
                op = p[a]
                nx = a + ilen(p, a)
                Ft = lambda x: ftot.get(x, 0)
                if op in (CHAR, CHARI, ANY, CLASS, BOL, EOL, WORDB, NWORDB, WBEG, WEND, MARK):
                    v = Ft(nx)
                elif op in (MATCH, FAIL):
                    v = 0
                elif op == JMP:
                    v = Ft(a + s16(p, a + 1))
                elif op == SPLIT:
                    v = max(1 + Ft(nx), Ft(a + s16(p, a + 1)))
                else:                                   # RSTAR / RPLUS (no back edges in this branch)
                    v = 1 + Ft(nx)
                ftot[a] = v
        entries = {0}
        for a in starts:
            if p[a] in ATOMS or p[a] in (RSTAR, RPLUS):
                entries.add(a + ilen(p, a))
        triv = nmemo * (LINEMAX + 1) + 2
        E = max(f.get(a, 0) for a in entries)
        rec = min(E * (LINEMAX + 1) + 2, triv)
        if not looped:
            rec = min(rec, ftot.get(0, 0) + 2)          # each instruction runs at most once per path
        self.nmemo, self.looped, self.L = nmemo, looped, L
        self.nruns = sum(1 for a in starts if p[a] in (RSTAR, RPLUS))
        pr = Program(bytes(p), list(em.classes), nmemo, rec, L, self.x, looped)
        pr.nruns = self.nruns
        return pr


class Program:
    def __init__(self, code, classes, nmemo, rec, L, xwhole, looped):
        self.code, self.classes, self.nmemo, self.rec, self.L, self.x, self.looped = \
            code, classes, nmemo, rec, L, xwhole, looped

    def stack_bound_records(self):
        return self.rec

    def steps_bound(self):
        """memo-mode dispatches <= segments x (L + 1). One pushed run can be resumed once per position of its
        continuation set, and two pushed runs of one ordinal may overlap, so each run instruction can add up to
        (len+1)(len+2)/2 segments."""
        n = LINEMAX + 1
        # segments = restarts + 2 per first visit of a memo state (its preferred arm now, its pushed alternative
        # later) + run resumptions; every segment is <= L straight steps plus one memo dispatch
        return (n + 2 * self.nmemo * n + self.nruns * (n * (n + 1) // 2)) * (self.L + 1)

    def need_bytes(self):
        return self.stack_bound_records() * REC + self.nmemo * 32


ARENA = 24 * 1024            # bytes for BTSTK + MEMO (design: measured from the real window; >= 20 KB expected)


def compile_set(patterns, icase=False, x=False, arena=ARENA):
    prog = Comp(patterns, icase, x).compile()
    if prog.need_bytes() > arena:
        raise Refuse('pattern too complex (stack bound exceeds the arena)')
    if prog.steps_bound() >= STEP_LIMIT:
        raise Refuse('pattern too complex (step bound)')
    return prog


# ------------------------------------------------------------------ interpreter over the bytes
def isw(c):
    return 48 <= c <= 57 or 65 <= c <= 90 or 97 <= c <= 122 or c == 95


class Stats:
    def __init__(self):
        self.steps = 0
        self.high = 0
        self.mode = 'plain'
        self.redo = None            # 'K' | 'stack' | None
        self.witness = False


class Overflow(Exception):
    pass


class Kerr(Exception):
    pass


def atom_ok(prog, a, c):
    op = prog.code[a]
    if op == CHAR:
        return c == prog.code[a + 1]
    if op == CHARI:
        return (c | 0x20) == prog.code[a + 1]
    if op == ANY:
        return True
    return c in prog.classes[prog.code[a + 1]]


def run_line(prog, line, K=K_STEPS, cap=None, force_memo=False, span_rules=True, marks_in_memo=False,
             stats=None, loop_memo=True, shared_map=True):
    """line: list of 7-bit ints. Returns bool. `cap` = plain-mode stack capacity in records (None = arena)."""
    st = stats or Stats()
    cap_plain = cap if cap is not None else (ARENA - prog.nmemo * 32) // REC
    if not force_memo:
        try:
            r = _search(prog, line, 'plain', K, cap_plain, st, span_rules, marks_in_memo, loop_memo, shared_map)
            return r
        except (Kerr, Overflow) as e:
            st.redo = 'K' if isinstance(e, Kerr) else 'stack'
    st.mode = 'memo'
    st.steps = 0
    cap_memo = (ARENA - prog.nmemo * 32) // REC
    return _search(prog, line, 'memo', None, cap_memo, st, span_rules, marks_in_memo, loop_memo, shared_map)


def _search(prog, line, mode, K, cap, st, span_rules, marks_in_memo, loop_memo=True, shared_map=True):
    code, n = prog.code, len(line)
    visited = set()
    seen = {}
    bol_only = code[0] == BOL
    if bol_only:
        starts = [0]
    elif code[0] in (CHAR, CHARI):
        # first-byte PREFILTER (no step is charged for a skipped start): a match must begin with this byte
        starts = [q for q in range(n) if atom_ok(prog, 0, line[q])]
    else:
        starts = range(n + 1)
    marks = [0] * MARKMAX
    for start in starts:
        if mode == 'memo' and not shared_map:
            visited = set()
        stack = []
        pc, cur = 0, start

        def push(rec):
            if len(stack) + 1 > cap:
                raise Overflow()
            stack.append(rec)
            if len(stack) > st.high:
                st.high = len(stack)
        while True:
            st.steps += 1
            if mode == 'plain' and st.steps > K:
                raise Kerr()
            if mode == 'memo':
                assert st.steps <= STEP_LIMIT and st.steps <= prog.steps_bound() + 1, 'memo step bound violated'
            op = code[pc]
            fail = False
            if op == MATCH:
                return True
            if op in (CHAR, CHARI, ANY, CLASS):
                if cur < n and atom_ok(prog, pc, line[cur]):
                    cur += 1; pc += LEN[op]
                else:
                    fail = True
            elif op == FAIL:
                fail = True
            elif op in (BOL, EOL, WORDB, NWORDB, WBEG, WEND):
                before = cur > 0 and isw(line[cur - 1])
                after = cur < n and isw(line[cur])
                ok = {BOL: cur == 0, EOL: cur == n, WORDB: before != after, NWORDB: before == after,
                      WBEG: (not before) and after, WEND: before and not after}[op]
                if ok:
                    pc += 1
                else:
                    fail = True
            elif op == JMP:
                pc += s16(code, pc + 1)
            elif op == MARK:
                if mode == 'plain' or marks_in_memo:
                    push(('undo', code[pc + 1], marks[code[pc + 1]]))
                    marks[code[pc + 1]] = cur
                pc += 2
            elif op in (SPLIT, SPLITB, LOOP, RSTAR, RPLUS):
                ordn = code[pc + {SPLIT: 3, SPLITB: 3, LOOP: 4, RSTAR: 1, RPLUS: 1}[op]]
                if mode == 'memo' and (op != LOOP or loop_memo):
                    if (ordn, cur) in visited:
                        fail = True
                    else:
                        visited.add((ordn, cur))
                else:
                    key = (ordn, cur)
                    live = tuple(marks)
                    if key in seen and seen[key] != live:
                        st.witness = True
                    seen.setdefault(key, live)
                if not fail:
                    if op == SPLIT:
                        push(('alt', pc + s16(code, pc + 1), cur)); pc += 4
                    elif op == SPLITB:
                        push(('alt', pc + 4, cur)); pc += s16(code, pc + 1)
                    elif op == LOOP:
                        k = code[pc + 1]
                        if (mode == 'plain' or marks_in_memo) and marks[k] == cur:
                            pc += 5
                        else:
                            push(('alt', pc + 5, cur)); pc += s16(code, pc + 2)
                    else:
                        atom = pc + 2
                        e = cur
                        while e < n and atom_ok(prog, atom, line[e]):
                            e += 1
                        lo = cur + (1 if op == RPLUS else 0)
                        nxt = atom + LEN[code[atom]]
                        if e < lo:
                            fail = True
                        elif mode == 'memo' and span_rules:
                            covered = (ordn, cur + 1) in visited
                            for q in range(cur + 1, e + 1):
                                visited.add((ordn, q))
                            if covered:
                                cur = lo; pc = nxt
                            else:
                                if e > lo:
                                    push(('run', nxt, e, lo))
                                cur = e; pc = nxt
                        else:
                            if e > lo:
                                push(('run', nxt, e, lo))
                            cur = e; pc = nxt
            else:
                raise AssertionError(op)
            if fail:
                while True:
                    if not stack:
                        pc = None
                        break
                    ent = stack.pop()
                    if ent[0] == 'undo':
                        marks[ent[1]] = ent[2]
                        continue
                    if ent[0] == 'alt':
                        pc, cur = ent[1], ent[2]
                    else:
                        _, pc2, e, lo = ent
                        e -= 1
                        if e > lo:
                            stack.append(('run', pc2, e, lo))
                        pc, cur = pc2, e
                    break
                if pc is None:
                    break
        # next start offset: the memo map persists; plain mode's `seen` is a witness probe only
    return False


def egrep_line(patterns, text, icase=False, x=False, **kw):
    prog = compile_set(patterns, icase, x)
    return run_line(prog, [ord(c) & 0x7F for c in text], **kw)
