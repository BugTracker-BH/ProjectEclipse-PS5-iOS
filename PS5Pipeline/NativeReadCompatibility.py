"""
Bounded application-local I/O compatibility patch for the verified PS5 SDK 6.000 Unity 2022.3.5f1 release eboot.bin.

Replaces PlayGo/APR read calls with the engine's own built-in ordinary POSIX open/pread/seek fallback
(14 code bytes total + recomputed GNU Build-ID SHA-1) so loose folder / ShadowMountPlus / Kraken Mount
deployments on PS5 Firmware 13.60 read /app0/Media/* cleanly without hitting 0xA0020318.
"""
from __future__ import annotations

import hashlib
import struct

SOURCE_SHA256 = "8408b4cc8169d0fea332a9ea5db97c959ec7a61ec47d684d787f62e21a5a563e"
ORIGINAL_BUILD_ID = bytes.fromhex("7b6a81fa3420115c11b4a4a0d2c73c6400000000")
FSELF_MAGIC_1360 = struct.pack("<I", 0x1D3D154F)


def file_offset(data: bytes | bytearray, address: int) -> int:
    if data[:4] != b"\x7fELF":
        raise ValueError("Input eboot.bin is not a raw ELF64 image (unwrap FSELF first if already signed).")
    phoff = struct.unpack_from("<Q", data, 32)[0]
    phsize, phnum = struct.unpack_from("<HH", data, 54)
    for i in range(phnum):
        kind, _flags, offset, virtual, _physical, size, _memory, _align = struct.unpack_from(
            "<IIQQQQQQ", data, phoff + phsize * i
        )
        if kind == 1 and virtual <= address < virtual + size:
            return offset + address - virtual
    raise ValueError(f"Patch virtual address {hex(address)} is outside file-backed PT_LOAD segments.")


def is_already_patched(data: bytes, ordinary_files: bool = True) -> bool:
    if data[:4] != b"\x7fELF":
        return False
    try:
        checks = [
            (0x1418060, bytes.fromhex("31c0c3")),
            (0x14185E7, bytes.fromhex("e921000000")),
        ]
        if ordinary_files:
            checks.append((0x1417A18, bytes.fromhex("e9ff02000090")))
        for addr, expected in checks:
            off = file_offset(data, addr)
            if data[off : off + len(expected)] != expected:
                return False
        return True
    except ValueError:
        return False


def apply(original: bytes, ordinary_files: bool = True) -> tuple[bytes, dict]:
    if is_already_patched(original, ordinary_files=ordinary_files):
        return original, {
            "alreadyPatched": True,
            "outputSha256": hashlib.sha256(original).hexdigest(),
            "codeBytesCovered": 14 if ordinary_files else 8,
        }

    actual_sha = hashlib.sha256(original).hexdigest()
    if actual_sha != SOURCE_SHA256:
        raise ValueError(
            f"Unsupported eboot.bin SHA-256 ({actual_sha}); 14-byte APR->pread patch is locked to verified SDK 6.000 release engine ({SOURCE_SHA256})."
        )

    specs = [
        (
            0x1418060,
            "554889",
            "31c0c3",
            "ReadApr returns 0 (unavailable) so cache caller uses built-in pread fallback.",
        ),
        (
            0x14185E7,
            "e874faffff",
            "e921000000",
            "Second APR call jumps to existing ordinary-read path at 0x141860d.",
        ),
    ]
    if ordinary_files:
        specs.append(
            (
                0x1417A18,
                "0f85fe020000",
                "e9ff02000090",
                "Retain real opened FD through ordinary-file finalization (size, seek, and pread).",
            )
        )

    patched = bytearray(original)
    changes = []
    ranges = []
    for address, before_hex, after_hex, purpose in specs:
        before, after = bytes.fromhex(before_hex), bytes.fromhex(after_hex)
        offset = file_offset(original, address)
        if original[offset : offset + len(before)] != before or len(after) != len(before):
            raise ValueError(f"Unexpected instruction bytes at {hex(address)} (file offset {offset})")
        patched[offset : offset + len(before)] = after
        changes.append(
            {
                "virtualAddress": hex(address),
                "fileOffset": offset,
                "before": before_hex,
                "after": after_hex,
                "purpose": purpose,
            }
        )
        ranges.append((offset, offset + len(before)))

    if patched.count(ORIGINAL_BUILD_ID) != 1:
        raise ValueError("Expected exactly one GNU Build-ID note descriptor")
    position = patched.find(ORIGINAL_BUILD_ID)
    if patched[position - 16 : position - 12] != struct.pack("<I", 4) or patched[position - 4 : position] != b"GNU\0":
        raise ValueError("Unexpected GNU Build-ID note layout")

    identity = hashlib.sha1(patched).digest()
    patched[position : position + 20] = identity
    ranges.append((position, position + 20))

    # Strict byte-range proof: zero bytes outside declared patch & Build-ID ranges may differ
    cursor = 0
    for start, end in sorted(ranges):
        if start < cursor or original[cursor:start] != patched[cursor:start]:
            raise ValueError("Unexpected byte modification outside declared patch ranges")
        cursor = end
    if original[cursor:] != patched[cursor:] or len(original) != len(patched):
        raise ValueError("Unexpected eboot.bin size or trailing byte modification")

    out_bytes = bytes(patched)
    return out_bytes, {
        "alreadyPatched": False,
        "sourceSha256": SOURCE_SHA256,
        "outputSha256": hashlib.sha256(out_bytes).hexdigest(),
        "patches": changes,
        "gnuBuildId": {"fileOffset": position, "before": ORIGINAL_BUILD_ID.hex(), "after": identity.hex()},
        "codeBytesCovered": 14 if ordinary_files else 8,
        "onlyDeclaredBytesChanged": True,
    }
