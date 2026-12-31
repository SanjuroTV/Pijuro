import logging
import os
import signal
import socket
import sys
import threading

from .keeper import Keeper
from .server import Server


def ready():
    """Tells systemd that Sanjuro can start."""
    where = os.environ.get("NOTIFY_SOCKET")
    if where:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as to:
            to.sendto(b"READY=1", "\0" + where[1:] if where.startswith("@") else where)


def main():
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    keeper = Keeper()
    if keeper.system.view.is_symlink():
        # Mounting there would cover up whatever it leads to.
        keeper.system.view.unlink()
    keeper.system.view.mkdir(parents=True, exist_ok=True)
    try:
        keeper.settle()
    except Exception:
        # It still answers, so that the page can say what's there.
        logging.exception("The chosen folder couldn't be checked")
    user = keeper.system.account()
    server = Server(sys.argv[1] if len(sys.argv) > 1 else "/run/pijuro/helper.sock", keeper, user.pw_uid, user.pw_gid)
    stop = threading.Event()
    threading.Thread(target=keeper.watch, args=(stop,), daemon=True).start()

    def end(*_):
        stop.set()
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, end)
    signal.signal(signal.SIGINT, end)
    ready()
    server.serve_forever()
