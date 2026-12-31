"""Looks into folders, in a process of its own that has Sanjuro's rights and no others.

So it can't see more than Sanjuro may, and a network folder that has stopped answering holds up nothing but this. The
helper runs it as `python3 -I look.py WHAT PLACE FOLDER [FD]`, and it writes one line of JSON."""
import errno
import json
import os
import socket
import sys

MOST = 2000
HIDDEN = {"lost+found", "$RECYCLE.BIN", "System Volume Information"}
O_PATH = getattr(os, "O_PATH", os.O_RDONLY)


def enter(place, folder, last=os.O_RDONLY):
    """Opens a folder one step at a time. A link on the way isn't followed, so it can't lead out of the place."""
    steps = [s for s in folder.split("/") if s]
    fd = os.open(place, (O_PATH if steps else last) | os.O_DIRECTORY)
    for i, step in enumerate(steps):
        flags = (last if i == len(steps) - 1 else O_PATH) | os.O_DIRECTORY | os.O_NOFOLLOW
        try:
            inner = os.open(step, flags, dir_fd=fd)
        finally:
            os.close(fd)
        fd = inner
    return fd


def folders(fd):
    """The folders in one, and whether Sanjuro may open them. Links are left out, as scans don't follow them."""
    found = []
    with os.scandir(fd) as entries:
        for entry in entries:
            if entry.name.startswith(".") or entry.name in HIDDEN:
                continue
            try:
                entry.name.encode()
                if not entry.is_dir(follow_symlinks=False):
                    continue
            except (OSError, UnicodeEncodeError):
                continue
            found.append({"name": entry.name, "closed": not os.access(entry.name, os.R_OK | os.X_OK, dir_fd=fd)})
    found.sort(key=lambda f: f["name"].casefold())
    return {"folders": found[:MOST], "more": len(found) > MOST}


def look(what, place, folder, *rest):
    fd = enter(place, folder)
    if not os.access(".", os.R_OK | os.X_OK, dir_fd=fd):
        return {"why": "closed"}
    if what == "space":
        space = os.fstatvfs(fd)
        return {"size": space.f_blocks * space.f_frsize, "free": space.f_bavail * space.f_frsize}
    if what == "folders":
        return folders(fd)
    if what == "open":
        # The helper gets the open folder itself, not its name, which could mean another folder by then.
        with socket.socket(fileno=int(rest[0])) as helper:
            socket.send_fds(helper, [b"."], [fd])
        return {}
    raise ValueError(what)


def main(args):
    try:
        said = look(*args)
    except OSError as error:
        said = {"why": "closed" if error.errno in (errno.EACCES, errno.EPERM) else "gone"}
    print(json.dumps(said))


if __name__ == "__main__":
    main(sys.argv[1:])
