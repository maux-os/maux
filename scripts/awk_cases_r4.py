"""awk_cases_r4.py -- rows from the slice-1 round-1 verification (the review's r4 probes), folded in.

Same shape as awk_cases_r3.py: add(C, seen) feeds them through the corpus' C() with the group prefixed r4-,
skipping any row identical (program, input, options) to one already there.
"""


def add(C0, seen):
    def C(group, name, prog, inp="", args=(), files=None, results=(), refuse=False, foreign=False,
          argv=(), noinput=False, hand=None, msg=None, either=None, ovlhack=None):
        key = (prog, inp, tuple(args), tuple(argv), noinput)
        if key in seen:
            return
        seen.add(key)
        C0("r4-" + group, name, prog, inp, args, files, results, refuse, foreign, argv, noinput, hand, msg,
           either, ovlhack)

    # ---- b.py
    C('cch', 'concat element then for in', 'BEGIN { a[1] = 0.5; s = a[1] ""; n = 0; for (k in a) n++; print n, s }', noinput=True)
    C('cch', 'printf s of element then for in', 'BEGIN { a["x"] = 7; printf "%s\\n", a["x"]; for (k in a) print "key", k }', noinput=True)
    C('cch', 'word count printed twice', '{ c[$1]++ } END { for (w in c) printf "%s=%s\\n", w, c[w]; n = 0; for (w in c) n++; print n }', inp='a\nb\na\nc\nb\na\n')
    C('cch', 'element used as string key', 'BEGIN { a[1] = 3; b[a[1]] = 1; for (k in a) print "a", k; for (k in b) print "b", k }', noinput=True)
    C('cch', 'element compared with string', 'BEGIN { a[1] = 3; if (a[1] == "3") x = 1; for (k in a) print k, x }', noinput=True)
    C('cch', 'sum then join', '{ t[$1] += $2 } END { for (k in t) s = s k ":" t[k] " "; m = 0; for (k in t) m++; print m }', inp='a 1\nb 2\na 3\n')
    C('cch', 'length of element', 'BEGIN { a[1] = 12345; x = length(a[1]); for (k in a) print k, x }', noinput=True)
    C('cch', 'index of element', 'BEGIN { a[1] = 2.5; x = index(a[1], "."); n = 0; for (k in a) n++; print n, x }', noinput=True)
    C('nf', 'NF assigned fraction', '{ NF = 2.5; print NF; print $0 }', inp='a b c\n')
    C('nf', 'NF assigned string', '{ NF = "2"; print NF, NF + 0; print $0 }', inp='a b c\n')
    C('nf', 'NF read after field assign beyond', '{ $5 = "e"; print NF; NF = 3; print NF, $0 }', inp='a b\n')
    C('cache', 'CONVFMT changed 256 times', 'BEGIN { x = 3.14159; a = x ""; for (i = 0; i < 256; i++) CONVFMT = (i % 2 ? "%.2f" : "%.3f"); b = x ""; print a, b, CONVFMT }', noinput=True)
    C('cache', 'CONVFMT set to the same text', 'BEGIN { x = 3.14159; CONVFMT = "%.2f"; a = x ""; CONVFMT = "%.2f"; b = x ""; print a, b }', noinput=True)

    # ---- a.py
    C('uaf', 'inner loop deletes same array', 'BEGIN { for (i = 0; i < 30; i++) a[i]; for (k in a) { for (j in a) if (j % 3 == 0) delete a[j]; n++ }; print n, length(a) }', noinput=True)
    C('uaf', 'delete current key', 'BEGIN { for (i = 0; i < 30; i++) a[i] = i; for (k in a) { delete a[k]; n++ }; print n, length(a) }', noinput=True)
    C('uaf', 'delete current then reinsert it', 'BEGIN { a[0]; a[20]; for (k in a) { delete a[k]; a[k] = 1; if (++n > 5) break }; print length(a) }', noinput=True, hand=None, either='awk:')
    C('uaf', 'nested same array delete chain next', 'BEGIN { a[0]; a[20]; a[57]; for (k in a) for (j in a) { delete a[0]; delete a[57]; x = sprintf("%30s", j) }; print length(a) }', noinput=True, hand='1\n')
    C('uaf', 'three deep loops with deletes and allocs', 'BEGIN { for (i = 0; i < 12; i++) a[i]; for (k in a) for (j in a) for (m in a) { delete a[m]; s = sprintf("%20d", m) }; print length(a) }', noinput=True)
    C('uaf', 'deferred frees then fill memory', 'BEGIN { for (r = 0; r < 5; r++) { for (i = 0; i < 40; i++) a[i] = sprintf("%20d", i); for (k in a) for (j in a) delete a[j] }; for (i = 0; i < 100; i++) b[i] = i; print length(b) }', noinput=True, hand='100\n')   # the oracle segfaults here; this awk finishes
    C('uaf', 'break out of inner loop after deletes', 'BEGIN { for (i = 0; i < 20; i++) a[i]; for (k in a) { for (j in a) { delete a[j]; if (++m == 3) break }; n++ }; print length(a) }', noinput=True, either='awk:')
    C('uaf', 'next out of for in', '{ for (k in a) { delete a[k]; next } } { a[$1] } END { print length(a) }', inp='x\ny\nz\nw\n')
    C('uaf', 'exit inside for in with deletes', 'BEGIN { for (i = 0; i < 10; i++) a[i]; for (k in a) { delete a[k]; exit } } END { print length(a) }', noinput=True)
    C('uaf', 'split onto array inside its loop', 'BEGIN { for (i = 0; i < 10; i++) a[i]; for (k in a) { n++; split("p q r s t u", a) }; print length(a) }', noinput=True, either='awk:')
    # ---- the cache
    C('cache', 'CONVFMT between two conversions of the same cell', 'BEGIN { x = 1.23456789; CONVFMT = "%.2g"; a = x ""; CONVFMT = "%.4g"; b = x ""; print a, b }', noinput=True)
    C('cache', 'strnum field keeps its text after OFMT', '{ OFMT = "%.1f"; print $1; x = $1; print x; y = $1 + 0; print y }', inp='3.14159\n')
    C('cache', 'strnum field used as number then printed', '{ s = $1 * 2; OFMT = "%.2f"; print $1, s }', inp='2.71828\n')
    C('cache', 'strnum array element keeps text', '{ a[1] = $1; OFMT = "%.1f"; print a[1], a[1] + 0 }', inp='1.23456\n')
    C('cache', 'split element keeps text', 'BEGIN { split("1.23456 2.5", p); OFMT = "%.1f"; print p[1], p[1] + 0 }', noinput=True)
    C('cache', 'getline-free -v number keeps text', 'BEGIN { OFMT = "%.1f"; print v, v + 0 }', noinput=True, args=['-v', 'v=1.23456'])
    C('cache', 'converted then assigned field', '{ x = 0.123456789; y = x ""; $1 = x; OFMT = "%.3f"; print $1, x }', inp='a b\n')
    C('cache', 'OFMT nondefault then default', 'BEGIN { x = 3.14159; OFMT = "%.2f"; print x; OFMT = "%.6g"; print x }', noinput=True)
    # ---- ARGV / ARGC
    C('argv', 'ARGV deleted element', 'BEGIN { delete ARGV[1] } { print FILENAME == "" ? "-" : "f", $0 }', inp='main\n', files={'B': 'second\n'}, argv=['@B@'])
    C('argv', 'ARGC lowered after a file is open', 'NR == 1 { ARGC = 1 } { print $0 }', inp='m1\nm2\n', files={'B': 'second\n'}, argv=['@B@'])
    C('argv', 'ARGV changed for a later file', 'NR == 1 { ARGV[2] = "" } { print $0 }', inp='m1\n', files={'B': 'second\n'}, argv=['@B@'])
    C('argv', 'ARGV set to a missing file', 'BEGIN { ARGV[1] = "nosuchfile" } { print }', inp='m\n')
    C('argv', 'ARGC raised past ARGV', 'BEGIN { ARGC = 5 } { print }', inp='m\n')
    C('argv', 'ARGV numeric element', 'BEGIN { ARGV[1] = 7; ARGV[1] = "@B@" } { print }', inp='m\n', files={'B': 'b\n'})
    # ---- int32 edges and mixed int/float in the fast paths
    C('int', 'add overflow', 'BEGIN { x = 2147483647; print x + 1, x + x, -x - 1, -x - 2; y = -2147483648; print y - 1, y + y, -y }', noinput=True)
    C('int', 'incr overflow', 'BEGIN { x = 2147483647; x++; print x; y = -2147483648; y--; print y; z = 2147483646; z += 1; z += 1; print z }', noinput=True)
    C('int', 'pre incr overflow', 'BEGIN { x = 2147483647; print ++x, x; y = -2147483647; print --y, --y, y }', noinput=True)
    C('int', 'mul and sub edges', 'BEGIN { print 65536 * 32768, 65536 * 65536, 46341 * 46341, -46341 * 46341, 0 - 2147483648 }', noinput=True)
    C('int', 'compare int and float', 'BEGIN { print (1 < 1.5), (2 > 1.5), (2147483647 < 2147483648), (-2147483648 > -2147483649), (3 == 3.0), (3 == 3.0000000001) }', noinput=True)
    C('int', 'loop with float step', 'BEGIN { for (i = 0; i < 1; i += 0.25) n++; print n, i }', noinput=True)
    C('int', 'loop crossing int max', 'BEGIN { for (i = 2147483645; i <= 2147483649; i++) printf "%s ", i; print "" }', noinput=True)
    C('int', 'loop crossing int min', 'BEGIN { for (i = -2147483646; i >= -2147483650; i--) printf "%s ", i; print "" }', noinput=True)
    C('int', 'incr of a string', 'BEGIN { s = "9"; s++; print s; t = "abc"; t++; print t; u = "1.5"; u++; print u }', noinput=True)
    C('int', 'incr of field and array', '{ $1++; a[$2]++; a[$2]++; print $1, a[$2] }', inp='2147483647 k\n')
    C('int', 'compare strnum int fields', '{ print ($1 < $2), ($1 == $2) }', inp='2147483647 2147483648\n-2147483648 -2147483649\n10 9\n1e3 1000\n')
    C('int', 'mixed int float increments', 'BEGIN { x = 0.5; x++; print x; y = 1; y += 0.5; y++; print y; z = 1e10; z++; print z }', noinput=True)
    C('int', 'division of ints stays exact', 'BEGIN { print 7 / 2, -7 / 2, 2147483647 / 1, 2147483647 % 2, -2147483648 % 3, 6 / 3 }', noinput=True)
    C('int', 'unary minus of int min', 'BEGIN { x = -2147483648; print -x, -(-x), x * -1 }', noinput=True)
    C('int', 'negative zero from int path', 'BEGIN { x = 0; y = -x; print y, y ""; z = 1; z--; z = -z; print z }', noinput=True)
    C('int', 'NF and NR compare fast path', '{ print (NF < 3), (NR <= 1.5), (NF == "2") }', inp='a b\nc d e\n')
    C('int', 'modulo edges', 'BEGIN { print 2147483647 % -1, -2147483648 % -1, 5 % 2147483647, -5 % 3 }', noinput=True)
    C('int', 'power to int', 'BEGIN { print 2 ^ 31, 2 ^ 30 * 2, (-2) ^ 31, 3 ^ 20 }', noinput=True)
    C('int', 'compare uninit with int', 'BEGIN { print (u < 1), (u == 0), (u > -1) }', noinput=True)

    # ---- c.py
    C('fs', 'operand FS between files', '{ print $1 }', inp='a:b\n', files={'B': 'c:d\n'}, argv=['FS=:', '@B@'])
    C('fs', 'operand FS before first file', '{ print $1 }', inp='a:b\n', argv=[], args=[])
    C('fs', '-v FS', '{ print $1 }', inp='a:b c\n', args=['-v', 'FS=:'])
    C('fs', 'sub on FS', 'BEGIN { FS = "x"; sub(/x/, ":", FS) } { print $1 }', inp='a:b\n')
    C('fs', 'gsub on FS', 'BEGIN { FS = "xx"; gsub(/x/, ",", FS) } { print NF, $1 }', inp='a,,b\n')
    C('fs', 'FS incremented', 'BEGIN { FS = 0; FS++ } { print $1 }', inp='a1b\n')
    C('fs', 'FS assigned in rule takes effect next record', '{ print $1; FS = ":" }', inp='a:b c\nd:e f\n')
    C('fs', 'FS via split default after change', 'BEGIN { FS = ":" } { FS = ","; n = split("p,q:r", z); print n, $1 }', inp='a:b,c\n')
    C('fs', '$0 assigned after FS change', '{ FS = ","; $0 = "x,y z"; print $1 }', inp='a b\n')
    C('fs', 'FS same text reassigned', 'BEGIN { FS = ":" } { FS = ":"; print $2 }', inp='a:b\nc:d\n')
    C('fs', 'ARGV operand FS', 'BEGIN { ARGV[1] = "FS=:"; ARGV[2] = "@B@"; ARGC = 3 } { print $1 }', inp='m:n\n', files={'B': 'c:d\n'})
    C('rs', 'operand RS between files', '{ print NR ": " $0 }', inp='a;b\n', files={'B': 'c;d\n'}, argv=['RS=;', '@B@'])
    C('rs', 'sub on RS', 'BEGIN { RS = "x"; sub(/x/, ";", RS) } { print NR ": " $0 }', inp='a;b\n')
    C('rs', 'RS changed mid stream', 'NR == 1 { RS = ";" } { print NR ": " $0 }', inp='a;b\nc;d\n')

    # ---- d.py
    for n in (20, 30, 36, 40, 42, 44, 46, 48, 60):
        C('vars', 'assign %d vars' % n, 'BEGIN { ' + ' '.join('v%d = %d;' % (i, i) for i in range(n)) + ' print v%d }' % (n - 1), noinput=True)
    for n in (40, 48, 60):
        C('vars', 'assign %d vars one var name' % n, 'BEGIN { ' + ' '.join('v = %d;' % i for i in range(n)) + ' print v }', noinput=True)
    C('vars', 'assign 48 vars main rule', '{ ' + ' '.join('v%d = %d;' % (i, i) for i in range(48)) + ' print v47 }', inp='x\n')

