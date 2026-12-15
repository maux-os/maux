#!/usr/bin/env python3
r"""check_awk.py -- `make check-awk`: maux's awk against Kernighan's awk 20200816 (docs/AWK-NOTES.md
sec 14, docs/AWK-BUILD.md).

THE ORACLE IS THE HOST'S /usr/bin/awk (the macOS one-true-awk, version 20200816).  Every case in
awk_cases.py is run through it and through maux's awk on the emulator, with the same program
(a -f file), the same input and the same options, and stdout, the exit status and every file the
program writes are compared BYTE-EXACT after the one translation the platforms differ by: maux
text is high-bit ASCII with CR line ends, and the gate folds both sides to low ASCII with LF.
A refusal row (a construct this awk declines by design) must exit 2 on maux.

METHOD (check_posixsed's): each case is staged with a2til into a FRESH file set under /AWKN on a
copy of build/awk.po, the image is booted once per batch, and each case is typed at the shell
prompt as

    AWK [options] -f /mnt/MAUX/AWKN/<tag>P /mnt/MAUX/AWKN/<tag>I [operands] > <tag>O
    echo $? > <tag>X

    check_awk.py [NAME-or-GROUP ...]     run the named groups/cases (default: all)
"""
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import awk_cases  # noqa: E402
import awk_oracle  # noqa: E402
import check_vi as V  # noqa: E402
import scratchclean as SC  # noqa: E402
from mcp_drive import MCPClient, SUPERVISOR, ROMS_DIR  # noqa: E402

sys.path.insert(0, os.path.expanduser(os.environ.get('A2TIL', '~/src/a2til')))
import a2til  # noqa: E402
from a2til import convert, prodos  # noqa: E402
import vpath  # noqa: E402,F401  (docs/VROOT.md)

ROOT = os.path.dirname(HERE)
DISK = os.path.join(ROOT, 'build', 'awk.po')
SUBDIR = '/mnt/MAUX/AWKN'
HOST_AWK = os.environ.get('HOST_AWK', '/usr/bin/awk')
SCRATCH = awk_oracle.scratch_root('checkawk')   # keyed by checkout (awk_oracle.py)
BATCH = int(os.environ.get('AWK_BATCH', '10'))
MADE = []


def hi(text):
    """maux text (bit 7 set, $8D line ends), via a2til's converter: the same bytes the
    hand-rolled loop made for every program, input and file of all 703 cases (compared
    when this was ported), and no second copy of the convention for check-encoding to count."""
    return convert.text_from_host(text.encode('latin-1'), high_bit=True)


def lo(text):
    """foreign text: low ASCII, LF."""
    return text.encode('latin-1')


def fold(raw):
    """Either side's bytes -> low ASCII with LF."""
    out = bytes(b & 0x7F for b in raw)
    return out.replace(b'\r\n', b'\n').replace(b'\r', b'\n')


def path_map(tag, case):
    m = {'W': '%s/%sW' % (SUBDIR, tag)}
    for t in case['files']:
        m[t] = '%s/%s%s' % (SUBDIR, tag, t)
    return m


def render(text, m):
    for k, v in m.items():
        text = text.replace('@%s@' % k, v)
    return text


# ---------------------------------------------------------------------------- host oracle
def host_once(case):
    d = tempfile.mkdtemp(dir=SCRATCH)
    try:
        m = {'W': 'w.out'}
        for t, txt in case['files'].items():
            m[t] = t.lower() + '.txt'
            with open(os.path.join(d, m[t]), 'wb') as f:
                f.write(lo(txt))
        with open(os.path.join(d, 'prog.awk'), 'wb') as f:
            f.write(lo(render(case['prog'], m)))
        with open(os.path.join(d, 'main.txt'), 'wb') as f:
            f.write(lo(case['inp']))
        cmd = [HOST_AWK] + case['args'] + ['-f', 'prog.awk']
        if not case['noinput']:
            cmd.append('main.txt')
        cmd += [render(a, m) for a in case['argv']]
        r = subprocess.run(cmd, cwd=d, capture_output=True, timeout=30, stdin=subprocess.DEVNULL)
        files = {}
        for t in case['results']:
            p = os.path.join(d, m[t])
            files[t] = fold(open(p, 'rb').read()) if os.path.exists(p) else None
        return {'stdout': fold(r.stdout), 'rc': r.returncode, 'files': files}
    finally:
        shutil.rmtree(d, ignore_errors=True)


