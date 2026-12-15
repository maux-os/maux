"""awk_cases.py -- the differential corpus of `make check-awk` (docs/AWK-NOTES.md sec 14).

Every case is run through the host oracle (/usr/bin/awk, Kernighan's awk 20200816) and through
maux's awk on the emulator; stdout, the exit status and every named result file are compared
byte for byte.  A case dict: name, group, prog (the program text, staged as a -f file), inp (the
text of the main input file, '' for none), args (words typed before -f: options), files (extra
input files {tag: text}), results (names of files the program writes), refuse (True: both must
exit 2 -- the oracle may succeed, maux refuses by design), foreign (stage the input as low-ASCII
LF text instead of maux text), argv (words typed after the input file).
"""

CASES = []


def C(group, name, prog, inp='', args=(), files=None, results=(), refuse=False, foreign=False,
      argv=(), noinput=False, hand=None, msg=None, either=None, ovlhack=None):
    CASES.append(dict(group=group, name=name, prog=prog, inp=inp, args=list(args),
                      files=files or {}, results=list(results), refuse=refuse,
                      foreign=foreign, argv=list(argv), noinput=noinput, hand=hand, msg=msg, either=either,
                      ovlhack=ovlhack))


L3 = 'alpha beta gamma\none two three\nx y\n'
NUMS = '3 4\n10 20\n-1 5.5\n0 0\n'
CSV = 'a,b,c\n1,2,3\n,,x\n'

# ---- BEGIN only, expressions --------------------------------------------------------
C('expr', 'integer add', 'BEGIN { print 1 + 2 }', noinput=True)
C('expr', 'precedence', 'BEGIN { print 2 + 3 * 4, (2 + 3) * 4, 2 ^ 3 ^ 2, -2 ^ 2, 7 % 3, -7 % 3 }', noinput=True)
C('expr', 'division', 'BEGIN { print 7 / 2, 1 / 3, 22 / 7, 1e6 / 3, 100 / 8 }', noinput=True)
C('expr', 'big and small', 'BEGIN { print 1e6, 123456789012, 0.1 + 0.2, 1e300 * 1e300, 100000 * 100000, 2 ^ 53 }', noinput=True)
C('expr', 'concatenation', 'BEGIN { x = "a" "b" 1 + 2 "c"; print x; print 1 " " 2, 3 }', noinput=True)
C('expr', 'unary minus concat', 'BEGIN { print -1 " " -1; print 1 - 1 " " 1 }', noinput=True)
C('expr', 'comparison', 'BEGIN { print (1 == 1.0), ("a" < "b"), ("10" < "9"), (10 < 9), ("abc" < "abd") }', noinput=True)
C('expr', 'logic', 'BEGIN { print (1 && 0), (1 || 0), !0, !1, !"", !"a", (0 || "x") }', noinput=True)
C('expr', 'ternary', 'BEGIN { x = 5; print (x > 3 ? "big" : "small"); print (x < 3 ? "big" : "small") }', noinput=True)
C('expr', 'assign ops', 'BEGIN { x = 10; x += 5; x -= 3; x *= 2; x /= 4; x %= 4; x ^= 3; print x }', noinput=True)
C('expr', 'incr decr', 'BEGIN { i = 5; print i++, i, ++i, i--, i, --i }', noinput=True)
C('expr', 'string to number', 'BEGIN { print "3x" + 1, "x3" + 1, " 12 " + 1, ".5" + 1, "1e2" + 1 }', noinput=True)
C('expr', 'uninitialised', 'BEGIN { print x + 1, "[" x "]", length(x), (x == 0), (x == "") }', noinput=True)
C('expr', 'int and sqrt', 'BEGIN { print int(3.9), int(-3.9), int("4x"), int(""), sqrt(16), sqrt(2) }', noinput=True)
C('expr', 'number output', 'BEGIN { print 3.0, 3.10, 1e-5, 123456.789, 1234567.89, 0.000001234, 100 / 3 }', noinput=True)
C('expr', 'convfmt', 'BEGIN { CONVFMT = "%.2g"; a = 3.14159; b = a ""; print b; x[a] = 1; for (k in x) print k }', noinput=True)
C('expr', 'ofmt', 'BEGIN { OFMT = "%.2f"; print 3.14159, 3, 1e6 + 0.5; x = 3.14159 ""; print x }', noinput=True)
C('expr', 'division by zero', 'BEGIN { print 1 / 0 }', noinput=True)
C('expr', 'modulo by zero', 'BEGIN { print 1 % 0 }', noinput=True)
C('expr', 'in operator', 'BEGIN { a["x"] = 1; print ("x" in a), ("y" in a); if ("y" in a) print "no"; else print "ok" }', noinput=True)
C('expr', 'multi subscripts', 'BEGIN { a[1, 2] = "p"; a["x", "y"] = "q"; for (k in a) { split(k, parts, SUBSEP); print parts[1], parts[2], a[k] }; print ((1, 2) in a) }', noinput=True)

