#!/bin/bash -e
# Our two packages, which `image/build` puts in `files`. They start nothing here: the image isn't running.
install -d "${ROOTFS_DIR}/var/tmp/pijuro"
install -m 644 files/*.deb "${ROOTFS_DIR}/var/tmp/pijuro/"
on_chroot << EOF
apt-get -o Acquire::Retries=3 install -y --no-install-recommends /var/tmp/pijuro/*.deb
EOF
rm -r "${ROOTFS_DIR}/var/tmp/pijuro"
