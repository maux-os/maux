#!/usr/bin/env python3
"""check_doctruth.py -- documented claims that were once false, held true.

WHY. Four claims were found contradicting the code on 2026-10-26 (DOC-TRUTH):
  1. docs/man/sh.1 said pipelines inside $( ) are refused; they work (the
     body goes to a nested sh since 2026-08-27).  Only nesting and an
     unclosed $( are refused.
  2. the prose said sh implements `set -x` only; the builtin's usage
     string is `set -x|+x|-e|+e`.  Asserted against docs/man/sh.1 since
     2026-11-02: the doc that carried the original stale claim is not
     published, and a gate must read what a reader can read.
  3. docs/ARCHITECTURE.md and docs/SUPPORT.md described a PROBED aux-bank
     free list; the release kernel fills a FIXED list (PRC_INIT), so maux
     needs >= 1 MB of aux RAM and runs at most 15 processes.
  4. src/kernel/timer.s called the Mockingboard tier "presence-only, no
     timer programmed"; TMR_INT_MB programs the 6522 T1.

Each check derives the TRUTH from the source (a literal, a string, a
compare) and requires the prose to agree.  Static, host-only, ~0.1 s.
`--selftest` plants the stale claim (or the code change that would make
the prose stale) in an in-memory copy and requires red; the real run
only passes if the selftest does.

NOT GATED, honestly: that a comment says anything TRUE about its code in
general.  Check 4 catches only the specific contradiction (a comment that
says no timer is programmed beside code that programs the 6522).  The
runtime half of claim 1 (`$(ls | wc -l)` works) is already gated by
check-play (typed case ECHO X$(ECHO P | CAT)Y) and check-shlang (OPP);
this gate pins that those rows still exist, and that SUB_GRAB still
refuses only what the man page says it refuses.
"""
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
from check_posixawk import refused_words  # noqa: E402  (awk.1 REFUSED parse)

FILES = {
    'man': 'docs/man/sh.1',
    'arch': 'docs/ARCHITECTURE.md',
    'supp': 'docs/SUPPORT.md',
    'proc': 'src/kernel/process.s',
    'shblt': 'src/bin/shbltn.s',
    'shexp': 'src/bin/shexp2.s',
    'timer': 'src/kernel/timer.s',
    'play': 'scripts/check_play.py',
    'shlang': 'scripts/build_shlang_image.py',
    'facts': 'site/facts.py',
    'manpy': 'scripts/check_man.py',
    'fullimg': 'scripts/build_full_image.py',
    'klim': 'docs/KNOWN-LIMITATIONS.md',
    'gaps': 'docs/POSIX-GAPS.md',
    'anach': 'docs/ANACHRONISMS.md',
    'conf': 'docs/POSIX-CONFORMANCE.md',
    'printf1': 'docs/man/printf.1',
    'grep1': 'docs/man/grep.1',
    'grepbody': 'src/bin/grepbody.s',
    'pxutil': 'scripts/check_posixutil.py',
    'mk': 'Makefile',
}

#: Inputs whose ABSENCE is itself a fact (None when the file is not there).
OPTIONAL = {'awk1': 'docs/man/awk.1', 'egrep1': 'docs/man/egrep.1'}


def load():
    t = {}
    for k, p in FILES.items():
        with open(os.path.join(ROOT, p), encoding='ascii') as f:
            t[k] = f.read()
    for k, p in OPTIONAL.items():
        try:
            with open(os.path.join(ROOT, p), encoding='ascii') as f:
                t[k] = f.read()
        except FileNotFoundError:
            t[k] = None
    t['src_nontest'] = nontest_probe_calls()
    return t


def nontest_probe_calls():
    """Files under src/ (outside src/test) that CALL BankProbe."""
    hits = []
    for d, _, fs in os.walk(os.path.join(ROOT, 'src')):
        rel = os.path.relpath(d, ROOT)
        if rel.startswith('src/test') or rel == 'src/test':
            continue
        for fn in fs:
            if not fn.endswith('.s'):
                continue
            with open(os.path.join(d, fn), encoding='latin-1') as f:
                for line in f:
                    if re.match(r'^\s+(jsr|jmp)\s+BankProbe\b', line,
                                re.I):
                        hits.append(os.path.join(rel, fn))
    return hits


def code_lines(text):
    """Source lines with comment-only lines dropped."""
    return [l for l in text.splitlines() if not l.startswith('*')]


