"""ffgolden.py -- the $FFxx page oracle (KSPACE3 step A, docs/KSPACE3.md
sec 4.2a).  GOLDEN_PAGE is TODAY's installed page: the 256 bytes of
build/ffpage_size.bin as built from src/kernel/ffpage.s at main
8310afdf, BEFORE the 190-byte slack was removed (sha256 below).  It
is kept as bytes here, not as a generated file, so the oracle cannot
move when the template does.

synthesize(template) is the host twin of ffstamp.s's FFP_FILL: zero
the page, the 60 stub bytes to +0, the 6 vector bytes to +250.
"""
import hashlib

STUBLEN = 60
VECLEN = 6
GOLDEN_SHA256 = "8a9a3d01675613fda714424b499da7c0927c7b7e117e57748d529048c400d277"
_HEX = (
    "0878d8488a4898488d02c08d04c04c0008000000488a4898"
    "488d02c08d04c04c00088d03c08d05c068a868aa68400000"
    "0000000080fe78a9008d73c0000000000000000000000000"
    "000000000000000000000000000000000000000000000000"
    "000000000000000000000000000000000000000000000000"
    "000000000000000000000000000000000000000000000000"
    "000000000000000000000000000000000000000000000000"
    "000000000000000000000000000000000000000000000000"
    "000000000000000000000000000000000000000000000000"
    "000000000000000000000000000000000000000000000000"
    "0000000000000000000034ff36ff14ff"
)
GOLDEN_PAGE = bytes.fromhex(_HEX)
assert hashlib.sha256(GOLDEN_PAGE).hexdigest() == GOLDEN_SHA256


def synthesize(template, zero=True, vec_at=250):
    """Build the installed 256-byte page from the 66-byte template.
    zero=False / vec_at!=250 are the teeth: wrong synthesizers."""
    assert len(template) == STUBLEN + VECLEN
    page = bytearray(256 if zero else b"\xa5" * 256)
    page[0:STUBLEN] = template[:STUBLEN]
    page[vec_at:vec_at + VECLEN] = template[STUBLEN:]
    return bytes(page)


def golden_template():
    """The 66-byte compact template the golden page implies."""
    return GOLDEN_PAGE[:STUBLEN] + GOLDEN_PAGE[250:]
