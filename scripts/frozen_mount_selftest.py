#!/usr/bin/env python3
"""frozen_mount_selftest.py -- hermetic rows for the frozen-image mount
guard in scripts/mcp_drive.py (SWEEP-PLAYSPLIT D1, tooth T1b).

A stub transport replaces MCPClient.request, so there is no emulator and
no supervisor. Each row names the guard rule it holds; removing that rule
from mcp_drive.py turns the row red (proved by sabotage, see
docs/SWEEP-PLAYSPLIT-NOTES.md).
"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mcp_drive as M  # noqa: E402


def client(reply):
    """An MCPClient with no process: request() records the call and
    returns `reply` (the inner mount_disk result) double-encoded."""
    c = object.__new__(M.MCPClient)
    c.sent = []
    c.gr_cycles = 0
    c._gr_line = ['']
    c.gr_lag = None

    def request(method, params=None):
        c.sent.append(params)
        return {'content': [{'type': 'text', 'text': json.dumps(reply)}]}
    c.request = request
    return c


def raises(fn):
    try:
        fn()
    except M.MCPError as e:
        return str(e)
    return None


def main():
    bad = []

    def row(name, ok):
        print(('ok    ' if ok else 'FAIL  ') + name)
        if not ok:
            bad.append(name)

    with tempfile.TemporaryDirectory() as d:
        frozen = os.path.join(d, 'play.po')
        with open(frozen, 'wb') as f:
            f.write(b'x' * 512)
        link = os.path.join(d, 'link.po')
        os.link(frozen, link)
        sym = os.path.join(d, 'sym.po')
        os.symlink(frozen, sym)
        other = os.path.join(d, 'other.po')
        with open(other, 'wb') as f:
            f.write(b'y' * 512)
        os.environ['MAUX_SWEEP_FROZEN'] = '1'
        os.environ['MAUX_FROZEN_IMAGES'] = frozen
        sp_copy = {'ok': True, 'type': 'smartport', 'write_mode': 'copy'}
        sp_wt = {'ok': True, 'type': 'smartport',
                 'write_mode': 'write_through'}

        # request side
        c = client(sp_copy)
        msg = raises(lambda: c.call_tool('mount_disk', {'path': frozen}))
        row('request: frozen mount without copy raises, names the image',
            msg is not None and 'play.po' in msg and c.sent == [])
        c = client(sp_copy)
        row('request: copy:true on a frozen image passes',
            raises(lambda: c.call_tool(
                'mount_disk', {'path': frozen, 'copy': True})) is None
            and len(c.sent) == 1)
        c = client(sp_copy)
        row('identity: a symlink (realpath) is recognised',
            raises(lambda: c.call_tool('mount_disk', {'path': sym})) is not None)
        c = client(sp_copy)
        row('identity: a hard link (samefile) is recognised',
            raises(lambda: c.call_tool('mount_disk', {'path': link})) is not None)
        c = client(sp_copy)
        row('scope: an unrelated image is untouched',
            raises(lambda: c.call_tool('mount_disk', {'path': other})) is None)

        # response side
        c = client(sp_wt)
        row('response: copy:true answered write_through raises',
            raises(lambda: c.call_tool(
                'mount_disk', {'path': frozen, 'copy': True})) is not None)
        c = client({'ok': True, 'type': 'sector', 'slot': 6})
        row('response: slot-6 sector success with no write_mode passes',
            raises(lambda: c.call_tool(
                'mount_disk', {'path': frozen, 'slot': 6, 'copy': True}))
            is None)
        c = client({'ok': True, 'type': 'woz', 'slot': 6})
        row('response: slot-6 woz success passes',
            raises(lambda: c.call_tool(
                'mount_disk', {'path': frozen, 'slot': 6, 'copy': True}))
            is None)
        c = client({'ok': True, 'type': 'mystery'})
        row('response: an unknown type raises',
            raises(lambda: c.call_tool(
                'mount_disk', {'path': frozen, 'copy': True})) is not None)
        c = client({'ok': True})
        row('response: a missing type raises',
            raises(lambda: c.call_tool(
                'mount_disk', {'path': frozen, 'copy': True})) is not None)
        c = client({'ok': False, 'type': 'smartport'})
        row('response: a FAILED mount is the gate\'s to report, not ours',
            raises(lambda: c.call_tool(
                'mount_disk', {'path': frozen, 'copy': True})) is None)

        # freeze off
        del os.environ['MAUX_SWEEP_FROZEN']
        c = client(sp_wt)
        row('scope: no MAUX_SWEEP_FROZEN, no guard',
            raises(lambda: c.call_tool('mount_disk', {'path': frozen})) is None)
    if bad:
        print(f'frozen_mount_selftest: {len(bad)} row(s) FAILED')
        return 1
    print('frozen_mount_selftest: PASS')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