RECORDED = None     # {key: packed result} when the live oracle is not Kernighan's awk


def setup_oracle():
    """None when an oracle is in place, else why not.  The live host awk if it is Kernighan's
    20200816 (the Mac); otherwise the recorded bytes of that awk (awk_oracle.py), which is how the
    box, with only mawk, runs these gates; otherwise a rig problem."""
    global RECORDED
    prob = awk_oracle.oracle_problem(HOST_AWK)
    if prob is None:
        return None
    try:
        entries = awk_oracle.load_cache()
    except (ValueError, OSError) as e:
        return '%s; and the recorded oracle is unusable: %s' % (prob, e)
    if entries is None:
        return ('%s; and there is no recorded oracle (scripts/awk_oracle_cache.json) -- record one on '
                'the Mac: python3 scripts/awk_oracle_record.py' % prob)
    RECORDED = entries
    print('[check-awk] oracle: the live %s is not Kernighan\'s awk; using the %d results recorded from it '
          'on the Mac (scripts/awk_oracle_cache.json)' % (HOST_AWK, len(entries)), flush=True)
    return None


def oracle(case):
    if case.get('hand') is not None:
        return {'stdout': case['hand'].encode('latin-1'), 'rc': 0, 'files': {}}
    if RECORDED is not None:
        return awk_oracle.recorded(RECORDED, case)
    a = host_once(case)
    b = host_once(case)
    if a != b:
        raise RuntimeError('oracle UNSTABLE across two runs')
    return a


# ---------------------------------------------------------------------------- maux side
def stage_batch(img, batch, tags):
    prodos.mount(img)
    try:
        for case in batch:
            if case.get('ovlhack'):
                # a case alone in its batch: /USR/LIB/AWKP with a doctored length word (bytes 4-5),
                # zero-padded so a loader that trusted it would read that many bytes
                path = '/mnt/MAUX/USR/LIB/AWKP'
                ovl = bytearray(bytes(prodos.read(path)))
                n = case['ovlhack']
                ovl[4] = n & 255
                ovl[5] = n >> 8
                ovl += bytes(max(0, 6 + n - len(ovl)))
                prodos.write(path, bytes(ovl), file_type=0x06, aux_type=0, overwrite=True)
        for tag, case in zip(tags, batch):
            m = path_map(tag, case)
            enc = lo if case['foreign'] else hi
            prodos.write('%s/%sP' % (SUBDIR, tag), hi(render(case['prog'], m)),
                         file_type=0x04, aux_type=0, overwrite=True)
            prodos.write('%s/%sI' % (SUBDIR, tag), enc(case['inp']) if case['inp'] else b'',
                         file_type=0x04, aux_type=0, overwrite=True)
            for t, txt in case['files'].items():
                prodos.write(m[t], enc(txt), file_type=0x04, aux_type=0, overwrite=True)
    finally:
        try:
            prodos.unmount('MAUX')
        except Exception:
            pass


def quote(w):
    return "'" + w + "'"


def command_line(tag, case):
    m = path_map(tag, case)
    words = ['AWK'] + [quote(a) for a in case['args']]
    # typed from inside the directory (boot() cds there): the console line has a length limit
    words += ['-f', '%sP' % tag]
    if not case['noinput']:
        words.append('%sI' % tag)
    words += [quote(render(a, m).replace(SUBDIR + '/', '')) for a in case['argv']]
    # stdin is the null device, as the oracle's is: a program that reads standard input sees end of file
    words += ['<', '/dev/null', '>', '%sO' % tag, '2>', '%sE' % tag]
    return ' '.join(words)