# ---- control flow -----------------------------------------------------------------------
C('flow', 'if else chain', 'BEGIN { for (i = 1; i <= 5; i++) { if (i == 1) print "one"; else if (i == 2) print "two"; else if (i % 2) print "odd"; else print "even" } }', noinput=True)
C('flow', 'while and break', 'BEGIN { i = 0; while (1) { i++; if (i > 5) break; if (i % 2) continue; print i } print "done", i }', noinput=True)
C('flow', 'do while', 'BEGIN { i = 10; do { print i; i++ } while (i < 12); do print "once"; while (0) }', noinput=True)
C('flow', 'for variants', 'BEGIN { for (;;) { n++; if (n > 3) break }; print n; for (i = 3; i > 0; i--) printf "%d ", i; print "" }', noinput=True)
C('flow', 'nested loops', 'BEGIN { for (i = 1; i <= 3; i++) for (j = 1; j <= i; j++) s = s i j " "; print s }', noinput=True)
C('flow', 'newline rules', 'BEGIN {\n  if (1)\n    print "a"\n  else\n    print "b"\n  x = 1 +\n  2\n}\n', noinput=True, refuse=False)
C('flow', 'semicolons', 'BEGIN { ; ; print "a"; ; print "b" ; }', noinput=True)
C('flow', 'exit code', 'BEGIN { print "x"; exit 3; print "y" } END { print "end" }', noinput=True)
C('flow', 'exit in main runs END', '{ print; if (NR == 2) exit 4 } END { print "end", NR }', inp=L3)
C('flow', 'exit in END', 'END { print "a"; exit 5; print "b" }', inp=L3)
C('flow', 'next', 'NR % 2 { next } { print NR, $0 }', inp='a\nb\nc\nd\n')
C('flow', 'for in order', 'BEGIN { for (i = 0; i < 12; i++) a[i] = i * i; for (k in a) printf "%s=%s ", k, a[k]; print "" }', noinput=True)
C('flow', 'for in strings', 'BEGIN { split("the quick brown fox jumps over", w); for (k in w) printf "%s:%s ", k, w[k]; print ""; a["x"]; a["y"]; a["z"]; for (k in a) printf "%s ", k; print "" }', noinput=True)
C('flow', 'delete', 'BEGIN { for (i = 0; i < 5; i++) a[i] = i; delete a[2]; delete a[9]; n = 0; for (k in a) n++; print n, (2 in a), (3 in a); delete a; n = 0; for (k in a) n++; print n }', noinput=True)
C('flow', 'array growth order', 'BEGIN { for (i = 1; i <= 120; i++) a[i] = i; n = 0; for (k in a) { if (n++ < 15) printf "%s ", k }; print n }', noinput=True)
C('flow', 'getline refused', 'BEGIN { getline x; print x }', noinput=True, refuse=True, msg='getline')
C('flow', 'function refused', 'function f(x) { return x + 1 }\nBEGIN { print f(1) }', noinput=True, refuse=True, msg='function')
C('flow', 'system refused', 'BEGIN { system("echo hi") }', noinput=True, refuse=True, msg='system')
C('flow', 'rand refused', 'BEGIN { print rand() }', noinput=True, refuse=True, msg='rand')
C('flow', 'pipe refused', 'BEGIN { print "x" | "cat" }', noinput=True, refuse=True, msg='pipe')
C('flow', 'exp refused', 'BEGIN { print exp(1) }', noinput=True, refuse=True, msg='exp')
C('flow', 'syntax error', 'BEGIN { print ( }', noinput=True, refuse=True)

# ---- records and fields ---------------------------------------------------------------------
C('rec', 'print all', '{ print }', inp=L3)
C('rec', 'print fields', '{ print $2, $1 }', inp=L3)
C('rec', 'NF NR', '{ print NR, NF, $NF }', inp=L3)
C('rec', 'sum columns', '{ s += $1; t += $2 } END { print s, t, s / NR }', inp=NUMS)
C('rec', 'field assign', '{ $2 = "X"; print; print NF }', inp=L3)
C('rec', 'field extend', '{ $6 = "z"; print; print NF }', inp=L3)
C('rec', 'NF assign', '{ NF = 2; print; $0 = $0 " more"; print NF }', inp=L3)
C('rec', 'OFS rebuild', 'BEGIN { OFS = "-" } { $1 = $1; print; print $1, $2 }', inp=L3)
C('rec', 'dollar zero assign', '{ $0 = "p q r s"; print NF, $3 }', inp=L3)
C('rec', 'computed field', '{ i = 1; print $(i + 1), $NF, $(NF - 1) }', inp=L3)
C('rec', 'regex pattern', '/a/ { print "A:" $0 }\n/o/ { print "O:" $0 }', inp=L3)
C('rec', 'expr pattern', 'NR == 2', inp=L3)
C('rec', 'range pattern', '/one/,/x/', inp=L3 + 'tail\n')
C('rec', 'range same line', 'NR == 1, NR == 1', inp=L3)
C('rec', 'BEGIN END', 'BEGIN { print "begin" } { n++ } END { print "end", n, NR, $0 }', inp=L3)
C('rec', 'empty lines', '{ print NR ":" NF ":" length($0) }', inp='\na\n\n  \nb c\n')
C('rec', 'FS comma', '{ print NF, $2 }', inp=CSV, args=['-F,'])
C('rec', 'FS tab', '{ print $2 }', inp='a\tb c\td\n', args=['-F', '\\t'])
C('rec', 'FS in program', 'BEGIN { FS = ":" } { print $1 }', inp='a:b\nc:d\n')
C('rec', 'FS regex', 'BEGIN { FS = "[0-9]+" } { print NF, $1, $2 }', inp='a12b345c\nx1y\n')
C('rec', 'FS single space', 'BEGIN { FS = " " } { print NF, $1 }', inp='  a   b  \n')
C('rec', 'FS empty', 'BEGIN { FS = "" } { print NF, $1, $3 }', inp='abc\n')
C('rec', 'RS char', 'BEGIN { RS = ";" } { print NR, $0 }', inp='a;b c;d\n')
C('rec', 'v option', '{ print x, $1 }', inp='a\n', args=['-v', 'x=5'])
C('rec', 'var operand', '{ print x, $1 }', inp='a\n', argv=['x=7'])
C('rec', 'strnum compare', '$1 > $2 { print $1 ">" $2 }', inp='10 9\n9 10\nabc abd\n2 10\n')
C('rec', 'CRLF input', '{ print $1 "|" NF }', inp='a b\r\nc\r\n', foreign=True,
  hand='a|2\nc|1\n')   # maux reads CR, LF and CRLF as one line end (the oracle keeps the CR)
C('rec', 'two files', '{ print (length(FILENAME) > 0), FNR, NR, $0 }', inp='a\nb\n', files={'B': 'c\nd\n'}, argv=['@B@'])
C('rec', 'no trailing newline', '{ print NR ": " $0 }', inp='a\nb', foreign=True)

