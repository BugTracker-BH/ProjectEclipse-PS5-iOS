"""Inspect Mach-O or static ar containers for ARM64 slices without requiring Xcode on Windows."""
import struct

CPU_TYPE_ARM64 = 0x0100000C


def has_arm64(stream) -> bool:
    stream.seek(0)
    header = stream.read(8)
    if len(header) < 8:
        return False
    # 64-bit little-endian Mach-O
    if header[:4] == b"\xcf\xfa\xed\xfe":
        return struct.unpack("<I", header[4:])[0] == CPU_TYPE_ARM64
    # Universal / fat Mach-O (32-bit or 64-bit offsets)
    if header[:4] in (b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"):
        wide = header[:4] == b"\xca\xfe\xba\xbf"
        count = struct.unpack(">I", header[4:])[0]
        if not (0 < count <= 32):
            return False
        entry_size = 32 if wide else 20
        entries = [stream.read(entry_size) for _ in range(count)]
        return any(len(e) == entry_size and struct.unpack(">I", e[:4])[0] == CPU_TYPE_ARM64 for e in entries)
    # BSD / GNU static archive (.a)
    if header != b"!<arch>\n":
        return False
    while True:
        member = stream.read(60)
        if not member:
            return False
        if len(member) != 60 or member[-2:] != b"`\n":
            raise ValueError("Invalid static archive member")
        size = int(member[48:58])
        start = stream.tell()
        name = member[:16].decode("ascii").strip()
        if name.startswith("#1/"):
            stream.read(int(name[3:]))
        body = stream.read(8)
        if len(body) == 8 and body[:4] == b"\xcf\xfa\xed\xfe" and struct.unpack("<I", body[4:])[0] == CPU_TYPE_ARM64:
            return True
        stream.seek(start + size + (size % 2))
