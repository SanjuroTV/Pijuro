#!/bin/bash -e
# The builder brings everything up to date now. Our repository is put aside for that, so the image has exactly the packages it was given.
mv "${ROOTFS_DIR}/etc/apt/sources.list.d/pijuro.sources" "${ROOTFS_DIR}/root/pijuro.sources"
