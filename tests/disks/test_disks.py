"""The helper on real file systems. Only in the container that `bin/dev test-disks` makes, as it mounts things for real."""
import json
import os
import subprocess
import threading
import time
from pathlib import Path

import pytest

from pijuro_helper import fstab, mounts
from pijuro_helper.keeper import Keeper
from pijuro_helper.server import Server, answer
from pijuro_helper.system import Problem, System

MAKE = {
    "ext4": ["mkfs.ext4", "-q", "-L"], "xfs": ["mkfs.xfs", "-q", "-L"], "btrfs": ["mkfs.btrfs", "-q", "-L"],
    "exfat": ["mkfs.exfat", "-L"], "vfat": ["mkfs.vfat", "-F", "32", "-n"], "ntfs": ["mkfs.ntfs", "-q", "-F", "-Q", "-L"],
}
OWNERS = {"ext4", "xfs", "btrfs"}
SIZE = 320 * 1024 * 1024
FSTAB = "# Someone's own lines\nproc /proc proc defaults 0 0\n"


class Disks(System):
    """lsblk asks udev what's on a drive, and a container has none. So this looks at the drive itself.
    It leaves out the virtual disks that were there before the test: a container sees the whole computer's."""

    others = frozenset()

    def run(self, *args, **options):
        done, out, errors = super().run(*args, **options)
        if args[0] != "lsblk":
            return done, out, errors
        said = json.loads(out)
        said["blockdevices"] = [node for node in said["blockdevices"] if node["path"] not in self.others]
        for node in said["blockdevices"]:
            if node["type"] == "loop" and node["size"]:
                found = subprocess.run(["blkid", "-p", "-o", "export", node["path"]], capture_output=True, text=True).stdout
                values = dict(line.split("=", 1) for line in found.splitlines())
                # A backslash in front of a space or such is only for shells.
                node.update({key: values[name].replace("\\", "") for key, name in
                             (("fstype", "TYPE"), ("label", "LABEL"), ("uuid", "UUID")) if name in values})
        return done, json.dumps(said).encode(), errors


