# What it takes to look into an image: its partitions are mounted, read-only.
FROM debian:13-slim
RUN apt-get update && apt-get install -y --no-install-recommends fdisk mount xz-utils && rm -rf /var/lib/apt/lists/*
