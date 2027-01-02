"""What needs no drives. What's mounted, and what lsblk and the other programs say, is made up."""
import contextlib
import json
import os
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import pytest

from pijuro_helper import drives, fstab, health, look, mounts
from pijuro_helper.keeper import Keeper
from pijuro_helper.server import Server, answer, understand
from pijuro_helper.system import Problem, System

UUID = "0f0e0d0c-1111-2222-3333-444455556666"
MOUNTS = r"""25 1 179:2 / / rw,noatime shared:1 - ext4 /dev/mmcblk0p2 rw
26 25 0:5 / /dev rw - devtmpfs devtmpfs rw
41 25 179:1 / /boot/firmware rw - vfat /dev/mmcblk0p1 rw
50 25 0:40 / /run/user/1000 rw - tmpfs tmpfs rw
55 25 8:1 / /media/My\040Drive rw,nosuid shared:124 - ext4 /dev/sda1 ro,norecovery
60 25 0:51 / /mnt/shared rw - cifs //192.0.2.10/videos rw
61 25 0:52 / /run/user/1000/gvfs rw - fuse.gvfsd-fuse gvfsd-fuse rw
70 25 8:1 /Films /var/lib/pijuro/videos ro - ext4 /dev/sda1 ro
"""


def node(path, device, **more):
    return {"path": path, "type": "part", "size": 10 ** 12, "fstype": None, "label": None, "uuid": None, "partlabel": None,
            "partuuid": None, "parttype": None, "tran": None, "maj:min": device, **more}


DISKS = [
    node("/dev/sda", "8:0", type="disk", tran="usb", children=[
        node("/dev/sda1", "8:1", fstype="ext4", label="My Drive", uuid=UUID)]),
    node("/dev/sdb", "8:16", type="disk", tran="usb", children=[
        node("/dev/sdb1", "8:17", fstype="vfat", label="EFI", uuid="67E3-17ED", size=2 * 10 ** 8,
             parttype="c12a7328-f81f-11d2-ba4b-00a0c93ec93b"),
        node("/dev/sdb2", "8:18", fstype="apfs", uuid="aaaa-bbbb")]),
    node("/dev/sdc", "8:32", type="disk", size=0),
    node("/dev/mmcblk0", "179:0", type="disk", tran="mmc", children=[
        node("/dev/mmcblk0p1", "179:1", fstype="vfat", label="bootfs", uuid="BDB6-0000"),
        node("/dev/mmcblk0p2", "179:2", fstype="ext4", label="rootfs", uuid="1" * 8),
        node("/dev/mmcblk0p3", "179:3", fstype="ext4", label="spare", uuid="2" * 8)]),
    node("/dev/zram0", "254:0", type="disk", fstype="swap"),
]


class Pretend(System):
    def run(self, *args, **options):
        if args[0] == "lsblk":
            # As the real one does: parts are inside their drive only when names are asked for.
            nested = "NAME" in args[-1].split(",")
            flat = [{k: v for k, v in n.items() if k != "children"} for d in DISKS for n in [d, *d.get("children", [])]]
            return True, json.dumps({"blockdevices": DISKS if nested else flat}).encode(), ""
        if args[0] == sys.executable:
            options.pop("user", None)
            return super().run(*args, **options)
        raise AssertionError(args)

    def as_sanjuro(self):
        return {}


@pytest.fixture
def system(tmp_path):
    system = Pretend(fstab=tmp_path / "fstab", media=tmp_path / "media", remembered=tmp_path / "chosen.json",
                     mountinfo=tmp_path / "mountinfo", sys=tmp_path / "sys")
    system.media.mkdir()
    system.mountinfo.write_text(MOUNTS)
    system.fstab.write_text("")
    return system


@pytest.fixture
def keeper(system):
    return Keeper(system)


# --- What's mounted, and the drives ------------------------------------------------------------------------------

def test_only_places_that_can_hold_videos_are_offered(system):
    found = mounts.for_videos(mounts.read(system.mountinfo), system.view)
    assert [(m.at, m.read_only, m.elsewhere) for m in found] == [("/media/My Drive", True, False), ("/mnt/shared", False, True)]


