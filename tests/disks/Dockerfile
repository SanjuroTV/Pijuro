# Debian 13, as on the Pi, with what makes each kind of file system.
FROM debian:13-slim
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-pytest tzdata mount fdisk \
      e2fsprogs xfsprogs btrfs-progs exfatprogs dosfstools ntfs-3g \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --no-create-home sanjuro && useradd --uid 1000 --create-home maya && chmod 700 /home/maya
