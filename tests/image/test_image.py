"""The image, as it's written to a card (`bin/dev test-image`). Its system is started in a container, where Sanjuro installs itself from its real
release. What only a Raspberry Pi has isn't tried here: its start, its Wi-Fi and Imager's settings."""
import hashlib
import json
import lzma
import os
import subprocess
import time
import urllib.parse
import uuid
from pathlib import Path

import pytest

FOLDER = os.environ.get("PIJURO_TEST_FOLDER")
ADDRESS = os.environ.get("PIJURO_TEST_ADDRESS")  # where the image will be published, when it will be
pytestmark = pytest.mark.skipif(not FOLDER, reason="bin/dev test-image runs these")
HERE = Path(__file__).resolve().parent


def docker(*args, check=True, timeout=600):
    done = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)
    assert not check or done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]
    return done.stdout.strip()


@pytest.fixture(scope="module")
def image():
    return Path(FOLDER, "pijuro.img.xz")


@pytest.fixture(scope="module")
def system(image):
    """What's on the image, as a Docker image."""
    name = f"pijuro-test-{uuid.uuid4().hex[:8]}"
    docker("build", "--quiet", "--tag", "pijuro-unpack:dev", str(HERE))
    unpack = subprocess.Popen(["docker", "run", "--rm", "--privileged", "--volume", f"{image.parent}:/images:ro", "--volume", f"{HERE}/unpack:/unpack:ro",
                               "pijuro-unpack:dev", "/unpack", f"/images/{image.name}"], stdout=subprocess.PIPE)
    subprocess.run(["docker", "import", "--change", 'CMD ["/sbin/init"]', "--change", "STOPSIGNAL SIGRTMIN+3", "-", name], stdin=unpack.stdout, check=True,
                   capture_output=True)
    assert unpack.wait() == 0
    yield name
    docker("rmi", "--force", name, check=False)


@pytest.fixture(scope="module")
def look(system):
    """Runs something on the system as it is on the card, before it was ever started."""
    return lambda text: docker("run", "--rm", "--network", "none", "--entrypoint", "sh", system, "-c", text)


def test_nobody_can_sign_in_before_a_user_is_made(look):
    passwords = dict(line.split(":")[:2] for line in look("cat /etc/shadow").splitlines())
    assert "root" in passwords and all(password[:1] in ("!", "*") for password in passwords.values())
    assert look("find /etc/ssh/ssh_host_* /root/.ssh /home/*/.ssh -type f 2>/dev/null || true") == ""
    assert look("systemctl is-enabled ssh || true") == "disabled"
    assert "rw" not in look("cat /boot/firmware/cmdline.txt").split()  # see the last test


def test_nothing_on_it_is_from_where_it_was_made(look):
    assert look("cat /etc/machine-id") == "uninitialized"
    assert look("ls -A /var/lib/sanjuro /var/lib/pijuro 2>/dev/null | grep -v : || true") == ""  # no secret key, no library
    assert look("ls -A /var/tmp /srv/videos | grep -v : || true") == ""


def test_what_we_add(look, image):
    version = json.loads((image.parent / "pijuro.rpi-imager-manifest").read_text())["os_list"][0]["name"].removeprefix("Pijuro ")
    assert look("cat /hostname-on-the-image") == "pijuro"
    assert look("readlink -f /etc/localtime").endswith("UTC")
    assert look("systemctl is-enabled sanjuro pijuro-helper avahi-daemon").split() == ["enabled"] * 3
    installed = dict(line.split() for line in look("dpkg-query -W -f '${Package} ${Version}\\n'").splitlines())
    assert installed["sanjuro-launcher"] and installed["pijuro"] == version and installed["python3"].startswith("3.13")
    assert look("dpkg --audit; dpkg --verify pijuro sanjuro-launcher") == ""
    assert "sanjurotv.github.io/Pijuro" in look("cat /etc/apt/sources.list.d/pijuro.sources")
    assert look("head -1 /etc/rpi-issue").startswith(f"Pijuro {version}")


def test_its_source_packages_are_listed(look, image):
    """What `image/sources` gets, and is published beside the image."""
    listed = set((image.parent / image.name.replace(".img.xz", ".sources")).read_text().splitlines())
    assert set(look("dpkg-query -W -f '${source:Package} ${source:Version}\\n'").splitlines()) <= listed
    assert all(len(line.split()) == 2 for line in listed)


def test_imagers_file(image):
    said = json.loads(next(Path(FOLDER).glob("*.rpi-imager-manifest")).read_text())
    details = said["os_list"][0]
    # Imager shows no other devices than these, and lists the image only for those with a tag in common.
    assert said["imager"]["devices"] and all(set(device["tags"]) & set(details["devices"]) for device in said["imager"]["devices"])
    if ADDRESS:
        assert details["url"] == f"{ADDRESS}/{image.name}" and details["icon"].startswith("https://")
    else:
        assert Path(urllib.parse.unquote(urllib.parse.urlparse(details["url"]).path)).name == image.name
    assert details["init_format"] == "cloudinit-rpi" and details["image_download_size"] == image.stat().st_size
    with image.open("rb") as file:
        assert hashlib.file_digest(file, "sha256").hexdigest() == details["image_download_sha256"]


def test_its_hash_is_of_what_dd_writes(image):
    """The README unpacks the download straight into `pijuro.img`, which the published hash names."""
    with lzma.open(image) as file:
        unpacked = hashlib.file_digest(file, "sha256").hexdigest()
    assert (image.parent / image.name.replace(".img.xz", ".sha256")).read_text() == f"{unpacked}  pijuro.img\n"
    assert json.loads(next(Path(FOLDER).glob("*.rpi-imager-manifest")).read_text())["os_list"][0]["extract_sha256"] == unpacked


def test_it_starts_and_sanjuro_installs_itself(system):
    name = f"{system}-started"
    # It starts read-only, as the card does, and is made writable by its fstab. Otherwise systemd turns on what Debian has on by default, SSH too.
    # A container has neither the card's partitions nor a console to ask for a user on, nor swap.
    docker("run", "--detach", "--privileged", "--read-only", "--name", name, "--tmpfs", "/run", "--tmpfs", "/tmp", "--volume", f"{HERE}/fstab:/etc/fstab:ro",
           "--volume", "/dev/null:/etc/systemd/system/userconfig.service:ro",
           "--volume", "/dev/null:/usr/lib/systemd/system-generators/rpi-swap-generator:ro", system)
    try:
        end, code = time.monotonic() + 300, ""
        while time.monotonic() < end and code != "200 http://localhost/welcome":
            time.sleep(2)
            code = docker("exec", name, "curl", "--silent", "--location", "--max-time", "5", "--output", "/dev/null", "--write-out", "%{http_code} %{url_effective}",
                          "http://localhost/", check=False)
        log = docker("exec", name, "journalctl", "--no-pager", "--output=cat", "--unit", "sanjuro", "--unit", "pijuro-helper", check=False)
        assert code == "200 http://localhost/welcome", f"{code}\n{log}"
        assert docker("exec", name, "stat", "-c", "%U %a", "/var/lib/sanjuro") == "sanjuro 700"
        assert docker("exec", name, "systemctl", "is-active", "pijuro-helper") == "active"
        assert docker("exec", name, "systemctl", "is-active", "ssh", check=False) == "inactive"
    finally:
        docker("rm", "--force", "--volumes", name)
