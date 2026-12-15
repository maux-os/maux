"""shlowring.py -- the SH-ARGCOPY rows (docs/SH-ARGCOPY.md sec 4, with the
rev 3 amendments A1-A7; docs/SH-ARGCOPY-NOTES.md has the design of the
rows). Imported by scripts/check_shedit.py, whose `lr_*` cases these are
(text40 only: the rows test the shell's low-window layout, not the
console backend). Run one with

    python3 scripts/check_shedit.py text40 lr_r1b

THE CLAIM UNDER TEST. sh keeps its 512 B editor history ring at the
fixed low-window range $0600-$07FF, the top of the argv/envp staging
window. The kernel packs argv's strings FIRST from $0300 and then envp's.
sh is done with envp after ENV_IMPORT, so the ring may sit on it, but
argv stays live (positional expansion reads it lazily), so history is
available only when argv's packed strings end at an exclusive end of
<= $0600 (exactly 768 packed bytes counting argv[0], every option word
and every NUL). Otherwise ED_HOFF is set at entry and ED_HADD records
nothing. The flag is re-derived on every entry, warm or cold.

HOW THE FIXTURE GETS A 768-BYTE ARGV (the spec's A4 asked for option
words; they cannot do it from a typed line). sh's own word expansion is
bounded by EXPBUFLEN (128 B), and the editor caps a typed line, so no
command typed at the console can spawn `sh` with more than a few hundred
packed argv bytes. So the rows spawn a genuine interactive `sh -s a b c`
from the login shell, stop on its FIRST instruction (until_pc START) and
RESTAGE the argv/envp block in that bank exactly as the kernel lays it
down (inc/startup.equ: ARGC, argv pointers, envc, envp pointers; strings
packed from $0300, argv first, then envp, high-bit text with the
environment's '=' as $BD). Everything after that is the real shell on a
real console. The restage is checked against the kernel's own block shape
before the edit (the unedited block must be argc 5, pointers from $0300),
so a layout change makes the fixture say so instead of testing nothing.
"""
import os
import re
import sys

sys.path.insert(0, os.path.expanduser(os.environ.get('A2TIL', '~/src/a2til')))
from a2til import convert  # noqa: E402

import arena
from split_kseg import _read_symbol

LIMIT = 0x0600                   # exclusive end of argv's strings
RING = 0x0600
RINGSZ = 0x0200
MAXENT = 8
PAD = 0xA5

ENV = [('E%d' % i, str(i) * 31) for i in range(1, 6)]
TAIL = ['a', 'b', 'c']           # the positional operands: $1 $2 $3
LONGLINE = '#' + 'x' * 118       # one ring entry of 120 B


def hib(s):
    """liba text, no NUL: high bit set (a2til's converter, the house
    answer -- check-encoding); the environment's '=' is $BD."""
    return convert.text_from_host(s.encode('ascii'), high_bit=True)


def hi(s):
    return hib(s) + b'\x00'


def syms():
    if not hasattr(syms, 'cache'):
        syms.cache = arena.symbol_table('sh')
    return syms.cache


def argv_words(total, tail=None):
    """An argv word list whose packed size (strings + NULs) is TOTAL.
    'sh -s' first so the shell is interactive on the console and the
    operands are positional; the rest is option words of s's, each at
    most 100 characters (the option scanner indexes with Y)."""
    tail = TAIL if tail is None else tail
    words = ['sh', '-s']
    fixed = sum(len(w) + 1 for w in words + tail)
    rest = total - fixed
    if rest < 0 or rest in (1, 2):
        raise ValueError('cannot build %d packed bytes' % total)
    opts = []
    while rest:
        size = min(rest, 102)
        if rest - size in (1, 2):
            size -= 3
        opts.append('-' + 's' * (size - 2))
        rest -= size
    return words + opts + tail


def build_block(words, env):
    """The kernel's staging, from the startup.equ layout. Returns
    (header bytes for $0200.., string bytes for $0300.., argv_end,
    {name: (start, end)} of each env string)."""
    addr = 0x300
    ptrs, blob = [], b''
    for w in words:
        ptrs.append(addr)
        b = hi(w)
        blob += b
        addr += len(b)
    end = addr
    eptrs, spans = [], {}
    for name, val in env:
        eptrs.append(addr)
        b = hi(name + '=' + val)
        spans[name] = (addr, addr + len(b))
        blob += b
        addr += len(b)
    hdr = bytes([len(words)])
    for p in ptrs:
        hdr += bytes([p & 0xFF, p >> 8])
    hdr += bytes([len(env)])
    for p in eptrs:
        hdr += bytes([p & 0xFF, p >> 8])
    if len(hdr) > 0x100 or addr > 0x300 + 1280:
        raise ValueError('block does not fit the kernel limits')
    return hdr, blob, end, spans


