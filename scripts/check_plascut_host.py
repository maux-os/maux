#!/usr/bin/env python3
"""Host checks for verified, opt-in native restore boundaries.

Uses the actual compiler-produced fixtures. The emulator gate separately
executes mutable globals/native code over warm launches and compares NAS
outputs with merlin32. Run after make build/nas.cut build/cookt.cut.
"""
import contextlib
import io
from pathlib import Path
import struct
import tempfile
import unittest

import plascut
from plascut import Cooker, CookError, Image, LOAD_BASE, ROOT, cook, dci, r16, tail_sum

BUILD = Path(ROOT) / 'build'


def load(name, immutable=(), search=None, const=()):
    img = Image((BUILD / 'plasma.bin').read_bytes(),
                (BUILD / 'rt.mod').read_bytes())
    ck = Cooker(img, search or [str(BUILD)], const, immutable)
    ck.loadmod(name)
    return ck


def esd_entries(b):
    p = 2 + r16(b, 0)
    while b[p]:
        p += 4
    p += 1
    entries = []
    while b[p]:
        start = p
        name, p = dci(b, p)
        entries.append((name, start, p, p + 3))
        p += 3
    return entries


class RestoreBoundaryTests(unittest.TestCase):
    def test_nas_recovery_and_identical_loaded_program(self):
        old = load('NAS', const=('NAS',))
        new = load('NAS', immutable=('nas',), const=('nas',))
        # All relocated executable/data bytes are unchanged before finish
        # patches the heap/restore-table pointers in the runtime header.
        self.assertEqual(old.img.heap, new.img.heap)
        self.assertEqual(old.img.buf, new.img.buf)
        native = new.loaded[-1][4] - new.symtab['CKDATAEND']
        self.assertGreater(native, 0)
        old_end, _, _, old_copies = old.finish('NAS')
        new_end, _, _, new_copies = new.finish('NAS')
        self.assertEqual(old_end - new_end, native)
        self.assertEqual(old_copies[-1][2] - new_copies[-1][2], native)
        self.assertEqual(old_copies[:-1], new_copies[:-1])
        self.assertEqual(new_copies[-1][0] + new_copies[-1][2],
                         new.symtab['CKDATAEND'])
        print(f'[check-plascut-host] NAS saves {native} B; cooked '
              f'{old_end - LOAD_BASE} -> {new_end - LOAD_BASE} B; '
              f'NAS restore {old_copies[-1][2]} -> {new_copies[-1][2]} B')

    def test_mutable_native_and_default_restore(self):
        old = load('COOKT')
        new = load('COOKT', ('COOKT',))
        start = new.loaded[-1][3]
        mark = new.symtab['CKDATAEND']
        bytecode = new.loaded[-1][4]
        # Independent native oracle: DEX / LDA #42 / STA $C0,X /
        # LDA #0 / STA $A0,X / RTS. Only this helper can be excluded.
        native = bytes.fromhex('ca a9 2a 95 c0 a9 00 95 a0 60')
        # xplasm emits a zero PAD BYTE before _SUBSEG in this fixture.
        actual = bytes(new.img.buf[new.img.off(mark):new.img.off(bytecode)])
        self.assertEqual(actual, native + b'\x00')
        self.assertEqual(new.datasegs[-1][:2], (start, 2 + len(native)))
        self.assertEqual(old.datasegs[-1][:2], (start, bytecode - start))
        _, _, _, copies = new.finish('COOKT')
        dst, src, n, _ = copies[-1]
        self.assertEqual(new.img.r16(src), 0)  # runs
        self.assertEqual(new.img.r8(src + 4), 0)  # mutable LDA operand
        self.assertEqual(dst + n, mark)

    def rejected(self, b, name='COOKT', const=()):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / (name.lower() + '.mod')).write_bytes(b)
            with self.assertRaises(CookError):
                ck = load(name, (name,), [tmp, str(BUILD)], const)
                ck.finish(name)

    def test_missing_or_duplicate_local_export(self):
        b = bytearray((BUILD / 'cookt.mod').read_bytes())
        _, start, flag, end = next(e for e in esd_entries(b)
                                   if e[0] == 'CKDATAEND')
        missing = bytearray(b)
        missing[start] ^= 1
        self.rejected(missing)
        self.rejected(b[:end] + b[start:end] + b[end:])
        # A same-named export from the runtime/dependency cannot stand in
        # for a local marker (global lookup was a tempting unsafe shortcut).
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'cookt.mod').write_bytes(missing)
            # No opt-in: a module with mutable native code and no marker
            # remains supported and receives the complete restore copy.
            plain = load('COOKT', search=[tmp])
            self.assertEqual(plain.datasegs[-1][1],
                             plain.loaded[-1][4] - plain.loaded[-1][3])
            img = Image((BUILD / 'plasma.bin').read_bytes(),
                        (BUILD / 'rt.mod').read_bytes())
            ck = Cooker(img, [tmp], immutable_native=('COOKT',))
            ck.symtab['CKDATAEND'] = 0x405D
            with self.assertRaises(CookError):
                ck.loadmod('COOKT')

    def test_invalid_boundaries(self):
        b = bytearray((BUILD / 'cookt.mod').read_bytes())
        flag = next(e[2] for e in esd_entries(b) if e[0] == 'CKDATAEND')
        for val in (0, 0xFFFF, r16(b, 6), r16(b, 6) + 1):
            with self.subTest(boundary=val):
                bad = bytearray(b)
                struct.pack_into('<H', bad, flag + 1, val)
                self.rejected(bad)
        # A native boundary inside/before the const-prefix mutable marker
        # would omit globals even though it is inside the module's image.
        nas = bytearray((BUILD / 'nas.mod').read_bytes())
        flag = next(e[2] for e in esd_entries(nas) if e[0] == 'CKDATAEND')
        ck = load('NAS', const=('NAS',))
        module_addr = ck.loaded[-1][3]
        modofst = ck.loaded[-1][4] - r16(nas, 6)
        for addr in (module_addr, ck.datasegs[-1][0] + 3):
            bad = bytearray(nas)
            struct.pack_into('<H', bad, flag + 1, addr - modofst)
            self.rejected(bad, 'NAS', ('NAS',))

    def test_unloaded_opt_in_refused(self):
        ck = load('COOKT', ('TYPO',))
        with self.assertRaisesRegex(CookError, 'not loaded: TYPO'):
            ck.finish('COOKT')

    def test_refusal_does_not_overwrite_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'prior.cut'
            out.write_bytes(b'previous valid image')
            with self.assertRaises(CookError):
                cook('COOKT', [str(BUILD)], BUILD / 'plasma.bin',
                     BUILD / 'rt.mod', out, verbose=False,
                     immutable_native=('TYPO',))
            self.assertEqual(out.read_bytes(), b'previous valid image')


