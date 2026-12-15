"""posixawk_cases.py -- the rows of `make check-posixawk`: POSIX awk
constructs maux's awk does not have, HELD RED so the divergence is gated
(the way `printf %e` is in check_posixutil's KNOWN_GAPS).

A GAP row is a program the POSIX.1-2024 awk page requires (see `spec`)
and the host awk (the oracle) runs.  It must stay red against the host:
maux's awk refuses it, status 2, nothing on stdout, a diagnostic naming
`msg`.  Three outcomes are possible and only the first is green:

  red as declared   refused exactly so                        -> ok
  now passes        output and status equal the oracle's      -> FAIL: the gap
                    closed; retire the row by hand (and the docs/POSIX-GAPS.md
                    sec 2 `awk` row) rather than let it absorb silently
  anything else     a trap, garbage, another status, output   -> FAIL: red for
                    before the refusal                          the wrong reason

A CONTROL row is an ordinary program that must equal the oracle: it proves
the rig CAN go green (awk is on the image, SANE loads, the compare works),
so a wall of reds is not just "awk is missing".

`cls` is NOT-YET (the construct is a fence of the first slice, not a
machine limit) or PERMANENT (the design forbids it); the reasons are in
docs/POSIX-GAPS.md sec 2 and are not restated here.  `covers` names the
words of docs/man/awk.1 REFUSED the row exercises; check_posixawk.py
refuses to run if a word of that section has no row, so the man page and
this table cannot drift apart.
"""

GAPS = []
CONTROLS = []


def _case(group, name, prog, inp, files, noinput, msg, spec, cls, covers,
          kind):
    return dict(group=group, name=name, prog=prog, inp=inp, args=[],
                files=files or {}, results=[], refuse=(kind == 'gap'),
                foreign=False, argv=[], noinput=noinput, hand=None, msg=msg,
                either=None, ovlhack=None, kind=kind, spec=spec, cls=cls,
                covers=list(covers))


def G(name, prog, msg, spec, cls, covers, inp='', files=None,
      noinput=True):
    GAPS.append(_case('gap', name, prog, inp, files, noinput, msg, spec,
                      cls, covers, 'gap'))


def K(name, prog, inp='', noinput=False):
    CONTROLS.append(_case('control', name, prog, inp, None, noinput, None,
                          'control', None, [], 'control'))


# ---- controls: must equal the host awk --------------------------------
K('fields and printf', '{ printf "%s:%d\\n", $1, NF }',
  inp='a b c\nd e\n')
K('arithmetic and sqrt', 'BEGIN { printf "%d %.4f\\n", 2 ^ 3, sqrt(2) }',
  noinput=True)
K('arrays and delete', 'BEGIN { a[1] = 1; a[2] = 2; delete a[1]; '
  'n = 0; for (k in a) n++; print n }', noinput=True)

# ---- gaps: POSIX requires them, the host runs them, maux refuses ------
G('user function', 'function f(x) { return x + 1 }\nBEGIN { print f(1) }',
  'function', 'The awk language also provides user-defined functions.',
  'NOT-YET', ['function'])
G('getline < file',
  'BEGIN { while ((getline l < "@A@") > 0) print l }', 'getline',
  'getline < expression: all forms of getline shall return 1 for '
  'successful input, zero for end-of-file, and -1 for an error.',
  'NOT-YET', ['getline'], files={'A': 'one\ntwo\n'})
G('close', 'BEGIN { print close("nothing") }', 'close',
  'close(expression): if the close was successful, the function shall '
  'return zero; otherwise, it shall return non-zero.',
  'NOT-YET', ['close'])
G('system', 'BEGIN { r = system("true"); print "r=" r }', 'system',
  'system(expression): execute the command given by expression in a '
  'manner equivalent to the system() function.',
  'NOT-YET', ['system'])
G('output pipe', 'BEGIN { print "piped" | "cat" }', 'pipe',
  'print > expression, print | expression: the third form shall write '
  'output onto a stream piped to the input of a command.',
  'NOT-YET', ['print', 'printf'])
G('srand and rand',
  'BEGIN { srand(1); x = rand(); print (x >= 0 && x < 1) }', 'rand',
  'rand(): return a floating point pseudo-random number n, such that '
  '0 <= n < 1.  The sequence is unspecified, so the row asserts the range.',
  'NOT-YET', ['rand', 'srand'])
G('exp', 'BEGIN { printf "%.4f\\n", exp(1) }', 'exp',
  'The arithmetic functions, except for int, shall be based on the ISO C '
  'standard.', 'NOT-YET', ['exp'])
G('log', 'BEGIN { printf "%.4f\\n", log(10) }', 'log',
  'as exp', 'NOT-YET', ['log'])
G('sin', 'BEGIN { printf "%.4f\\n", sin(1) }', 'sin',
  'as exp', 'NOT-YET', ['sin'])
G('cos', 'BEGIN { printf "%.4f\\n", cos(1) }', 'cos',
  'as exp', 'NOT-YET', ['cos'])
G('atan2', 'BEGIN { printf "%.4f\\n", atan2(0, -1) }', 'atan2',
  'as exp', 'NOT-YET', ['atan2'])
G('non-integral exponent', 'BEGIN { printf "%.4f\\n", 2 ^ 0.5 }',
  'exponent',
  'expr1 ^ expr2 shall be equivalent to the value returned by the ISO C '
  'function call pow(expr1, expr2).', 'NOT-YET', [])
G('ENVIRON', 'BEGIN { print (length(ENVIRON["PATH"]) > 0) }', 'ENVIRON',
  'ENVIRON: all environment variables shall be visible via the awk '
  'variable ENVIRON.', 'NOT-YET', ['ENVIRON'])
G('nextfile', 'FNR == 2 { nextfile }\n{ print }', 'nextfile',
  'POSIX.1-2024: the nextfile statement shall cause all further '
  'processing of the current input file to be abandoned.',
  'NOT-YET', ['nextfile'], inp='a\nb\nc\n', noinput=False)
G('empty RS (paragraph mode)',
  'BEGIN { RS = "" }\n{ print NR ": " $1 "|" NF }', 'paragraph mode',
  'If RS is null, then records are separated by sequences consisting of a '
  '<newline> plus one or more blank lines.', 'NOT-YET', ['RS'],
  inp='a b\nc\n\nd\n', noinput=False)
G('string past 255 characters',
  'BEGIN { for (i = 0; i < 30; i++) s = s "0123456789"; print length(s) }',
  '255',
  'Implementations shall support records terminated with the specified '
  'separator up to {LINE_MAX} bytes.', 'PERMANENT', [])