# ---- strings and builtins -------------------------------------------------------------------------
C('str', 'length', 'BEGIN { print length("hello"), length(12345), length(1/3), length("") } { print length, length() }', inp='abc\nde fg\n')
C('str', 'substr', 'BEGIN { print substr("hello", 2, 3) "|" substr("hello", 0, 2) "|" substr("hello", -1, 3) "|" substr("hello", 2) "|" substr("hello", 5, 10) "|" substr("hello", 6) "|" substr("hello", 1.5, 2.5) }', noinput=True)
C('str', 'index', 'BEGIN { print index("hello", "l"), index("hello", ""), index("", "a"), index("abc", "abc"), index("abc", "d") }', noinput=True)
C('str', 'case', 'BEGIN { print toupper("aBc1"), tolower("AbC1") }', noinput=True)
C('str', 'split', 'BEGIN { n = split("a b  c", arr); print n, arr[1], arr[3]; n = split("a:b:c", b, ":"); print n, b[2]; n = split("", c); print n; n = split("abc", d, ""); print n, d[2] }', noinput=True)
C('str', 'split regex', 'BEGIN { n = split("a1b22c", p, /[0-9]+/); print n, p[1], p[2], p[3]; n = split("x--y", q, "-+"); print n, q[2] }', noinput=True)
C('str', 'sub gsub', 'BEGIN { s = "hello world"; n = gsub(/o/, "0", s); print n, s; t = "aaa"; print gsub(/a/, "b&b", t), t; u = "abc"; sub(/b/, "[\\&]", u); print u; v = "xyz"; print sub(/q/, "r", v), v }', noinput=True)
C('str', 'gsub empty match', 'BEGIN { s = "abc"; print gsub(/x*/, "-", s), s; t = "hello"; gsub(/l*/, "L", t); print t; u = "abc"; gsub(//, "-", u); print u }', noinput=True)
C('str', 'gsub on record', '{ gsub(/[aeiou]/, "#"); print; print NF }', inp=L3)
C('str', 'sub field', '{ sub(/a/, "A", $2); print }', inp=L3)
C('str', 'match', 'BEGIN { print match("foobar", /o+/), RSTART, RLENGTH; print match("abc", /z/), RSTART, RLENGTH; print match("aaa", /a*/), RLENGTH }', noinput=True)
C('str', 'sprintf', 'BEGIN { s = sprintf("%d-%s-%5.2f", 42, "x", 3.14159); print s; print sprintf("%c%c", 72, "ello") }', noinput=True)
C('str', 'printf d', 'BEGIN { printf "%d %i %5d|%-5d|%05d|%+d|% d\\n", 42, -7, 42, 42, 42, 42, 42 }', noinput=True)
C('str', 'printf unsigned', 'BEGIN { printf "%x %X %o %u %#x %#o\\n", 255, 255, 8, 42, 255, 8 }', noinput=True)
C('str', 'printf float', 'BEGIN { printf "%e %E %f %g %G %10.3f|%-10.1e|\\n", 12345.678, 0.000123, 3.14159, 1e10, 1e-10, 2.5, 1234.5 }', noinput=True)
C('str', 'printf string', 'BEGIN { printf "%s|%10s|%-10s|%.2s|%5.1s|\\n", "str", "right", "left", "truncate", "xyz" }', noinput=True)
C('str', 'printf star', 'BEGIN { printf "%*d|%-*d|%.*f\\n", 5, 42, 5, 42, 2, 3.14159 }', noinput=True)
C('str', 'printf percent', 'BEGIN { printf "100%%\\n"; printf "%d%%\\n", 50 }', noinput=True)
C('str', 'printf no newline', 'BEGIN { printf "a"; printf "b"; printf "\\n" }', noinput=True)
C('str', 'printf negative zero', 'BEGIN { x = -0; printf "%d %s %g\\n", x, x, x; y = 0 * -5; print y }', noinput=True)
C('str', 'printf unsigned negative', 'BEGIN { printf "%u %x %o\\n", -1, -1, -1 }', noinput=True)
C('str', 'printf big precision', 'BEGIN { printf "%.30f\\n%.20e\\n", 0.1, 0.1 }', noinput=True)
C('str', 'printf precision clamp', 'BEGIN { printf "%.40000g\\n", 0.1 }', noinput=True)
C('str', 'string escapes', 'BEGIN { print "a\\tb\\\\c\\"d\\/e\\101" }', noinput=True)
C('str', 'long strings', 'BEGIN { s = "0123456789"; for (i = 0; i < 12; i++) t = t s; print length(t); print substr(t, 100, 10) }', noinput=True)
C('str', 'toupper field', '{ print toupper($1) }', inp=L3)

# ---- regular expressions ------------------------------------------------------------------------------
C('re', 'dot star', '/a.*a/', inp='aba\nab\nxaay\nb\n')
C('re', 'anchors', '/^a/ { print "S:" $0 }\n/a$/ { print "E:" $0 }', inp='abc\ncba\nxax\n')
C('re', 'classes', '/[0-9]+/ { print "D:" $0 }\n/[[:upper:]]/ { print "U:" $0 }', inp='abc 123\nABC\nx\n')
C('re', 'alternation', '/cat|dog/ { print }', inp='a cat\nthe dog\nbird\n')
C('re', 'group alternation', '/gr(a|e)y/ { print }', inp='gray\ngrey\ngriy\n')
C('re', 'plus question', '/ab+c?d/ { print "m:" $0 }', inp='abd\nabbcd\nacd\nabcd\n')
C('re', 'interval', '/^a{2,3}$/ { print "i:" $0 }', inp='a\naa\naaa\naaaa\n')
C('re', 'bracket specials', '/[]a]/ { print "1:" $0 }\n/[^a-c]/ { print "2:" $0 }\n/[a\\-z]/ { print "3:" $0 }', inp=']\nb\nx\n-\n')
C('re', 'dynamic regex', '{ if ($0 ~ pat) print "y:" $0; else print "n:" $0 }', inp='abc\nxyz\n', args=['-v', 'pat=b.'])
C('re', 'match operators', '$1 ~ /^a/ { print "a" } $1 !~ /^a/ { print "not a" }', inp='ab\ncd\n')
C('re', 'escapes', '/\\./ { print "dot:" $0 }\n/\\$/ { print "dollar:" $0 }\n/\\// { print "slash:" $0 }', inp='a.b\nc$d\ne/f\ng\n')
C('re', 'leftmost longest', 'BEGIN { s = "xxabab"; match(s, /(ab)+/); print RSTART, RLENGTH; match(s, /x*/); print RSTART, RLENGTH; match("abcd", /b|bc|bcd/); print RLENGTH }', noinput=True)
C('re', 'gsub anchors', 'BEGIN { s = "aaa"; gsub(/^a/, "X", s); print s; t = "abc"; gsub(/$/, "!", t); print t; u = "a b"; gsub(/ */, "_", u); print u }', noinput=True)
C('re', 'quantified group refused', 'BEGIN { print match("abab", /(ab|cd)+/) }', noinput=True, refuse=True)