class Child:
    """One interactive `sh -s` in its own bank, restaged at START."""

    def __init__(self, t, total, env=ENV, tail=None):
        import check_shedit as S
        self.S, self.t, self.total, self.env = S, t, total, env
        self.words = argv_words(total, tail)
        self.hdr, self.blob, self.end, self.spans = build_block(
            self.words, env)
        self.typed = []
        self.pid = None
        self.watch = None

    # -- the memory of the child's bank ------------------------------
    def peek(self, addr, n):
        out = b''
        while n:
            k = min(n, 256)
            r = self.t.c.call_tool('peek', {'addr': addr, 'count': k,
                                            'bank': 'aux',
                                            'aux_bank': self.pid})
            out += bytes(r['bytes'])
            addr += k
            n -= k
        return out

    def poke(self, addr, data):
        for i in range(0, len(data), 128):
            self.t.c.call_tool('poke', {'addr': addr + i,
                                        'bytes': list(data[i:i + 128]),
                                        'bank': 'aux',
                                        'aux_bank': self.pid})

    # -- start -------------------------------------------------------
    def start(self, until_write=False):
        S, t = self.S, self.t
        t.wait_prompt('ready')
        S.keys(t, 'sh -s a b c')
        t.c.call_tool('type', {'text': '\r'})
        sy = syms()
        hit = t.c.call_tool('until_pc', {'pc': sy['START'],
                                         'max_cycles': 40_000_000})
        S.need(hit.get('hit'), 'the child never reached START')
        self.pid = S.peek_main(t, _read_symbol(S.SYMS, 'K_CURPID'))[0]
        got = self.peek(0x200, 8)
        S.need(got[0] == 5 and got[1:3] == b'\x00\x03',
               'the kernel\'s staged block is not argc 5 from $0300 '
               f'({list(got)}): the restage fixture no longer matches '
               'the layout', t)
        self.poke(0x200, self.hdr)
        self.poke(0x300, self.blob)
        S.need(self.peek(0x200, len(self.hdr)) == self.hdr,
               'the restaged header did not land', t)
        S.need(self.peek(0x300, len(self.blob)) == self.blob,
               'the restaged strings did not land', t)
        S.need(self.end - 0x300 == self.total,
               'fixture: packed size %d != %d' % (self.end - 0x300,
                                                  self.total), t)
        if until_write:
            self.queue('echo go')
            return
        S.settle(t, 12)
        t.wait_prompt('child prompt')
        S.need(self.line('echo $$', ret=True)[-2] == str(self.pid),
               'the line after START is not the restaged child '
               '(echo $$ != %d)' % self.pid, t)

    def queue(self, s):
        """Type a line into the guest without stepping it."""
        self.t.c.call_tool('type', {'text': s + '\r'})
        self.typed.append(s)

    def line(self, s, ret=False):
        S, t = self.S, self.t
        S.run_line(t, s, s[:20])
        self.typed.append(s)
        if ret:
            return [r for r in S.rows(t)]

    # -- direct oracles ----------------------------------------------
    def block(self):
        return self.peek(0x200, len(self.hdr)), self.peek(
            0x300, self.end - 0x300)

    def cell(self, name, n=1):
        return self.peek(syms()[name], n)

    def hist(self):
        """(ED_HN, ED_HUSED, the ring bytes, ED_HOFF or None)."""
        hn = self.cell('ED_HN')[0]
        used = int.from_bytes(self.cell('ED_HUSED', 2), 'little')
        off = self.cell('ED_HOFF')[0] if 'ED_HOFF' in syms() else None
        return hn, used, self.peek(syms()['ED_HRING'], RINGSZ), off


def sim_ring(lines):
    """What ED_HADD leaves in the ring for these entered lines: newest
    first, [len][text], at most eight entries and RINGSZ bytes."""
    ents, used = [], 0
    for ln in lines:
        if not ln:
            continue
        size = len(ln) + 1
        while len(ents) >= MAXENT or used + size > RINGSZ:
            used -= len(ents.pop()) + 1
        ents.insert(0, ln)
        used += size
    return ents, used