def boot(client, img):
    r = client.call_tool('reset', {'backend': 'fast', 'aux': 'ramworks'})
    if not r.get('ok'):
        raise RuntimeError('reset failed: %s' % r)
    r = client.call_tool('mount_disk', {'path': img, 'unit': 1})
    if r.get('ok') is False:
        raise RuntimeError('mount_disk failed: %s' % r)
    V.settle(client, V._at_prompt, 'shell prompt after boot', max_steps=3000)
    V.t(client, 'cd %s\r' % SUBDIR)
    V.settle(client, V._at_prompt, 'cd to the case directory', max_steps=400)


def run_case(client, tag, case):
    V.t(client, command_line(tag, case) + '\r')
    V.settle(client, V._at_prompt, '%s finished' % tag, max_steps=4000)
    V.t(client, 'echo $? > %sX\r' % tag)
    V.settle(client, V._at_prompt, '%s status captured' % tag, max_steps=400)


def recover(client):
    V.t(client, '\x03')
    V.settle(client, V._at_prompt, 'recovered to prompt', max_steps=400)


def process_batch(env, batch, idx):
    tags = ['K%03d' % (idx * 100 + i) for i in range(len(batch))]
    img = os.path.join(SCRATCH, 'grp_%d.po' % idx)
    shutil.copy(DISK, img)
    MADE.append(img)
    stage_batch(img, batch, tags)
    client = MCPClient([SUPERVISOR], env, read_timeout=300, strict=True)
    harness_err = {}
    try:
        boot(client, img)
        pid0 = client.call_tool('instance_status', {}).get('pid')
        for tag, case in zip(tags, batch):
            try:
                run_case(client, tag, case)
                # a verdict only from the worker that booted the image: a replaced worker is cold and diskless
                now = client.call_tool('instance_status', {}).get('pid')
                if now != pid0:
                    raise RuntimeError('the emulator worker changed (pid %s -> %s)' % (pid0, now))
            except Exception as e:  # noqa: BLE001
                harness_err[tag] = '%s: %s' % (type(e).__name__, str(e)[:300])
                try:
                    recover(client)
                except Exception:
                    break
    finally:
        try:
            client.call_tool('eject_disk', {'unit': 1})
        except Exception:
            pass
        client.close()
    vol = None
    vol_err = None
    try:
        vol = a2til.open_image(img)
    except Exception as e:  # noqa: BLE001
        vol_err = '%s: %s' % (type(e).__name__, e)
    results = []
    for tag, case in zip(tags, batch):
        if tag in harness_err:
            results.append((case, None, harness_err[tag]))
            continue
        if vol is None:
            results.append((case, None, 'a2til open_image failed: %s' % vol_err))
            continue
        try:
            got = {}
            raw_out = bytes(vol.read_file('%s/%sO' % (SUBDIR, tag)))
            got['stdout'] = fold(raw_out)
            # fold() reads both text forms alike, so it cannot see a block that left awk
            # UNCONVERTED (every full 256-byte output buffer did, until 2026-12-15). awk.1
            # says bit 7 is set on output and a line ends in CR: count the bytes that are not.
            got['lowbytes'] = sum(1 for b in raw_out if b < 0x80 or b == 0x8A)
            st = fold(bytes(vol.read_file('%s/%sX' % (SUBDIR, tag)))).strip()
            got['rc'] = int(st) if st.isdigit() else None
            try:
                got['stderr'] = fold(bytes(vol.read_file('%s/%sE' % (SUBDIR, tag)))).decode('latin-1')
            except Exception:
                got['stderr'] = ''
            got['files'] = {}
            m = path_map(tag, case)
            for t in case['results']:
                try:
                    got['files'][t] = fold(bytes(vol.read_file(m[t])))
                except Exception:
                    got['files'][t] = None
            results.append((case, got, None))
        except Exception as e:  # noqa: BLE001
            results.append((case, None, 'a2til read-back failed: %s: %s' % (type(e).__name__, e)))
    return results