def sh(*args):
    return subprocess.run(args, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture(autouse=True)
def system():
    system = Disks(kinds=("loop",))
    system.others = frozenset(sh("losetup", "--noheadings", "--output", "NAME").split())
    system.fstab.write_text(FSTAB)
    system.view.mkdir(parents=True, exist_ok=True)
    system.remembered.unlink(missing_ok=True)
    yield system
    for _ in range(5):
        for mount in reversed(mounts.read(system.mountinfo)):
            if mount.at.startswith(("/media/", "/mnt/", "/var/lib/pijuro")):
                subprocess.run(["umount", "-l", mount.at])
    subprocess.run(["losetup", "-D"])
    for left in Path("/media").iterdir():
        left.rmdir()


@pytest.fixture
def keeper(system):
    return Keeper(system)


@pytest.fixture
def make(tmp_path):
    def make(kind="ext4", label="Movies", fill=True):
        image = tmp_path / f"{len(list(tmp_path.iterdir()))}.img"
        with open(image, "wb") as file:
            file.truncate(SIZE)
        sh(*MAKE[kind], label, str(image))
        loop = sh("losetup", "--find", "--show", str(image))
        if fill:
            at = tmp_path / "fill"
            at.mkdir(exist_ok=True)
            # ntfs-3g leaves no Linux owners on it, as Windows doesn't. ntfs3 would.
            way = {"vfat": ["mount", "-t", "vfat", "-o", "utf8"], "ntfs": ["ntfs-3g"]}.get(kind, ["mount", "-t", kind])
            tried = subprocess.run([*way, loop, at], capture_output=True, text=True)
            if tried.returncode:
                if "unknown filesystem type" in tried.stderr:
                    pytest.skip(f"This kernel has no {kind}")
                raise AssertionError(tried.stderr)
            (at / "Films" / "Été").mkdir(parents=True)
            (at / "Films" / "Été" / "one.mp4").write_text("video")
            (at / "Series").mkdir()
            (at / ".hidden").mkdir()
            if kind in OWNERS:
                (at / "Closed").mkdir()
                (at / "Closed").chmod(0o700)
                (at / "Link").symlink_to("/etc")
            sh("umount", str(at))
        return loop
    return make


def image(loop):
    return sh("losetup", "--noheadings", "--output", "BACK-FILE", loop)


def plug(path):
    return sh("losetup", "--find", "--show", path)


def contents(loop):
    """What's really on the drive: /dev/loop0 itself also shows what Linux only has in memory."""
    sh("sync")
    return sh("sha256sum", image(loop))


def places(keeper):
    said = answer(keeper, b'{"ask": "places"}')
    assert said["ok"], said
    json.dumps(said)
    return said


def waiting(keeper):
    drive, = places(keeper)["not_mounted"]
    return drive


def seen(keeper):
    return sorted(os.listdir(keeper.system.view))


def writes(user, path):
    return subprocess.run(["setpriv", "--reuid", user, "--regid", user, "--clear-groups", "touch", path],
                          capture_output=True).returncode == 0


@pytest.mark.parametrize("kind", MAKE)
def test_each_format_can_be_mounted_and_chosen(keeper, make, kind):
    make(kind)
    drive = waiting(keeper)
    assert (drive["name"].lower(), drive["problem"], drive["at"].lower()) == ("movies", None, "/media/movies")
    assert drive["format"] == kind
    keeper.mount(drive["id"], True)
    said = places(keeper)
    mounted, = said["mounted"]
    assert said["not_mounted"] == []
    assert mounted["id"] == drive["id"] and mounted["ours"] and mounted["read_only"] and mounted["comes_back"]
    assert mounted["size"] > mounted["free"] > 0 and mounted["format"] == kind and said["computer"] == "Raspberry Pi"
    inner = keeper.folders(drive["id"], "")["folders"]
    assert [f["name"] for f in inner if not f["closed"]] == ["Films", "Series"]
    assert [f["name"] for f in inner if f["closed"]] == (["Closed"] if kind in OWNERS else [])
    keeper.use(drive["id"], "Films")
    assert seen(keeper) == ["Été"]
    assert os.listdir(keeper.system.view / "Été") == ["one.mp4"]
    chosen = places(keeper)["chosen"]
    assert (chosen["place"], chosen["folder"], chosen["available"]) == (drive["id"], "Films", True)
    assert not writes("root", keeper.system.view / "x") and not writes("root", mounted["at"] + "/x")


@pytest.mark.parametrize("kind", ["ext4", "xfs", "btrfs", "exfat", "vfat", "ntfs"])
def test_read_only_can_be_unchecked_and_checked_again(keeper, make, kind):
    loop = make(kind)
    drive = waiting(keeper)
    keeper.mount(drive["id"], True)
    at = places(keeper)["mounted"][0]["at"]
    keeper.use(drive["id"], "Films")
    keeper.mount(drive["id"], False)
    assert writes("root", at + "/Films/new.mp4")
    if kind not in OWNERS:
        assert writes("maya", at + "/Films/maya.mp4") and not writes("sanjuro", at + "/Films/no.mp4")
    assert "new.mp4" in seen(keeper) and not writes("root", keeper.system.view / "x")
    keeper.mount(drive["id"], True)
    assert not writes("root", at + "/x") and "new.mp4" in seen(keeper)
    lines = [line for line in fstab.read(fstab.load(keeper.system)) if line.ours]
    assert len(lines) == 1 and "ro" in lines[0].options and loop


def test_reading_never_writes_to_the_drive(keeper, make):
    for kind in ("ext4", "xfs", "btrfs", "exfat", "vfat", "ntfs"):
        loop = make(kind)
        before = contents(loop)
        drive = waiting(keeper)
        keeper.mount(drive["id"], True)
        keeper.use(drive["id"], "")
        keeper._let_go()
        sh("umount", places(keeper)["mounted"][0]["at"])
        assert contents(loop) == before, kind
        sh("losetup", "--detach", loop)


def test_fstab_keeps_other_lines_and_mounts_the_drive_by_itself(keeper, make):
    loop = make(label="My Films #1")
    drive = waiting(keeper)
    assert drive["at"] == "/media/My-Films-1"
    keeper.mount(drive["id"], True)
    text = keeper.system.fstab.read_text()
    assert text.startswith(FSTAB) and text.count("\n") == FSTAB.count("\n") + 1
    # As at a start: nothing but the line, and the drive's ID, which udev would have put there.
    sh("umount", drive["at"])
    os.makedirs("/dev/disk/by-uuid", exist_ok=True)
    os.symlink(loop, "/dev/disk/by-uuid/" + drive["id"].removeprefix("drive:"))
    sh("mount", drive["at"])
    assert places(keeper)["mounted"][0]["read_only"]


def test_a_broken_fstab_never_takes_the_old_ones_place(keeper):
    with pytest.raises(Problem):
        fstab.put(keeper.system, "1234-ABCD", "UUID=1234-ABCD")
    assert keeper.system.fstab.read_text() == FSTAB
    assert [p.name for p in Path("/etc").glob("fstab*")] == ["fstab"]


def test_a_line_for_a_drive_that_is_away_is_no_mistake(keeper, make):
    text = FSTAB + "UUID=0000-1111 /media/away exfat nofail 0 0\n"
    keeper.system.fstab.write_text(text)
    make()
    keeper.mount(waiting(keeper)["id"], True)
    assert keeper.system.fstab.read_text().startswith(text)


def test_someones_own_line_says_how_it_is_mounted(keeper, make):
    make()
    os.makedirs("/mnt/mine", exist_ok=True)
    text = FSTAB + 'LABEL="Movies" /mnt/mine ext4 rw,noauto 0 0\n'
    keeper.system.fstab.write_text(text)
    drive = waiting(keeper)
    assert drive["theirs"] and drive["at"] == "/mnt/mine"
    keeper.mount(drive["id"], True)
    mounted, = places(keeper)["mounted"]
    assert mounted["at"] == "/mnt/mine" and not mounted["ours"] and not mounted["read_only"] and not mounted["comes_back"]
    keeper.mount(drive["id"], True)
    assert not places(keeper)["mounted"][0]["read_only"] and keeper.system.fstab.read_text() == text


def test_a_name_that_is_taken_gets_a_number(keeper, make):
    make()
    Path("/media/Movies").mkdir()
    Path("/media/Movies/kept").mkdir()
    try:
        assert waiting(keeper)["at"] == "/media/Movies-2"
    finally:
        Path("/media/Movies/kept").rmdir()


def test_a_linux_drive_that_was_not_unmounted(keeper, make, tmp_path):
    loop = make()
    at = tmp_path / "fill"
    sh("mount", loop, str(at))
    (at / "Films" / "late.mp4").write_text("video")
    sh("sync", "-f", str(at))
    copy = tmp_path / "copy.img"
    sh("dd", f"if={loop}", f"of={copy}", "bs=1M", "status=none")
    sh("umount", str(at))
    sh("losetup", "--detach", loop)
    loop = plug(str(copy))
    before = contents(loop)
    drive = waiting(keeper)
    assert drive["unclean"] and not drive["problem"]
    keeper.mount(drive["id"], True)
    assert places(keeper)["mounted"][0]["unclean"] and contents(loop) == before
    keeper.mount(drive["id"], False)
    assert not places(keeper)["mounted"][0]["unclean"]
    assert os.path.exists(drive["at"] + "/Films/late.mp4")


@pytest.mark.parametrize("how", ["noted", "no journal"])
def test_a_damaged_drive_is_not_touched(keeper, make, how):
    loop = make()
    sh("debugfs", "-w", "-R", "ssv state 2" if how == "noted" else "clri <8>", loop)
    before = contents(loop)
    drive = waiting(keeper)
    assert drive["problem"] == ("damaged" if how == "noted" else None)
    with pytest.raises(Problem) as problem:
        keeper.mount(drive["id"], True)
    assert problem.value.why == "damaged"
    assert contents(loop) == before
    assert keeper.system.fstab.read_text() == FSTAB and not Path("/media/Movies").exists()


def test_windows_did_not_close_it(keeper, make):
    loop = make("ntfs")
    # It leaves the same note that Windows does.
    sh("ntfsfix", loop)
    drive = waiting(keeper)
    assert drive["only_read"]
    keeper.mount(drive["id"], False)
    mounted, = places(keeper)["mounted"]
    assert mounted["read_only"] and mounted["only_read"]
    with pytest.raises(Problem) as problem:
        keeper.mount(drive["id"], False)
    assert problem.value.why == "only-read"


def test_drives_that_cannot_be_read_or_told_apart(keeper, make, tmp_path):
    loop = make()
    copy = tmp_path / "twin.img"
    sh("dd", f"if={loop}", f"of={copy}", "bs=1M", "status=none")
    plug(str(copy))
    empty = tmp_path / "empty.img"
    empty.write_bytes(b"\0" * 8 * 1024 * 1024)
    plug(str(empty))
    found = places(keeper)["not_mounted"]
    assert sorted(d["problem"] for d in found) == ["twin", "twin", "unreadable"]
    assert {d["id"] for d in found} == {None}


def test_unplugged_and_plugged_back_in(keeper, make):
    loop = make()
    drive = waiting(keeper)
    keeper.mount(drive["id"], True)
    keeper.use(drive["id"], "Films")
    path = image(loop)
    # What systemd does when the drive's gone.
    sh("umount", "--lazy", drive["at"])
    assert not keeper.settle()
    assert seen(keeper) == []
    sh("losetup", "--detach", loop)
    chosen = places(keeper)["chosen"]
    assert not chosen["available"] and chosen["name"] == "Movies" and chosen["at"] == "/media/Movies/Films"
    # Another port gives it another name.
    other = make(label="Other")
    plug(path)
    keeper.recover()
    assert seen(keeper) == ["Été"] and places(keeper)["chosen"]["available"] and other


def test_the_watcher_follows_what_is_mounted_by_hand(keeper, make):
    first, second = make(label="One"), make(label="Two")
    os.makedirs("/mnt/shared", exist_ok=True)
    sh("mount", first, "/mnt/shared")
    place, = [p["id"] for p in places(keeper)["mounted"]]
    keeper.use(place, "Films")
    stop = threading.Event()
    watching = threading.Thread(target=keeper.watch, args=(stop,))
    watching.start()

    def soon(want, within=4):
        until = time.monotonic() + within
        while seen(keeper) != want and time.monotonic() < until:
            time.sleep(0.05)
        return seen(keeper) == want
    try:
        time.sleep(0.5)
        sh("umount", "/mnt/shared")
        assert soon([])
        # Something else at the same place isn't what was chosen.
        sh("mount", second, "/mnt/shared")
        assert not soon(["Été"], within=1.5)
        sh("umount", "/mnt/shared")
        sh("mount", first, "/mnt/shared")
        assert soon(["Été"])
    finally:
        stop.set()
        watching.join()


def test_a_folder_that_a_program_or_another_computer_has(keeper):
    os.makedirs("/mnt/shared", exist_ok=True)
    keeper.system.mountinfo = Path("/tmp/mountinfo")
    real = Path("/proc/self/mountinfo").read_text()
    keeper.system.mountinfo.write_text(real + "999 1 0:99 / /mnt/shared rw - nfs4 192.0.2.10:/videos rw\n")
    place, = places(keeper)["mounted"]
    assert (place["id"], place["kind"], place["from"]) == ("at:/mnt/shared", "elsewhere", "192.0.2.10:/videos")
    assert not place["ours"] and not place["comes_back"]


def test_busy_drives_go_back_to_how_they_were(keeper, make):
    make()
    drive = waiting(keeper)
    keeper.mount(drive["id"], True)
    keeper.use(drive["id"], "Films")
    text = keeper.system.fstab.read_text()
    with open(drive["at"] + "/Films/Été/one.mp4"):
        with pytest.raises(Problem) as problem:
            keeper.mount(drive["id"], False)
    assert problem.value.why == "busy"
    assert places(keeper)["chosen"]["available"] and seen(keeper) == ["Été"] and keeper.system.fstab.read_text() == text


def test_a_playing_video_does_not_leave_the_drive_lost(keeper, make):
    make()
    drive = waiting(keeper)
    keeper.mount(drive["id"], True)
    keeper.use(drive["id"], "Films")
    with open(keeper.system.view / "Été/one.mp4") as playing:
        try:
            keeper.mount(drive["id"], False)
        except Problem as problem:
            assert problem.why == "busy"
        assert playing.read() == "video"
        assert places(keeper)["chosen"]["available"] and seen(keeper) == ["Été"]


def test_the_card(keeper):
    os.makedirs("/srv/videos/Films", exist_ok=True)
    os.makedirs("/srv/another", exist_ok=True)
    said = keeper.folders("card", "")["folders"]
    assert said[0]["name"] == "/srv/videos"
    assert {"name": "/home/maya", "folder": "home/maya", "closed": True} in said
    assert [f["folder"] for f in keeper.folders("card", "srv/videos")["folders"]] == ["srv/videos/Films"]
    keeper.use("card", "srv/videos")
    chosen = places(keeper)["chosen"]
    assert seen(keeper) == ["Films"] and chosen["at"] == "/srv/videos" and chosen["place"] == "card" and chosen["available"]
    for folder in ("", "srv", "etc", "etc/ssl", "home/maya", "home/maya/Videos", "var/lib/pijuro"):
        with pytest.raises(Problem):
            keeper.use("card", folder)
    assert places(keeper)["chosen"]["at"] == "/srv/videos"


def test_links_and_closed_folders_lead_nowhere(keeper, make):
    make()
    place = keeper.mount(waiting(keeper)["id"], True)["place"]
    for folder, why in (("Link", "gone"), ("Link/ssl", "gone"), ("Closed", "closed"), ("Nothing", "gone")):
        for ask in (keeper.folders, keeper.use):
            with pytest.raises(Problem) as problem:
                ask(place, folder)
            assert problem.value.why == why, folder
    assert places(keeper)["chosen"] is None and seen(keeper) == []


def test_only_sanjuro_and_root_get_an_answer(keeper):
    user = keeper.system.account()
    server = Server("/tmp/helper.sock", keeper, user.pw_uid, user.pw_gid)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    ask = ("import socket; s = socket.socket(socket.AF_UNIX); s.connect('/tmp/helper.sock'); "
           "s.sendall(b'{\"ask\": \"places\"}\\n'); print(s.makefile().readline())")

    def said(name):
        return subprocess.run(["setpriv", "--reuid", name, "--regid", name, "--clear-groups", "python3", "-c", ask],
                              capture_output=True, text=True)
    try:
        assert json.loads(said("sanjuro").stdout)["ok"]
        assert "PermissionError" in said("maya").stderr
        os.chmod("/tmp/helper.sock", 0o666)
        assert '"ok"' not in said("maya").stdout
    finally:
        server.shutdown()
        server.server_close()
