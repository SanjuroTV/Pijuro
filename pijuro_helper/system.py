"""Where things are on the system, and how its programs are run. Tests give the helper another one of these."""
import contextlib
import logging
import os
import pwd
import subprocess
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("pijuro")


class Problem(Exception):
    """What was asked can't be done. `why` is one of a few fixed words, which Sanjuro has its own sentences for."""

    def __init__(self, why, detail=""):
        super().__init__(f"{why}: {detail}" if detail else why)
        self.why = why


@dataclass
class System:
    fstab: Path = Path("/etc/fstab")
    media: Path = Path("/media")
    # Where Sanjuro finds its videos: the chosen folder is mounted here, read-only.
    view: Path = Path("/var/lib/pijuro/videos")
    remembered: Path = Path("/var/lib/pijuro/chosen.json")
    mountinfo: Path = Path("/proc/self/mountinfo")
    sys: Path = Path("/sys")
    user: str = "sanjuro"
    # The kinds of block device that can hold videos. Tests add "loop", for disk images.
    kinds: tuple = ("disk", "part", "crypt", "lvm")

    def run(self, *args, timeout=90, **options):
        """Runs a program, and gives (whether it worked, what it wrote, its errors)."""
        env = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C.UTF-8"}
        try:
            process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, env=env, cwd="/", **options)
        except FileNotFoundError:
            return False, b"", f"{args[0]} isn't installed"
        try:
            out, errors = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            # Only for a moment: a program that's stuck on a drive or a network folder may not even end when it's killed.
            with contextlib.suppress(subprocess.TimeoutExpired):
                process.wait(timeout=2)
            raise Problem("slow", args[0]) from None
        return process.returncode == 0, out, errors.decode("utf-8", "replace").strip()

    def account(self):
        return pwd.getpwnam(self.user)

    def as_sanjuro(self):
        """What makes a program run with Sanjuro's rights and no others."""
        user = self.account()
        return {"user": user.pw_uid, "group": user.pw_gid, "extra_groups": os.getgrouplist(user.pw_name, user.pw_gid)}

    def owner(self):
        """Whose files are on a drive that doesn't remember that: the Pi's own user, the first one that was made."""
        people = [u for u in pwd.getpwall() if 1000 <= u.pw_uid < 60000]
        if not people:
            return 0, 0
        first = min(people, key=lambda u: u.pw_uid)
        return first.pw_uid, first.pw_gid

    def reload(self):
        """systemd makes its units from /etc/fstab, and has to be told that it changed."""
        if Path("/run/systemd/system").is_dir():
            done, _, errors = self.run("systemctl", "daemon-reload")
            if not done:
                log.warning("systemd didn't read /etc/fstab again: %s", errors)


def write(path, text, mode):
    """Replaces a file in one step, so that a power cut leaves the old one or the new one."""
    path = Path(os.path.realpath(path))
    new = path.with_name(path.name + ".pijuro-new")
    new.unlink(missing_ok=True)
    fd = os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape", newline="") as file:
        os.fchmod(fd, mode)
        file.write(text)
        file.flush()
        os.fsync(fd)
    return new, path


def replace(new, path):
    os.replace(new, path)
    folder = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(folder)
    finally:
        os.close(folder)