def ring_entries(ring, hn):
    out, p = [], 0
    for _ in range(hn):
        n = ring[p]
        out.append(''.join(chr(b & 0x7F) for b in ring[p + 1:p + 1 + n]))
        p += n + 1
    return out


def fill(c, extra=()):
    """Enough lines to fill the ring either way: nine short ones (past
    the eight-entry cap) and three long (past 512 B, and long enough that
    an always-on ring would overwrite argv bytes past $05FF)."""
    for i in range(1, 10):
        c.line('echo L%d' % i)
    for _ in range(3):
        c.line(LONGLINE)
    for ln in extra:
        c.line(ln)


def need(cond, what, t=None):
    import check_shedit as S
    S.need(cond, what, t)


def check_argv_intact(c, before, label):
    after = c.block()
    need(after == before, '%s: argv block changed while the shell ran: '
         'header %s, strings differ at %s' % (
             label, after[0] == before[0],
             [hex(0x300 + i) for i in range(len(before[1]))
              if after[1][i] != before[1][i]][:6]), c.t)
    need(after[0] == c.hdr and after[1] == c.blob[:len(after[1])],
         '%s: argv is not what was staged' % label, c.t)


def positional(c):
    """Expand $0 $1 $9 $# $* $@ and shift, after the ring writes."""
    S = c.S
    c.line('echo $0 $1 $9 $# $* $@')
    need(S.rows(c.t)[-2:-1] == ['sh a 3 a b c a b c'],
         'positional expansion after the ring writes: %r'
         % S.rows(c.t)[-3:], c.t)
    c.line('shift')
    c.line('echo $# $1 $*')
    need(S.rows(c.t)[-2:-1] == ['2 b b c'],
         'shift / positional after the ring writes: %r'
         % S.rows(c.t)[-3:], c.t)


def editing(c):
    """Line editing still works with no history: type, step left,
    insert, Return."""
    S = c.S
    S.keys(c.t, 'echo ab' + S.LEFT + 'X')
    c.t.enter()
    c.t.wait_prompt('edit')
    c.typed.append('echo aXb')
    need(S.rows(c.t)[-2:-1] == ['aXb'],
         'line editing broke: %r' % S.rows(c.t)[-3:], c.t)


def recall_newest(c, want):
    """^P at an empty prompt: the newest entry, or nothing."""
    S = c.S
    c.t.press(S.CTRL['P'])
    S.settle(c.t, 4)
    last = S.rows(c.t)[-1]
    c.t.press(S.CTRL['C'])
    c.t.wait_prompt('abandon recall')
    if want is None:
        need(last == '$', 'history is off but ^P recalled %r' % last, c.t)
    else:
        need(last == '$ ' + want, '^P recalled %r, not the newest entry %r'
             % (last, want), c.t)


def hist_row(t, total, label):
    on = total <= LIMIT - 0x300
    c = Child(t, total)
    c.start()
    before = c.block()
    fill(c)
    positional(c)
    editing(c)
    c.line('echo zz')
    check_argv_intact(c, before, label)
    hn, used, ring, off = c.hist()
    if off is not None:
        need(off == (0 if on else 1),
             '%s: ED_HOFF is %d for a %d-byte argv' % (label, off, total),
             t)
    if on:
        ents, usedwant = sim_ring(c.typed)
        need(hn == len(ents) and used == usedwant,
             '%s: ED_HN/ED_HUSED %d/%d, want %d/%d' % (
                 label, hn, used, len(ents), usedwant), t)
        got = ring_entries(ring, hn)
        need(got == ents, '%s: ring contents %r != %r' % (
             label, got[:3], ents[:3]), t)
        recall_newest(c, 'echo zz')
    else:
        need(hn == 0 and used == 0,
             '%s: history recorded (ED_HN %d, ED_HUSED %d) with argv '
             'ending at $%04X, past $0600' % (label, hn, used, c.end), t)
        recall_newest(c, None)
    check_argv_intact(c, before, label + ' (after recall)')


def case_r1(t):
    hist_row(t, 760, 'R1 760 B')


def case_r1b(t):
    hist_row(t, 768, 'R1b 768 B')


def case_r2(t):
    hist_row(t, 800, 'R2 800 B')


def case_r2b(t):
    hist_row(t, 769, 'R2b 769 B')


