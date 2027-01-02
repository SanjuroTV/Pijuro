#!/bin/bash -e
mv "${ROOTFS_DIR}/root/pijuro.sources" "${ROOTFS_DIR}/etc/apt/sources.list.d/pijuro.sources"
# The source packages of what's on the image, and of what was built into it, for `image/sources`.
on_chroot << 'EOF' | sort -u > "${DEPLOY_DIR}/${IMG_NAME}.sources"
dpkg-query -W -f '${source:Package} ${source:Version}\n'
dpkg-query -W -f '${Built-Using}, ${Static-Built-Using}\n' | tr ',' '\n' | sed -nE 's/^ *([^ ]+) \(= ([^)]+)\).*/\1 \2/p'
EOF