# ---- output ----------------------------------------------------------------------------------------------
C('out', 'redirect file', 'BEGIN { print "one" > "@W@"; print "two" > "@W@"; close_not_needed = 1 }', noinput=True, results=['W'])
C('out', 'append file', 'BEGIN { print "one" >> "@W@"; print "two" >> "@W@" }', noinput=True, results=['W'])
C('out', 'printf file', 'BEGIN { printf "%d\\n", 5 > "@W@"; printf "%s\\n", "x" > "@W@" }', noinput=True, results=['W'])
C('out', 'stderr', 'BEGIN { print "to err" > "/dev/stderr"; print "to out" > "/dev/stdout" }', noinput=True)
C('out', 'ORS OFS', 'BEGIN { OFS = "-"; ORS = "!\\n" } { print $1, $2 }', inp=L3)
C('out', 'print parens', 'BEGIN { print("a", "b"); print ("c")("d"); print (1)(2), 3 }', noinput=True)
C('out', 'print empty', 'BEGIN { print; print "" ; print "x" }', noinput=True)
C('out', 'many args', '{ print $1, $2, $3, $1 $2, NF }', inp=L3)

# ---- arrays ---------------------------------------------------------------------------------
WORDS = 'the quick brown fox\njumps over the lazy dog\nthe end\n'
C('arr', 'word count', '{ for (i = 1; i <= NF; i++) c[$i]++ } END { for (w in c) print w, c[w] }', inp=WORDS)
C('arr', 'numeric keys', 'BEGIN { a[1] = "x"; a["1"] = "y"; a[01] = "z"; a["01"] = "w"; n = 0; for (k in a) n++; print n, a[1], a["01"]; a[0.1 + 0.2] = 5; for (k in a) print k }', noinput=True)
C('arr', 'delete during loop', 'BEGIN { for (i = 0; i < 8; i++) a[i] = i; for (k in a) delete a[k]; n = 0; for (k in a) n++; print n }', noinput=True)
C('arr', 'subsep', 'BEGIN { SUBSEP = ":"; a[1, 2] = 3; for (k in a) print k; if ((1, 2) in a) print "in" }', noinput=True)
C('arr', 'split into array', '{ n = split($0, p, " "); for (i = n; i >= 1; i--) printf "%s ", p[i]; print "" }', inp=WORDS)
C('arr', 'array length', 'BEGIN { for (i = 0; i < 7; i++) a[i]; print length(a); delete a[3]; print length(a) }', noinput=True)
C('arr', 'uninit element', 'BEGIN { if (a["x"] == "") print "empty"; if (a["x"] == 0) print "zero"; print length(a) }', noinput=True)
C('arr', 'many keys', 'BEGIN { for (i = 0; i < 110; i++) a[i "k"] = i; n = 0; for (k in a) { n++; s += a[k] }; print n, s }', noinput=True)
C('arr', 'argv', 'BEGIN { for (i = 0; i < ARGC; i++) print i, (i == 0 ? "awk" : ARGV[i]) }', noinput=True, argv=['one', 'two=3', '4'])
C('arr', 'array as scalar fails', 'BEGIN { a[1] = 1; print a }', noinput=True, refuse=True)

# ---- types and conversions ----------------------------------------------------------------------
C('type', 'string var becomes number', 'BEGIN { x = "10"; y = x + 0; if (x < 9) print "str"; else print "num"; z = "10"; if (z < 9) print "str"; else print "num" }', noinput=True)
C('type', 'strnum fields', '{ print ($1 == $2), ($1 < $2), ($1 "" == $2 "") }', inp='1 1.0\n abc abc\n10 9\n1e1 10\n')
C('type', 'getline free uninit', '{ x = x + $1 } END { print x, x / NR, NR }', inp='1\n2\n3.5\n')
C('type', 'string compare', 'BEGIN { print ("a" < "B"), ("abc" < "abd"), ("" < "a"), ("10" < "9"), (10 < 9), ("a" > "A") }', noinput=True)
C('type', 'numeric string output', 'BEGIN { x = "3.0"; print x, x + 0, x * 1; y = 3.0; print y, y ""; print 1e3 "", 0.1 "" }', noinput=True)
C('type', 'integer precision', 'BEGIN { print 2147483647 + 1, 4294967296 * 4294967296, 1e15 + 1, 2 ^ 31, -2 ^ 31, 123456789 * 1000 }', noinput=True)
C('type', 'int conversion', 'BEGIN { print int("12abc"), int(-0.5), int(1e18), int(2.5e9), int(" 7 ") }', noinput=True)

# ---- printf in depth -------------------------------------------------------------------------------
C('printf', 'percent d forms', 'BEGIN { printf "%d|%d|%d|%d|%d\\n", "3abc", -3.9, 3.9, 2147483648, 1e10 }', noinput=True)
C('printf', 'percent c forms', 'BEGIN { printf "%c|%c|%c|%5c|%-5c|\\n", "hello", 65, "", "x", "y" }', noinput=True)
C('printf', 'percent s numbers', 'BEGIN { printf "%s|%s|%s|%10s|\\n", 3.14159265, 100, 1e6, 0.5 }', noinput=True)
C('printf', 'flags', 'BEGIN { printf "%+d|% d|%05d|%-05d|%+.2f|%#o|%#x|%#.3g\\n", 5, 5, 5, 5, 2.5, 8, 255, 1 }', noinput=True)
C('printf', 'g forms', 'BEGIN { printf "%g|%g|%g|%g|%g|%.3g|%.10g\\n", 100000, 1000000, 0.0001, 0.00001, 123456789, 3.14159, 1/3 }', noinput=True)
C('printf', 'e forms', 'BEGIN { printf "%e|%.0e|%.10e|%E\\n", 0, 12345, 1/3, 1e100 }', noinput=True)
C('printf', 'f forms', 'BEGIN { printf "%f|%.0f|%.0f|%.0f|%10.4f|%-10.1f|\\n", 1/3, 0.5, 1.5, 2.5, 3.14159265, 2.55 }', noinput=True)
C('printf', 'too few args', 'BEGIN { printf "%d %d\\n", 1 }', noinput=True, refuse=True)
C('printf', 'extra args', 'BEGIN { printf "%d\\n", 1, 2, 3 }', noinput=True)
C('printf', 'weird conversion', 'BEGIN { printf "%F|\\n", 1.5 }', noinput=True)
C('printf', 'format from variable', 'BEGIN { f = "%s-%s\\n"; printf f, "a", "b"; printf(f, "c", "d") }', noinput=True)
C('printf', 'field widths', '{ printf "%-10s|%5d|%8.2f\\n", $1, $2, $3 }', inp='ab 12 3.14159\ncdefghijkl 7 100\n')
C('printf', 'octal hex negative', 'BEGIN { printf "%o %x %X %u\\n", -8, -255, -255, -3 }', noinput=True)
C('printf', 'big width refused', 'BEGIN { printf "%300d\\n", 1 }', noinput=True, refuse=True)

