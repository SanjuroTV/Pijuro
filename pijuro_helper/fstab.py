"""The lines in /etc/fstab that bring drives back after a restart. Only lines with our mark are ever changed."""
import os
import re
from dataclasses import dataclass

from . import system as files
from .mounts import plain
from .system import Problem

# mount and systemd both leave options alone that start with "x-", so the mark can't get lost from its line.
MARK = "x-pijuro"


@dataclass(frozen=True)
class Line:
    number: int
    source: str
    at: str
    kind: str
    options: tuple

    @property
    def ours(self):
        return MARK in self.options

    @property
    def by_itself(self):
        return "noauto" not in self.options


def load(system):
    with open(system.fstab, encoding="utf-8", errors="surrogateescape", newline="") as file:
        return file.read()


def read(text):
    lines = []
    for number, line in enumerate(text.splitlines()):
        fields = line.split()
        if len(fields) < 3 or fields[0].startswith("#"):
            continue
        options = tuple(fields[3].split(",")) if len(fields) > 3 else ()
        source = re.sub(r'^(\w+)="(.*)"$', r"\1=\2", plain(fields[0]))
        lines.append(Line(number, source, plain(fields[1]), fields[2], options))
    return lines


def written(value):
    r"""As the file wants it: \040 for a space."""
    return re.sub(r"[\s\\#]", lambda m: "".join(f"\\{b:03o}" for b in m[0].encode()), value)


def line(uuid, at, kind, options):
    # The drive's own unit wants the mount, which mounts it again when it's plugged back in.
    device = "dev-disk-by\\x2duuid-" + uuid.replace("-", "\\x2d") + ".device"
    all_ = [*options, "nofail", "x-systemd.device-timeout=5s", f"x-systemd.wanted-by={written(device)}", MARK]
    return f"UUID={uuid} {written(at)} {kind} {','.join(all_)} 0 0"


def put(system, uuid, new):
    """Puts our line for a drive in the file, in place of the one it had. None takes it out."""
    before = load(system)
    lines = before.splitlines(keepends=True)
    old = [entry.number for entry in read(before) if entry.ours and entry.source == f"UUID={uuid}"]
    for number in reversed(old):
        del lines[number]
    if new:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += "\n"
        lines.insert(old[0] if old else len(lines), new + "\n")
    restore(system, "".join(lines))
    return before


def restore(system, text):
    """Takes the text as the whole file, once it's been checked: a broken one could keep the Pi from starting."""
    if text == load(system):
        return
    new, path = files.write(system.fstab, text, os.stat(system.fstab).st_mode & 0o777)
    try:
        # Mistakes in other lines aren't ours to mend, and were there before.
        if mistakes(system, new) > mistakes(system, path):
            raise Problem("failed", "The new /etc/fstab would have a mistake")
        files.replace(new, path)
    finally:
        new.unlink(missing_ok=True)
    system.reload()


def mistakes(system, path):
    """How many lines can't be understood. A drive that isn't connected is called an error too, but isn't counted."""
    _, out, errors = system.run("findmnt", "--verify", "--tab-file", str(path), timeout=20)
    said = out.decode("utf-8", "replace") + errors
    if not said:
        raise Problem("failed", "/etc/fstab couldn't be checked")
    return len(re.findall(r"parse error at line \d+", said))
