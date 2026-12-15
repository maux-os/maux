#!/usr/bin/env python3
"""check_ffpage.py -- the installed $FFxx page is exactly what the host
synthesizer says (`make check-ffpage`, docs/KSPACE3.md sec 4.5 A3).

src/kernel/ffstamp.s's FFP_FILL BUILDS a child bank's $FFxx page (zero
fill, 60 stub bytes to $FF00, 6 vector bytes to $FFFA) instead of
copying a 256-byte template.  The static census (check-ffstamp) and the
template oracle (check-syscall) cannot see a bank whose OLD contents
leak through, so this gate poisons first:

  1. boot the play image to the prompt;
  2. poke $A5 over $FF00-$FFFF of every process bank that is NOT live
     (raw aux DRAM, the same view peek has);
  3. spawn `sleep` in the background and a `( sleep )` subshell (a
     fork): each new bank's page must equal ffgolden.synthesize() of
     the 66 template bytes read from the RUNNING kernel image
     (FFP_SYSC_ENT..), with BANK_ID = its bank number.

Live control first: a bank that was already running (the shell's own)
is compared the same way, proving the peek/poke view reaches the LC.

Tooth (recorded once in docs/KSPACE3-NOTES.md, WIP-commit first):
delete the zero loop in FFP_FILL -> red on the poisoned bank.
ASCII only.  Exit 0 green, 1 red, 2 rig problem.
"""
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.expanduser(os.environ.get('A2TIL', '~/src/a2til')))
import check_brk as B   # noqa: E402
import ffgolden         # noqa: E402

M = B.M
ROOT = B.ROOT
PLAY = os.path.join(ROOT, 'build', 'play.po')
LISTING = B.LISTING
BANK_ID_OFF = 0x2E


def page(client, bank):
    return bytes(B.peek(client, 0xFF00, 256, 'aux', bank))


def want_page(tpl, bank):
    p = bytearray(ffgolden.synthesize(tpl))
    p[BANK_ID_OFF] = bank
    return bytes(p)


def first_diff(a, b):
    for i in range(min(len(a), len(b))):
        if a[i] != b[i]:
            return i
    return None


def main():
    if not os.path.exists(PLAY):
        print('[check-ffpage] build/play.po missing -- make play-image')
        return 2
    f = []
    tmp, client = B.boot(PLAY, {})
    try:
        tpl_at = B.sym(LISTING, 'FFP_SYSC_ENT')
        tpl = bytes(B.peek(client, tpl_at, 66))
        pcbs = B.pcbs(client, 16)
        live = {p[B.PCB_BANK] for p in pcbs if p[B.PCB_STATE] in B.ST_LIVE}
        live_pids = {i for i, p in enumerate(pcbs)
                     if p[B.PCB_STATE] in B.ST_LIVE}
        if not live:
            print('[check-ffpage] FAIL: no live process banks found')
            return 2
        # control: an already-running bank must match (peek reaches LC)
        ctl = sorted(live)[0]
        got = page(client, ctl)
        exp = want_page(tpl, ctl)
        if got != exp:
            d = first_diff(got, exp)
            f.append('control: live bank %d $FF00 page differs from the '
                     'synthesized page at +%d (got $%02X want $%02X)' %
                     (ctl, d, got[d], exp[d]))
        poisoned = [b for b in range(1, 16) if b not in live]
        for b in poisoned:
            client.call_tool('poke', {'addr': 0xFF00, 'bytes': [0xA5] * 256,
                                      'bank': 'aux', 'aux_bank': b})
        chk = page(client, poisoned[0])
        if chk != bytes([0xA5]) * 256:
            f.append('rig: the $A5 poison did not take on bank %d' %
                     poisoned[0])
        # spawn: a plain background child, then a forked subshell
        M.sh(client, 'sleep 6 > /dev/null &', 'spawn', f)
        M.sh(client, '( sleep 6 ) > /dev/null &', 'fork', f)
        new = []
        for i, p in enumerate(B.pcbs(client, 16)):
            if p[B.PCB_STATE] in B.ST_LIVE and i not in live_pids:
                new.append((i, p[B.PCB_BANK]))
        if len(new) < 2:
            f.append('expected at least 2 new processes (spawn + fork), '
                     'found %s' % new)
        for pid, bank in new:
            got = page(client, bank)
            exp = want_page(tpl, bank)
            if got != exp:
                d = first_diff(got, exp)
                f.append('pid %d bank %d: installed $FFxx page differs '
                         'from the synthesized page at +%d (got $%02X '
                         'want $%02X)%s' % (
                             pid, bank, d, got[d], exp[d],
                             ' -- poison $A5 leaked through' if got[d] ==
                             0xA5 else ''))
        if not f:
            print('[check-ffpage] PASS: %d new bank page(s) from poisoned '
                  'banks %s equal the synthesized page; live control '
                  'bank %d too' % (len(new), [b for _, b in new], ctl))
    finally:
        try:
            client.call_tool('eject_disk', {'unit': 1})
        except Exception:
            pass
        client.close()
        shutil.rmtree(tmp, ignore_errors=True)
    for x in f:
        print('[check-ffpage] FAIL: ' + x)
    return 1 if f else 0


if __name__ == '__main__':
    sys.exit(main())