# ---- substrings, edge builtins ------------------------------------------------------------------------
C('str2', 'substr edges', 'BEGIN { s = "hello"; print substr(s, 0), substr(s, -3, 5), substr(s, 3, 0) "|" substr(s, 2, 100), substr(s, 1e9), substr(s, "2", "2") }', noinput=True)
C('str2', 'index edges', 'BEGIN { print index("abcabc", "ca"), index("aaa", "aa"), index("a", "abc") }', noinput=True)
C('str2', 'tolower toupper numbers', 'BEGIN { print toupper(12.5), tolower("AB") }', noinput=True)
C('str2', 'split edges', 'BEGIN { n = split(" a b ", p); print n, p[1]; n = split("a,b,,c,", q, ","); print n, q[3] "|" q[5] "|"; n = split("abc", r, "b"); print n, r[1], r[2] }', noinput=True)
C('str2', 'sub on array element', 'BEGIN { a["k"] = "hello"; gsub(/l/, "L", a["k"]); print a["k"] }', noinput=True)
C('str2', 'gsub special repl', 'BEGIN { s = "a.b"; gsub(/\\./, "\\\\&", s); print s; t = "abc"; gsub(/b/, "&&", t); print t; u = "abc"; gsub(/b/, "\\\\\\\\&", u); print u }', noinput=True)
C('str2', 'sprintf nested', 'BEGIN { print sprintf("%s", sprintf("%d", 3.7)) sprintf("[%5s]", "ab") }', noinput=True)
C('str2', 'length of number', 'BEGIN { print length(100), length(1.5), length(1e6), length(0.1 + 0.2) }', noinput=True)
C('str2', 'string concat numbers', 'BEGIN { print 1 2, 1 + 2 3, 1 " " 2 + 3, "a" 1 + 1 }', noinput=True)

# ---- regex in depth --------------------------------------------------------------------------------------------------
C('re2', 'group star', '/^(ab)*$/ { print "ab*:" $0 }', inp='\nab\nabab\naba\n')
C('re2', 'group plus', '/^(ab)+c$/ { print "m:" $0 }', inp='abc\nababc\nc\nac\n')
C('re2', 'bracket alternation fold', '/^(a|b)*c$/ { print "m:" $0 }', inp='abc\nbac\nc\nabx\n')
C('re2', 'fold refuses close bracket', '/^(a|])*$/ { print "m:" $0 }', inp='a]\n', refuse=True, msg='quantified group')
C('re2', 'fold refuses range dash', '/^(a|-|c)*$/ { print "m:" $0 }', inp='b\n', refuse=True, msg='quantified group')
C('re2', 'optional', '/^colou?r$/ { print "m:" $0 }', inp='color\ncolour\ncolouur\n')
C('re2', 'interval forms', '/^x{3}$/ { print "3:" $0 }\n/^y{2,}$/ { print "2+:" $0 }\n/^z{1,2}$/ { print "1-2:" $0 }', inp='xxx\nxx\nyyy\ny\nz\nzz\nzzz\n')
C('re2', 'dynamic with escapes', '$0 ~ "^a\\\\.b$" { print "m:" $0 }', inp='a.b\naxb\n')
C('re2', 'dot matches any', '/^a.c$/ { print "m:" $0 }', inp='abc\na c\na.c\nac\n')
C('re2', 'negated class', '/^[^0-9]+$/ { print "m:" $0 }', inp='abc\na1\n\n!!\n')
C('re2', 'class ranges', '/^[a-cx-z]+$/ { print "m:" $0 }', inp='abc\nxyz\ncx\nd\n')
C('re2', 'posix classes', '/^[[:alpha:]][[:alnum:]_]*$/ { print "id:" $0 }', inp='abc_1\n1abc\n_x\nA9\n')
C('re2', 'case sensitive', '/abc/ { print "m:" $0 }', inp='abc\nABC\naBc\n')
C('re2', 'regex on field', '$2 ~ /^[0-9]+$/ { print $1 }', inp='a 12\nb x\nc 7\n')
C('re2', 'alt with anchors', '/^a|b$/ { print "m:" $0 }', inp='ab\nxb\nax\nxx\n')
C('re2', 'special chars literal', '/a\\+b/ { print "plus:" $0 }\n/a\\*b/ { print "star:" $0 }\n/\\(x\\)/ { print "paren:" $0 }', inp='a+b\na*b\nag\n(x)\n')
C('re2', 'longest alternation', 'BEGIN { s = "foobar"; match(s, /foo|foobar/); print RSTART, RLENGTH; match(s, /o*b|oba/); print RSTART, RLENGTH }', noinput=True)
C('re2', 'sub with groups refused to translate', '{ gsub(/(a|bc)+/, "X"); print }', inp='abca\n', refuse=True)
C('re2', 'empty regex matches', '{ print match($0, //), RLENGTH }', inp='abc\n')
# a group that can match empty, repeated with + (the engine refuses the empty first iteration of \+; the front end
# spells X+ as X X*) and with a counted floor (refused: it cannot be spelled that way); a ^ after other text
C('re2', 'nullable group plus', 'BEGIN { print match("x", /(a*)+/), RLENGTH; print match("aab", /(a*)+b/), RLENGTH; print match("x", /([a]*)+x/), RLENGTH; print match("abbab", /(ab*)+/), RLENGTH; print match("-", /((a*))+/), RLENGTH }', noinput=True)
C('re2', 'nullable group plus on records', '/^(a?)+$/ { print "m:" $0 }', inp='\na\naa\nab\n')
C('re2', 'counted group', 'BEGIN { print match("abab", /(ab){2}/), RLENGTH; print match("x1.2.3.4", /([0-9]+\\.){3}/), RLENGTH; print match("abab", /(a*b){2}/), RLENGTH }', noinput=True)
C('re2', 'counted nullable group refused', 'BEGIN { print match("ax", /(a*){2}x/) }', noinput=True, refuse=True, msg='counted repeat')
C('re2', 'counted nullable group with a zero floor', 'BEGIN { print match("ax", /(a*){0,2}x/), RLENGTH }', noinput=True)
# The review of 70e88a2b found the "may match empty" test reading the LAST byte of the translated group only.  A counted
# repeat (floor above 0) of a group that is empty-capable by another road ($ or ^ last, or no body at all) must be
# refused or answered like the oracle -- never a silent wrong answer.  A valid group whose last byte is a quoted
# * ? ) } is refused by the same test: loud, accepted.  Each row is "the oracle's answer OR the named refusal".
_SUBJ = '|a|aa|x|ax|?|??|*|**|)|))|}|}}'
for _name, _rx in (('anchor end', r'(a*$){2}'), ('anchor only', r'(^){2}'), ('empty group', r'(){2}'),
                   ('dollar only', r'($){2}'), ('anchor end after text', r'(a$){2}'),
                   ('anchor start star', r'(^a*){2}'), ('empty alternative', r'(a|){2}'),
                   ('quoted question', r'(\?){2}'), ('quoted star', r'(\*){2}'),
                   ('quoted paren', r'(\)){2}'), ('quoted brace', r'(\}){2}'),
                   ('leading zero floor', r'(a*){01}'), ('empty group then text', r'(){2}x'),
                   ('anchor end then text', r'(a*$){2}a')):
    C('re2', 'counted repeat of ' + _name,
      'BEGIN { n = split("%s", s, "|"); for (i = 1; i <= n; i++) print i, match(s[i], /%s/), RLENGTH }' % (_SUBJ, _rx),
      noinput=True, either='is not supported by this awk')
