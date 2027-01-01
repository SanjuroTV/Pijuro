"""Updating from the package repository (`packaging/repository`), with a throwaway key in place of the real one."""
import os

import pytest

from test_package import IMAGE, Pi, until

pytestmark = pytest.mark.skipif(not IMAGE, reason="bin/dev test-package runs these")
SCRIPT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "packaging", "repository"))
KEYRING, SOURCES = "/usr/share/keyrings/pijuro.pgp", "/etc/apt/sources.list.d/pijuro.sources"
# Only our repository, not Debian's: nothing else is asked for, and the tests need no internet.
ONLY = "-o Dir::Etc::sourcelist=/dev/null -o Dir::Etc::sourceparts=/only"
LOOK = f"apt-get update {ONLY} --error-on=any"
INSTALL = f"DEBIAN_FRONTEND=noninteractive apt-get {ONLY} -o Dpkg::Options::=--force-confold -y"


@pytest.fixture(scope="module")
def pi():
    pi = Pi()
    try:
        pi.install()
        until(pi.look)
        pi.sh("mkdir /only /served")
        # As `packaging/repository` is run when it's published. The key that a Pi has is this one's.
        pi.sh("cat > /usr/local/bin/repository && chmod +x /usr/local/bin/repository", given=open(SCRIPT).read())
        pi.sh(f"cp {KEYRING} /root/real.pgp && {key('ours')} && GNUPGHOME=/root/ours gpg --export > {KEYRING} && cp {KEYRING} /root/ours.pgp")
        pi.sh(f"sed 's#^URIs: .*#URIs: http://127.0.0.1:8098/#' {SOURCES} > /only/pijuro.sources")
        pi.sh("systemd-run --quiet --unit=repository --working-directory=/served python3 -m http.server 8098")
        yield pi
    finally:
        pi.remove()


def key(name):
    return f"mkdir -m700 /root/{name} && GNUPGHOME=/root/{name} gpg --batch --quiet --passphrase '' --quick-gen-key {name} ed25519 sign never"


def publish(pi, version, signed_by="ours", checked_with=KEYRING):
    """A repository with our package as `version`, in place of the last one."""
    pi.sh(f"rm -rf /new /next /served/* && mkdir /next && cp /packages/sanjuro-launcher_*.deb /next/ && dpkg-deb -R /packages/pijuro_0.0_all.deb /new "
          f"&& sed -i 's/^Version: .*/Version: {version}/' /new/DEBIAN/control && cp /root/ours.pgp /new{KEYRING} && dpkg-deb --build /new /next/pijuro_{version}_all.deb")
    return pi.sh(f"rm -rf /tmp/made; GNUPGHOME=/root/{signed_by} repository /next /tmp/made {checked_with} 2>&1 && cp -R /tmp/made/. /served/ && echo published", check=False)


def installed(pi):
    return pi.run("dpkg-query", "-W", "-f", "${Version}", "pijuro")


def test_what_a_pi_is_told(pi):
    assert "https://sanjurotv.github.io/Pijuro/" in pi.run("cat", SOURCES) and f"Signed-By: {KEYRING}" in pi.run("cat", SOURCES)
    assert pi.sh("gpg --show-keys --with-colons /root/real.pgp | grep -c ^pub") == "1"
    assert pi.sh("gpg --show-keys --with-colons /root/real.pgp | grep -c ^sec", check=False) == "0"


def test_an_update_comes_through_apt(pi):
    assert publish(pi, "0.1").endswith("published")
    sanjuro = pi.run("systemctl", "show", "--property=MainPID", "--value", "sanjuro")
    said = pi.sh(f"{LOOK} 2>&1")
    assert "W:" not in said and "N:" not in said
    pi.sh(f"{INSTALL} full-upgrade")
    assert installed(pi) == "0.1"
    assert pi.run("systemctl", "show", "--property=MainPID", "--value", "sanjuro") == sanjuro


def test_another_key_is_refused(pi):
    pi.sh(key("theirs"))
    pi.sh("GNUPGHOME=/root/theirs gpg --export > /root/theirs.pgp")
    assert "published" not in publish(pi, "6.6", "theirs")  # the script itself doesn't make one that Pis would refuse
    assert pi.sh("ls /served") == ""
    assert publish(pi, "6.6", "theirs", "/root/theirs.pgp").endswith("published")
    refused(pi)


def test_a_changed_list_or_package_is_refused(pi):
    assert publish(pi, "6.6").endswith("published")
    pi.sh("cd /served/dists/trixie/main/binary-all && rm Packages.xz && sed -i 's/^Version: 6.6/Version: 6.7/' Packages")
    refused(pi)
    assert publish(pi, "6.6").endswith("published")
    pi.sh("echo more >> /served/pool/pijuro_6.6_all.deb")
    refused(pi)


def refused(pi):
    pi.sh("rm -rf /var/lib/apt/lists/127.0.0.1*")
    pi.sh(f"{LOOK}; {INSTALL} full-upgrade; {INSTALL} install pijuro=6.6", check=False)
    assert installed(pi) == "0.1"


def test_a_right_one_is_taken_after_all_that(pi):
    """So what was refused before was refused for its signature, not because the tests ask wrongly."""
    assert publish(pi, "6.6").endswith("published")
    # The last test's list too: apt asks for a newer one by the second, and this one can be made within the same.
    pi.sh(f"rm -rf /var/cache/apt/archives/*.deb /var/lib/apt/lists/127.0.0.1*; {LOOK} && {INSTALL} full-upgrade")
    assert installed(pi) == "6.6"
