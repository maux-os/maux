*---------------------------------------------------------------
* egrep.s -- print lines matching an extended regular expression
* (POSIX ERE, XBD 9.4).
*
* Usage: egrep [-cilnqsvx] [-e RE] [-f FILE] RE [FILE...]
*
* The manifest: equate puts, the org/dsk/typ triple, the body
* modules, the liba puts and the shared bss arena. The tool is
* NATIVE assembly like grep; its design is
* docs/EGREP-B1-DESIGN.md
* and its executable specification scripts/egrep_ref.py.
*   egrepbody.s  options, patterns, lines, output, exit status
*   egrepcomp.s  the ERE compiler  (EGC_COMPILE), parse half
*   egrepcomp2.s the compiler's post-pass half
*   egrepeng.s   the matcher       (EGE_SETUP, EGE_RUN)
*   egrepbss.s   the bss arena and the modules' interface
*---------------------------------------------------------------
            lst   off
            xc
            put   ../../inc/mm.procbank.equ
            put   ../../inc/sc.proc.equ
            put   ../../inc/sc.file.equ
            put   ../../inc/sc.fd.equ
            org   LOAD_BASE
            dsk   ../../build/egrep.bin
            typ   $00

            put   ../../inc/zp.equ
            put   ../../inc/egrep.equ
            put   ../../inc/stdio.equ
            put   ../../inc/startup.equ
            put   ../../inc/mli.equ

            put   egrepbody.s
            put   egrepcomp.s
            put   egrepcomp2.s
            put   egrepeng.s

            put   ../liba/string.s
            put   ../liba/mli.s
            put   ../liba/stdio.s
            put   ../liba/stdiofl.s
            put   ../liba/print.s
            put   ../liba/num.s
            put   ../liba/argv.s
            put   ../liba/getopt.s
            put   ../liba/syscalls.s
            put   ../liba/libabss.s

            put   egrepbss.s
