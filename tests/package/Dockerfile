# Debian 13 with systemd running, as on the Pi. The packages are installed by the tests, with everything they ask for.
FROM debian:13-slim
RUN apt-get update && apt-get install -y --no-install-recommends systemd systemd-sysv dbus curl ca-certificates python3 python3-pip ffmpeg tzdata \
      util-linux mount e2fsprogs avahi-daemon procps apt-utils gnupg gpgv xz-utils
# Debian's image keeps packages from starting services, which a real computer doesn't.
RUN rm -f /usr/sbin/policy-rc.d
# The container has the rights of a real computer, and this would clear Docker's own setting for programs made for other processors.
RUN systemctl mask systemd-binfmt.service proc-sys-fs-binfmt_misc.automount
STOPSIGNAL SIGRTMIN+3
CMD ["/sbin/init"]