def test_a_label_names_a_drive_only_when_no_other_has_it(system, keeper, monkeypatch):
    def lines(text):
        found = drives.read(system, mounts.read(system.mountinfo))
        return {d.path: line and line.at for d in found for line in [keeper._line(d, fstab.read(text))]}

    movies = [node("/dev/sdd", "8:48", type="disk", children=[node("/dev/sdd1", "8:49", fstype="ext4", label="Movies", uuid="aaaa-1111")])]
    monkeypatch.setattr(sys.modules[__name__], "DISKS", movies)
    label = "LABEL=Movies /mnt/mine ext4 rw,noauto 0 0\n"
    own = "UUID=aaaa-1111 /media/Movies ext4 ro,x-pijuro 0 0\n"
    assert lines(label) == {"/dev/sdd1": "/mnt/mine"}
    assert lines(label + own) == lines(own + label) == {"/dev/sdd1": "/media/Movies"}

    movies.append(node("/dev/sde", "8:64", type="disk", children=[
        node("/dev/sde1", "8:65", fstype="ext4", label="Movies", uuid="bbbb-2222")]))
    assert lines(label) == {"/dev/sdd1": None, "/dev/sde1": None}
    assert lines(label + own) == {"/dev/sdd1": "/media/Movies", "/dev/sde1": None}


def test_a_program_that_takes_too_long_leaves_nothing_behind(monkeypatch):
    started, start = [], subprocess.Popen
    monkeypatch.setattr(subprocess, "Popen", lambda *args, **options: started.append(start(*args, **options)) or started[-1])
    with pytest.raises(Problem, match="slow"):
        System().run("sleep", "30", timeout=0.1)
    assert started[0].returncode == -signal.SIGKILL


def test_what_is_mounted_last_at_a_place_hides_the_rest(system):
    system.mountinfo.write_text(MOUNTS + "99 60 8:18 / /mnt/shared rw - ext4 /dev/sdb2 rw\n")
    shared, = [m for m in mounts.read(system.mountinfo) if m.at == "/mnt/shared"]
    assert shared.kind == "ext4"


def test_the_systems_own_drive_and_what_computers_keep_are_left_out(system):
    found = drives.read(system, mounts.read(system.mountinfo))
    assert [(d.path, d.usb, d.readable) for d in found] == [("/dev/sda1", True, True), ("/dev/sdb2", True, False)]


@pytest.mark.parametrize("label, name", [
    ("Movies", "Movies"), ("My Films #1", "My-Films-1"), ("Фильмы", "Фильмы"), ("../../etc", "etc"), ("", "drive"),
    ("/", "drive"), ("a\nb\tc", "a-b-c"), (".hidden", "hidden"), ("x" * 80, "x" * 40), ("...", "drive"),
])
def test_a_drives_folder_has_a_plain_name(label, name):
    assert drives.folder_name(label) == name


def test_a_drive_can_not_write_its_own_options():
    for uuid in ("1234,exec", "a b c d", "1234\nx", "", "12/34"):
        assert not drives.Drive("/dev/sda1", "8:1", 1, "ext4", "", uuid, frozenset(), True).readable


def test_the_options_never_let_anything_run():
    for kind in drives.READABLE:
        for read_only in (True, False):
            options = drives.options(kind, read_only, (1000, 1000))
            assert {"nosuid", "nodev", "noexec", "ro" if read_only else "rw"} <= set(options)
            assert read_only or not {"noload", "norecovery", "rescue=nologreplay"} & set(options)


# --- /etc/fstab ------------------------------------------------------------------------------------------------------

def test_the_line_for_a_drive():
    line = fstab.line("12-AB", "/media/a b", "exfat", ["ro", "nosuid"])
    assert line == ("UUID=12-AB /media/a\\040b exfat ro,nosuid,nofail,x-systemd.device-timeout=5s,"
                    "x-systemd.wanted-by=dev-disk-by\\134x2duuid-12\\134x2dAB.device,x-pijuro 0 0")
    read, = fstab.read(line)
    assert read.ours and read.by_itself and read.at == "/media/a b" and read.source == "UUID=12-AB"


def test_only_our_line_is_replaced(system, monkeypatch):
    monkeypatch.setattr(System, "run", lambda *a, **k: (True, b"Success", ""))
    monkeypatch.setattr(Pretend, "run", System.run)
    mine = f"UUID={UUID} /mnt/x ext4 defaults 0 0\r\n# A note, x-pijuro\n\nLABEL=a /b ext4"
    system.fstab.write_text(mine, newline="")
    system.fstab.chmod(0o640)
    fstab.put(system, UUID, fstab.line(UUID, "/media/a", "ext4", ["ro"]))
    fstab.put(system, UUID, fstab.line(UUID, "/media/a", "ext4", ["rw"]))
    text = fstab.load(system)
    assert text.startswith(mine + "\n") and text.count("x-pijuro") == 2 and " ext4 rw,nofail" in text
    assert system.fstab.stat().st_mode & 0o777 == 0o640
    fstab.put(system, UUID, None)
    assert fstab.load(system) == mine + "\n"


# --- The state of a drive ----------------------------------------------------------------------------------------

def disk(tmp_path, *parts):
    data = bytearray(1024 * 1024)
    for at, part in parts:
        data[at:at + len(part)] = part
    path = tmp_path / "disk"
    path.write_bytes(data)
    return path


