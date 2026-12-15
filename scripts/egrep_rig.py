#!/usr/bin/env python3
"""egrep_rig.py -- shared emulator rig of the egrep gates (check_grep_handoff.py, check_egrep*.py): boot a COPY of
build/play.po with chosen /BIN programs and AWKN data files staged by a2til, type commands one at a time and read
their output off the screen; plus ps parsing, cycle stepping and the cleanup helpers the signal rows need."""
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.expanduser(os.environ.get('A2TIL', '~/src/a2til')))
import awknum_session as S  # noqa: E402
from mcp_drive import MCPClient, ROMS_DIR, SUPERVISOR  # noqa: E402
from a2til import prodos  # noqa: E402
import vpath  # noqa: E402,F401

ROOT = os.path.dirname(HERE)
PLAY = os.path.join(ROOT, 'build', 'play.po')
FOO = b'\xe1\xe2\xc5\x8d'           # "abE\r" in maux text


def hb(name):
    return open(os.path.join(ROOT, 'build', name + '.bin'), 'rb').read()


class Rig:
    """one booted copy of PLAY with /BIN/EGREP replaced; commands typed one at a time"""

    def __init__(self, egrep=None, egrep_type=0x06, extra=None, bins=None, files=None, grep=True):
        self.work = tempfile.mkdtemp(prefix='ho-')
        self.path = os.path.join(self.work, 'ho.po')
        shutil.copyfile(PLAY, self.path)
        prodos.mount(self.path)
        try:
            if grep:
                prodos.write('/mnt/MAUX/BIN/GREP', hb('grep'), file_type=0x06, aux_type=0x0800, overwrite=True)
            for nm, data in (bins or {}).items():
                prodos.write('/mnt/MAUX/BIN/' + nm, data, file_type=0x06, aux_type=0x0800, overwrite=True)
            if egrep is not None:
                prodos.write('/mnt/MAUX/BIN/EGREP', egrep, file_type=egrep_type, aux_type=0x0800, overwrite=True)
            try:
                prodos.mkdir('/mnt/MAUX/AWKN')
            except Exception:
                pass
            prodos.write('/mnt/MAUX/AWKN/FOO', FOO, file_type=0x04, aux_type=0, overwrite=True)
            for nm, data in (files or {}).items():
                prodos.write('/mnt/MAUX/AWKN/' + nm, data, file_type=0x04, aux_type=0, overwrite=True)
        finally:
            prodos.unmount('MAUX')
        env = dict(os.environ)
        env['VERILOGAPPLE_ROMS'] = ROMS_DIR
        self.c = MCPClient([SUPERVISOR], env, read_timeout=300, strict=True)
        self.c.initialize()
        self.c.call_tool('reset', {'backend': 'fast'})
        for addr, val in ((0x9FF0, 0xF4), (0x9FF1, 0x0A)):
            self.c.call_tool('poke', {'addr': addr, 'bytes': [val], 'bank': 'main'})
        self.c.call_tool('mount_disk', {'path': self.path})
        S.step_until(self.c, S.at_prompt, 'shell prompt', 1200, 200_000)
        self.last_o = []
        self.run('cd /mnt/MAUX/AWKN')

    def run(self, cmd, chunk=20_000, max_steps=40000):
        rows, cyc = S.run_cmd(self.c, cmd, cmd, max_steps=max_steps, chunk=chunk)
        live = S.live(rows)
        # the output of THIS command: the rows after its echo (the 40-column screen wraps long commands) up to
        # the next bare prompt
        echo = '$ ' + cmd
        idx = -1
        for i, r in enumerate(live):
            if r.startswith(echo[:38]):
                idx = i
        nrows = (len(echo) + 39) // 40
        out = []
        for r in live[idx + nrows:]:
            if r.strip() == '$':
                break
            out.append(r.strip())
        return out

    def step(self, cycles):
        done = 0
        while done < cycles:
            n = min(100_000, cycles - done)
            self.c.call_tool('step', {'cycles': n})
            done += n

    def ps(self):
        """-> list of (pid, state, ppid, command) excluding the ps command itself"""
        res = []
        for r in self.run('ps')[1:]:
            f = r.split(None, 4)
            if len(f) >= 5 and f[0].isdigit():
                res.append((int(f[0]), f[1], int(f[3]), f[4]))
        return [x for x in res if x[3] != 'ps']

    def read_back(self, names):
        """stop the emulator, then read AWKN files back from the image (a2til: only the LAST file written in a
        session is reliably readable -- so a gate writes ONE result file)"""
        self.c.close()
        out = {}
        vol = prodos.mount(self.path, replace=True, readonly=True)
        try:
            for n in names:
                try:
                    out[n] = prodos.read('/mnt/%s/AWKN/%s' % (vol, n))
                except FileNotFoundError:
                    out[n] = None
        finally:
            prodos.unmount(vol)
        shutil.rmtree(self.work, ignore_errors=True)
        return out

    def close(self):
        self.c.close()
        shutil.rmtree(self.work, ignore_errors=True)
