#!/usr/bin/env python3
"""awk_depth.py -- measure how deep awk programs may nest (docs/AWK-NOTES.md sec 14, "depth").

    awk_depth.py KIND N [N ...]      run KIND programs nested N deep on build/awk.po, print
                                     what each does (the result line, a diagnostic or a trap)
    awk_depth.py --kinds             list the kinds

Every PLASMA call costs four bytes of the 6502 stack; the parser (expr1 -> primary -> expr1) and
the evaluator (ev -> helper -> ev) recurse once per nesting level, so the stack, not the heap,
bounds the nesting.  This tool finds where it gives out so PMAX and EMAX (src/awk/awkc.plh) can
be set with margin.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import awknum_session as S  # noqa: E402
from a2til import convert  # noqa: E402  (awknum_session puts a2til on the path)


def gen(kind, n):
    if kind == 'paren':
        return 'BEGIN { print %s1%s }\n' % ('(' * n, ')' * n)
    if kind == 'rightadd':
        return 'BEGIN { print %s1%s }\n' % ('1+(' * n, ')' * n)
    if kind == 'rightaddf':
        return 'BEGIN { printf "%%.17g %%e\\n", %s0.1%s, 1 }\n' % ('0.1+(' * n, ')' * n)
    if kind == 'ifprintf':
        return 'BEGIN { %s printf "%%.30g %%e %%s\\n", 1/3, 1e-300 / 7, sprintf("%%5.2f", 22/7) }\n' % ('if (1) ' * n)
    if kind == 'rightdivf':
        return 'BEGIN { x = %s0.7%s; printf "%%.30g\\n", x }\n' % ('0.3/(' * n, ')' * n)
    if kind == 'rightre':
        return 'BEGIN { print %smatch("aaaaaaaa", /a*a*a*a*b/)%s }\n' % ('1+(' * n, ')' * n)
    if kind == 'rightcat':
        return 'BEGIN { print %s0.1%s }\n' % ('0.1 (' * n, ')' * n)
    if kind == 'leftadd':
        return 'BEGIN { print %s }\n' % '+'.join(['1'] * n)
    if kind == 'concat':
        return 'BEGIN { print %s }\n' % ' '.join(['"a"'] * n)
    if kind == 'and':
        return 'BEGIN { print %s }\n' % ' && '.join(['1'] * n)
    if kind == 'if':
        return 'BEGIN { %s print 1 }\n' % ('if (1) ' * n)
    if kind == 'block':
        return 'BEGIN { %s print 1 %s }\n' % ('{ ' * n, '} ' * n)
    if kind == 'while':
        return 'BEGIN { %s print 1 }\n' % ('while (i++ < 1) ' * n)
    if kind == 'ternary':
        return 'BEGIN { print %s 1 }\n' % ('1 ? 2 : ' * n)
    if kind == 'ternary2':
        return 'BEGIN { print %s 1 %s }\n' % ('1 ? ' * n, ' : 2' * n)
    if kind == 'neg':
        return 'BEGIN { print %s1 }\n' % ('- ' * n)
    if kind == 'not':
        return 'BEGIN { print %s1 }\n' % ('!' * n)
    if kind == 'assign':
        return 'BEGIN { %s 1; print a }\n' % ('a = ' * n)
    if kind == 'index':
        return 'BEGIN { a[1] = 1; print %s1%s }\n' % ('a[' * n, ']' * n)
    if kind == 'field':
        return '{ print %s1 }\n' % ('$' * n)
    if kind == 'pow':
        return 'BEGIN { print %s1 }\n' % ('1 ^ ' * n)
    if kind == 'call':
        return 'BEGIN { print %s"a"%s }\n' % ('length(' * n, ')' * n)
    raise SystemExit('unknown kind ' + kind)


KINDS = ['paren', 'rightadd', 'leftadd', 'concat', 'and', 'if', 'block', 'while', 'ternary',
         'ternary2', 'neg', 'not', 'assign', 'index', 'field', 'pow', 'call']


def main():
    if sys.argv[1] == '--kinds':
        print(' '.join(KINDS))
        return
    kind = sys.argv[1]
    ns = [int(x) for x in sys.argv[2:]]
    files = {}
    cmds = []
    for n in ns:
        name = 'd%d' % n
        text = gen(kind, n)
        files[name] = convert.text_from_host(text.encode(), high_bit=True)
        cmds.append('awk -f %s' % name)
    files['din'] = bytes([0xC1, 0x8D])
    img = os.path.join(os.path.dirname(HERE), 'build', 'awk.po')
    screens, cycles, _ = S.session(cmds, files=files, img=img, chunk=500_000, max_steps=4000)
    for n, scr in zip(ns, screens):
        # the lines after the last echo of this command, up to the next prompt
        idx = [i for i, r in enumerate(scr) if r.strip().startswith('$ awk -f d%d' % n)]
        res = []
        if idx:
            for r in scr[idx[-1] + 1:]:
                if r.strip().startswith('$'):
                    break
                res.append(r)
        print('%-9s %4d: %s' % (kind, n, ' | '.join(r.strip() for r in res)[:100]))


if __name__ == '__main__':
    main()