C('re2', 'anchor at the start of a group', 'BEGIN { print match("aa", /(^a)/), RLENGTH; print match("aa", /x|(^a)/), RLENGTH }', noinput=True)
C('re2', 'anchor after text refused', 'BEGIN { print match("aa", /a*(^a)/) }', noinput=True, refuse=True, msg='inside an alternative')
C('re2', 'anchor after text in a group refused', 'BEGIN { print match("xa", /x(^a)/) }', noinput=True, refuse=True, msg='inside an alternative')

# ---- larger inputs and encodings ------------------------------------------------------------------------------------
NUMLINES = ''.join('%d %d line%d\n' % (i, i * i, i) for i in range(1, 61))
C('big', 'sum 60 lines', '{ s += $1; q += $2 } END { print s, q, NR }', inp=NUMLINES)
C('big', 'fields of 60 lines', '$1 % 7 == 0 { print $3, $2 }', inp=NUMLINES)
C('big', 'long line', '{ print length($0), NF, substr($0, 250) }', inp=('x' * 250 + ' y\n'))
C('big', 'tabs and spaces', '{ print NF; print $2 }', inp='a\t b  \tc\n\t\tx\n', foreign=True)
C('big', 'foreign input', '{ print NR ": " $0 }', inp='one\ntwo three\n', foreign=True)
C('big', 'high bit text', '{ print toupper($0), length($0) }', inp='hello world\n')

# ---- named, intended differences from the oracle (hand-authored; the oracle's libc strtod
# ---- reads C99 hex, inf and nan out of strings, POSIX and this awk read decimal only) --------
C('diverge', 'hex inf nan strings', 'BEGIN { print "0x1A" + 0, "inf" + 0, "-inf" + 0, "nan" + 0, "0x10" * 2, "infinity" + 1 }',
  noinput=True, hand='0 0 0 0 0 1\n')
C('diverge', 'hex field is a string', '{ print ($1 == 16), ($1 == "0x10"), $1 + 0 }', inp='0x10\n', hand='0 1 0\n')
C('diverge', 'crlf is one line end', '{ print NR ":" $0 ":" length($0) }', inp='a\r\nbc\r\n', foreign=True,
  hand='1:a:1\n2:bc:2\n')

# ---- nesting: the stack, not the heap, bounds it; a program past the limit is REFUSED with a
# ---- diagnostic (status 2), never run on into the end of the 6502 stack.  Each kind has a row at
# ---- ten levels that must equal the oracle, and a row at one hundred that must either equal
# ---- the oracle (the construct is cheap enough to fit) or be refused by name.
import awk_depth  # noqa: E402

for _kind in ('paren', 'rightadd', 'rightcat', 'if', 'block', 'while',
              'ternary2', 'neg', 'not', 'assign', 'index', 'pow', 'call'):
    C('depth', _kind + ' 10', awk_depth.gen(_kind, 10), noinput=True)
    C('depth', _kind + ' 100', awk_depth.gen(_kind, 100), noinput=True, either='too deeply nested')
# a regex match needs a deeper reserve (the engine recurses), so it is tried at 5 levels
C('depth', 'rightre 5', awk_depth.gen('rightre', 5), noinput=True)
C('depth', 'rightre 100', awk_depth.gen('rightre', 100), noinput=True, either='too deeply nested')
# chains of one precedence level are ONE node and a loop: forty terms are no nesting at all
for _kind in ('leftadd', 'concat', 'and'):
    C('depth', _kind + ' 40', awk_depth.gen(_kind, 40), noinput=True)

# ---- memory: the arena is finite; running out is a diagnostic and status 2, never a wild write
C('mem', 'array fills the arena', 'BEGIN { for (i = 0; ; i++) a[i "k"] = i }', noinput=True, refuse=True, msg='out of memory')
C('mem', 'string grows past the limit', 'BEGIN { s = "x"; for (i = 0; i < 20; i++) s = s s }', noinput=True, refuse=True, msg='255')


# ---- the review's independent rows (round 3), minus any identical to one above ---------------------
import awk_cases_r3  # noqa: E402

awk_cases_r3.add(C, set((c['prog'], c['inp'], tuple(c['args']), tuple(c['argv']), c['noinput']) for c in CASES))