def test_ext(tmp_path):
    def said(state, needs):
        return health.check(disk(tmp_path, (1024 + 0x38, b"\x53\xef" + struct.pack("<H", state)),
                                 (1024 + 0x60, struct.pack("<I", needs))), "ext4")
    assert said(1, 0x2C2) == health.Health()
    assert said(1, 0x2C6) == health.Health(unclean=True)
    assert said(3, 0x2C2) == health.Health(damaged=True)


def test_btrfs(tmp_path):
    magic = (0x10040, b"_BHRfS_M")
    assert health.check(disk(tmp_path, magic), "btrfs") == health.Health()
    assert health.check(disk(tmp_path, magic, (0x10060, b"\1")), "btrfs") == health.Health(unclean=True)


@pytest.mark.parametrize("flags, only_read", [(1 << 8, False), (1 << 8 | 1 << 13, True), (0, True)])
def test_hfsplus(tmp_path, flags, only_read):
    path = disk(tmp_path, (1024, b"H+\0\4" + struct.pack(">I", flags)))
    assert health.check(path, "hfsplus") == health.Health(only_read=only_read)


def test_a_drive_that_can_not_be_read_or_makes_no_sense_is_damaged(tmp_path):
    for kind in ("ext4", "btrfs", "ntfs"):
        assert health.check(tmp_path / "nothing", kind).damaged
        assert health.check(disk(tmp_path), kind).damaged
        (tmp_path / "disk").write_bytes(b"short")
        assert health.check(tmp_path / "disk", kind).damaged
    # A size that would have it read without end.
    assert health.check(disk(tmp_path, (3, b"NTFS"), (0x0B, b"\xff" * 64)), "ntfs").damaged


# --- Folders -------------------------------------------------------------------------------------------------------

def test_folders_are_listed_without_links_and_leftovers(tmp_path):
    for name in ("b", "A", ".hidden", "lost+found", "$RECYCLE.BIN", "closed"):
        (tmp_path / name).mkdir()
    (tmp_path / "file").write_text("")
    (tmp_path / "link").symlink_to(tmp_path / "b")
    (tmp_path / "closed").chmod(0)
    try:
        said = look.look("folders", str(tmp_path), "")
        assert [f["name"] for f in said["folders"]] == ["A", "b", "closed"] and not said["more"]
        if os.getuid():
            assert [f["closed"] for f in said["folders"]] == [False, False, True]
        for folder in ("link", "file", "nothing"):
            with pytest.raises(OSError):
                look.look("folders", str(tmp_path), folder)
    finally:
        (tmp_path / "closed").chmod(0o700)


def test_very_many_folders_are_cut_off(tmp_path, monkeypatch):
    monkeypatch.setattr(look, "MOST", 3)
    for i in range(5):
        (tmp_path / str(i)).mkdir()
    said = look.look("folders", str(tmp_path), "")
    assert len(said["folders"]) == 3 and said["more"]


# --- What was chosen --------------------------------------------------------------------------------------------------

def find(keeper, **chosen):
    all_ = mounts.read(keeper.system.mountinfo)
    found = keeper._find(chosen, all_, drives.read(keeper.system, all_))
    return found and (found[0].at, found[1])


def test_the_chosen_folder_is_found_by_what_it_is_on(keeper):
    assert find(keeper, kind="drive", uuid=UUID, folder="Films/A") == ("/media/My Drive", "Films/A")
    assert find(keeper, kind="drive", uuid=UUID, folder="") == ("/media/My Drive", "")
    assert find(keeper, kind="drive", uuid="other", folder="Films") is None
    shared = {"kind": "elsewhere", "mounted": "/mnt/shared", "root": "/", "folder": "Films"}
    assert find(keeper, **shared, **{"from": "//192.0.2.10/videos"}) == ("/mnt/shared", "Films")
    assert find(keeper, **shared, **{"from": "//192.0.2.11/videos"}) is None
    assert find(keeper, kind="card", folder="srv/videos") == ("/", "srv/videos")


def test_a_part_of_a_drive_that_is_mounted(keeper):
    keeper.system.mountinfo.write_text(MOUNTS.replace(r"8:1 / /media/My\040Drive", "8:1 /Films /mnt/films"))
    assert find(keeper, kind="drive", uuid=UUID, folder="Films/A") == ("/mnt/films", "A")
    assert find(keeper, kind="drive", uuid=UUID, folder="Filmstrips") is None


def test_the_card_leaves_out_what_is_mounted_on_it(keeper):
    keeper.system.mountinfo.write_text(MOUNTS + "99 25 8:33 / /srv/videos rw - ext4 /dev/sdc1 rw\n")
    assert find(keeper, kind="card", folder="srv/videos") is None
    with pytest.raises(Problem):
        keeper._card_folder("srv/videos/Films")