def warm_pair(t, first, second):
    """R3. Two sibling shells in one bank (lazy free), with the window
    pre-poisoned between them; each decides the limit from its own argv."""
    runs = []
    for n, total in enumerate((first, second)):
        on = total <= LIMIT - 0x300
        c = Child(t, total)
        c.start()
        if n == 1:
            need(c.pid == runs[0].pid,
                 'run 2 ran in bank %d, not run 1\'s bank %d: the warm '
                 'row would prove nothing' % (c.pid, runs[0].pid), t)
        before = c.block()
        c.line('echo W%d' % n)
        c.line('echo V%d' % n)
        hn, used, ring, off = c.hist()
        ents, _ = sim_ring(c.typed)
        if on:
            need(hn == len(ents) and ring_entries(ring, hn) == ents,
                 'run %d (%d B, under): history is %r (ED_HN %d), want '
                 '%r -- an earlier run\'s ring or a stale ED_HOFF'
                 % (n + 1, total, ring_entries(ring, hn)[:3], hn,
                    ents[:3]), t)
            recall_newest(c, 'echo V%d' % n)
        else:
            need(hn == 0,
                 'run %d (%d B, over): ED_HN is %d, want 0 -- the limit '
                 'was not decided afresh from this run\'s argv'
                 % (n + 1, total, hn), t)
            recall_newest(c, None)
        check_argv_intact(c, before, 'run %d' % (n + 1))
        runs.append(c)
        if n == 0:
            t.press(c.S.CTRL['D'])               # the child exits
            c.S.settle(t, 20)
            t.wait_prompt('back at the login shell')
            c.poke(RING, bytes([PAD]) * RINGSZ)   # the dead bank, kept
            need(c.peek(RING, RINGSZ) == bytes([PAD]) * RINGSZ,
                 'the poison did not land', t)
    t.press(runs[1].S.CTRL['D'])
    runs[1].S.settle(t, 20)


def case_r3(t):
    warm_pair(t, 700, 800)       # under, then over


def case_r3r(t):
    warm_pair(t, 800, 700)       # over, then under


def case_r4(t):
    """Spawn coverage: positional expansion in a subshell, a pipeline
    stage, a background job and $( ), after the ring was written. The
    oracle is a byte compare in the guest against a literal."""
    c = Child(t, 760)
    c.start()
    before = c.block()
    fill(c)
    cases = [
        ('(echo sub $1 $2 $#) > /tmp/r4a', 'echo sub a b 3 > /tmp/r4A'),
        ('echo pipe $3 $# | cat > /tmp/r4b', 'echo pipe c 3 > /tmp/r4B'),
        ('echo bg $1 $3 > /tmp/r4c &', 'echo bg a c > /tmp/r4C'),
        ('echo cs $(echo $2 $#) > /tmp/r4d', 'echo cs b 3 > /tmp/r4D'),
    ]
    for run, lit in cases:
        c.line(run)
    c.line('wait')
    for run, lit in cases:
        c.line(lit)
    for tag in 'abcd':
        c.line('cmp /tmp/r4%s /tmp/r4%s && echo SAME%s'
               % (tag, tag.upper(), tag))
        got = [r for r in c.S.rows(t)]
        need('SAME' + tag in got,
             'R4 %s: the spawned stage did not leave the literal bytes '
             '(cmp): %r' % (tag, got[-4:]), t)
    check_argv_intact(c, before, 'R4')
    hn, used, ring, off = c.hist()
    need(off is None or off == 0, 'R4: history unexpectedly off', t)


def staged_env_ok(c):
    """E1..E5 as the PARENT's variable table holds them."""
    names = c.cell('VARNAMES', 8 * 16)
    vals = c.cell('VARVALS', 8 * 32)
    seen = {}
    for i in range(8):
        nm = ''.join(chr(b & 0x7F) for b in names[i * 16:i * 16 + 16]
                     if b)
        val = vals[i * 32:i * 32 + 32].split(b'\x00')[0]
        seen[nm.split('\x00')[0]] = ''.join(chr(b & 0x7F) for b in val)
    return seen