# ---- round 1 fixes: each row below failed (or could not be written) before ---------------------
C('ovl', 'overlay length beyond the window', 'BEGIN { print 1 }', noinput=True, refuse=True,
  msg='overlay too long', hand='', ovlhack=0x2000)
C('ovl', 'overlay length just over', 'BEGIN { print 1 }', noinput=True, refuse=True,
  msg='overlay too long', hand='', ovlhack=0x1981)
C('print', 'refused arithmetic leaves no partial line', 'BEGIN { print "first", 2 ^ 0.5 }', noinput=True,
  refuse=True, msg='exponent', hand='')
C('print', 'printf too few args leaves nothing', 'BEGIN { printf "abc %d %d\\n", 1 }', noinput=True,
  refuse=True, msg='not enough args', hand='')
C('print', 'printf star too few args', 'BEGIN { printf "%*d\\n", 5 }', noinput=True,
  refuse=True, msg='not enough args', hand='')
C('print', 'earlier lines stay', 'BEGIN { print "kept"; printf "x %s %s\\n", "a" }', noinput=True,
  refuse=True, msg='not enough args', hand='kept\n')
C('argv', 'ARGV element deleted', 'BEGIN { delete ARGV[1] } { print $0 }', inp='main\n', files={'B': 'second\n'}, argv=['@B@'])
C('argv', 'ARGC grown with an assignment', 'BEGIN { ARGV[ARGC++] = "v=7" } { n++ } END { print n, v }', inp='main\n')
C('argv', 'ARGC zero reads nothing', 'BEGIN { ARGC = 1 } { n++ } END { print n + 0 }', inp='main\n')
C('argv', 'operands seen in order', '{ print FILENAME == "" ? "stdin" : "file", $0 }', inp='a\n', files={'B': 'b\n', 'C': 'c\n'}, argv=['@B@', '@C@'])
C('cache', 'CONVFMT used by concatenation, OFMT by print', 'BEGIN { CONVFMT = "%.2f"; OFMT = "%.4f"; x = 3.14159265; s = x ""; print s, x }', noinput=True)
C('cache', 'cache survives a second conversion', 'BEGIN { x = 3.14159; a = x ""; b = x ""; print a, b }', noinput=True)
C('cache', 'a copy of a converted number keeps the string', 'BEGIN { x = 2.71828; y = x ""; z = x; OFMT = "%.1f"; print z, x }', noinput=True)
C('cache', 'a copy of an unconverted number stays a number', 'BEGIN { x = 2.71828; z = x; OFMT = "%.1f"; print z, x }', noinput=True)
C('cache', 'integral numbers ignore both formats', 'BEGIN { OFMT = "%.2f"; CONVFMT = "%.2f"; x = 42; y = x ""; print x, y, 1e3 }', noinput=True)
C('cache', 'CONVFMT set to a non-float conversion', 'BEGIN { CONVFMT = "%x"; x = 255.5; y = x ""; print y; OFMT = "%s"; print x }', noinput=True)
C('cache', 'CONVFMT changed twice', 'BEGIN { x = 1.23456789; a = x ""; CONVFMT = "%.3g"; b = x ""; CONVFMT = "%.5g"; c = x ""; print a, b, c }', noinput=True)
C('cache', 'array key sees CONVFMT', 'BEGIN { CONVFMT = "%.2f"; x = 0.123456; a[x] = 1; for (k in a) print k }', noinput=True)
C('grammar', 'print (expr) plus', 'BEGIN { print (1) + 2, (1) - 2 }', noinput=True)
C('grammar', 'print (expr) minus', 'BEGIN { print (5) - 2 }', noinput=True)
C('grammar', 'print (expr) then a unary term is a concatenation', 'BEGIN { print (1) !0, (2) -1 }', noinput=True)
C('grammar', 'print (expr) pow', 'BEGIN { print (2) ^ 3, (2) * 4 }', noinput=True)
C('grammar', 'regex literal then plus is a concatenation', '{ print /c/ + 0, /c/ - 1 }', inp='c\nd\n')
C('grammar', 'parenthesised regex is a value', '{ print (/c/) + 1 }', inp='c\nd\n')
C('grammar', 'regex literal times is a syntax error', '{ print /c/ * 2 }', inp='c\n')
C('grammar', 'regex literal less-than is a syntax error', '{ print /c/ < 2 }', inp='c\n')
C('grammar', 'empty alternative first', '{ print match($0, /|x/) }', inp='abc\n')
C('grammar', 'empty alternative in a group', '{ print match($0, /(x|)/) }', inp='abc\n')
C('grammar', 'empty group is fine', '{ print match($0, /a()b/), RLENGTH }', inp='ab\n')
C('grammar', 'next in END', 'END { next }', inp='a\n')
C('grammar', 'next inside a block in BEGIN', 'BEGIN { if (1) { next } }', noinput=True)
C('grammar', 'next in a main rule is fine', 'NR == 1 { next } { print }', inp='a\nb\n')
C('printf', 'percent c of zero writes a NUL', 'BEGIN { printf "[%c]\\n", 0 }', noinput=True)
C('printf', 'sprintf of zero c keeps no NUL', 'BEGIN { s = sprintf("%c", 0); print length(s) }', noinput=True)
C('uaf', 'deleting every element during the loop', 'BEGIN { for (i = 0; i < 60; i++) a[i]; for (k in a) { n++; for (j in a) delete a[j] }; print n, length(a) }', noinput=True, hand='1 0\n')
C('uaf', 'free list reused after the loop', 'BEGIN { for (i = 0; i < 30; i++) a[i] = i; for (k in a) delete a[k]; for (i = 0; i < 30; i++) b[i "x"] = i; print length(a), length(b) }', noinput=True)

# ---- capacity RATCHET: the reviewed build (4c44b865) measured these; a row here goes red if the arena shrinks.
# Together with the static check in check_awk.py (heap after numinit >= 12,299 B) they are what an
# `either='out of memory'` row elsewhere relies on.  Reviewed figures: 158 integer keys a[i], 148 string keys
# a[i "k"], 48 distinct variables ran (49 of your own is the cap: 64 named variables less the 15 specials).
C('ratchet', 'integer keys 158', 'BEGIN { for (i = 0; i < 158; i++) a[i] = i; print length(a) }', noinput=True)
C('ratchet', 'string keys 148', 'BEGIN { for (i = 0; i < 148; i++) a[i "k"] = i; print length(a) }', noinput=True)
C('ratchet', 'word count 150 distinct words', '{ c[$1]++ } END { for (k in c) n++; print n }',
  inp=''.join('word%03d x\n' % i for i in range(150)))