def test_low_power_and_the_kind_of_card(keeper):
    assert keeper._power() is None
    sensor = keeper.system.sys / "class/hwmon/hwmon1"
    sensor.mkdir(parents=True)
    (sensor / "name").write_text("rpi_volt\n")
    (sensor / "in0_lcrit_alarm").write_text("1\n")
    assert keeper._power() == "low"
    (sensor / "in0_lcrit_alarm").write_text("0\n")
    assert keeper._power() == "ok"
    disk = keeper.system.sys / "class/block/mmcblk0"
    (disk / "device").mkdir(parents=True)
    (disk / "device/type").write_text("SD\n")
    (disk / "mmcblk0p2").mkdir()
    (keeper.system.sys / "dev/block").mkdir(parents=True)
    (keeper.system.sys / "dev/block/179:2").symlink_to(disk / "mmcblk0p2")
    assert keeper._card(mounts.read(keeper.system.mountinfo))["kind"] == "card"


def test_only_the_systems_own_time_zones(keeper):
    for zone in ("Mars/Base", "../../etc/passwd", "", "Europe/Paris\0"):
        with pytest.raises(Problem) as problem:
            keeper.zone(zone)
        assert problem.value.why == "unknown-zone"


# --- Questions ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("line", [
    b"", b"\n", b"{", b"[]", b"1", b"null", b'"places"', b"\xff\xfe", b"[" * 15000,
    b'{"ask": null}', b'{"ask": ["places"]}', b'{"ask": "settle"}', b'{"ask": "__init__"}', b'{"ask": "recover"}',
    b'{"ask": "places", "more": 1}', b'{"ask": "mount", "place": "drive:x"}',
    b'{"ask": "mount", "place": "drive:x", "read_only": 1}', b'{"ask": "mount", "place": "drive:x", "read_only": "no"}',
    b'{"ask": "mount", "place": "drive:x", "read_only": true, "options": "exec"}',
    b'{"ask": "folders", "place": "card", "folder": "../etc"}', b'{"ask": "folders", "place": "card", "folder": "/etc"}',
    b'{"ask": "folders", "place": "card", "folder": "srv/./x"}', b'{"ask": "folders", "place": "card", "folder": "srv//x"}',
    b'{"ask": "folders", "place": "card", "folder": "srv/x/"}', b'{"ask": "folders", "place": "card", "folder": "a\\u0000b"}',
    b'{"ask": "folders", "place": "card", "folder": "a\\nb"}', b'{"ask": "folders", "place": "card", "folder": "\\ud800"}',
    b'{"ask": "use", "place": 5, "folder": ""}', b'{"ask": "folders", "place": "card", "folder": "' + b"a" * 5000 + b'"}',
])
def test_anything_else_is_refused(keeper, line):
    assert answer(keeper, line) == {"ok": False, "why": "not-understood"}


@pytest.mark.parametrize("place", ["drive:nothing", "/dev/sda1", "at:/", "at:/etc", "at:/var/lib/pijuro/videos", "../x", ""])
def test_only_what_was_listed_can_be_named(keeper, place):
    for ask in ({"ask": "mount", "read_only": True}, {"ask": "use", "folder": ""}, {"ask": "folders", "folder": ""}):
        assert answer(keeper, json.dumps({**ask, "place": place}).encode()) == {"ok": False, "why": "gone"}
    assert not keeper.system.remembered.exists()


def test_a_good_question():
    line = '{"ask": "use", "place": "drive:x", "folder": "Films/Été"}'.encode()
    assert understand(line) == ("use", {"place": "drive:x", "folder": "Films/Été"})


def test_the_socket(keeper):
    with tempfile.TemporaryDirectory(dir="/tmp") as folder:
        path = Path(folder) / "s"
        server = Server(path, keeper, os.getuid(), os.getgid())
        assert path.stat().st_mode & 0o777 == 0o600
        threading.Thread(target=server.serve_forever, daemon=True).start()

        def ask(data):
            with socket.socket(socket.AF_UNIX) as client:
                client.settimeout(5)
                client.connect(str(path))
                # It may have answered and hung up before everything was sent. The answer is there all the same.
                with contextlib.suppress(OSError):
                    client.sendall(data)
                    client.shutdown(socket.SHUT_WR)
                try:
                    return json.loads(client.makefile().readline() or "null")
                except OSError:
                    return None
        try:
            assert ask(b'{"ask": "nothing"}\n') == {"ok": False, "why": "not-understood"}
            assert ask(b'{"ask": "places"}') == {"ok": False, "why": "not-understood"}
            ask(b"a" * 100_000)
            assert ask(b'{"ask": "mount", "place": "x", "read_only": true}\n') == {"ok": False, "why": "gone"}
        finally:
            server.shutdown()
            server.server_close()