def compare(case, exp, got):
    diffs = []
    if case.get('either') is not None:
        # equal to the oracle, or refused by name with status 2 -- anything else (a trap, garbage) is red
        if got['stdout'] == exp['stdout'] and got['rc'] == exp['rc']:
            return diffs
        if got['rc'] == 2 and case['either'] in got.get('stderr', ''):
            return diffs
        return ['neither the oracle result nor a refusal naming %r: rc=%r stdout=%r stderr=%r'
                % (case['either'], got['rc'], got['stdout'][:80], got.get('stderr', '')[:120])]
    if case['refuse']:
        if case.get('hand') is not None and got['stdout'] != case['hand'].encode('latin-1'):
            diffs.append('a refused print must leave stdout %r, got %r' % (case['hand'], got['stdout'][:80]))
        if got['rc'] != 2:
            diffs.append('exit expected=2 (refusal) got=%r' % got['rc'])
        if case.get('msg') and case['msg'] not in got.get('stderr', ''):
            diffs.append('stderr should name %r, got %r' % (case['msg'], got.get('stderr', '')[:200]))
        return diffs
    if got['stdout'] != exp['stdout']:
        diffs.append('stdout expected=%r got=%r' % (exp['stdout'][:300], got['stdout'][:300]))
    if got.get('lowbytes') and not case.get('rawout'):
        diffs.append('stdout is not maux text: %d byte(s) without bit 7 or an LF line end '
                     '(an output buffer left awk unconverted)' % got['lowbytes'])
    if got['rc'] != exp['rc']:
        diffs.append('exit expected=%r got=%r' % (exp['rc'], got['rc']))
    for t in case['results']:
        if got['files'].get(t) != exp['files'].get(t):
            diffs.append('file %s expected=%r got=%r' % (t, exp['files'].get(t), got['files'].get(t)))
    return diffs


#: the heap left once numinit() has handed the glue blob back: the arena a program starts with.  It may
#: grow; it may not shrink.  History: 12,299 B on the reviewed build (4c44b865), 12,301 B after round 2,
#: 12,894 B once plasm-fix's rt (no static symbol table, zero-filled restore) is under it; 12,834 B after
#: the openx helper (floor 12,800).  The floor was 12,656 B, the MEASURED figure of the reviewed build
#: with no room: the Fowler fixes (a nullable group under `+` rewritten as X X*, the refusals of a counted
#: repeat of a nullable group and of a `^` after other text in an alternative) live in awk8, which is
#: RESIDENT, and cost 178 B.  12,621 B since the merge review's Medium (2026-11-08): rapply's nullable test reads
#: a missing body and a trailing $ or ^ too, and a floor of 01 is 1 (35 B; (){2}, (){2}x and (a*){01} were
#: silent wrong answers).  Architect ruling: any further loss is a stop-and-ask.
#: The `ratchet` rows are the same bound seen from inside (array and variable capacity, at the reviewed
#: build's figures, which the arena now clears by about 17 elements); an `either='out of memory'` row relies on both.
HEAP_FLOOR = 12621


def heap_after_numinit():
    """Re-cook the AWK image (the Makefile's recipe, output to a scratch file) and read plascut's figure."""
    cmd = [sys.executable, 'scripts/plascut.py', '--seed', 'build/awkseed/build/plasma.bin', '--rt',
           'build/rt-awkx.mod', '--rt-addr', '0x1800', '--immutable-native', 'AWKNUM', '--immutable-native', 'AWK',
           '--tail-blob', 'AWKNUM:LCBLOB=build/awknumlc.bin', '--overlay',
           'AWKP:0xA580:PROGRAM:' + os.path.join(SCRATCH, 'heapcheck.ovl'),     # plascut writes the overlay it relocates
           '-o', os.path.join(SCRATCH, 'heapcheck.cut'), 'AWK']
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
    import re
    m = re.search(r'\((\d+) once numinit releases the blob\)', r.stdout + r.stderr)
    return int(m.group(1)) if m else None