def env_row(t):
    """R5: the environment survives the ring."""
    c = Child(t, 760)
    c.start()
    e1 = c.spans['E1']
    need(e1[0] < 0x600 <= 0x601 < e1[1],
         'fixture: E1 does not straddle $0600-$0601 (%s)' % (e1,), t)
    for n, (a, b) in c.spans.items():
        need(b <= 0x800, 'fixture: %s ends past $07FF' % n, t)
    fill(c)
    seen = staged_env_ok(c)
    for name, val in ENV:
        need(seen.get(name) == val,
             'R5: the parent\'s %s is %r, want %r' % (name, seen.get(name),
                                                      val), c.t)
    c.line("sh -c 'echo $E1 $E5'")
    want = ' '.join((ENV[0][1], ENV[4][1]))
    rows = c.S.rows(t)
    joined = ''.join(rows[-4:])
    need(ENV[0][1] + ' ' + ENV[4][1] in ' '.join(rows[-3:])
         or (ENV[0][1] in joined and ENV[4][1] in joined),
         'R5: a grandchild lost the imported variable: %r' % rows[-4:], t)
    # the outgoing block the last spawn staged
    out = c.cell('SHENVBUF', 8 * 48)
    for name, val in ENV:
        asc = (name + '=' + val).encode()
        need(asc in out or hib(name + '=' + val) in out,
             'R5: SHENVBUF lacks %s=%s...' % (name, val[:4]), t)
    return c


def case_r5(t):
    env_row(t)


def case_r5w(t):
    """R5w: the vacuity guard for R5. The range the environment's string
    lay in really was overwritten by the ring (so R5 proves something)."""
    c = env_row(t)
    ents, _ = sim_ring(c.typed)
    got = c.peek(RING, 1 + len(ents[0]))
    need(got[0] == len(ents[0]) and ''.join(
        chr(b & 0x7F) for b in got[1:]) == ents[0],
        'R5w: $0600 does not hold the newest history entry: the ring '
        'never overwrote the environment\'s string (%r)' % got[:8], c.t)


# The watch is bounded by CYCLES, not by a count of hits: the child
# reaches its prompt and enters `echo go` about 0.32 M cycles after
# START on the fast backend (measured on the box, 315,758), so 50 M is
# a bound 150 times that, about 50 s of Apple time, which a stuck shell
# still hits. A hit counts only if it is a write into the child's own
# PHYSICAL bank: RamWorks bank register == the child's bank (K_CURPID
# alone is not that: the kernel stages another child's bank while the
# parent is current) AND the write is routed to aux. The routing of a
# WRITE to $0400-$07FF is (verilogapple sim/fast/fast_mmu.h en80, rw_n
# false): STORE80 off -> RAMWRT; STORE80 on -> PAGE2. RAMRD governs
# reads and instruction fetch, NOT writes, so it is deliberately not
# tested: the kernel's copyout writes a child with RAMWRT aux and RAMRD
# main (src/kernel/bankcopy.s, entry2.s), and that is a real first write.
R6_BUDGET = 50_000_000


def routes_to_aux(sw):
    """True if a CPU write to $0600 lands in the aux bank, from a
    softswitches() snapshot taken at the write."""
    if sw.get('STORE80'):
        return bool(sw.get('PAGE2'))
    return bool(sw.get('RAMWRT'))


def case_r6(t):
    """R6, the ordering row: the first write to $0600 happens after
    ENV_IMPORT has returned."""
    c = Child(t, 760)
    c.start(until_write=True)
    # armed only now: the kernel's own staging wrote the window before
    # START and the restage pokes are not CPU writes
    start = t.c.call_tool('regs', {})['cycle']
    seen, skipped = None, 0
    while True:
        spent = t.c.call_tool('regs', {})['cycle'] - start
        if spent >= R6_BUDGET:
            break
        w = t.c.call_tool('until_write', {'addr': RING,
                                          'max_cycles': R6_BUDGET - spent})
        if not w.get('hit'):
            break
        sw = t.c.call_tool('softswitches', {})
        if sw.get('ramworks_bank') == c.pid and routes_to_aux(sw):
            seen = w
            break
        skipped += 1
    need(seen is not None,
         'R6: no write to $0600 by the child (bank %d) was seen within '
         '%d cycles of START, %d other write(s) skipped (the ring is not '
         'in the low window)' % (c.pid, R6_BUDGET, skipped), t)
    names = c.cell('VARNAMES', 8 * 16)
    got = {''.join(chr(b & 0x7F) for b in names[i * 16:i * 16 + 16]
                   if b) for i in range(8)}
    need({n for n, _ in ENV} <= got,
         'R6: the first write to $0600 came BEFORE ENV_IMPORT returned '
         '(variable table holds %r)' % sorted(got), t)


CASES = [
    ('lr_r1', case_r1), ('lr_r1b', case_r1b), ('lr_r2', case_r2),
    ('lr_r2b', case_r2b), ('lr_r3', case_r3), ('lr_r3r', case_r3r),
    ('lr_r4', case_r4), ('lr_r5', case_r5), ('lr_r5w', case_r5w),
    ('lr_r6', case_r6),
]
