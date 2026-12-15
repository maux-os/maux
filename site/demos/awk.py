"""W19 -- awk, a pattern and an action (docs/SITE.md sec 4).

The opening pages of Aho, Kernighan and Weinberger's "The AWK Programming
Language": six employees, a pay rate and the hours each worked, and
one-line programs over them. Then the same idioms on the machine's own
data, `ls -l` of /bin and /usr/lib: a total, a count by type in an array,
the `!seen[$1]++` filter, and awk in the middle of a pipeline.

Every expected row is computed on the host: the pay figures from the table
below, the file figures from the directory entries of the very image the
guest booted a copy of (a2til). Nothing awk prints is typed into this file.
awk's default number format is %.6g, and g6() is that.

Not in the film, because this awk refuses them by name (awk.1 REFUSED):
user functions, getline, pipes inside the program.
"""
import demo_host as H

DEMO = dict(
    name='awk',
    title='awk: a pattern and an action',
    backends=('text80', 'ut'),
    image='full',
    gate='check-demo-awk',
)

IMAGE = H.os.path.join(H.ROOT, 'build', 'full.po')

# name, dollars an hour, hours worked: the table the AWK book opens with
EMP = [('Beth', '4.00', '0'),
       ('Dan', '3.75', '0'),
       ('Kathy', '4.00', '10'),
       ('Mark', '5.00', '20'),
       ('Mary', '5.50', '22'),
       ('Susie', '4.25', '18')]
EMP_LINES = [' '.join(e) for e in EMP]
BIG = 20000                     # "the big programs" are larger than this
TOP = 5
# ProDOS file types as maux's ls -l names them
TYPES = {0x04: 'TXT', 0x06: 'BIN', 0x0F: 'DIR', 0xFE: 'REL', 0xFF: 'SYS'}


def g6(x):
    """A number as awk's print shows it (OFMT %.6g; an integer plain)."""
    if x == int(x):
        return '%d' % x
    return '%.6g' % x


def entries(path):
    """(type name, size, name) of each entry, in ls's order."""
    v = H.prodos.Volume(IMAGE, readonly=True)
    by = {e.name: e for e in v.scandir(path)}
    out = []
    for n in H.ls_order(by):
        e = by[n]
        assert e.type in TYPES, '%s/%s has a type this demo does not know: $%02X' % (path, n, e.type)
        out.append((TYPES[e.type], e.size, n))
    return out