def main():
    sel = set(sys.argv[1:])
    bad = setup_oracle()
    if bad:
        print('[check-awk] ERROR: %s' % bad, file=sys.stderr)
        return 2
    cases = [c for c in awk_cases.CASES if not sel or c['group'] in sel or c['name'] in sel]
    if not os.path.exists(DISK):
        print('error: %s not found -- run make awk-image first' % DISK, file=sys.stderr)
        return 2
    os.makedirs(SCRATCH, exist_ok=True)
    env = dict(os.environ)
    env['VERILOGAPPLE_ROMS'] = ROMS_DIR
    batches = []
    cur = []
    for c in cases:
        if c.get('ovlhack'):
            if cur:
                batches.append(cur)
                cur = []
            batches.append([c])
            continue
        cur.append(c)
        if len(cur) == BATCH:
            batches.append(cur)
            cur = []
    if cur:
        batches.append(cur)
    print('[check-awk] %d cases vs %s, %d boot groups' % (len(cases), HOST_AWK, len(batches)))
    fails = []
    errors = []
    passed = 0
    if not sel or 'ratchet' in sel:
        os.makedirs(SCRATCH, exist_ok=True)
        heap = heap_after_numinit()
        if heap is None:
            errors.append(('ratchet/heap after numinit', 'plascut printed no figure'))
        elif heap < HEAP_FLOOR:
            fails.append(('ratchet/heap after numinit', 'heap after numinit %d B < the reviewed build\'s %d B' % (heap, HEAP_FLOOR)))
            print('[check-awk] FAIL ratchet/heap after numinit: %d B < %d B' % (heap, HEAP_FLOOR), file=sys.stderr)
        else:
            print('[check-awk] ok   ratchet/heap after numinit: %d B (floor %d)' % (heap, HEAP_FLOOR))
            passed += 1
    for idx, batch in enumerate(batches):
        print('[check-awk] group %d/%d' % (idx + 1, len(batches)))
        res = process_batch(env, batch, idx)
        if any(h for _, _, h in res):
            print('[check-awk] harness trouble in group %d; retrying the group once' % (idx + 1), file=sys.stderr)
            res = process_batch(env, batch, idx)
        for case, got, herr in res:
            label = '%s/%s' % (case['group'], case['name'])
            if herr:
                errors.append((label, herr))
                print('[check-awk] ERROR %s: %s' % (label, herr), file=sys.stderr)
                continue
            try:
                exp = {} if case['refuse'] else oracle(case)
            except Exception as e:  # noqa: BLE001
                fails.append((label, 'ORACLE: %s' % e))
                print('[check-awk] FAIL %s: oracle: %s' % (label, e), file=sys.stderr)
                continue
            diffs = compare(case, exp, got)
            if diffs:
                fails.append((label, '; '.join(diffs)))
                print('[check-awk] FAIL %s: %s' % (label, '; '.join(diffs)), file=sys.stderr)
            else:
                passed += 1
                print('[check-awk] ok   %s' % label)
    print()
    if errors:
        print('[check-awk] ERROR: %d row(s) could not be judged (rig failure, not a verdict):' % len(errors),
              file=sys.stderr)
        for label, why in errors:
            print('  %s: %s' % (label, why[:300]), file=sys.stderr)
        return 2
    ok = not fails
    SC.settle('check-awk', SCRATCH, MADE, ok)
    if fails:
        print('[check-awk] FAIL: %d of %d cases differ from %s:' % (len(fails), len(cases), HOST_AWK),
              file=sys.stderr)
        for label, why in fails:
            print('  %s: %s' % (label, why[:600]), file=sys.stderr)
        return 1
    print('[check-awk] PASS: %d/%d checks (cases byte-exact against %s, and the heap floor)'
          % (passed, len(cases) + (1 if not sel or 'ratchet' in sel else 0), HOST_AWK))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