C('ratchet', 'distinct variables 48', 'BEGIN { ' + ' '.join('v%d = %d;' % (i, i) for i in range(48)) + ' print v47 }', noinput=True)
C('ratchet', 'distinct variables 60 are refused by name', 'BEGIN { ' + ' '.join('v%d = %d;' % (i, i) for i in range(60)) + ' print v59 }',
  noinput=True, refuse=True, msg='too many variables')
C('ratchet', 'distinct variables 70 are refused by name', 'BEGIN { ' + ' '.join('v%d = %d;' % (i, i) for i in range(70)) + ' print v69 }',
  noinput=True, refuse=True, msg='too many variables')
C('ratchet', 'array of 60 values of 30 characters', 'BEGIN { for (i = 0; i < 60; i++) a[i] = sprintf("%30d", i); print length(a), a[59] + 0 }', noinput=True)

# ---- round 2 (the verification): the dead-element mark and the cache flag shared a bit
C('cch', 'a converted element stays in the loop', 'BEGIN { a[1] = 0.5; s = a[1] ""; for (k in a) n++; print n, s }', noinput=True)
C('cch', 'every flag of a live element survives conversion and a loop', '{ c[$1]++ } END { for (w in c) x = x c[w] w; for (w in c) n++; print n, length(x) }',
  inp='a\nb\na\nc\nb\na\n')
C('cch', 'deleted while walking, converted while walking', 'BEGIN { for (i = 0; i < 20; i++) a[i] = i / 4; for (k in a) { s = a[k] ""; delete a[k + 1]; n++ }; print (n >= 10), (length(a) < 20) }', noinput=True)
C('cache', 'CONVFMT changed 256 times', 'BEGIN { x = 3.14159; a = x ""; for (i = 0; i < 256; i++) CONVFMT = (i % 2 ? "%.2f" : "%.3f"); b = x ""; print a, b, CONVFMT }', noinput=True)
C('cache', 'CONVFMT changed 300 times, ends where it began', 'BEGIN { x = 3.14159; a = x ""; for (i = 0; i < 300; i++) CONVFMT = (i % 2 ? "%.2f" : "%.3f"); CONVFMT = "%.3f"; b = x ""; print a, b }', noinput=True)
# expected-different from the oracle, each with the reason (hand = what this awk prints)
C('nr', 'NR is an integer counter (expected-different)', 'BEGIN { NR = 10; NR /= 4; print NR }', noinput=True,
  hand='2\n')     # the oracle keeps 2.5; NR here is a 32-bit counter that numbers records, so a fraction is truncated
C('nf', 'NF assigned a fraction (expected-different)', '{ NF = 2.5; print NF; print $0 }', inp='a b c\n',
  hand='2\na b\n')     # the oracle keeps NF = 2.5 and prints "a b " (three fields); NF here is an integer
C('fs', 'operand FS between files (expected-different)', '{ print $1 }', inp='a:b\n', files={'B': 'c:d\n'},
  argv=['FS=:', '@B@'], hand='a:b\nc\n')     # the oracle splits the next file\'s first record with the OLD FS; this awk applies the operand when it reaches it
C('argv', 'ARGC lowered once a file is open', 'NR == 1 { ARGC = 1 } { print $0 }', inp='m1\nm2\n',
  files={'B': 'second\n'}, argv=['@B@'])     # the oracle stops at once (m1)
C('argv', 'ARGC lowered but not below the open file', 'NR == 1 { ARGC = 2 } { print $0 }', inp='m1\nm2\n',
  files={'B': 'second\n'}, argv=['@B@'])

import awk_cases_r4  # noqa: E402

awk_cases_r4.add(C, set((c['prog'], c['inp'], tuple(c['args']), tuple(c['argv']), c['noinput']) for c in CASES))
C('argv', 'ARGC negative once a file is open', 'NR == 1 { ARGC = -1 } { print $0 }', inp='m1\nm2\n',
  files={'B': 'second\n'}, argv=['@B@'])
C('argv', '-v ARGC=1 reads no operands', '{ print $0 }', inp='m1\nm2\n', files={'B': 'second\n'}, argv=['@B@'],
  args=['-v', 'ARGC=1'])
C('argv', 'ARGC fractional (expected-different)', 'NR == 1 { ARGC = 1.5 } { print $0 }', inp='m1\nm2\n',
  files={'B': 'second\n'}, argv=['@B@'], hand='m1\n')     # the oracle compares the open file's number with 1.5 and goes on to finish it (m1 m2); here ARGC is an integer, truncated to 1
C('argv', 'ARGC assigned a string (expected-different)', 'NR == 1 { ARGC = "1" } { print $0 }', inp='m1\nm2\n',
  files={'B': 'second\n'}, argv=['@B@'], hand='m1\n')     # the oracle keeps ARGC\'s stale numeric value when a string is assigned and reads everything; here the string is converted

# ---- output longer than one 255-byte buffer ----------------------------------------
# awk kept 256 bytes a buffer and its converter takes an 8-bit count, so every FULL buffer
# left unconverted (low ASCII, LF). check_awk.py's `lowbytes` row is what sees that; these
# cases are the ones that fill a buffer (found 2026-12-15 by `awk ... | head` on the glass).
C('out', 'print across output buffers',
  'BEGIN { for (i = 1; i <= 60; i++) print "line", i, "abcdefghij" }', noinput=True)
C('out', 'printf across output buffers',
  'BEGIN { for (i = 1; i <= 60; i++) printf "%3d %s\\n", i, "abcdefghijklmno" }', noinput=True)
C('out', 'one print longer than a buffer',
  'BEGIN { s = "0123456789"; for (i = 0; i < 20; i++) t = t s; print t, t, t; print "end" }', noinput=True)
C('out', 'a buffer filled exactly',
  'BEGIN { s = "0123456789"; for (i = 0; i < 25; i++) t = t s; printf "%s1234\\n", t; print "x" }', noinput=True)
C('out', 'a short print is under one buffer', 'BEGIN { print "ok", 1 + 1 }', noinput=True)
