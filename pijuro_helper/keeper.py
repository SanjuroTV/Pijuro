"""What the helper does: lists places, mounts drives, and keeps the chosen folder where Sanjuro finds it."""
import json
import logging
import os
import select
import socket
import stat
import sys
import threading
import time
import zoneinfo
from pathlib import Path

from . import drives, fstab, mounts
from . import system as files
from .system import Problem, System

log = logging.getLogger("pijuro")
LOOK = Path(__file__).with_name("look.py")
# The only folders on the card that are shown, and the first of all.
CARD = ("srv", "home")
FIRST = "srv/videos"
# What Sanjuro's pages call the computer. It doesn't know what it runs on.
COMPUTER = "Raspberry Pi"


class Keeper:
    def __init__(self, system=None):
        self.system = system or System()
        # One change at a time. Lists don't wait for it, as a drive can take a while to wake up.
        self.changing = threading.RLock()
        self.next_try = 0

    # --- What is there ---------------------------------------------------------------------------------------

    def places(self):
        """The three groups, which folder is chosen, and what else Sanjuro's pages say about the server."""
        all_ = mounts.read(self.system.mountinfo)
        connected = drives.read(self.system, all_)
        lines = fstab.read(fstab.load(self.system))
        by_path = {d.path: d for d in connected}
        mounted, seen = [], set()
        for mount in sorted(mounts.for_videos(all_, self.system.view), key=lambda m: (m.elsewhere, m.at)):
            drive = by_path.get(os.path.realpath(mount.source)) if not mount.elsewhere else None
            place = self._id(mount, drive)
            if place in seen or not _sendable(mount.at, mount.source):
                continue
            seen.add(place)
            mounted.append(self._mounted(place, mount, drive, lines))
        waiting = [self._waiting(d, lines) for d in connected
                   if d.path not in {os.path.realpath(m.source) for m in all_}]
        return {"mounted": mounted, "not_mounted": waiting, "card": self._card(all_), "chosen": self.chosen(all_, connected),
                "power": self._power(), "zone": self._zone(), "computer": COMPUTER}

    @staticmethod
    def _id(mount, drive):
        return f"drive:{drive.uuid}" if drive and drive.uuid and not drive.twin else f"at:{mount.at}"

    def _mounted(self, place, mount, drive, lines):
        line = next((entry for entry in lines if entry.at == mount.at), None)
        ours = bool(line and line.ours)
        said = {"id": place, "at": mount.at, "kind": "drive" if drive else "elsewhere" if mount.elsewhere else "other",
                "name": drive.label if drive else "", "format": drive.kind if drive else mount.kind, "usb": bool(drive and drive.usb),
                "from": mount.source if mount.elsewhere else None, "size": None, "free": None,
                "read_only": mount.read_only, "ours": ours, "comes_back": bool(line and line.by_itself),
                "unclean": False, "only_read": False}
        try:
            if mount.elsewhere:
                said.update(self._look("space", mount.at, "", timeout=5))
            else:
                said.update(_space(mount.at))
        except (Problem, OSError):
            pass    # It's listed without its size.
        if drive and ours and mount.read_only:
            state = drives.state(drive)
            # "rw" in our line and read-only in fact: Linux wouldn't have it another way.
            said.update(unclean=state.unclean, only_read=state.only_read or "rw" in line.options)
        return said

    def _waiting(self, drive, lines):
        said = {"id": None, "name": drive.label, "format": drive.kind, "size": drive.size, "usb": drive.usb, "problem": None, "at": None,
                "theirs": False, "unclean": False, "only_read": False}
        if not drive.readable:
            return {**said, "problem": "unreadable"}
        if drive.twin:
            return {**said, "problem": "twin"}
        state = drives.state(drive)
        if state.damaged:
            return {**said, "id": f"drive:{drive.uuid}", "problem": "damaged"}
        line = self._line(drive, lines)
        return {**said, "id": f"drive:{drive.uuid}", "at": line.at if line else str(self._free_name(drive, lines)),
                "theirs": bool(line and not line.ours), "unclean": state.unclean, "only_read": state.only_read}

    def _card(self, all_):
        root = next((m for m in all_ if m.at == "/"), None)
        disk = os.path.basename(os.path.realpath(self.system.sys / "dev/block" / root.device)) if root else ""
        try:
            kind = (self.system.sys / "class/block" / disk.partition("p")[0] / "device/type").read_text().strip()
        except OSError:
            kind = ""
        return {"id": "card", "kind": "card" if disk.startswith("mmcblk") and kind == "SD" else "disk", **_space("/")}

    def _power(self):
        """"low" when the Raspberry Pi says it doesn't get enough, None when it can't say."""
        for name in self.system.sys.glob("class/hwmon/*/name"):
            try:
                if name.read_text().strip() == "rpi_volt":
                    return "low" if (name.parent / "in0_lcrit_alarm").read_text().strip() == "1" else "ok"
            except OSError:
                pass
        return None

    # --- Folders ---------------------------------------------------------------------------------------------

    def folders(self, place, folder):
        if place == "card":
            if not folder:
                return self._on_card()
            at = self._card_folder(folder)
        else:
            at = self._place(place).at
        said = self._look("folders", at, folder)
        inner = [{**f, "folder": mounts.join(folder, f["name"]) if folder else f["name"]} for f in said["folders"]]
        return {"at": mounts.join(at, folder), "folders": inner, "more": said["more"]}

    def _on_card(self):
        found = []
        for top in CARD:
            try:
                inner = self._look("folders", "/", top)["folders"]
            except Problem:
                continue
            found += [{"name": f"/{top}/{f['name']}", "folder": f"{top}/{f['name']}", "closed": f["closed"]} for f in inner]
        found = [f for f in found if self._on_the_card(f["folder"])]
        found.sort(key=lambda f: f["folder"] != FIRST)
        return {"at": "/", "folders": found, "more": False}

    def _card_folder(self, folder):
        """Only what's in /srv and /home, and only what's on the card itself. Gives the place that it's in."""
        steps = folder.split("/")
        if len(steps) < 2 or steps[0] not in CARD:
            raise Problem("gone", "Only folders in /srv and /home are offered")
        if not self._on_the_card(folder):
            raise Problem("gone", "Something else is mounted there")
        return "/"

    def _on_the_card(self, folder):
        path = "/" + folder
        return not any(m.at != "/" and mounts.inside(path, m.at) for m in mounts.read(self.system.mountinfo))

    def _place(self, place):
        """What an ID from the list means now. It's looked up, never taken apart for a path."""
        all_ = mounts.read(self.system.mountinfo)
        by_path = {d.path: d for d in drives.read(self.system, all_)}
        for mount in mounts.for_videos(all_, self.system.view):
            if self._id(mount, by_path.get(os.path.realpath(mount.source))) == place:
                return mount
        raise Problem("gone", place)

    def _look(self, what, place, folder, *rest, timeout=20, **options):
        done, out, errors = self.system.run(sys.executable, "-I", str(LOOK), what, place, folder, *map(str, rest),
                                            timeout=timeout, **self.system.as_sanjuro(), **options)
        if not done:
            raise Problem("failed", errors)
        said = json.loads(out)
        if "why" in said:
            raise Problem(said["why"], mounts.join(place, folder))
        return said

    # --- Mounting a drive ------------------------------------------------------------------------------------

    def mount(self, place, read_only):
        """Mounts a drive, or mounts it again when read-only is to change. Gives the place it's at."""
        with self.changing:
            all_ = mounts.read(self.system.mountinfo)
            drive = next((d for d in drives.read(self.system, all_) if f"drive:{d.uuid}" == place), None)
            if not drive:
                raise Problem("gone", place)
            if not drive.readable:
                raise Problem("unreadable", place)
            if drive.twin:
                raise Problem("twin", place)
            lines = fstab.read(fstab.load(self.system))
            line = self._line(drive, lines)
            now = [m for m in all_ if m.at != str(self.system.view) and os.path.realpath(m.source) == drive.path]
            try:
                if now:
                    self._mount_again(drive, now, line, read_only)
                elif line and not line.ours:
                    # Someone wrote a line for it already, so it's mounted the way they want it.
                    self._checked(drive)
                    self._mount_line(drive, line)
                else:
                    at = line.at if line else str(self._free_name(drive, lines))
                    self._mount_new(drive, at, read_only)
            finally:
                self.settle()
            return {"place": place}

    def _checked(self, drive):
        if drives.state(drive).damaged:
            raise Problem("damaged", drive.path)
        if drive.kind.startswith("ext"):
            # It reads more than the first block does, such as whether the journal is there. Without the program, that's skipped.
            done, _, errors = self.system.run("dumpe2fs", "-h", drive.path, timeout=60)
            if not done and "isn't installed" not in errors:
                raise Problem("damaged", errors)

    def _mount_new(self, drive, at, read_only):
        self._checked(drive)
        read_only = read_only or drives.state(drive).only_read
        try:
            options = self._attach(drive, at, read_only)
        except Problem:
            _drop(at)
            raise
        # The line comes after, so that a drive which can't be mounted never gets one.
        try:
            fstab.put(self.system, drive.uuid, fstab.line(drive.uuid, at, drives.driver(drive.kind), options))
        except BaseException:
            self._detach(at)
            _drop(at)
            raise
        log.info("Mounted %s at %s", drive.path, at)

    def _mount_again(self, drive, now, line, read_only):
        if not line or not line.ours or [m.at for m in now] != [line.at]:
            if line and line.ours:
                raise Problem("busy", "It's mounted in another place too")
            return      # Someone else mounted it, so how it's mounted is theirs to say.
        mount = now[0]
        if mount.read_only == read_only:
            return
        if not read_only and drives.state(drive).only_read:
            raise Problem("only-read", drive.path)
        kind = drives.driver(drive.kind)
        before = fstab.load(self.system)
        # Sanjuro's folder first: the drive can't be let go of while that's there.
        self._let_go()
        self._detach(line.at)
        try:
            options = self._attach(drive, line.at, read_only, fall_back=False)
            fstab.put(self.system, drive.uuid, fstab.line(drive.uuid, line.at, kind, options))
        except BaseException:
            # As it was. The line that's still there says how.
            log.warning("%s couldn't be mounted another way, and goes back", drive.path)
            if any(m.at == line.at for m in mounts.read(self.system.mountinfo)):
                self._detach(line.at)
            fstab.restore(self.system, before)
            self._attach(drive, line.at, mount.read_only)
            raise
        log.info("%s is now mounted %s", line.at, "read-only" if read_only else "for writing too")

    def _attach(self, drive, at, read_only, fall_back=True):
        """Mounts it, and gives the options that worked."""
        os.makedirs(at, mode=0o755, exist_ok=True)
        owner = self.system.owner()
        options = drives.options(drive.kind, read_only, owner)
        done, _, errors = self._mount_it(drive, at, options)
        if not done and not read_only and fall_back and drive.kind == "ntfs":
            # Linux won't write to one that wasn't closed properly, but reading is safe.
            log.info("%s can only be read: %s", drive.path, errors)
            options = drives.options(drive.kind, True, owner)
            done, _, errors = self._mount_it(drive, at, options)
        if not done:
            log.warning("%s can't be mounted: %s", drive.path, errors)
            raise Problem("gone" if not os.path.exists(drive.path) else "busy" if "already mounted" in errors
                          else "damaged", errors)
        return options

    def _mount_it(self, drive, at, options):
        return self.system.run("mount", "-t", drives.driver(drive.kind), "-o", ",".join(options), drive.path, at)

    def _mount_line(self, drive, line):
        os.makedirs(line.at, mode=0o755, exist_ok=True)
        done, _, errors = self.system.run("mount", "-T", str(self.system.fstab), line.at)
        if not done:
            raise Problem("damaged", errors)
        # With "nofail" in the line, it says nothing when it can't find the drive.
        if not any(m.at == line.at for m in mounts.read(self.system.mountinfo)):
            raise Problem("gone", line.at)

    def _detach(self, at):
        # What's reading from it gets a moment to finish.
        for wait in (0.2, 0.5, 1, 0):
            done, _, errors = self.system.run("umount", at)
            if done:
                return
            time.sleep(wait)
        raise Problem("busy", errors)

    @staticmethod
    def _line(drive, lines):
        def names(line):
            return line.source in drive.names or (
                line.source.startswith("/dev/") and os.path.realpath(line.source) == drive.path)
        # One with the drive's own ID comes before one with a label, wherever they are in the file.
        by_id = ("UUID=", "PARTUUID=", "/dev/disk/by-uuid/", "/dev/disk/by-partuuid/")
        return min(filter(names, lines), key=lambda entry: not entry.source.startswith(by_id), default=None)

    def _free_name(self, drive, lines):
        name, taken = drives.folder_name(drive.label), {entry.at for entry in lines}
        for number in range(1, 1000):
            at = self.system.media / (name if number == 1 else f"{name}-{number}")
            if str(at) not in taken and _empty(at):
                return at
        raise Problem("failed", "Every name in /media is taken")

    # --- The chosen folder -----------------------------------------------------------------------------------

    def use(self, place, folder):
        """Remembers a folder, and shows it to Sanjuro."""
        with self.changing:
            if place == "card":
                self._card_folder(folder)
                self._look("folders", "/", folder)
                chosen = {"kind": "card", "folder": folder}
            else:
                mount = self._place(place)
                self._look("folders", mount.at, folder)
                if place.startswith("drive:"):
                    drive = next(d for d in drives.read(self.system, mounts.read(self.system.mountinfo))
                                 if f"drive:{d.uuid}" == place)
                    # Where it is on the drive, however the drive is mounted.
                    inside = mounts.join(mount.root, folder).strip("/")
                    chosen = {"kind": "drive", "uuid": drive.uuid, "name": drive.label, "usb": drive.usb,
                              "size": drive.size, "folder": inside, "at": mounts.join(mount.at, folder)}
                else:
                    chosen = {"kind": "elsewhere" if mount.elsewhere else "other", "mounted": mount.at,
                              "from": mount.source, "root": mount.root, "folder": folder}
            before = self._remembered()
            self._remember(chosen)
            if not self.settle():
                self._remember(before)
                self.settle()
                raise Problem("failed", "The folder couldn't be shown to Sanjuro")
            return {}

    def chosen(self, all_, connected):
        chosen = self._remembered()
        if not chosen:
            return None
        found = self._find(chosen, all_, connected)
        now = self._now(all_)
        said = {key: chosen.get(key) for key in ("kind", "name", "usb", "size", "from")}
        if found:
            mount, folder = found
            at = mounts.join(mount.at, folder)
            drive = next((d for d in connected if d.path == os.path.realpath(mount.source)), None)
            place = "card" if chosen["kind"] == "card" else self._id(mount, drive)
        else:
            place, folder = None, chosen["folder"]
            at = "/" + folder if chosen["kind"] == "card" else chosen.get("at") or mounts.join(chosen["mounted"], folder)
        return {**said, "place": place, "folder": folder, "at": at,
                "available": bool(found and now and self._same(now, *found))}

    def _remembered(self):
        try:
            return json.loads(self.system.remembered.read_text("utf-8"))
        except (FileNotFoundError, ValueError):
            return None

    def _remember(self, chosen):
        files.replace(*files.write(self.system.remembered, json.dumps(chosen), 0o600))

    def _find(self, chosen, all_, connected):
        """The mount that has the chosen folder now, and the folder in it. Something else at the same place isn't it."""
        if chosen["kind"] == "card":
            root = next((m for m in all_ if m.at == "/"), None)
            return (root, chosen["folder"]) if root and self._on_the_card(chosen["folder"]) else None
        all_ = mounts.for_videos(all_, self.system.view)
        if chosen["kind"] == "drive":
            paths = {d.path for d in connected if d.uuid == chosen["uuid"] and not d.twin}
            wanted = "/" + chosen["folder"]
            for mount in all_:
                if os.path.realpath(mount.source) in paths and mounts.inside(wanted, mount.root):
                    return mount, wanted[len(mount.root.rstrip("/")):].strip("/")
            return None
        for mount in all_:
            if (mount.at, mount.source, mount.root) == (chosen["mounted"], chosen["from"], chosen["root"]):
                return mount, chosen["folder"]
        return None

    def _now(self, all_):
        return next((m for m in all_ if m.at == str(self.system.view)), None)

    @staticmethod
    def _same(now, mount, folder):
        return now.device == mount.device and now.root == mounts.join(mount.root, folder)

    def settle(self):
        """Makes what Sanjuro sees match what was chosen: that folder, or an empty one. True when the folder is there."""
        with self.changing:
            chosen = self._remembered()
            all_ = mounts.read(self.system.mountinfo)
            found = self._find(chosen, all_, drives.read(self.system, all_)) if chosen else None
            now = self._now(all_)
            if now and found and self._same(now, *found):
                return True
            if now:
                self._let_go()
            if not found:
                return False
            try:
                self._show(*found)
            except (Problem, OSError) as problem:
                log.warning("Sanjuro can't have the folder now: %s", problem)
                return False
            return True

    def _let_go(self):
        # Lazily: a video that's playing doesn't keep the folder there.
        for _ in range(10):
            if not self._now(mounts.read(self.system.mountinfo)):
                return
            self.system.run("umount", "--lazy", str(self.system.view))
        raise Problem("busy", str(self.system.view))

    def _show(self, mount, folder):
        here, there = socket.socketpair()
        with here, there:
            here.settimeout(5)
            self._look("open", mount.at, folder, there.fileno(), pass_fds=(there.fileno(),))
            _, (fd, *_), _, _ = socket.recv_fds(here, 16, 1)
        try:
            # Any program of Sanjuro's user could have meddled with that one, so what it gave is checked.
            if os.readlink(f"/proc/self/fd/{fd}") != mounts.join(mount.at, folder):
                raise Problem("gone", "It's another folder now")
            done, _, errors = self.system.run("mount", "--no-canonicalize", "--bind", "-o", "ro,nosuid,nodev,noexec",
                                              f"/proc/self/fd/{fd}", str(self.system.view), pass_fds=(fd,))
        finally:
            os.close(fd)
        if not done:
            self._let_go()
            raise Problem("failed", errors)
        now = self._now(mounts.read(self.system.mountinfo))
        if not now or not now.read_only or not self._same(now, mount, folder):
            self._let_go()
            raise Problem("failed", "Something else was mounted")
        log.info("Sanjuro has %s", mounts.join(mount.at, folder))

    # --- Watching --------------------------------------------------------------------------------------------

    def watch(self, stop):
        """Follows what's mounted, by whomever, and mounts our drives when systemd couldn't."""
        connected, steady = None, True
        with open(self.system.mountinfo, encoding="utf-8", errors="surrogateescape") as file:
            poll = select.poll()
            poll.register(file, select.POLLPRI | select.POLLERR)
            while not stop.is_set():
                changed = poll.poll(5000)
                try:
                    now = _connected()
                    if now != connected:
                        connected, steady = now, False
                    elif not steady:
                        # A moment later, as systemd mounts most of them by itself.
                        steady = True
                        self.recover()
                    if changed or time.monotonic() >= self.next_try:
                        self.next_try = time.monotonic() + 30
                        self.settle()
                except Exception:
                    log.exception("Something went wrong while watching")
                    stop.wait(5)

    def recover(self):
        """Mounts the drives that have a line of ours and aren't mounted, such as one that can only be read now."""
        with self.changing:
            all_ = mounts.read(self.system.mountinfo)
            used = {os.path.realpath(m.source) for m in all_}
            lines = fstab.read(fstab.load(self.system))
            for drive in drives.read(self.system, all_):
                line = self._line(drive, lines)
                if not line or not line.ours or drive.path in used or drive.twin or not drive.readable:
                    continue
                try:
                    self._checked(drive)
                    self._attach(drive, line.at, "ro" in line.options or drives.state(drive).only_read)
                except Problem as problem:
                    log.warning("%s couldn't be mounted: %s", drive.path, problem)
            self.settle()

    # --- The time zone ---------------------------------------------------------------------------------------

    @staticmethod
    def _zone():
        path = os.path.realpath("/etc/localtime")
        return path.partition("/zoneinfo/")[2] or None

    def zone(self, zone):
        if zone not in zoneinfo.available_timezones():
            raise Problem("unknown-zone")
        done, _, errors = self.system.run("timedatectl", "set-timezone", zone, timeout=30)
        if not done:
            raise Problem("failed", errors)
        return {}


def _connected():
    try:
        return Path("/proc/partitions").read_text()
    except OSError:
        return ""


def _space(at):
    space = os.statvfs(at)
    return {"size": space.f_blocks * space.f_frsize, "free": space.f_bavail * space.f_frsize}


def _sendable(*texts):
    try:
        return bool("".join(texts).encode())
    except UnicodeEncodeError:
        return False


def _empty(path):
    """Nothing's there, or an empty folder. A link is something."""
    try:
        return stat.S_ISDIR(os.lstat(path).st_mode) and not os.listdir(path)
    except FileNotFoundError:
        return True


def _drop(at):
    try:
        os.rmdir(at)
    except OSError:
        pass