class TailBlobTests(unittest.TestCase):
    """--tail-blob (docs/PLASCUT.md 5.1): the good path, and every refusal.
    Uses the real AWKNUMT driver and glue (make builds them first)."""

    BLOB = BUILD / 'awknumlc.bin'

    def run_cut(self, tail_blobs, immutable=True, blob_bytes=None, module='AWKNUMT'):
        """plascut.main on AWKNUMT; (rc, stderr, output bytes or None)."""
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'out.cut'
            args = [module, '-q', '-o', str(out), '--seed', str(BUILD / 'awkseed' / 'build' / 'plasma.bin'), '--rt-addr', '0x1800', '--rt', str(BUILD / 'rt-awk.mod')]
            if immutable:
                args += ['--immutable-native', 'AWKNUM']
            for k, spec in enumerate(tail_blobs):
                if blob_bytes is not None:
                    f = Path(tmp) / f'blob{k}.bin'
                    f.write_bytes(blob_bytes)
                    spec = spec.replace('@FILE', str(f))
                else:
                    spec = spec.replace('@FILE', str(self.BLOB))
                args += ['--tail-blob', spec]
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                rc = plascut.main(args)
            return rc, err.getvalue(), (out.read_bytes() if out.exists() else None)

    def refused(self, why, *a, **k):
        rc, err, out = self.run_cut(*a, **k)
        self.assertEqual(rc, 1, f'{why}: exit {rc}, stderr {err!r}')
        self.assertIsNone(out, f'{why}: an output file was written')
        self.assertIn('plascut:', err)
        return err

    def test_good_blob_patches_address_length_checksum(self):
        blob = self.BLOB.read_bytes()
        rc, err, cut = self.run_cut(['AWKNUM:LCBLOB=@FILE'])
        self.assertEqual((rc, err), (0, ''))
        self.assertEqual(cut[-len(blob):], blob)
        ckend = cut[12] | (cut[13] << 8)
        # the heap starts PAST the blob; the init releases it down to the blob
        self.assertEqual(ckend, 0x0800 + len(cut))
        self.assertEqual(cut.count(struct.pack('<HHH', ckend - len(blob), len(blob), tail_sum(blob))), 1)

    def test_checksum_sees_what_mod_256_could_not(self):
        # Fletcher mod 256 weights every byte periodically in 256: a +d/-d pair 256 bytes apart,
        # a page swap, a zero-fill of the right length cancelled.  Mod 255 does not.
        blob = bytearray(self.BLOB.read_bytes())
        base = tail_sum(bytes(blob))
        a = bytearray(blob)
        a[300] = (a[300] + 1) & 255
        a[556] = (a[556] - 1) & 255
        self.assertNotEqual(tail_sum(bytes(a)), base)
        b = bytearray(blob)
        b[256:512], b[512:768] = blob[512:768], blob[256:512]
        if bytes(b) != bytes(blob):
            self.assertNotEqual(tail_sum(bytes(b)), base)
        c = bytearray(blob)
        for k in range(3059, 3066):
            c[k] = 0
        self.assertNotEqual(tail_sum(bytes(c)), base)

    def test_not_whole_pages_refused(self):
        blob = self.BLOB.read_bytes()
        err = self.refused('one byte short', ['AWKNUM:LCBLOB=@FILE'], blob_bytes=blob[:-1])
        self.assertIn('whole number of 256-byte pages', err)
        err = self.refused('empty', ['AWKNUM:LCBLOB=@FILE'], blob_bytes=b'')
        self.assertIn('whole number of 256-byte pages', err)

    def test_over_long_refused(self):
        err = self.refused('256 pages', ['AWKNUM:LCBLOB=@FILE'], blob_bytes=bytes(256 * 256))
        self.assertIn('limit is 255 pages', err)

    def test_option_twice_refused(self):
        err = self.refused('given twice', ['AWKNUM:LCBLOB=@FILE', 'AWKNUM:LCBLOB=@FILE'])
        self.assertIn('given 2 times', err)

    def test_missing_symbol_refused(self):
        err = self.refused('no such symbol', ['AWKNUM:NOSUCH=@FILE'])
        self.assertIn('has no local export NOSUCH', err)

    def test_not_immutable_native_refused(self):
        err = self.refused('no --immutable-native', ['AWKNUM:LCBLOB=@FILE'], immutable=False)
        self.assertIn('--immutable-native', err)

    def test_symbol_outside_immutable_suffix_refused(self):
        # NUMWARM is an exported def: bytecode, past the immutable suffix
        err = self.refused('cell in bytecode', ['AWKNUM:NUMWARM=@FILE'])
        self.assertIn('outside the immutable native suffix', err)

    def test_module_not_linked_refused(self):
        err = self.refused('unlinked module', ['NOSUCH:LCBLOB=@FILE'])
        self.assertIn('not linked into this image', err)

    def test_blob_file_unreadable_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'o.cut'
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                rc = plascut.main(['AWKNUMT', '-q', '-o', str(out), '--seed', str(BUILD / 'awkseed' / 'build' / 'plasma.bin'), '--rt-addr', '0x1800', '--rt', str(BUILD / 'rt-awk.mod'),
                                   '--immutable-native', 'AWKNUM',
                                   '--tail-blob', 'AWKNUM:LCBLOB=' + str(Path(tmp) / 'nope')])
            self.assertEqual(rc, 1)
            self.assertFalse(out.exists())


if __name__ == '__main__':
    unittest.main()
