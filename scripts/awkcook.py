#!/usr/bin/env python3
"""awkcook.py -- the awk-ONLY cook variants of the PLASMA runtime and seed.

Two levers (docs/AWK-NOTES.md sec 12-13), taken for awk alone so that every other cooked tool
(nas, plasm, cookt ...) keeps byte-identical output:

  rt     `awkcook.py rt SRC.pla DST.pla`: src/plasma/rt.pla with the uncooked-loader half cut out
         (loadmod, execmod, execsys, lookuptbl and friends, addsym/adddef, the symbol-table scan
         routines, dcitos/stodci, reloc, the uncooked init tail) and the symbol table shrunk to
         two bytes.  A cooked image binds every import on the host (plascut) and never calls any
         of them.  The CMDSYS table keeps its slots (they point at `exit`: nobody calls them).
  seed   `awkcook.py seed SRCDIR DSTDIR ADDR`: a copy of the plasma seed (src/bin/plasma*.s and the
         inc/ files it `put`s) whose module/runtime load address TENANT -- and with it the top of
         the interpreter's FRAME STACK, which grows down from it -- is ADDR instead of $2000.

Every substitution must apply exactly once: a drift in rt.pla or plasmald.s is an error here, not
a silently different runtime.
"""
import os
import shutil
import sys

BAN = '//\n'


def cut(s, start, end, what):
    a = s.find(start)
    if a < 0 or s.count(start) != 1:
        raise SystemExit('awkcook: start anchor for %s found %d times' % (what, s.count(start)))
    b = s.find(end, a + len(start))
    if b < 0:
        raise SystemExit('awkcook: end anchor for %s not found' % what)
    return s[:a] + s[b:]


def sub(s, old, new, what):
    if s.count(old) != 1:
        raise SystemExit('awkcook: %s: %d matches' % (what, s.count(old)))
    return s.replace(old, new)


def rt(src, dst, keep=False):
    s = open(src).read()
    s = cut(s, BAN + '// A DCI string is one that has the high bit set for every character',
            'asm toupper(c)#1', 'dcitos/stodci')
    s = cut(s, BAN + '// Lookup routines (KEPT verbatim below',
            BAN + '// PRINT BYTE/WORD -- hand-rolled', 'lookuptbl_scan .. reloc')
    s = cut(s, BAN + '// Symbol table routines.', BAN + '// String routines (KEPT verbatim).', 'addsym')
    s = cut(s, BAN + '// lookuptbl -- the PLASMA-level wrapper', BAN + '// File primitives -- unchanged',
            'lookuptbl .. execsys')
    s = cut(s, 'def loadmod(mod)#1', BAN + '// Heap routines -- PLASMA', 'loadmod, execmod')
    s = sub(s, 'predef execmod(modfile)#1, open(path)#1, close(refnum)#1, read(refnum, buff, len)#1\n'
               'predef lookuptbl(dci)#1, lookuptbl_scan(base,dci)#1, execsys(sysfile)#0\n',
            'predef open(path)#1, close(refnum)#1, read(refnum, buff, len)#1\n', 'predef 1')
    s = sub(s, 'predef adddef(addr,deflast)#1, addsym(sym,addr)#0, loadmod(mod)#1\n'
               'predef dcitos(dci,str)#1, stodci(str,dci)#1, lookupidx(esd,index)#1, lookupdef(addr,deftbl)#1\n'
               'predef reloc(modfix,modofst,bytecode,rld)#3, lookupextern(esd,index)#1\n', '', 'predef 2')
    s = sub(s, 'word             = @execmod, @open, @close, @read, 0',
            'word             = @exit, @open, @close, @read, 0', 'vtable execmod')
    s = sub(s, 'word             = @execsys // Different between Apple II and ///',
            'word             = @exit', 'vtable execsys')
    s = sub(s, 'word             = @lookuptbl', 'word             = @exit', 'vtable lookuptbl')
    # (plasm-fix moved the loader's symbol table to the heap of the seed path and made `target` a word, so
    # there is no static table or 64-byte array to shrink here any more.)
    # awk reads its own argument block ($0201), so its cooked rt does not build the command line at all:
    # buildcmdln, its call and the 128-byte buffer go.  keep=True (the AWKNUMT test tool, which reads its
    # arguments through ARGS) leaves them in.
    if not keep:
        s = cut(s, BAN + '// Build syscmdln from argv[cookargs..]', BAN + '// Init -- no ProDOS', 'buildcmdln')
        s = sub(s, '    syscmdln = @cmdln\n    buildcmdln()\n    rc = 0\n', '    syscmdln = @cmdln\n    rc = 0\n', 'cooked buildcmdln call')
        s = sub(s, 'const CMDLN_MAX  = 127', 'const CMDLN_MAX  = 1', 'command line buffer')
    a = s.index("heap   = sbrk(0)     // the seed's break, past rt's own image")
    b = s.rindex('done')
    s = s[:a] + 'exit(1)     // the awk-only rt is cooked: no loader behind this line\n' + s[b:]
    open(dst, 'w').write(s)


def seed(srcdir, dstdir, addr):
    """srcdir = repo src/bin, dstdir = a scratch tree; creates dstdir/src/bin, dstdir/inc, dstdir/build."""
    repo = os.path.dirname(os.path.abspath(srcdir.rstrip('/')))   # .../src
    repo = os.path.dirname(repo)
    os.makedirs(os.path.join(dstdir, 'src', 'bin'), exist_ok=True)
    os.makedirs(os.path.join(dstdir, 'build'), exist_ok=True)
    inc = os.path.join(dstdir, 'inc')
    if os.path.isdir(inc):
        shutil.rmtree(inc)
    shutil.copytree(os.path.join(repo, 'inc'), inc)
    for n in ('plasma.s', 'plasmavm.s', 'plasmals.s', 'plasmaop.s', 'plasmald.s'):
        t = open(os.path.join(srcdir, n)).read()
        if n == 'plasmald.s':
            t = sub(t, 'TENANT      equ   $2000            ;module load addr = heap base',
                    'TENANT      equ   $%04X            ;module load addr (awk-only seed)' % addr, 'TENANT')
        open(os.path.join(dstdir, 'src', 'bin', n), 'w').write(t)


if __name__ == '__main__':
    if len(sys.argv) in (4, 5) and sys.argv[1] == 'rt':
        rt(sys.argv[2], sys.argv[3], len(sys.argv) == 5 and sys.argv[4] == 'keep')
    elif len(sys.argv) == 5 and sys.argv[1] == 'seed':
        seed(sys.argv[2], sys.argv[3], int(sys.argv[4], 0))
    else:
        raise SystemExit(__doc__)