def run(t):
    pay = [(n, float(r) * float(h)) for n, r, h in EMP]
    worked = [(n, p) for n, p in pay if p > 0]
    total = sum(p for _, p in pay)
    bins = entries('/BIN')
    lib = entries('/USR/LIB')
    big = [(n, s) for _, s, n in bins if s > BIG]
    t.expect(2 <= len(big) <= 12, 'host: a few programs are over %d bytes' % BIG)
    kinds = {}
    first = []
    for ty, s, n in lib:
        if ty not in kinds:
            first.append(n)
        kinds[ty] = kinds.get(ty, 0) + 1
    t.expect(len(kinds) >= 2, 'host: /usr/lib holds more than one type of entry')
    # sort -rn: by size, largest first (no two of the top sizes may tie,
    # or the order would be sort's business and not this file's)
    ranked = sorted(bins, key=lambda e: -e[1])
    top = ranked[:TOP]
    t.expect(len(set(e[1] for e in ranked[:TOP + 1])) == TOP + 1,
             'host: the %d largest programs have distinct sizes' % TOP)

    t.say('awk reads lines and splits each into fields: $1, $2, $3.')
    t.press('\x0c')
    t.wait_prompt('clear screen')
    t.run_cmd_echoed('cd /tmp', 'a scratch directory')
    t.run_cmd_echoed('cat > emp.data', 'the table')
    for line in EMP_LINES:
        t.type_line(line, 'table line ' + line)
    t.press(t.CTRL_D)
    t.wait_prompt('table written')
    t.say('Name, pay rate, hours worked. The table the AWK book opens with.')

    t.say('A program is a pattern and an action. Who worked, and what are they owed?')
    t.press('\x0c')
    t.wait_prompt('clear screen')
    t.run_cmd_echoed("awk '$3 > 0 { print $1, $2 * $3 }' emp.data", 'pattern and action')
    t.expect_lines(['%s %s' % (n, g6(p)) for n, p in worked],
                   'the four who worked, and rate times hours for each')
    t.hold(2.5)

    t.say('Leave the action out and awk prints the line. Who did not work?')
    t.run_cmd_echoed("awk '$3 == 0' emp.data", 'pattern alone')
    t.expect_lines([l for l, e in zip(EMP_LINES, EMP) if float(e[2]) == 0],
                   'the lines whose third field is zero, whole')
    t.hold(2.5)

    t.say('Variables need no declaring. END runs after the last line.')
    t.press('\x0c')
    t.wait_prompt('clear screen')
    t.run_cmd_echoed("awk '{ pay += $2 * $3 } END { print NR, pay, pay / NR }' emp.data",
                     'sum and average')
    t.expect_lines(['%d %s %s' % (len(EMP), g6(total), g6(total / len(EMP)))],
                   'the count, the total pay and the average')
    t.hold(2.5)
    t.run_cmd_echoed("awk '{ printf \"%-6s $%7.2f\\n\", $1, $2 * $3 }' emp.data", 'printf')
    t.expect_lines(['%-6s $%7.2f' % (n, p) for n, p in pay],
                   'printf lines the names and the money up')
    t.hold(3.0)

    t.say("Now the machine's own data. ls -l: type, size, date, time, name.")
    t.press('\x0c')
    t.wait_prompt('clear screen')
    t.run_cmd_echoed('ls -l /bin | sed 3q', 'what ls -l prints')
    rows = t.output('three rows of ls -l')
    t.expect([(r.split()[0], r.split()[1], r.split()[-1]) for r in rows] ==
             [(ty, str(s), n) for ty, s, n in bins[:3]],
             'ls -l shows type, size and name as the directory holds them')
    t.run_cmd_echoed("ls -l /bin | awk '{ s += $2 } END { print NR, s }'", 'count and total')
    t.expect_lines(['%d %d' % (len(bins), sum(s for _, s, _ in bins))],
                   'the number of programs and their bytes, as the host adds them')
    t.hold(2.5)
    t.run_cmd_echoed("ls -l /bin | awk '$2 > %d { print $5, $2 }'" % BIG, 'the big ones')
    t.expect_lines(['%s %d' % b for b in big], 'the programs over %d bytes, in ls order' % BIG)
    t.hold(3.0)

    t.say('Arrays are indexed by strings. Count the entries of each type.')
    t.press('\x0c')
    t.wait_prompt('clear screen')
    t.run_cmd_echoed("ls -l /usr/lib | awk '{ n[$1]++ } END { for (t in n) print t, n[t] }'"
                     ' | sort', 'count by type')
    t.expect_lines(sorted('%s %d' % kv for kv in kinds.items()),
                   'one row a type, with the count the host finds')
    t.hold(2.5)
    t.say('The best-known awk program: print a line the first time its key is seen.')
    t.run_cmd_echoed("ls -l /usr/lib | awk '!seen[$1]++ { print $5 }'", 'first of each')
    t.expect_lines(first, 'the first entry of each type, in ls order')
    t.hold(3.0)

    t.say('And in a pipeline: the five largest programs on the disk.')
    t.press('\x0c')
    t.wait_prompt('clear screen')
    # sh pipes at most three stages (sh.1), so the listing goes to a file
    t.run_cmd_echoed('ls -l /bin > L', 'keep the listing')
    t.expect_cmp_silent('the capture prints nothing')
    t.run_cmd_echoed("awk '{ print $2, $5 }' L | sort -rn | head -%d" % TOP,
                     'the largest')
    t.expect_lines(['%d %s' % (s, n) for _, s, n in top],
                   'the %d largest, largest first, as the host ranks them' % TOP,
                   seconds=120)
    t.hold(3.0)

    t.say('No input at all makes awk a calculator. The numbers are IEEE doubles.')
    t.run_cmd_echoed("awk 'BEGIN { print 2 ^ 10, 1 / 3, sqrt(2) }'", 'calculator')
    t.expect_lines(['%s %s %s' % (g6(2.0 ** 10), g6(1 / 3.0), g6(2 ** 0.5))],
                   'a power, a third and a square root, to six digits')
    t.poster()
    t.hold(3.0)
