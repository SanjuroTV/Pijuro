"""The packages, installed on a Debian with systemd (`bin/dev test-package`). A stand-in for Sanjuro says what it finds there."""
import json
import os
import subprocess
import time
import uuid

import pytest

IMAGE, FOLDER = os.environ.get("PIJURO_TEST_IMAGE"), os.environ.get("PIJURO_TEST_PACKAGES")
pytestmark = pytest.mark.skipif(not IMAGE, reason="bin/dev test-package runs these")
HERE = os.path.dirname(os.path.abspath(__file__))
ASK = """import json,socket,sys
s=socket.socket(socket.AF_UNIX); s.connect("/run/pijuro/helper.sock"); s.sendall(sys.argv[1].encode()+b"\\n"); print(s.makefile().readline())"""


def docker(*args, check=True, timeout=300, given=None):
    done = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout, input=given)
    assert not check or done.returncode == 0, done.stdout + done.stderr
    return done.stdout.strip()


def until(look, seconds=60):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if found := look():
            return found
        time.sleep(0.5)
    raise AssertionError("It didn't happen")


class Pi:
    def __init__(self):
        self.name = f"pijuro-test-{uuid.uuid4().hex[:8]}"
        docker("run", "--detach", "--privileged", "--name", self.name, "--tmpfs", "/run", "--tmpfs", "/tmp", "--volume", f"{FOLDER}:/packages:ro",
               "--volume", f"{HERE}/release.py:/release.py:ro", IMAGE)
        until(lambda: docker("exec", self.name, "systemctl", "is-system-running", check=False) in ("running", "degraded"))

        # As systemd does on a real computer, but not in a container: what's mounted later is passed on to services that run.
        self.run("mount", "--make-rshared", "/")

    def run(self, *command, check=True):
        return docker("exec", self.name, *command, check=check)

    def sh(self, text, check=True, given=None):
        """`given` is what it reads."""
        if given is not None:
            return docker("exec", "--interactive", self.name, "sh", "-c", text, check=check, given=given)
        return self.run("sh", "-c", text, check=check)

    def remove(self):
        print(self.sh("journalctl --no-pager --output=cat --unit sanjuro --unit pijuro-helper | tail -60", check=False))
        docker("rm", "--force", "--volumes", self.name)

    def install(self):
        """As on the image, but Sanjuro is the stand-in."""
        self.sh("systemd-run --quiet --unit=releases python3 /release.py 8099")
        self.sh("mkdir -p /etc/default; echo 'SANJURO_RELEASES=http://127.0.0.1:8099\nSANJURO_MINE=1' > /etc/default/sanjuro")
        self.sh("DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends -o Dpkg::Options::=--force-confold /packages/*.deb")

    def look(self):
        try:
            return json.loads(self.run("curl", "--silent", "--max-time", "5", "http://localhost/", check=False))
        except ValueError:
            return None

    def ask(self, **question):
        return json.loads(self.run("setpriv", "--reuid=sanjuro", "--regid=sanjuro", "--clear-groups", "python3", "-c", ASK, json.dumps(question)))


@pytest.fixture(scope="module")
def pi():
    pi = Pi()
    try:
        pi.install()
        yield pi
    finally:
        pi.remove()


def test_sanjuro_runs_with_its_own_user_and_settings(pi):
    said = until(pi.look)
    env = said["env"]
    assert said["uid"] == int(pi.run("id", "-u", "sanjuro")) != 0
    assert env["SANJURO_MINE"] == "1" and env["SANJURO_HELPER"] == "/run/pijuro/helper.sock" and env["SANJURO_LAUNCHER_PACKAGE"]
    assert "TZ" not in env and "SANJURO_SLOW_STORAGE" not in env  # this isn't a memory card
    assert said["writes"] == {"/var/lib/pijuro/videos": False, "/etc": False, "/usr/lib/pijuro": False, "/var/lib/sanjuro": True}
    assert said["sees"] == {"/media": False, "/mnt": False, "/srv": False, "/home": False}
    assert pi.run("stat", "-c", "%U %a", "/var/lib/sanjuro") == "sanjuro 700"
    for unit in ("sanjuro", "pijuro-helper"):
        assert pi.run("systemctl", "is-enabled", unit) == "enabled"


