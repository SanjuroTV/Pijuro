"""The drives that are connected."""
import json
import re
from collections import Counter
from dataclasses import dataclass

from . import health
from .system import Problem

READABLE = {"ext2", "ext3", "ext4", "xfs", "btrfs", "exfat", "vfat", "ntfs", "hfsplus"}
# Parts of a drive that computers keep for themselves: what it starts from, and Windows's own two.
KEPT = {"c12a7328-f81f-11d2-ba4b-00a0c93ec93b", "e3c9e316-0b5c-4db8-817d-f92df00215ae",
        "de94bba4-06d1-4d40-a16a-bfd50179d6ac", "0xef"}
# Without NAME, lsblk lists parts beside their drive and not inside it.
COLUMNS = "NAME,PATH,TYPE,SIZE,FSTYPE,LABEL,UUID,PARTLABEL,PARTUUID,PARTTYPE,TRAN,MAJ:MIN"

IDS = (("UUID", "uuid"), ("PARTUUID", "partuuid"))
LABELS = (("LABEL", "label"), ("PARTLABEL", "partlabel"))


@dataclass(frozen=True)
class Drive:
    path: str
    device: str
    size: int
    kind: str
    label: str
    uuid: str
    names: frozenset    # what a line in /etc/fstab may call it
    usb: bool
    twin: bool = False

    @property
    def readable(self):
        return self.kind in READABLE and bool(re.fullmatch(r"[0-9A-Za-z-]{4,64}", self.uuid))


def read(system, mounts):
    """All drives but the one the system is on."""
    done, out, errors = system.run("lsblk", "--json", "--bytes", "--output", COLUMNS, timeout=20)
    if not done:
        raise Problem("failed", errors)
    at_home = {m.device for m in mounts if m.at == "/" or m.at.startswith("/boot")}
    paths_at_home = {m.source for m in mounts if m.at == "/" or m.at.startswith("/boot")}
    disks, found, labels = json.loads(out)["blockdevices"], {}, Counter()

    def count_labels(node):
        labels.update({f"{key}={node[column]}" for key, column in LABELS if node[column]})
        for child in node.get("children", ()):
            count_labels(child)

    def mine(node):
        return node["maj:min"] in at_home or node["path"] in paths_at_home or any(map(mine, node.get("children", ())))

    def walk(node, usb):
        usb = usb or node["tran"] == "usb"
        children = node.get("children", ())
        for child in children:
            walk(child, usb)
        if children or node["type"] not in system.kinds or not int(node["size"] or 0):
            return
        if (node["parttype"] or "").lower() in KEPT or node["fstype"] == "swap" or node["path"].startswith("/dev/zram"):
            return
        label, uuid = node["label"] or "", node["uuid"] or ""
        names = {node["path"]} | {f"{key}={node[column]}" for key, column in IDS + LABELS if node[column]}
        # A label that another drive has too doesn't say which of them is meant.
        names = {name for name in names if labels[name] < 2}
        found[node["path"]] = Drive(node["path"], node["maj:min"], int(node["size"]), node["fstype"] or "", label, uuid,
                                    frozenset(names), usb)

    for disk in disks:
        count_labels(disk)
    for disk in disks:
        if not mine(disk):
            walk(disk, False)
    count = Counter(d.uuid for d in found.values() if d.uuid)
    return [Drive(**{**vars(d), "twin": count[d.uuid] > 1}) for d in found.values()]


def state(drive):
    return health.check(drive.path, drive.kind)


def options(kind, read_only, owner):
    """How a drive is mounted. Nothing on it is ever run, and read-only leaves even its journal alone."""
    all_ = ["ro" if read_only else "rw", "nosuid", "nodev", "noexec"]
    if read_only:
        skip = {"ext3": "noload", "ext4": "noload", "xfs": "norecovery", "btrfs": "rescue=nologreplay"}.get(kind)
        all_ += [skip] if skip else []
    # These don't remember whose a file is: everyone may read, and the Pi's own user may write.
    own = [f"uid={owner[0]}", f"gid={owner[1]}", "umask=022"]
    all_ += {"vfat": [*own, "utf8"], "exfat": [*own, "iocharset=utf8"], "ntfs": [*own, "iocharset=utf8"],
             "hfsplus": [*own, "nls=utf8"]}.get(kind, [])
    return all_


def driver(kind):
    return {"ntfs": "ntfs3"}.get(kind, kind)


def folder_name(label):
    """A name for the drive's folder in /media, with only letters, digits and -_. in it."""
    name = "".join(c if c.isalnum() or c in "-_." else "-" for c in label)
    return re.sub(r"-{2,}", "-", name).strip("-.")[:40].rstrip("-.") or "drive"
