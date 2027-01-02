# Pijuro

An image that turns a Raspberry Pi 4 or 5 into a [Sanjuro](https://github.com/SanjuroTV/Sanjuro) server, a self-hosted video library. Write it
to a card, connect a drive with your videos, and set it up in a browser.

## What you need

- A Raspberry Pi 4 or 5 with 2 GB of memory or more.
- The power supply made for it. For a Raspberry Pi 5 that's the 27 W one. A phone charger or a computer's USB port is often too weak: the Raspberry Pi then
  gets slow, or stops in the middle of its work.
- A memory card of 16 GB or more. Everything on it will be erased.
- A USB drive with your videos. Nothing on it is changed or erased. An SSD works better than a memory stick, which is slower.
- A computer that can write the card.

## Write the card

There are two ways. Both files are with the [latest version](https://github.com/SanjuroTV/Pijuro/releases/latest). You need only one of them.

### With Raspberry Pi Imager

Use this if you aren't sure, or if the Raspberry Pi will be on Wi-Fi.

1. **Download** the file that ends in `.rpi-imager-manifest`, and open it with a double-click. [Raspberry Pi Imager](https://www.raspberrypi.com/software/) starts, and offers Pijuro as
   the system. It downloads the rest itself.
2. **Choose** your Raspberry Pi, Pijuro and your card. Then Imager asks for a few settings:
   - **The name** (hostname): type `pijuro`. Imager may fill in one that you used before.
   - **The time zone.**
   - **A user name and password.** You need them only if you sign in to the Raspberry Pi itself. Sanjuro has its own accounts.
   - **Your Wi-Fi.** Skip it if you use a network cable, which is faster.
3. **Write the card.**

### With `dd`

For those who know their way around a terminal on Linux or a Mac. Nothing asks for settings this way, so **the Raspberry Pi needs a network cable**, and nobody can sign in to it over SSH. Its name is
`pijuro`, and Sanjuro asks for the time zone.

1. **Download** the file that ends in `.img.xz`, and the one that ends in `.sha256`. In their folder, check the download and unpack it, with the version's number for `X.Y`. It takes about
   4 GB of space.

   ```sh
   # Linux
   sha256sum -c pijuro-X.Y.sha256 && unxz --keep pijuro-X.Y.img.xz
   # Mac
   shasum -a 256 -c pijuro-X.Y.sha256 && gunzip -k pijuro-X.Y.img.xz
   ```

2. **Find the card** with `lsblk` on Linux, or `diskutil list` on a Mac. Look at the size to be sure which one it is: **`dd` erases whatever you name, without asking.**
3. **Write it,** with your card's name for `sdX` or `diskN`. On Linux, unmount it first if it was mounted.

   ```sh
   # Linux
   sudo dd if=pijuro-X.Y.img of=/dev/sdX bs=4M conv=fsync status=progress
   # Mac
   diskutil unmountDisk /dev/diskN
   sudo dd if=pijuro-X.Y.img of=/dev/rdiskN bs=4m
   diskutil eject /dev/diskN
   ```

## Start it

1. **Put the card into the Raspberry Pi,** connect the drive, and connect the power last.
2. **Wait two or three minutes,** and open **http://pijuro.local** in a browser on the same network. Type the `http://` too: without it,
   some browsers look for a secure page, which isn't there.
3. **Follow the pages.** You create your account and say where your videos are. If your drive is listed as not mounted, choose it, and it's
   mounted for you.

Sanjuro then looks through your videos. That takes a few seconds for each, and you can watch the first ones while it goes on.

## If the page doesn't open

- **Wait a little longer.** The first start takes the longest, as Sanjuro is downloaded.
- **Check the address.** It's `http://pijuro.local`, with `http` and not `https`. If you gave the Raspberry Pi another name, use that one.
- **Check the network.** The Raspberry Pi and your computer have to be on the same one. A mistake in the Wi-Fi's password is easily made: write the card again, or
  connect a network cable.
- **Try its number.** Your router lists the Raspberry Pi with an address like `192.0.2.10`. Open `http://192.0.2.10`, with the numbers that you see there.

## If it stops or gets slow

- **Check the power supply first.** Use the one made for your Raspberry Pi. Making captions needs the most power, so a weak one may seem fine until then.
- **If it doesn't answer at all,** unplug it, wait ten seconds, and plug it back in. Sanjuro and your drive come back by themselves.

## Everyday use

- **Switching it off:** there's no button for it. Pulling the plug is fine while nobody is changing anything. If it happens during a scan, the scan starts again by itself.
- **Adding videos:** unplug the drive, copy them onto it with a computer, and plug it back in. That's safe at any time, as long as the drive is
  mounted read-only, which it is unless you unchecked it. You can also [copy them over the network](docs/copying-videos.md).
- **Updating Sanjuro:** open **Library → Updates**.
- **Updating the rest of the system:** sign in over SSH and run `sudo apt update && sudo apt full-upgrade`.

## Which drives work

Drives formatted as exFAT, FAT32, NTFS, ext4, XFS, Btrfs or HFS+. For a drive that stays connected to the Raspberry Pi, ext4 is the safest. exFAT suits one that you also connect to
Windows or a Mac.

## Source code

The image is Raspberry Pi OS Lite with two packages added: the one in this repository, and [Sanjuro's launcher](https://github.com/SanjuroTV/launcher).
The source code of everything on an image is published beside it, in the files that end in `.tar`. What's in this repository has the licence in `LICENSE`.
Each other package on the image has its own, in `/usr/share/doc`.

To run Sanjuro on another computer, see [how to install it with Docker](https://github.com/SanjuroTV/launcher#running-sanjuro).

Raspberry Pi is a trademark of Raspberry Pi Ltd. This project isn't made or endorsed by them.
