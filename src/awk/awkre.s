*---------------------------------------------------------------
* awkre.s -- awk's copy of the liba regex engine, assembled at a
* FIXED address (docs/AWK-NOTES.md sec 14).
*
* The engine is the SAME source the other tools link
* (src/liba/regex.s, regex2.s, regexbss.s): nothing here forks
* it, so the Fowler gates that hold the engine hold this copy.
* What differs is only where it sits:
*   - the zero-page equates (awkre.equ) are moved into the
*     window PLASMA leaves free ($34-$79);
*   - the code is placed at ENGBASE, the top of the process
*     window, and its storage (regexbss.s) at ENGBSS, the page
*     above it; awk's cooked image carries the code as a
*     run-once tail blob that awk copies there at start (the
*     blob's file copy is then handed back to the heap);
*   - ENGBASE holds a three-byte entry, JMP RE_MATCH: the only
*     entry awk calls.
*
* RE_MATCH:  PTR0 = start of line, PTR1 = NUL-terminated BRE,
*            PTR2 = where to search from, NUL-terminated text.
*            carry clear = matched, span = RE_MSTART/RE_MEND.
*---------------------------------------------------------------
            lst   off
            xc
ENGBASE     equ   $A580
ENGBSS      equ   $B180
            org   ENGBASE
            dsk   ../../build/awkre.bin
            typ   $00

LIBA_BSSEND equ   ENGBSS
            put   awkre.equ

            jmp   RE_MATCH
            put   ../liba/regex.s
            put   ../liba/regex2.s
            put   ../liba/regexbss.s