# ---- 3: the fixed bank list -------------------------------------------
def bank_facts(proc):
    m = re.search(
        r'^PRC_INIT\b.*?lda\s+#(\d+)\s*\n\s*sta\s+PRC_FREE_CNT.*?'
        r'lda\s+#(\d+)\s*\n:freelp.*?cpx\s+#(\d+)', proc, re.S | re.M)
    if not m:
        return None
    cnt, top, cpx = int(m.group(1)), int(m.group(2)), int(m.group(3))
    return dict(cnt=cnt, top=top, cpx=cpx, low=top - cnt + 1,
                procs=cnt + 1, mb=(top + 1) * 64 // 1024)


def check_banks(t):
    p = []
    f = bank_facts(t['proc'])
    if f is None:
        return ['process.s: PRC_INIT free-list shape not recognised '
                '(update check_doctruth.bank_facts)']
    if f['cpx'] != f['cnt']:
        p.append('process.s: PRC_FREE_CNT %d != loop bound %d'
                 % (f['cnt'], f['cpx']))
    want = ['banks %d-%d' % (f['low'], f['top']),
            'at most %d processes' % f['procs'],
            '%d MB' % f['mb']]
    for doc in ('arch', 'supp'):
        for w in want:
            if w not in t[doc]:
                p.append('%s: missing "%s" (PRC_INIT fills banks %d-%d)'
                         % (FILES[doc], w, f['low'], f['top']))
    if 'allocated from a probed free-list' in t['arch']:
        p.append('ARCHITECTURE.md: still says banks are "allocated from '
                 'a probed free-list"')
    if t['src_nontest']:
        p.append('BankProbe is now CALLED outside src/test (%s): the '
                 '"probe is unshipped" prose in ARCHITECTURE/SUPPORT is '
                 'stale' % ', '.join(t['src_nontest']))
    return p


# ---- 2: set builtin usage ---------------------------------------------
def check_set(t):
    p = []
    m = re.search(r'SETUSAGE_MSG\s+asc\s+"usage: set ([^"]+)"', t['shblt'])
    if not m:
        return ['shbltn.s: SETUSAGE_MSG not found']
    usage = m.group(1)
    flags = sorted(set(re.findall(r'[-+]([a-z])', usage)))
    if not flags:
        return ['shbltn.s: SETUSAGE_MSG has no flags']
    # The man page is the ONLY prose asserted against, and that is the
    # point of this version. It used to also require docs/SH-FEATURES.md
    # to quote the usage string verbatim -- then SH-FEATURES.md was
    # withheld from the published tree (2026-11-02), and this gate
    # CRASHED there with FileNotFoundError while passing in-house,
    # because the file is present in a real checkout and absent from
    # what gets published. A claim that lives only in an unpublished
    # document is a claim a reader cannot check, which is the house
    # rule this gate exists to enforce; sh.1 already documented all
    # four flags, so nothing was lost by moving the assertion to it.
    #
    # Both SIGNS are required, derived from the usage string rather
    # than matched as one literal: `set -x|+x` means the man page owes
    # a `set -x` AND a `set +x`, so dropping half the pair is red.
    for fl in flags:
        for sign in ('-', '+'):
            if 'set %s%s' % (sign, fl) not in t['man']:
                p.append('%s: no mention of `set %s%s`, which '
                         'SETUSAGE_MSG offers'
                         % (FILES['man'], sign, fl))
    return p


# ---- 1: $( ) and operators --------------------------------------------
def check_subst(t):
    p = []
    m = re.search(r'^SUB_GRAB\b.*?^:close', t['shexp'], re.S | re.M)
    if not m:
        return ['shexp2.s: SUB_GRAB not found']
    body = '\n'.join(code_lines(m.group(0)))
    cmps = sorted(set(re.findall(r'cmp\s+#(\$[0-9A-Fa-f]+)', body)))
    if cmps != ['$A8', '$A9']:
        p.append('shexp2.s SUB_GRAB compares %s; the man page claims '
                 'only "(" (nesting) and a missing ")" are refused -- '
                 'update both together' % cmps)
    para = re.search(r'\$\(command args\).*?\n\.PP', t['man'], re.S)
    if not para:
        return p + ['sh.1: the $(command args) paragraph is gone']
    txt = para.group(0)
    for sent in re.split(r'\.\s', txt):
        if re.search(r'\brefused\b', sent):
            for w in ('pipeline', 'redirection', 'list', 'background'):
                if w in sent:
                    p.append('sh.1: a "refused" sentence names "%s" -- '
                             'operators work inside $( ) (nested sh)' % w)
    if 'nest' not in txt:
        p.append('sh.1: $( ) paragraph no longer says nesting is refused')
    if 'one external command' in txt:
        p.append('sh.1: still says $( ) runs "one external command"')
    if 'ECHO X$(ECHO P | CAT)Y' not in t['play']:
        p.append('check_play.py: the pipe-inside-$( ) runtime row is gone')
    if 'ECHO $(CAT /mnt/MAUX/MGFILE | GREP CAT)' not in t['shlang']:
        p.append('build_shlang_image.py: the OPP pipe-in-$( ) row is gone')
    return p


# ---- 4: timer.s Mockingboard comment ----------------------------------
def check_timer(t):
    p = []
    m = re.search(r'^TMR_INT_MB\b.*?\n\s+rts', t['timer'], re.S | re.M)
    if not m:
        return ['timer.s: TMR_INT_MB not found']
    arms = re.search(r'sta\s+MB_T1CH', m.group(0)) is not None
    if arms:
        for i, l in enumerate(t['timer'].splitlines(), 1):
            if l.startswith('*') and re.search(
                    r'no\s+timer\s+programmed|Mockingboard-stub', l):
                p.append('timer.s:%d: comment says the Mockingboard tier '
                         'programs no timer, but TMR_INT_MB writes '
                         'MB_T1CH' % i)
    else:
        p.append('timer.s: TMR_INT_MB no longer arms T1 -- the '
                 'Mockingboard-tier prose needs a second look')
    return p


# ---- 5: ONE command roster --------------------------------------------
def toolchain_names(manpy):
    m = re.search(r'^TOOLCHAIN\s*=\s*\{([^}]*)\}', manpy, re.M)
    if not m:
        return None
    return set(re.findall(r"'([a-z0-9]+)'", m.group(1)))


def check_rosters(t):
    """site/facts.py roster() and scripts/check_man.py command_roster() are
    two spellings of one definition (the build roster). They drifted once:
    plasm was added to TOOLCHAIN and not to facts.py's own literal, so the
    site printed a command count one short of the man gate's. facts.py
    must either take TOOLCHAIN from check_man or carry a literal equal to
    it."""
    tool = toolchain_names(t['manpy'])
    if not tool:
        return ['check_man.py: TOOLCHAIN literal not found']
    m = re.search(r'^def roster\(root\):.*?(?=^def )', t['facts'],
                  re.S | re.M)
    if not m:
        return ['facts.py: roster() not found']
    body = m.group(0)
    lit = re.search(r'\{([^{}]*)\}', body)
    if lit:
        names = set(re.findall(r"'([a-z0-9]+)'", lit.group(1)))
        if names != tool:
            return ['facts.py roster() carries the toolchain literal %s but '
                    'check_man.TOOLCHAIN is %s' % (sorted(names),
                                                   sorted(tool))]
        return []
    t2 = re.search(r'^def toolchain\(root\):.*?(?=^def )', t['facts'],
                   re.S | re.M)
    if 'toolchain(root)' not in body or not t2 \
            or 'check_man.TOOLCHAIN' not in t2.group(0):
        return ['facts.py roster(): neither a literal equal to '
                'check_man.TOOLCHAIN nor a call that reads it']
    return []


# ---- 6: awk exists iff the build roster says so ------------------------
def flat(text):
    return ' '.join(text.split())


def awk_present(fullimg):
    """The source of truth: is awk among the commands build_full_image.py
    puts in /bin beside the Makefile UTILS (FULL_EXTRA_NAMES)? awk is not
    a UTILS member -- like nas and ld it is a separately built command -- so
    this tuple, with scripts/check_man.py TOOLCHAIN, is the roster."""
    m = re.search(r'^FULL_EXTRA_NAMES\s*=\s*\(([^)]*)\)', fullimg, re.M)
    if not m:
        return None
    return 'awk' in re.findall(r"'([a-z0-9]+)'", m.group(1))


def row_cells(text, lead):
    for line in text.splitlines():
        if line.startswith(lead):
            return [c.strip() for c in line.strip().strip('|').split('|')]
    return None


NOFP = (r"this machine has no floating|no floating[- ]point on this "
        r"machine|machine does not have|machine has no floating")


def check_awk_presence(t):
    """Docs say awk is absent exactly when the roster says it is. The claims
    follow the roster in BOTH directions, so the day awk is withdrawn the
    prose that now says it ships goes red, and the day it lands the prose
    that said it was not supplied does."""
    here = awk_present(t['fullimg'])
    if here is None:
        return ['build_full_image.py: FULL_EXTRA_NAMES not found '
                '(update check_doctruth.awk_present)']
    p = []
    tool = toolchain_names(t['manpy']) or set()
    if ('awk' in tool) != here:
        p.append('check_man.py TOOLCHAIN %s awk but FULL_EXTRA_NAMES %s'
                 % ('has' if 'awk' in tool else 'lacks',
                    'has it' if here else 'lacks it'))
    if (t['awk1'] is not None) != here:
        p.append('docs/man/awk.1 %s but awk %s the build roster'
                 % ('exists' if t['awk1'] is not None else 'is missing',
                    'is in' if here else 'is not in'))
    # KNOWN-LIMITATIONS: the "not supplied" list, and an awk section.
    k = flat(t['klim'])
    m = re.search(r'((?:`[a-z0-9]+`,? ?(?:and )?)+)are the large applicable '
                  r'POSIX utilities not supplied', k)
    if not m:
        p.append('KNOWN-LIMITATIONS.md: the "large applicable POSIX '
                 'utilities not supplied" sentence is gone')
    else:
        listed = 'awk' in re.findall(r'`([a-z0-9]+)`', m.group(1))
        if listed == here:
            p.append('KNOWN-LIMITATIONS.md: awk %s in the "not supplied" '
                     'list but %s in the roster'
                     % ('is' if listed else 'is not',
                        'is' if here else 'is not'))
    has_sec = re.search(r'^## awk\b', t['klim'], re.M) is not None
    if has_sec != here:
        p.append('KNOWN-LIMITATIONS.md: the awk section %s but awk %s in '
                 'the roster' % ('exists' if has_sec else 'is missing',
                                 'is' if here else 'is not'))
    # POSIX-GAPS scorecard.
    have = row_cells(t['gaps'], '| **Have**')
    big = row_cells(t['gaps'], '| **Missing, large, applicable**')
    if not have or not big:
        p.append('POSIX-GAPS.md: scorecard rows not found')
    else:
        hn = have[2].split(' (')[0].split()     # names, then a note
        bn = big[2].split(' (')[0].split()
        if str(len(hn)) != have[1]:
            p.append('POSIX-GAPS.md: Have says %s but lists %d names'
                     % (have[1], len(hn)))
        if str(len(bn)) != big[1]:
            p.append('POSIX-GAPS.md: Missing-large says %s but lists %d '
                     'names' % (big[1], len(bn)))
        if ('awk' in hn) != here:
            p.append('POSIX-GAPS.md: awk %s the Have list but %s in the '
                     'roster' % ('is in' if 'awk' in hn else 'is not in',
                                 'is' if here else 'is not'))
        if ('awk' in bn) == here:
            p.append('POSIX-GAPS.md: awk %s the Missing-large list but %s '
                     'in the roster' % ('is in' if 'awk' in bn
                                        else 'is not in',
                                        'is' if here else 'is not'))
    # ANACHRONISMS: the decline row is live exactly while awk is absent.
    decl = '| **`awk`** |' in t['anach']
    if decl == here:
        p.append('ANACHRONISMS.md: the awk decline row %s but awk %s in '
                 'the roster' % ('is live' if decl else 'is gone',
                                 'is' if here else 'is not'))
    # Floating point: only printf lacks it once awk ships.
    if here:
        for key in ('klim', 'gaps', 'conf', 'printf1'):
            m = re.search(NOFP, flat(t[key]), re.I)
            if m:
                p.append('%s: says "%s" but awk loads SANE; scope the '
                         'claim to printf' % (FILES[key], m.group(0)))
        pf = flat(t['printf1'])
        i = pf.find('No floating-point conversions')
        if i < 0 or 'printf' not in pf[i:pf.find('. ', i) if
                                       pf.find('. ', i) > 0 else None]:
            p.append('printf.1: the floating-point BUGS sentence is gone '
                     'or not scoped to printf')
    return p


def sec2_awk_row(gaps):
    """The `awk` row of POSIX-GAPS sec 2 (between its `## 2.` and `## 3.`
    headings), or None."""
    m = re.search(r'^## 2\. .*?(?=^## 3\. )', gaps, re.S | re.M)
    if not m:
        return None
    for line in m.group(0).splitlines():
        if line.startswith('| `awk` |'):
            return line
    return None


def check_awk_subset(t):
    """awk ships as a SUBSET, and POSIX-GAPS must say so where a reader
    counts: sec 1's Have row carries a note naming awk a subset (the count
    is names present, not conformance), and sec 2 has an awk row that
    classes the refusals NOT-YET / PERMANENT, names the gate that holds
    them (check-posixawk) and mentions every word of awk.1's REFUSED
    section -- so a refusal added to the man page cannot stay out of the
    gap ledger.  Silent while awk is withdrawn from the roster."""
    if not awk_present(t['fullimg']) or t['awk1'] is None:
        return []
    p = []
    have = row_cells(t['gaps'], '| **Have**')
    note = have[2].partition(' (')[2] if have else ''
    if not (note and 'awk' in note and 'SUBSET' in note and 'sec 2' in note):
        p.append('POSIX-GAPS.md sec 1: the Have row has no note saying awk '
                 'is a SUBSET and pointing at sec 2 -- the count reads as '
                 'full conformance')
    row = sec2_awk_row(t['gaps'])
    if row is None:
        return p + ['POSIX-GAPS.md sec 2: no `awk` row naming what awk '
                    'refuses']
    for need in ('**NOT-YET**', '**PERMANENT', 'check-posixawk'):
        if need not in row:
            p.append('POSIX-GAPS.md sec 2 awk row lacks %r' % need)
    words = refused_words(t['awk1'])
    if not words:
        return p + ['docs/man/awk.1: no REFUSED section to read']
    miss = sorted(w for w in words
                  if not re.search(r'(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])'
                                   % re.escape(w), row))
    if miss:
        p.append('POSIX-GAPS.md sec 2 awk row does not mention %s, which '
                 'awk.1 REFUSED names' % ', '.join(miss))
    return p


# ---- 7: egrep (and so `grep -E`) exists iff the Makefile UTILS say so ---
def egrep_present(mk):
    """The source of truth: is egrep a member of Makefile UTILS (egrep is
    an ordinary utility, unlike awk/nas/ld)? Parsed from the UTILS
    assignment and its backslash continuations."""
    m = re.search(r'^UTILS\s*:=\s*((?:[^\n]*\\\n)*[^\n]*)', mk, re.M)
    if not m:
        return None
    return 'egrep' in m.group(1).replace('\\', ' ').split()


def check_egrep_presence(t):
    """Docs, gates and source say `grep -E` works exactly when egrep ships.
    The claims follow the roster in BOTH directions: the day egrep is
    withdrawn, the prose that says grep -E hands off goes red; the day it
    lands, the rows and sentences that call -E a gap (a known_gap row in
    check_posixutil, the BRE-only ruling in the conformance and limits
    lists, grep.1's "-E is refused") do."""
    here = egrep_present(t['mk'])
    if here is None:
        return ['Makefile: UTILS not found (update check_doctruth.'
                'egrep_present)']
    p = []

    def want(cond, msg):
        if bool(cond) != here:
            p.append('%s but egrep %s in Makefile UTILS'
                     % (msg, 'is' if here else 'is not'))
    want(t['egrep1'] is not None, 'docs/man/egrep.1 '
         + ('exists' if t['egrep1'] is not None else 'is missing'))
    g1 = t['grep1']
    want(re.search(r'^\.B \\-E\b', g1, re.M) and 'egrep(1)' in g1,
         'docs/man/grep.1 ' + ('documents -E as a hand-off to egrep(1)'
         if re.search(r'^\.B \\-E\b', g1, re.M) else 'has no -E hand-off'))
    if 'E is refused' in g1 and here:
        p.append('docs/man/grep.1 still says -E is refused')
    gb = re.search(r'^GREPOPTS\s+asc\s+"([^"]*)"', t['grepbody'], re.M)
    if not gb:
        p.append('grepbody.s: GREPOPTS not found '
                 '(update check_doctruth.check_egrep_presence)')
    else:
        want('E' in gb.group(1), 'grepbody.s GREPOPTS %s -E'
             % ('has' if 'E' in gb.group(1) else 'lacks'))
    # check_posixutil: the -E row is a known_gap exactly while egrep is
    # absent; once it ships the SAME row is an ordinary oracle row.
    row = re.search(r"C\('grep', '-E .*?(?=\n    (?:C\(|#))", t['pxutil'],
                    re.S)
    if not row:
        p.append('check_posixutil.py: the grep -E row is gone (a passing '
                 'oracle row is never deleted)')
    else:
        want('known_gap' not in row.group(0), 'check_posixutil.py grep -E '
             'row %s known_gap' % ('lacks' if 'known_gap' not in row.group(0)
                                    else 'carries'))
    # The prose that calls -E out by ruling.
    gone = ('`grep -E` | ERE is out by ruling',)
    for key in ('conf', 'klim'):
        txt = flat(t[key])
        stale = ('BRE-only ruling for `grep -E`' in txt
                 or '`grep -E` | ERE is out by ruling' in txt)
        want(not stale, '%s %s the BRE-only ruling for grep -E'
             % (FILES[key], 'drops' if not stale else 'still states'))
    return p


def run_checks(t):
    return (check_banks(t) + check_set(t) + check_subst(t)
            + check_timer(t) + check_rosters(t)
            + check_awk_presence(t) + check_awk_subset(t)
            + check_egrep_presence(t))


def selftest(t):
    """Each mutation re-plants a stale claim; every one must go red."""
    def mut(key, old, new):
        assert old in t[key], (key, old)
        u = dict(t)
        u[key] = t[key].replace(old, new, 1)
        return u
    cases = []
    cases.append(('bank list grows to 15 entries (docs say 14)',
                  mut('proc', 'lda   #14\n            sta   PRC_FREE_CNT',
                      'lda   #15\n            sta   PRC_FREE_CNT')))
    cases.append(('bank list top moves to 7 (docs say 2-15)',
                  mut('proc', 'lda   #15\n:freelp', 'lda   #7\n:freelp')))
    cases.append(('arch reverts to probed free-list prose',
                  mut('arch', 'allocated from a FIXED free list',
                      'allocated from a probed free-list')))
    u = dict(t)
    u['src_nontest'] = ['src/kernel/boot.s']
    cases.append(('BankProbe called from the boot', u))
    cases.append(('support loses its process cap',
                  mut('supp', 'at most 15 processes', 'many processes')))
    cases.append(('set gains -u in the usage string',
                  mut('shblt', 'set -x|+x|-e|+e"',
                      'set -x|+x|-e|+e|-u|+u"')))
    cases.append(('sh.1 forgets set +x',
                  mut('man', 'set -x, set +x, set -e, set +e',
                      'set -x, set -e, set +e')))
    cases.append(('sh.1 forgets set -e',
                  mut('man', 'set -x, set +x, set -e, set +e',
                      'set -x, set +x')))
    cases.append(('sh.1 says pipelines refused again',
                  mut('man', 'The body is run by a nested sh, so pipelines, '
                      'redirections, lists and\nbackground operators inside '
                      'it mean what they say, as in\n$(ls | wc -l).',
                      'It is not a general subshell: pipelines, '
                      'redirections, lists and\nbackground operators inside '
                      'it are refused.')))
    cases.append(('SUB_GRAB starts refusing "|"',
                  mut('shexp', "cmp   #$A9                   ;')' high",
                      "cmp   #$FC\n            beq   :bad\n"
                      "            cmp   #$A9                   ;')' high")))
    cases.append(('timer comment says no timer programmed',
                  mut('timer', 'The REAL Mockingboard tier is NOT one of',
                      'Mockingboard: presence-only, no timer programmed, '
                      'NOT one of')))
    cases.append(('facts.py roster() grows its own stale literal again',
                  mut('facts', "| toolchain(root)",
                      "| {'nas', 'ld'}")))
    cases.append(('facts.py toolchain() stops reading check_man',
                  mut('facts', 'return set(check_man.TOOLCHAIN)',
                      "return {'nas', 'ld', 'awk', 'plasm'}")))
    cases.append(('facts.py literal lacks plasm (the 2026-11 drift)',
                  mut('facts', "| toolchain(root)",
                      "| {'nas', 'ld', 'awk'}")))
    cases.append(('awk leaves FULL_EXTRA_NAMES, the docs still say it ships',
                  mut('fullimg', "FULL_EXTRA_NAMES = ('nas', 'ld', 'plasm', 'awk')",
                      "FULL_EXTRA_NAMES = ('nas', 'ld', 'plasm')")))
    cases.append(('"not supplied" list names awk again',
                  mut('klim', '`bc`, `m4`, and `pax` are the large',
                      '`awk`, `bc`, `m4`, and `pax` are the large')))
    cases.append(('KNOWN-LIMITATIONS loses its awk section',
                  mut('klim', '## awk (`awk`, on the release disk)',
                      '## the awk question')))
    cases.append(('check_man TOOLCHAIN drops awk',
                  mut('manpy', "TOOLCHAIN = {'nas', 'ld', 'awk', 'plasm'}",
                      "TOOLCHAIN = {'nas', 'ld', 'plasm'}")))
    cases.append(('facts.py toolchain() hard-codes a list without awk',
                  mut('facts', 'return set(check_man.TOOLCHAIN)',
                      "return {'nas', 'ld', 'plasm'}")))
    cases.append(('ANACHRONISMS gets the awk decline row back',
                  mut('anach', '| ~~`awk`~~ | V7 |', '| **`awk`** | V7 |')))
    cases.append(('printf.1 says the machine has no floating point',
                  mut('printf1', "-- printf links no floating-point engine "
                      "(awk(1) does, through Apple's SANE). No",
                      "-- this machine has no floating point. No")))
    cases.append(('POSIX-GAPS Have count disagrees with its names',
                  mut('gaps', '| **Have** (binary or builtin) | 82 |',
                      '| **Have** (binary or builtin) | 81 |')))
    cases.append(('POSIX-GAPS lists awk as missing again',
                  mut('gaps', '| 3 | bc m4 pax (', '| 4 | awk bc m4 pax (')))
    u = dict(t)
    u['awk1'] = None
    cases.append(('awk.1 deleted while awk is in the roster', u))
    cases.append(('awk withdrawn from the roster, the docs unchanged',
                  mut('fullimg', "FULL_EXTRA_NAMES = ('nas', 'ld', 'plasm', 'awk')",
                      "FULL_EXTRA_NAMES = ('nas', 'ld', 'plasm')")))
    cases.append(('POSIX-GAPS Have row loses its awk-is-a-subset note',
                  mut('gaps', '(`awk` is a SUBSET of POSIX awk, not the '
                      'whole utility', '(`awk` is in')))
    cases.append(('POSIX-GAPS sec 2 loses its awk row',
                  mut('gaps', '| `awk` | a SUBSET (`man awk`)',
                      '| `awk2` | a SUBSET (`man awk`)')))
    cases.append(('the awk row drops a refusal (srand/rand)',
                  mut('gaps', '`srand`/`rand` (refused because',
                      'random numbers (refused because')))
    cases.append(('the awk row loses its NOT-YET class',
                  mut('gaps', '**NOT-YET** (POSIX requires it',
                      '**LATER** (POSIX requires it')))
    cases.append(('awk.1 REFUSED grows a word the ledger lacks',
                  mut('awk1', '.BR nextfile ,',
                      '.BR nextfile ,\n.B zorkbuiltin')))
    cases.append(('egrep leaves Makefile UTILS (docs still say it ships)',
                  mut('mk', 'mkfifo \\\n                  egrep\n',
                      'mkfifo\n')))
    cases.append(('docs/man/egrep.1 goes missing',
                  dict(t, egrep1=None)))
    cases.append(('the posixutil -E row regains known_gap',
                  mut('pxutil', "['-E', Q('ba+na'), '@F@'], files={'F': ['banana']}),",
                      "['-E', Q('ba+na'), '@F@'], files={'F': ['banana']},\n"
                      "      known_gap='x'),")))
    cases.append(('the posixutil -E row is deleted',
                  mut('pxutil', "C('grep', '-E matches", "C('grep', 'Z matches")))
    cases.append(('grep.1 says -E is refused again',
                  mut('grep1', 'Lines are truncated', '-E is refused. Lines are truncated')))
    cases.append(('grep.1 loses its -E hand-off paragraph',
                  mut('grep1', '.B \\-E\n', '.B \\-Z\n')))
    cases.append(('grepbody GREPOPTS drops E',
                  mut('grepbody', 'GREPOPTS    asc   "cnvilse:qxFf:E"',
                      'GREPOPTS    asc   "cnvilse:qxFf:"')))
    cases.append(('POSIX-CONFORMANCE regains the BRE-only -E gap row',
                  mut('conf', '| `mkdir -m` |',
                      '| `grep -E` | ERE is out by ruling: BRE only |\n| `mkdir -m` |')))
    cases.append(('KNOWN-LIMITATIONS regains the BRE-only ruling',
                  mut('klim', 'no ProDOS mode for',
                      'the BRE-only ruling for `grep -E` (awk alone speaks ERE); no ProDOS mode for')))
    bad = 0
    # A control that must stay GREEN: the opposite, coherent world (awk
    # withdrawn from the roster AND every claim reverted). Without it the
    # awk rule could be always-red and every mutant above would "prove" it.
    absent = dict(t)

    def edit(key, old, new):
        assert old in absent[key], (key, old)
        absent[key] = absent[key].replace(old, new, 1)
    edit('fullimg', "FULL_EXTRA_NAMES = ('nas', 'ld', 'plasm', 'awk')",
         "FULL_EXTRA_NAMES = ('nas', 'ld', 'plasm')")
    edit('manpy', "TOOLCHAIN = {'nas', 'ld', 'awk', 'plasm'}",
         "TOOLCHAIN = {'nas', 'ld', 'plasm'}")
    edit('klim', '`bc`, `m4`, and `pax` are the large',
         '`awk`, `bc`, `m4`, and `pax` are the large')
    edit('klim', '## awk (`awk`, on the release disk)', '## the awk question')
    edit('anach', '| ~~`awk`~~ | V7 |', '| **`awk`** | V7 |')
    edit('gaps', '| 3 | bc m4 pax (', '| 4 | awk bc m4 pax (')
    edit('gaps', '| **Have** (binary or builtin) | 82 |',
         '| **Have** (binary or builtin) | 81 |')
    have = [l for l in absent['gaps'].splitlines()
            if l.startswith('| **Have**')][0]
    cells = have.split('|')
    cells[3] = ' ' + ' '.join(x for x in cells[3].split() if x != 'awk') + ' '
    absent['gaps'] = absent['gaps'].replace(have, '|'.join(cells), 1)
    absent['awk1'] = None
    got = check_awk_presence(absent) + check_awk_subset(absent)
    if got:
        print('[check-doctruth] SELFTEST FAIL (control not green): '
              + '; '.join(got))
        bad += 1
    else:
        print('[check-doctruth] selftest ok (green): the coherent world '
              'with awk withdrawn passes the awk rule')
    # The egrep control: the coherent world with egrep withdrawn.
    gone = dict(t)
    gone['mk'] = gone['mk'].replace('mkfifo \\\n                  egrep\n',
                                    'mkfifo\n', 1)
    gone['egrep1'] = None
    gone['grep1'] = gone['grep1'].replace('.B \\-E\n', '.B \\-Z\n', 1) \
                                 .replace('egrep(1), ', '')
    gone['grepbody'] = gone['grepbody'].replace(
        'GREPOPTS    asc   "cnvilse:qxFf:E"',
        'GREPOPTS    asc   "cnvilse:qxFf:"', 1)
    gone['pxutil'] = gone['pxutil'].replace(
        "['-E', Q('ba+na'), '@F@'], files={'F': ['banana']}),",
        "['-E', Q('ba+na'), '@F@'], files={'F': ['banana']},\n"
        "      known_gap='x'),", 1)
    gone['conf'] = gone['conf'].replace(
        '| `mkdir -m` |',
        '| `grep -E` | ERE is out by ruling: BRE only |\n| `mkdir -m` |', 1)
    gone['klim'] = gone['klim'].replace(
        'no ProDOS mode for',
        'the BRE-only ruling for `grep -E` (awk alone speaks ERE); '
        'no ProDOS mode for', 1)
    got = check_egrep_presence(gone)
    if got:
        print('[check-doctruth] SELFTEST FAIL (control not green): '
              + '; '.join(got))
        bad += 1
    else:
        print('[check-doctruth] selftest ok (green): the coherent world '
              'with egrep withdrawn passes the egrep rule')
    for name, u in cases:
        got = run_checks(u)
        if not got:
            print('[check-doctruth] SELFTEST FAIL (stayed green): ' + name)
            bad += 1
        else:
            print('[check-doctruth] selftest ok (red): %s' % name)
    return bad


def main():
    t = load()
    bad = 0 if '--no-selftest' in sys.argv else selftest(t)
    if bad:
        print('[check-doctruth] FAIL: %d mutation(s) not caught' % bad)
        return 1
    if '--selftest-only' in sys.argv:
        return 0
    probs = run_checks(t)
    for x in probs:
        print('[check-doctruth] RED: ' + x)
    if probs:
        return 1
    print('[check-doctruth] PASS: bank list, set usage, $( ) operators, '
          'timer comment, command roster and the awk and egrep claims agree with '
          'the source')
    return 0


if __name__ == '__main__':
    sys.exit(main())