def test_it_gets_the_chosen_folder_while_it_runs(pi):
    until(pi.look)
    pi.sh("echo x > /srv/videos/film.mp4")
    assert pi.look()["videos"] == []
    assert pi.ask(ask="folders", place="card", folder="")["folders"][0] == {"name": "/srv/videos", "folder": "srv/videos", "closed": False}
    assert pi.ask(ask="use", place="card", folder="srv/videos")["ok"]
    said = pi.look()
    assert said["videos"] == ["film.mp4"] and not said["writes"]["/var/lib/pijuro/videos"]


def test_the_time_zone_can_be_set(pi):
    assert pi.ask(ask="zone", zone="Europe/Paris") == {"ok": True}
    assert os.path.basename(pi.run("readlink", "/etc/localtime")) == "Paris"


def test_the_command(pi):
    until(pi.look)
    uid = pi.run("id", "-u", "sanjuro")
    assert pi.run("sanjuro", "users", "list") == f"flask users list {uid} /var/lib/sanjuro 1"
    refused = pi.sh("setpriv --reuid=nobody --clear-groups sanjuro users list 2>&1", check=False)
    assert "sudo sanjuro users list" in refused


def test_it_starts_again_whatever_happens(pi):
    until(pi.look)
    before = pi.run("systemctl", "show", "--property=MainPID", "--value", "sanjuro")
    pi.run("pkill", "-KILL", "-f", "sanjuro.start web")
    until(lambda: pi.run("systemctl", "show", "--property=MainPID", "--value", "sanjuro") not in (before, "0") and pi.look())
    assert pi.look()["videos"] == ["film.mp4"]


def test_a_memory_card_is_known(pi):
    """With a stand-in for what the system says of the disk, as no container has a card."""
    pi.sh("sed 's#/sys/dev/block/[^ ]*) ||#/tmp/disk ||#; s#^exec .*#echo slow=${SANJURO_SLOW_STORAGE-unset}#' /usr/lib/pijuro/bin/start-sanjuro > /tmp/start")
    pi.sh("sed -i 's#disk=/sys/dev/block/.*#disk=/tmp/disk/part#' /tmp/start; mkdir -p /tmp/disk/part /tmp/disk/device; touch /tmp/disk/part/partition")
    run = "SANJURO_DATA_DIR=/var/lib/sanjuro sh /tmp/start"
    for kind, slow in (("SD", "slow=1"), ("MMC", "slow=unset")):
        pi.sh(f"echo {kind} > /tmp/disk/device/type")
        assert pi.sh(run) == slow
    pi.sh("echo SD > /tmp/disk/device/type")
    assert pi.sh(f"SANJURO_SLOW_STORAGE=0 {run}") == "slow=0"


def test_a_newer_package_leaves_sanjuro_running(pi):
    until(pi.look)
    pid = lambda unit: pi.run("systemctl", "show", "--property=MainPID", "--value", unit)  # noqa: E731
    sanjuro, helper = pid("sanjuro"), pid("pijuro-helper")
    # The same package under a higher version.
    pi.sh("dpkg-deb -R /packages/pijuro_0.0_all.deb /tmp/newer && sed -i 's/^Version: .*/Version: 0.1/' /tmp/newer/DEBIAN/control && dpkg-deb --build /tmp/newer /tmp/newer.deb && dpkg -i --force-confold /tmp/newer.deb")
    assert pid("sanjuro") == sanjuro and pid("pijuro-helper") not in (helper, "0")
    assert "SANJURO_MINE=1" in pi.run("cat", "/etc/default/sanjuro") and pi.look()["videos"] == ["film.mp4"]
    # Someone who turned it off keeps it off.
    pi.run("systemctl", "disable", "sanjuro")
    pi.sh("sed -i 's/^Version: .*/Version: 0.2/' /tmp/newer/DEBIAN/control && dpkg-deb --build /tmp/newer /tmp/newer.deb && dpkg -i --force-confold /tmp/newer.deb")
    assert pi.run("systemctl", "is-enabled", "sanjuro", check=False) == "disabled"


def test_removing_it_keeps_the_library_and_the_videos(pi):
    said = pi.sh("apt-get purge -y pijuro 2>&1")
    assert "still in /var/lib/sanjuro" in said
    assert pi.sh("ls /srv/videos; test -d /var/lib/sanjuro/app && echo kept; ls -d /usr/lib/pijuro /var/lib/pijuro /etc/default/sanjuro 2>/dev/null", check=False) == "film.mp4\nkept"
    assert pi.run("systemctl", "is-active", "sanjuro", check=False) in ("inactive", "unknown")
