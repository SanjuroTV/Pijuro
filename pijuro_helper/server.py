"""The socket. One question at a time on each connection: a line of JSON, and a line back."""
import json
import logging
import os
import socket
import socketserver
import struct
import threading

from .system import Problem

log = logging.getLogger("pijuro")
LONGEST = 16 * 1024
# What can be asked, and what goes with it. Nothing else is taken.
QUESTIONS = {
    "places": {},
    "folders": {"place": str, "folder": str},
    "mount": {"place": str, "read_only": bool},
    "use": {"place": str, "folder": str},
    "zone": {"zone": str},
}


def answer(keeper, line):
    try:
        ask, given = understand(line)
        return {"ok": True, **getattr(keeper, ask)(**given)}
    except Problem as problem:
        log.info("Not done, %s", ascii(str(problem)))
        return {"ok": False, "why": problem.why}
    except Exception:
        log.exception("Something went wrong")
        return {"ok": False, "why": "failed"}


def understand(line):
    try:
        given = json.loads(line)
    except (ValueError, RecursionError):
        raise Problem("not-understood") from None
    if not isinstance(given, dict):
        raise Problem("not-understood")
    ask = given.pop("ask", None)
    wanted = QUESTIONS.get(ask) if isinstance(ask, str) else None
    if wanted is None or given.keys() != wanted.keys():
        raise Problem("not-understood")
    if any(type(given[key]) is not kind for key, kind in wanted.items()):
        raise Problem("not-understood")
    for text in (value for value in given.values() if isinstance(value, str)):
        try:
            if len(text.encode()) > 4096 or any(ord(c) < 32 or ord(c) == 127 for c in text):
                raise Problem("not-understood")
        except UnicodeEncodeError:
            raise Problem("not-understood") from None
    folder = given.get("folder", "")
    if folder and any(step in ("", ".", "..") for step in folder.split("/")):
        raise Problem("not-understood")
    return ask, given


class Handler(socketserver.StreamRequestHandler):
    timeout = 10

    def handle(self):
        server = self.server
        if not server.places.acquire(blocking=False):
            return
        try:
            line = self.rfile.readline(LONGEST + 1)
            if not line.endswith(b"\n") or len(line) > LONGEST:
                said = {"ok": False, "why": "not-understood"}
            else:
                said = answer(server.keeper, line)
            self.wfile.write(json.dumps(said).encode() + b"\n")
        except OSError:
            pass    # Whoever asked has gone.
        finally:
            server.places.release()


class Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True

    def __init__(self, path, keeper, uid, gid):
        self.keeper, self.uid = keeper, uid
        # So that nobody can keep it busy without end.
        self.places = threading.BoundedSemaphore(16)
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        old = os.umask(0o177)
        try:
            super().__init__(str(path), Handler)
        finally:
            os.umask(old)
        os.chown(path, uid, gid)

    def verify_request(self, request, address):
        if not hasattr(socket, "SO_PEERCRED"):
            return True
        said = request.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
        return struct.unpack("3i", said)[1] in (0, self.uid)

    def handle_error(self, request, address):
        log.exception("A question couldn't be answered")
