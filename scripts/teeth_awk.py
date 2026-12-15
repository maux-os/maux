#!/usr/bin/env python3
"""teeth_awk.py -- the sabotage runner behind check-awk (docs/AWK-NOTES.md
sec 14, "prove the teeth of every gate"), on scripts/teeth_lib.py (HYG-4).
NOT a gate and in no sweep (`make check-awk-teeth` runs it): it edits one awk
source, rebuilds the awk image, runs the gate rows that should notice and
requires the tooth's NAMED rows RED (and its controls green) with the
sabotaged build DIFFERING from the good one. It restores from the bytes it
captured (never `git checkout`) and the final rebuild must reproduce the good
artifacts. Exit status: teeth_lib.py (0 all behaved, 1 a tooth did not bite,
2 the runner or its spec is broken).

  python3 scripts/teeth_awk.py                  # every tooth
  python3 scripts/teeth_awk.py guard-removed    # by tooth name (first token)
  python3 scripts/teeth_awk.py --dry            # static lint, builds nothing
  python3 scripts/teeth_awk.py --observe NAME   # which rows fail, no verdict

THE RED ROWS ARE DECLARED FROM DESIGN. Each tooth names the rows it was built
to break (read from the case list and the mutation) and, for most, two or
three rows of the same selection that must stay green. They have NOT yet been
observed on a machine: the first run on the box is
`python3 scripts/teeth_awk.py --observe` (prints the rows that failed per
tooth, judges nothing), after which a declaration that is too strong or too
weak is corrected to the observed set. A row id that no longer exists in the
case list stops this file at load (the lint cannot go stale silently).

Rule: a tooth that breaks one thing names it (ALL); a tooth that breaks a
class of rows names the likely ones and uses ANY.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import teeth_lib as T  # noqa: E402

try:
    import awk_cases  # noqa: E402
except Exception as e:                                   # noqa: BLE001
    raise SystemExit('teeth_awk: cannot read the case list (%s: %s)'
                     % (type(e).__name__, e))

#: every row id check_awk.py can print: group/name, plus the heap ratchet
LABELS = {'%s/%s' % (c['group'], c['name']) for c in awk_cases.CASES}
LABELS.add('ratchet/heap after numinit')


def selected(sel):
    """The row ids `check_awk.py SEL...` prints (its own selection rule:
    a group name OR a case name; `ratchet` adds the heap row)."""
    ids = {'%s/%s' % (c['group'], c['name']) for c in awk_cases.CASES
           if c['group'] in sel or c['name'] in sel}
    if 'ratchet' in sel:
        ids.add('ratchet/heap after numinit')
    return ids


AW = 'src/awk/'
A0, A1, A2, A3, A4, A5, A6, A7, A8 = (AW + 'awk%d.pla' % i for i in range(9))
EQU = AW + 'awkre.equ'

#: (name + why, file, old, new, check_awk selection, red rows, controls, rule)
#: Row ids are 'group/name'. ANY = at least one of the named rows is red.
SPECS = [
    ('guard-removed (the stack guard answers "fine": the 100-level rows '
     'crash instead of being refused)',
     A1, 'SKBAD   LDA     #0\n        TAY', 'SKBAD   LDA     #1\n        LDY     #0',
     ['depth'],
     ['depth/paren 100', 'depth/rightadd 100', 'depth/rightcat 100',
      'depth/neg 100', 'depth/not 100'],
     ['depth/paren 10'], T.ANY),
    ('hibit-removed (the engine compares high-bit text: low-ASCII text '
     'never matches a literal)',
     A8, '    hibit(s + 1, hbuf, ^s)\n',
     '    memcpy(hbuf, s + 1, ^s)\n    ^(hbuf + ^s) = 0\n',
     ['re', 're2'],
     ['re/classes', 're/alternation', 're/plus question', 're/anchors',
      're2/optional', 're2/case sensitive'],
     ['re/quantified group refused', 're2/empty regex matches'], T.ANY),
    ('negative-zero (nz removed: -0 prints)',
     A2, '    nc = nz(nc)\n', '', ['str'],
     ['str/printf negative zero'], ['str/length', 'str/index'], T.ALL),
    ('hash-multiplier (31 becomes 30: for-in order is not the oracle\'s)',
     A1, '        LDA     #5\n        STA     NS3\nHSSH',
     '        LDA     #4\n        STA     NS3\nHSSH',
     ['flow', 'arr'],
     ['flow/for in order', 'flow/for in strings', 'flow/array growth order',
      'arr/word count'],
     ['flow/if else chain', 'flow/while and break'], T.ANY),
    ('escape-keeps-backslash (an unknown string escape keeps its backslash)',
     A3, '                    if c < 0\n                        syntax("non-terminated string")\n                    fin\n',
     '                    if c < 0\n                        syntax("non-terminated string")\n                    fin\n                    tadd(92)\n',
     ['str'],
     ['str/sub gsub'], ['str/length', 'str/index', 'str/string escapes'], T.ALL),
    ('exit-in-begin-skips-end (the END loop starts with the exit status '
     'still set)',
     A6, '    r = 0\n    p = rend[0]\n    while p and r <> X_EXIT',
     '    p = rend[0]\n    while p and r <> X_EXIT',
     ['flow'],
     ['flow/exit code', 'flow/exit in main runs END'],
     ['flow/if else chain', 'flow/while and break'], T.ANY),
    ('substr-clamp (m <= 0 becomes m < 0)',
     A7, '            if m <= 0\n                m = 1\n            elsif m > k',
     '            if m < 0\n                m = 1\n            elsif m > k',
     ['str'],
     ['str/substr'], ['str/length', 'str/index'], T.ALL),
    ('gsub-empty-after-match (an empty match right after a match counts)',
     A7, '                if not mflag\n                    num++\n                    subrepl(r, s + 1 + ms, 0)',
     '                if 1\n                    num++\n                    subrepl(r, s + 1 + ms, 0)',
     ['str'],
     ['str/gsub empty match', 'str/gsub on record'],
     ['str/length', 'str/index'], T.ANY),
    ('crlf (CR followed by LF is two line ends)',
     A1, 'RDNC    CMP     #10\n        BNE     RDCLR\n        LDA     (NP2),Y\n        BEQ     RDLF\n',
     'RDNC    CMP     #10\n        BNE     RDCLR\n        LDA     (NP2),Y\n        BRA     RDLF\n',
     ['diverge'],
     ['diverge/crlf is one line end'], ['diverge/hex field is a string'], T.ALL),
    ('out-full-buffer (a buffer flushed at 256 bytes leaves awk unconverted: outconv\'s count is 8 bits)',
     A2, '        k = 255 - os_cnt[st]\n        if k > n\n            k = n\n        fin\n        memcpy(os_buf[st] + os_cnt[st], p, k)\n        os_cnt[st] = os_cnt[st] + k\n        p = p + k\n        n = n - k\n        if os_cnt[st] == 255\n',
     '        k = 256 - os_cnt[st]\n        if k > n\n            k = n\n        fin\n        memcpy(os_buf[st] + os_cnt[st], p, k)\n        os_cnt[st] = os_cnt[st] + k\n        p = p + k\n        n = n - k\n        if os_cnt[st] == 256\n',
     ['out'],
     ['out/print across output buffers', 'out/printf across output buffers',
      'out/one print longer than a buffer', 'out/a buffer filled exactly'],
     ['out/a short print is under one buffer'], T.ALL),
    ('nr-stale-string (csetnr leaves the old string on the NR cell)',
     A5, 'def csetnr(c, lo, hi)#0\n    cfree(c)\n', 'def csetnr(c, lo, hi)#0\n',
     ['flow', 'rec'],
     ['rec/empty lines', 'rec/no trailing newline'],
     ['rec/print all', 'rec/sum columns', 'rec/NF NR'], T.ANY),
    ('engine-zp-collision (the regex engine\'s return cell collides with '
     'the SANE page)',
     EQU, 'RE_RET      equ   $40', 'RE_RET      equ   $3E',
     ['re', 're2'],
     ['re/leftmost longest', 're/group alternation', 're/plus question',
      're/classes', 're2/group star', 're2/longest alternation'],
     ['re/quantified group refused', 're2/counted nullable group refused'], T.ANY),
    ('regex-star-fold (the bracket-alternation fold accepts any character)',
     A8, '            if c == \']\' or c == \'^\' or c == \'\\\\\' or c == \'-\' or c == \'[\'',
     '            if c == 1000',
     ['re2'],
     ['re2/fold refuses close bracket', 're2/fold refuses range dash'],
     ['re2/optional', 're2/group star'], T.ANY),
    # ---- round 1 ----
    ('forin-immediate-free (for-in frees the deleted element at once)',
     A5, '    cfree(e + 4)\n    if iterdep\n', '    cfree(e + 4)\n    if 0\n',
     ['uaf', 'r3-uaf'],
     ['uaf/deleting every element during the loop',
      'uaf/free list reused after the loop', 'r3-uaf/delete whole in for in',
      'r3-uaf/nested for in deleting'],
     ['r3-uaf/field ref after NF shrink', 'r3-uaf/cell after $0 reassign'],
     T.ANY),
    ('cache-printed (print uses a CONVFMT string cached on the cell)',
     A6, '    if ^c & F_STR and not (^c & F_CCH)\n', '    if ^c & F_STR\n',
     ['cache', 'r3-cache'],
     ['cache/CONVFMT used by concatenation, OFMT by print',
      'r3-cache/OFMT after CONVFMT use', 'r3-cache/OFMT change after print'],
     ['cache/integral numbers ignore both formats',
      'cache/a copy of an unconverted number stays a number'], T.ANY),
    ('convfmt-generation (a CONVFMT change does not invalidate the cache)',
     A6, '            cdef = scmp(cstr(c), @dfltfmt) == 0\n            cgen++\n',
     '            cdef = scmp(cstr(c), @dfltfmt) == 0\n',
     ['cache', 'r3-cache'],
     ['cache/CONVFMT changed twice', 'cache/CONVFMT changed 256 times',
      'r3-cache/CONVFMT change after use'],
     ['cache/integral numbers ignore both formats',
      'cache/a copy of an unconverted number stays a number'], T.ANY),
    ('argv-frozen (ARGV is read only up to two operands)',
     A6, '        if argi >= ac\n            break\n',
     '        if argi >= 2\n            break\n',
     ['argv', 'r3-argv'],
     ['argv/ARGC grown with an assignment', 'r3-argv/ARGV add file',
      'argv/ARGC zero reads nothing'],
     ['argv/operands seen in order', 'r3-argv/ARGV skip empty'], T.ANY),
    ('print-no-rollback (a refused print keeps its partial line)',
     A6, '    pmark = os_cnt[st]\n    pstream = st\n    if not a\n',
     '    pmark = -1\n    pstream = st\n    if not a\n',
     ['print'],
     ['print/refused arithmetic leaves no partial line',
      'print/printf too few args leaves nothing',
      'print/printf star too few args'],
     ['print/earlier lines stay'], T.ANY),
    ('overlay-unbounded (the overlay length is no longer bounded)',
     A6, '    if n > $1980 or', '    if n > $7FFF or',
     ['overlay length just over'],
     ['ovl/overlay length just over'], [], T.ALL),
    ('incdec-direction (the decrement adds)',
     A5, '            if x & 2\n                numsub(c + 3, c + 3, @v1)\n',
     '            if x & 1\n                numsub(c + 3, c + 3, @v1)\n',
     ['incr decr'],
     ['expr/incr decr'], [], T.ALL),
    ('fs-never-refreshed (assigning FS does not reach the next record)',
     A6, '        is VS_FS\n            fsclean = 0\n',
     '        is VS_FS\n            fsclean = fsclean\n',
     ['r3-fs', 'r4-fs'],
     ['r3-fs/FS change mid stream',
      'r4-fs/FS assigned in rule takes effect next record',
      'r4-fs/FS incremented'],
     ['r3-fs/default blanks tabs', 'r3-fs/-F regex'], T.ANY),
    ('regex-bare-plus (a regex literal followed by + parses as an operand)',
     A4, '            if tok == \'+\' or tok == \'-\'\n                p = 6\n',
     '            if 0\n                p = 6\n',
     ['grammar'],
     ['grammar/regex literal then plus is a concatenation'],
     ['grammar/empty group is fine', 'grammar/next in a main rule is fine'],
     T.ALL),
    ('next-in-begin-ok (next in BEGIN is accepted)',
     A4, '            if inbe\n                synerr()\n',
     '            if 0\n                synerr()\n',
     ['grammar', 'r3-misc'],
     ['grammar/next inside a block in BEGIN'],
     ['grammar/next in a main rule is fine', 'grammar/empty group is fine'],
     T.ALL),
    ('empty-alternative-ok (an empty alternative is accepted)',
     A8, '    if rc() == \'|\' and rpos == st\n', '    if 0\n',
     ['grammar', 'r3-misc'],
     ['grammar/empty alternative first', 'grammar/empty alternative in a group',
      'r3-misc/empty alternative'],
     ['grammar/empty group is fine'], T.ANY),
    ('print-paren-unary (print (e) followed by a unary term is parsed as '
     'one expression)',
     A4, '    if pend\n        n = primary()\n    elsif tok == \'!\'\n',
     '    if tok == \'!\'\n',
     ['grammar'],
     ['grammar/print (expr) then a unary term is a concatenation',
      'grammar/print (expr) plus', 'grammar/print (expr) minus'],
     ['grammar/empty group is fine', 'grammar/next in a main rule is fine'],
     T.ANY),
    # ---- round 2 ----
    ('dead-mark-aliased (the dead mark of an element is a flag the loop '
     'also sets)',
     A5, '                    if not ^(e + 17)\n',
     '                    if not (^(e + 4) & F_CCH)\n',
     ['a converted element stays in the loop', 'word count printed twice',
      'printf s of element then for in'],
     ['cch/a converted element stays in the loop',
      'r4-cch/word count printed twice',
      'r4-cch/printf s of element then for in'], [], T.ANY),
    ('cgen-a-byte (the CONVFMT generation counter wraps at 256)',
     A0, 'word cgen ', 'byte cgen ',
     ['r4-cache', 'cache'],
     ['cache/CONVFMT changed 256 times',
      'cache/CONVFMT changed 300 times, ends where it began'],
     ['cache/integral numbers ignore both formats',
      'r4-cache/CONVFMT set to the same text'], T.ANY),
    ('arena-shrunk (a record buffer 900 bytes bigger leaves less arena)',
     A6, '    recbuf = mal(258)\n', '    recbuf = mal(1158)\n',
     ['ratchet'],
     ['ratchet/integer keys 158', 'ratchet/string keys 148',
      'ratchet/word count 150 distinct words'],
     ['ratchet/distinct variables 48'], T.ANY),
    ('heap-floor (600 bytes of data, twice: live and pristine copy)',
     A0, 'byte itb[12]', 'byte itb[600]',
     ['ratchet'],
     ['ratchet/heap after numinit'], [], T.ALL),
    # ---- round 2/3 (ARGC edges) ----
    ('argc-negative-ignored (a negative ARGC inside a file does not end '
     'the input)',
     A6, '(ah < 0 or (ah == 0 and ac >= 0 and argi > ac))',
     '(0 or (ah == 0 and ac >= 0 and argi > ac))',
     ['ARGC negative once a file is open'],
     ['argv/ARGC negative once a file is open'], [], T.ALL),
    ('v-argc-overwritten (-v ARGC=1 is overwritten when ARGV is built)',
     A6,
     '    mkargv()                    // before -v, so that -v ARGC=1 is not overwritten\n    for k = 0 to nv - 1\n        p = vopt[k]\n        n = isasg(p)\n        if not n\n            usage()\n        fin\n        doasg(p, n)\n    next\n',
     '    for k = 0 to nv - 1\n        p = vopt[k]\n        n = isasg(p)\n        if not n\n            usage()\n        fin\n        doasg(p, n)\n    next\n    mkargv()\n',
     ['-v ARGC=1 reads no operands'],
     ['argv/-v ARGC=1 reads no operands'], [], T.ALL),
    ('printf-flags (the - and + flags swap)',
     A7, "                is '-'\n                    fl = fl | 1\n                    break\n                is '+'\n                    fl = fl | 2",
     "                is '-'\n                    fl = fl | 2\n                    break\n                is '+'\n                    fl = fl | 1",
     ['printf'],
     ['printf/flags', 'printf/field widths'],
     ['printf/extra args', 'printf/e forms'], T.ANY),
    # ---- AWK-LAND: the command-line index (docs/AWK-LAND-NOTES.md sec 3.3) ----
    ('argv-start (the option scan starts at argv[2]: PLASM-FIX moved the '
     'program name, and an off-by-one here reads the program from the '
     'wrong word)',
     A6, '    argc = ^$0200\n    i = 1\n', '    argc = ^$0200\n    i = 2\n',
     ['operands seen in order', 'two files', 'v option',
      '-v ARGC=1 reads no operands'],
     ['argv/operands seen in order', 'rec/two files'], [], T.ALL),
]


def check_spec(name, sel, red, controls):
    """The static half the library cannot do: every declared row id is a
    row check_awk.py prints for exactly this selection."""
    ids = selected(sel)
    for r in list(red) + list(controls):
        if r not in LABELS:
            raise SystemExit('teeth_awk: %s names row %r, which is not in '
                             'the case list (renamed? fix the declaration)'
                             % (name.split()[0], r))
        if r not in ids:
            raise SystemExit('teeth_awk: %s names row %r, which its '
                             'selection %r does not run' % (name.split()[0],
                                                            r, sel))


def tooth(name, fn, old, new, sel, red, controls, rule):
    check_spec(name, sel, red, controls)
    cmd = ('python3', 'scripts/check_awk.py') + tuple(sel)
    return T.Tooth(
        name, edits=[T.Edit(fn, old, new)],
        checks=[T.Check(cmd, 'awk', T.Rows(red=red, controls=controls,
                                           rule=rule))],
        witness=T.Changed(['build/awk.cut', 'build/awkp.ovl',
                           'build/awkre.bin'], T.ANY))


#: the open-intent teeth: they run scripts/check_awk_open.py (the machine rows
#: that check-awk's differential cannot hold: a second process holding the
#: file, a FIFO node, a locked file), whose output the 'tagged' reporter reads
#: (`[check-awk-open] O6: PASS|FAIL`).  (name + why, old, new, count, red, controls)
OPEN_SPECS = [
    ('open-input-plain (an input operand opens with no intent, so a file one '
     'writer holds is $50)',
     "ifd = openx(s, OPEN_RO)", "ifd = openx(s, OPEN_PLAIN)", 1,
     ['O6'], ['O8']),
    ('open-append-plain (print >> opens with no intent: a second appender '
     'is $50 and the mark is not moved)',
     "ref = openx(name, OPEN_APPEND)", "ref = openx(name, OPEN_PLAIN)", 2,
     ['O7'], ['O8']),
    ('truncate-removed (print > no longer truncates the file it opened)',
     "if ref and fileio:seteof(ref, 0, 0)",
     "if ref and 0 and fileio:seteof(ref, 0, 0)", 1,
     ['O2'], ['O8']),
    ('locked-ignored (a failed SET_EOF is ignored: a locked file is opened '
     'and written to)',
     "if ref and fileio:seteof(ref, 0, 0)",
     "if ref and (fileio:seteof(ref, 0, 0) and 0)", 1,
     ['O3'], ['O2', 'O8']),
    ('destroy-first (print > DESTROYs the file, so a typed file becomes TXT)',
     "ref = openx(name, OPEN_PLAIN)\n        if not ref",
     "fileio:destroy(name)\n        ref = openx(name, OPEN_PLAIN)\n        if not ref", 1,
     ['O1'], ['O2']),
    ('fifo-write-elsewhere (the opened file or FIFO is never written: the '
     'stream is bound to fd 1, so `hi` goes to the glass and the reader '
     'gets nothing)',
     "    os_ref[i] = ref\n    return i", "    os_ref[i] = 1\n    return i", 1,
     ['O4'], ['O3']),
]


def open_tooth(name, old, new, count, red, controls):
    cmd = ('python3', 'scripts/check_awk_open.py') + tuple(red + controls)
    return T.Tooth(
        name, edits=[T.Edit(A6, old, new, count=count)],
        checks=[T.Check(cmd, 'tagged', T.Rows(red=red, controls=controls,
                                              rule=T.ALL))],
        witness=T.Changed(['build/awk.cut', 'build/awkp.ovl',
                           'build/awkre.bin'], T.ANY))


#: the Fowler-lane teeth: they run scripts/check_awk_fowler.py on the named rows only (the
#: lane's own `ID ...` selection, no ledger check) and read its `[check-awk-fowler] ID: PASS|FAIL`
#: lines with the 'tagged' reporter.  Rows are named by CONTENT (file, regex, subject), looked up
#: in vendor/fowler, because upstream may renumber lines.
#: (name + why, old, new, red rows, control rows)
#: A red row must FAIL (a wrong answer), not hang: under the first tooth `(ab|cd)e`, `aba|bab|bba` and
#: `(a|b|c|d|e)f` never finish, and a hung row wedges the batch (the lane then has no verdict, rc 2).
FOWLER_SPECS = [
    ('fowler-union-drops-b (alternation distribution: the union of two '
     'alternative sets keeps only the first set, so the second alternative '
     'never matches)',
     "        sadd(a, *(b + 2 + i * 2))\n", "        sadd(a, *(a + 2))\n",
     [('basic.dat', 'aba|bab', 'baaabbbaba'),
      ('basic.dat', '(foo|(bar))!bas', 'bar!bas'),
      ('basic.dat', '(foo|bar)!bas', 'bar!bas')],
     [('basic.dat', 'ab|a', 'xabc'), ('basic.dat', '(..)*(...)*', 'abcd')]),
    ('fowler-longest-becomes-shortest (among alternatives that start at '
     'the same place the SHORTEST wins)',
     "ms == bs and me > be", "ms == bs and me < be",
     [('basic.dat', 'ab|a', 'xabc'), ('basic.dat', 'ab|a', 'xxabc')],
     [('basic.dat', '(..)*(...)*', 'abcd'), ('basic.dat', 'a|b|c|d|e', 'e')]),
]


def fowler_ids(rows):
    """Row ids for (file, regex, subject) triples, by content, from the
    corpus the lane reads.  A triple that is absent or not unique stops the
    runner (a vendor refresh must not silently retarget a tooth)."""
    import check_awk_fowler as W
    try:
        have, _ = W.load_rows()
    except FileNotFoundError as e:
        raise SystemExit('teeth_awk: %s missing -- make vendor-fowler' % e)
    out = []
    for f, rx, st in rows:
        hit = [r['name'] for r in have if (r['file'], r['regex'],
                                            r['string']) == (f, rx, st)]
        if len(hit) != 1:
            raise SystemExit('teeth_awk: Fowler row %s /%s/ on %r matches '
                             '%d rows, want exactly 1' % (f, rx, st,
                                                          len(hit)))
        out.append(hit[0])
    return out


def fowler_tooth(name, old, new, red, controls):
    red, controls = fowler_ids(red), fowler_ids(controls)
    cmd = ('python3', 'scripts/check_awk_fowler.py') + tuple(red + controls)
    return T.Tooth(
        name, edits=[T.Edit(A8, old, new)],
        checks=[T.Check(cmd, 'tagged', T.Rows(red=red, controls=controls,
                                              rule=T.ALL))],
        witness=T.Changed(['build/awk.cut', 'build/awkp.ovl',
                           'build/awkre.bin'], T.ANY))


#: what the build derives from src/awk: deleted before every rebuild (the
#: library owns the GNU make 3.81 whole-second mtime wait), and the good
#: hashes the restore rebuild must reproduce. awk.po carries file dates.
ARTIFACTS = ['build/awk.pla', 'build/awk.mod', 'build/awkp.pla',
             'build/awkp.mod', 'build/awk.cut', 'build/awkp.ovl',
             'build/awkre.bin',
             T.Path('build/awk.po', deterministic=False,
                    reason='a2til writes the image\'s file dates')]

T.main('awk', [tooth(*s) for s in SPECS] + [open_tooth(*s) for s in OPEN_SPECS]
       + [fowler_tooth(*s) for s in FOWLER_SPECS],
       match=T.TOKEN,
       prep=T.Cmd('make build/awk.cut build/awkre.bin && '
                  'python3 scripts/build_awk_image.py'),
       artifacts=ARTIFACTS)
