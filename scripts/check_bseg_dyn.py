#!/usr/bin/env python3
"""check_bseg_dyn.py -- check-bseg's DYNAMIC rows D1-D3 (docs/KSPACE3.md
sec 4.5); the static rows S1-S3 live in check_bseg.py (split so the
static half stays host-sweep eligible: no emulator import).  See
check_bseg.py's header for what each row proves.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import kledger as K                                         # noqa: E402
from check_bseg import (LISTING, BSEG_BIN, PLAY, OUT, SIG,  # noqa: E402
                        K_HALT_KSEG, enrich, add_decimals)


def bye_roundtrip(c, tenant):
    """`bye TENANT`, then wait for `Welcome back.` and a prompt (the
    same walk check_tenant.py makes)."""
    import check_vi as V
    V.t(c, 'bye %s\r' % tenant)
    for _ in range(20000):
        c.call_tool('step', {'cycles': 20000})
        rs = V.rows(c)
        if any('Welcome back.' in r for r in rs) and V._at_prompt(rs):
            return
    raise AssertionError('`bye %s` never came back to a prompt' % tenant)


def dynamic():
    import shutil
    import check_vi as V
    from mcp_drive import MCPClient, SUPERVISOR, ROMS_DIR
    sys.path.insert(0, os.path.expanduser(os.environ.get('A2TIL',
                                                         '~/src/a2til')))
    from a2til import prodos
    import vpath  # noqa: F401
    rows, syms = K.read_listing(LISTING)
    # BSEG's own run-time cells (`ds` storage inside the segment:
    # IDLE_BANK, VT_PTR, VT_REMAIN) are WRITTEN while it runs, so D1
    # compares everything else; the exclusion is derived from the
    # listing, never typed here
    inside, state = [], 0
    for r in rows:
        if r.label == 'BSEG_LOW':
            state = 1
        elif r.label == 'BSEG_END':
            state = 2
        elif state == 1:
            inside.append(r)
    add_decimals(syms)
    with open(BSEG_BIN, 'rb') as fh:
        seg = fh.read()
    org, end = syms['BSEG_ORG'], syms['BSEG_END']
    n = end - org
    cells = set()
    for r in inside:
        if r.ltype == 'Data' and r.mnem == 'ds' and r.size:
            cells.update(range(r.addr - org, r.addr - org + r.size))
    fails = []
    os.makedirs(OUT, exist_ok=True)

    def client(img, copy_=True):
        c = MCPClient([SUPERVISOR], dict(os.environ,
                                         VERILOGAPPLE_ROMS=ROMS_DIR))
        c.initialize()
        r = c.call_tool('reset', {'backend': 'fast', 'aux': 'ramworks'})
        if not r.get('ok'):
            raise RuntimeError('reset failed: %s' % r)
        r = c.call_tool('mount_disk', {'path': img, 'unit': 1,
                                       'copy': copy_})
        if r.get('ok') is False:
            raise RuntimeError('mount_disk failed: %s' % r)
        return c

    def done(c):
        try:
            c.call_tool('eject_disk', {'unit': 1})
        except Exception:
            pass
        c.close()

    def peek(c, addr, count):
        out = bytearray()
        while count:
            k = min(count, 0x400)
            r = c.call_tool('peek', {'addr': addr, 'count': k,
                                     'bank': 'main'})
            out += bytes(r.get('bytes') or r.get('data'))
            addr += k
            count -= k
        return bytes(out)

    def sym(name):
        return syms[name]

    # ---- D1
    c = client(PLAY)
    try:
        r = c.call_tool('run_until', {'pc': sym('SCH_START'),
                                      'max_cycles': 200_000_000})
        if not r.get('matched'):
            fails.append('D1: the boot never reached SCH_START')
        else:
            got = peek(c, org, n)
            diff = [i for i in range(n) if got[i] != seg[i]
                    and i not in cells]
            if diff:
                bad = diff[0]
                fails.append('D1: BSEG differs from build/MAUXPLAY_BSEG '
                             'at +%d (got $%02X want $%02X) while live'
                             % (bad, got[bad], seg[bad]))
            inuse = peek(c, sym('K_IBF_INUSE'), 1)[0]
            used = peek(c, sym('MLI_BUF_USED'), 6)
            if inuse != 0 or any(used):
                fails.append('D1: at SCH_START K_IBF_INUSE=%d '
                             'MLI_BUF_USED=%s, expected all clear' %
                             (inuse, list(used)))
            else:
                print('[check-bseg] D1: %d pool bytes at $%04X equal '
                      'the file at SCH_START (%d run-time cell bytes '
                      'excluded); the pool is idle' %
                      (n, org, len(cells)))
    finally:
        done(c)

    # ---- D2
    def poisoned_boot(tag, image, expect_halt):
        c = client(image)
        try:
            # poison BEFORE the first instruction: the whole segment,
            # signature included, is already $B5
            c.call_tool('poke', {'addr': org, 'bank': 'main',
                                 'bytes': [SIG] * n})
            if expect_halt:
                r = c.call_tool('run_until', {
                    'pc': sym('PRC_HALT_CORE'),
                    'max_cycles': 200_000_000})
                if not r.get('matched'):
                    fails.append('%s: the boot never reached '
                                 'PRC_HALT_CORE: it ran on into a short '
                                 'segment' % tag)
                    return
                c.call_tool('step_inst', {})
                m = peek(c, sym('K_HALT_MARK'), 1)[0]
                if m != K_HALT_KSEG:
                    fails.append('%s: halted with K_HALT_MARK=$%02X, '
                                 'not K_HALT_KSEG' % (tag, m))
                else:
                    print('[check-bseg] %s: a page-truncated BSEG over '
                          'a $B5-poisoned pool halts (K_HALT_MARK=$%02X)'
                          % (tag, m))
            else:
                V.settle(c, V._at_prompt, tag + ' prompt',
                         max_steps=3000)
                print('[check-bseg] %s: the full BSEG over the same '
                      'poison boots to the prompt' % tag)
        except AssertionError as e:
            fails.append('%s: %s' % (tag, e))
        finally:
            done(c)

    trunc = os.path.join(OUT, 'bseg_trunc.po')
    shutil.copy(PLAY, trunc)
    prodos.mount(trunc)
    try:
        prodos.write('/mnt/MAUX/BSEG', seg[:-256], file_type=0x06,
                     aux_type=org, overwrite=True)
    finally:
        prodos.unmount('MAUX')
    poisoned_boot('D2', trunc, True)
    poisoned_boot('D2 control', PLAY, False)

    # ---- D3
    c = client(PLAY)
    try:
        V.settle(c, V._at_prompt, 'D3 prompt', max_steps=3000)
        used = peek(c, sym('MLI_BUF_USED'), 6)
        if used[0] or used[1]:
            fails.append('D3: precondition failed: MLI_BUF_USED[0..1] = '
                         '%s at the prompt, so a reload at $A400 could '
                         'be legitimate; the row does not decide' %
                         list(used[:2]))
        else:
            sent = bytes(0xC0 + i for i in range(16))
            c.call_tool('poke', {'addr': org, 'bank': 'main',
                                 'bytes': list(sent)})
            bye_roundtrip(c, '/mnt/MAUX/TENANT.SYSTEM')
            used = peek(c, sym('MLI_BUF_USED'), 6)
            now = peek(c, org, 16)
            if used[0] or used[1]:
                fails.append('D3: after bye MLI_BUF_USED[0..1] = %s: '
                             'precondition lost' % list(used[:2]))
            elif now != sent:
                fails.append('D3: 16 bytes at BSEG_ORG after bye are %s, '
                             'not the sentinel: something reloaded '
                             'BSEG' % list(now))
            else:
                print('[check-bseg] D3: BSEG_ORG sentinel survived a bye '
                      'round trip; never reloaded')
    except AssertionError as e:
        fails.append('D3: %s' % e)
    finally:
        done(c)
    for q in fails:
        print('[check-bseg] FAIL: ' + q)
    return 1 if fails else 0


def main():
    rc = dynamic()
    if rc == 0:
        print('[check-bseg] dynamic PASS')
    return rc


if __name__ == '__main__':
    sys.exit(main())
