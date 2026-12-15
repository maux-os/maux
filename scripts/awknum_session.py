"""awknum_session.py -- boot build/awknum.po in verilogapple, run the
AWKNUMT driver over case files, read the results back (shared by
check_awknum.py and the development runner).

A session copies the image, optionally edits it while mounted (`prep`),
writes each case file into /AWKN before boot (a2til), boots the fast
backend, types the commands, waits for the prompt after each, then
reads the result files with a2til after the emulator is closed (a2til
write-through: only the LAST file written in a session is reliably
readable, so a session produces ONE result file plus screen output; the
gate shapes its sessions around that).
"""
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.expanduser(os.environ.get('A2TIL', '~/src/a2til')))
from mcp_drive import MCPClient, ROMS_DIR, SUPERVISOR  # noqa: E402
from a2til import prodos  # noqa: E402
import vpath  # noqa: E402,F401

ROOT = os.path.dirname(HERE)
IMG = os.path.join(ROOT, 'build', 'awknum.po')
VOL = 'MAUX'
TRACE = bool(os.environ.get('AWKNUM_TRACE'))
# one supervisor answer may take at most this long (a 4 M-cycle step takes
# about a second); a silent emulator is then a red with a message, not a hang
READ_TIMEOUT = float(os.environ.get('AWKNUM_READ_TIMEOUT', '300'))


class SessionError(RuntimeError):
    """The harness failed around the build under test (boot, prompt, cd, mount,
    the worker replaced, a result file unreadable): never a verdict."""


class DriverHang(RuntimeError):
    """The emulator is alive and answering, but the driver gave no answer
    within the bound.  Distinct from an MCPError/MCPTimeout, which is the
    harness failing (check_awknum scores a hang as red, a harness error as
    an ERROR)."""


def screen_rows(c):
    return c.call_tool('screen_text', {}).get('main', [])


def at_prompt(rows):
    live = [r for r in rows if r.strip()]
    return bool(live) and live[-1].strip() == '$'


def step_until(c, pred, label, max_steps, chunk):
    total = 0
    rows = []
    for _ in range(max_steps):
        c.call_tool('step', {'cycles': chunk})
        total += chunk
        rows = screen_rows(c)
        if pred(rows):
            return rows, total
    raise DriverHang('timed out waiting for %s; screen:\n%s'
                     % (label, '\n'.join(rows)))


def run_cmd(c, cmd, label, max_steps=4000, chunk=500_000):
    """Type a command; return (rows, cycles) when the prompt is back.
    The screen must have CHANGED since before the typing, so a stale
    prompt from the previous command cannot end the wait early; cycles
    come from the emulator's own counter (chunk-granular at the end)."""
    before = screen_rows(c)
    c0 = c.call_tool('regs', {})['cycle']
    c.call_tool('type', {'text': cmd + '\r'})
    rows = before
    for n in range(max_steps):
        c.call_tool('step', {'cycles': chunk})
        rows = screen_rows(c)
        if TRACE and n % 20 == 0:
            print('[trace] %s step %d cycle %d' % (label[:30], n,
                  c.call_tool('regs', {})['cycle']), file=sys.stderr, flush=True)
        if rows != before and at_prompt(rows):
            return rows, c.call_tool('regs', {})['cycle'] - c0
    raise DriverHang('timed out waiting for %s; screen:\n%s' % (label, '\n'.join(rows)))


def live(rows):
    return [r.rstrip() for r in rows if r.strip()]


def session(commands, files=None, reads=(), img=IMG, keep=None,
            chunk=500_000, max_steps=4000, prep=None):
    """commands: shell lines run in /mnt/MAUX/AWKN after a cd.
    files: {name: bytes} written into /AWKN before boot. reads: names
    to read back afterwards. prep: callable(prodos) run while the image
    is mounted. Returns (screens, cycles, contents): screens is the list
    of live screen rows after each command, cycles the per-command
    cycle count (chunk-granular)."""
    work = tempfile.mkdtemp(prefix='awknum-')
    path = os.path.join(work, 'awknum.po')
    shutil.copyfile(img, path)
    prodos.mount(path)
    try:
        for name, data in (files or {}).items():
            prodos.write('/mnt/%s/AWKN/%s' % (VOL, name), data,
                         file_type=0x04, aux_type=0, overwrite=True)
        if prep:
            prep(prodos)
    finally:
        prodos.unmount(VOL)
    env = dict(os.environ)
    env['VERILOGAPPLE_ROMS'] = ROMS_DIR
    c = MCPClient([SUPERVISOR], env, read_timeout=READ_TIMEOUT, strict=True)
    screens, cycles = [], []
    try:
        c.initialize()
        c.call_tool('reset', {'backend': 'fast'})
        for addr, val in ((0x9FF0, 0xF4), (0x9FF1, 0x0A)):
            c.call_tool('poke', {'addr': addr, 'bytes': [val], 'bank': 'main'})
        c.call_tool('mount_disk', {'path': path})
        try:
            step_until(c, at_prompt, 'shell prompt', 1200, 200_000)
            run_cmd(c, 'cd /mnt/MAUX/AWKN', 'cd')
        except DriverHang as e:
            raise SessionError('boot/prompt/cd did not complete (the rig, not the driver): %s' % str(e)[:120])
        pid0 = c.call_tool('instance_status', {}).get('pid')
        for cmd in commands:
            try:
                rows, cyc = run_cmd(c, cmd, cmd, max_steps=max_steps, chunk=chunk)
            except DriverHang:
                # a hang is a verdict only if the SAME worker that booted the image
                # is still the one answering: the supervisor silently respawns a
                # cold, diskless worker after a kill, and that one never prints
                # the prompt either
                now = c.call_tool('instance_status', {}).get('pid')
                if now != pid0:
                    raise SessionError('the emulator worker changed (pid %s -> %s) mid-session' % (pid0, now))
                raise
            screens.append(live(rows))
            cycles.append(cyc)
        try:
            run_cmd(c, 'ls', 'ls (flush nudge)', max_steps=2000)
        except DriverHang:
            now = c.call_tool('instance_status', {}).get('pid')
            if now != pid0:
                raise SessionError('the emulator worker changed (pid %s -> %s) at the flush nudge' % (pid0, now))
            raise SessionError('the shell did not come back after the last command (the flush nudge)')
    finally:
        c.close()
    out = {}
    vol = prodos.mount(path, replace=True, readonly=True)
    try:
        for name in reads:
            try:
                out[name] = prodos.read('/mnt/%s/AWKN/%s' % (vol, name))
            except FileNotFoundError:
                out[name] = None      # the driver wrote nothing: the build's doing
            except Exception as e:  # noqa: BLE001 -- a2til failing is the rig's
                raise SessionError('cannot read %s back: %s' % (name, e))
    finally:
        prodos.unmount(vol)
    if keep:
        shutil.copyfile(path, keep)
    shutil.rmtree(work, ignore_errors=True)
    return screens, cycles, out
