"""What's mounted, from the kernel's own list."""
import posixpath
import re
from dataclasses import dataclass

# File systems that live on another computer, or are made by a program, and can hold videos all the same.
ELSEWHERE = re.compile(r"^(nfs4?|cifs|smb3|9p|virtiofs|zfs|fuse|fuse\..+)$")
# Made by programs for themselves.
NEVER = re.compile(r"^fuse\.(gvfsd-fuse|portal|snapfuse|lxcfs)$")
ON_DRIVES = {"ext2", "ext3", "ext4", "xfs", "btrfs", "exfat", "vfat", "ntfs3", "ntfs", "fuseblk", "hfsplus", "f2fs",
             "udf", "iso9660"}
# The system's own places. A desktop mounts drives in /run/media.
SYSTEMS = ("/boot", "/dev", "/etc", "/proc", "/root", "/run", "/sys", "/tmp", "/usr", "/var")


@dataclass(frozen=True)
class Mount:
    device: str     # major:minor
    root: str       # the folder of the file system that's mounted
    at: str
    options: frozenset
    kind: str
    source: str

    @property
    def read_only(self):
        return "ro" in self.options

    @property
    def elsewhere(self):
        return bool(ELSEWHERE.match(self.kind))


def plain(text):
    r"""Spaces and such are written as \040 there, and in /etc/fstab."""
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), text)


def read(path):
    """All mounts that can be seen: one that's mounted over another at the same place hides it."""
    found = {}
    with open(path, encoding="utf-8", errors="surrogateescape") as file:
        for line in file:
            first, _, last = line.rstrip("\n").partition(" - ")
            a, b = first.split(" "), last.split(" ")
            at = plain(a[4])
            found.pop(at, None)
            options = frozenset(a[5].split(",")) | (frozenset({"ro"}) & frozenset(b[2].split(",")))
            found[at] = Mount(a[2], plain(a[3]), at, options, b[0], plain(b[1]))
    return list(found.values())


def inside(path, folder):
    return folder == "/" or path == folder or path.startswith(folder + "/")


def of_the_system(at):
    return at == "/" or (any(inside(at, place) for place in SYSTEMS) and not inside(at, "/run/media"))


def for_videos(mounts, view):
    """Those that can be offered: never the whole card, the system's own, or the chosen folder a second time."""
    return [m for m in mounts if not of_the_system(m.at) and m.at != str(view)
            and (m.kind in ON_DRIVES or m.elsewhere) and not NEVER.match(m.kind)]


def join(root, folder):
    return posixpath.join(root, folder) if folder else root
