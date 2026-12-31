"""What state a drive is in, read from the drive itself before it's mounted.

Mounting is too late to find out: even an attempt can write to the drive. Nothing here writes."""
import struct
from dataclasses import dataclass


@dataclass(frozen=True)
class Health:
    damaged: bool = False
    # Its last changes are only in its journal. Read-only, they're skipped, so the newest files may be missing.
    unclean: bool = False
    # Linux would refuse to write to it.
    only_read: bool = False


def check(path, kind):
    look = {"ext2": ext, "ext3": ext, "ext4": ext, "btrfs": btrfs, "ntfs": ntfs, "hfsplus": hfsplus}.get(kind)
    if not look:
        return Health()
    try:
        with open(path, "rb", buffering=0) as drive:
            return look(lambda at, size: take(drive, at, size))
    except (OSError, struct.error, ValueError):
        return Health(damaged=True)


def take(drive, at, size):
    # Whole sectors, as some drives can be read only that way.
    start = at // 4096 * 4096
    drive.seek(start)
    data = b""
    want = -(-(at + size - start) // 4096) * 4096
    while len(data) < want:
        more = drive.read(want - len(data))
        if not more:
            break
        data += more
    data = data[at - start:at - start + size]
    if len(data) < size:
        raise ValueError("The drive ends too soon")
    return data


def ext(read):
    block = read(1024, 1024)
    if block[0x38:0x3A] != b"\x53\xef":
        return Health(damaged=True)
    state, = struct.unpack_from("<H", block, 0x3A)
    needs, = struct.unpack_from("<I", block, 0x60)
    return Health(damaged=bool(state & 2), unclean=bool(needs & 4))


def btrfs(read):
    block = read(0x10000, 4096)
    if block[0x40:0x48] != b"_BHRfS_M":
        return Health(damaged=True)
    journal, = struct.unpack_from("<Q", block, 0x60)
    return Health(unclean=journal != 0)


def ntfs(read):
    """Whether Windows left it "dirty", from the record that describes the volume (the fourth in the file table)."""
    boot = read(0, 512)
    if boot[3:7] != b"NTFS":
        return Health(damaged=True)
    sector, per_cluster = struct.unpack_from("<HB", boot, 0x0B)
    if per_cluster > 0x80:
        per_cluster = 1 << (256 - per_cluster)
    cluster = sector * per_cluster
    table, = struct.unpack_from("<Q", boot, 0x30)
    size, = struct.unpack_from("<b", boot, 0x40)
    size = size * cluster if size > 0 else 1 << -size
    if not 256 <= size <= 65536:
        return Health(damaged=True)
    record = bytearray(read(table * cluster + 3 * size, size))
    if record[:4] != b"FILE":
        return Health(damaged=True)
    # The last two bytes of each sector are kept elsewhere, to notice a record that was written halfway.
    where, count = struct.unpack_from("<HH", record, 4)
    for i in range(1, count):
        record[i * 512 - 2:i * 512] = record[where + 2 * i:where + 2 * i + 2]
    at, = struct.unpack_from("<H", record, 0x14)
    while at + 24 <= size:
        kind, length = struct.unpack_from("<II", record, at)
        if kind == 0xFFFFFFFF or not length:
            break
        if kind == 0x70:
            content, = struct.unpack_from("<H", record, at + 0x14)
            flags, = struct.unpack_from("<H", record, at + content + 10)
            return Health(only_read=bool(flags & 1))
        at += length
    return Health(damaged=True)


def hfsplus(read):
    block = read(1024, 512)
    if block[:2] not in (b"H+", b"HX"):
        # Inside an older kind of volume, where Linux finds it.
        return Health(only_read=True)
    flags, = struct.unpack_from(">I", block, 4)
    # Linux writes only to one without a journal that was unmounted cleanly.
    return Health(only_read=bool(flags & (1 << 13)) or not flags & (1 << 8))
