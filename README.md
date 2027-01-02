# Pijuro

An image that turns a Raspberry Pi 4 or 5 into a [Sanjuro](https://github.com/SanjuroTV/Sanjuro) server, a self-hosted video library. Write it
to a card, connect a drive with your videos, and set it up in a browser.

## What you need

- A Raspberry Pi 4 or 5 with 2 GB of memory or more.
- A decent power supply: 3 A for a Raspberry Pi 4, 5 A for a Raspberry Pi 5. Weaker supplies (or using a PC's port for power) will result in hangs and failures and can damage files over time.
- A memory card with 16 GB or more. Everything on it will be erased.
- A USB drive with videos. Use an SSD for most reliable performance; USB sticks may not be fast enough.
- A computer that can write the card.

## Write the card

Directions below apply to the [latest version](https://github.com/SanjuroTV/Pijuro/releases/latest) - use either one.

### With Raspberry Pi Imager

1. **Install** [Raspberry Pi Imager](https://www.raspberrypi.com/software/).
2. **Download** [`pijuro.rpi-imager-manifest`](https://github.com/SanjuroTV/Pijuro/releases/latest/download/pijuro.rpi-imager-manifest) and double-click to open. Imager downloads the image.
3. **Choose** your Raspberry Pi, Pijuro and the card.
4. **Fill in the settings:**
   - **Hostname:** the default is `pijuro`.
   - **Time zone.**
   - **User name and password.**
   - **SSH:** turn on to copy videos over the network or update the system.
   - **Wi-Fi,** unless you use a network cable.
5. **Write the card.**

### With `dd`

Linux or Mac. Unless connected via Ethernet, will need a separate Wi-Fi configuration. For Wi-Fi and SSH out of the box, use Raspberry Pi Imager.

1. **Download and unpack:**

   ```sh
   # Linux
   curl -fL https://github.com/SanjuroTV/Pijuro/releases/latest/download/pijuro.img.xz | unxz > pijuro.img

   # Mac
   curl -fL https://github.com/SanjuroTV/Pijuro/releases/latest/download/pijuro.img.xz | gunzip > pijuro.img
   ```

2. **Unmount the card, then flash.** Double-check the device name: everything on it will be erased. Use the whole card, like `/dev/disk4` or `/dev/sdb`.

   ```sh
   sudo dd if=pijuro.img of=/dev/YOUR_CARD bs=4M conv=fsync status=progress
   ```

To verify the image before flashing:

```sh
# Linux
curl -fsSL https://github.com/SanjuroTV/Pijuro/releases/latest/download/pijuro.sha256 | sha256sum -c

# Mac
curl -fsSL https://github.com/SanjuroTV/Pijuro/releases/latest/download/pijuro.sha256 | shasum -a 256 -c
```

## Start

1. **Insert the card,** connect the drive, then the power.
2. **Wait 2–3 minutes,** then open **http://pijuro.local** on the same network. Include the `http://`.
3. **Follow the setup.** Create an account and choose the folder with your videos. Sanjuro can mount the drive for you.

Scanning takes a few seconds per video. Start watching while the scan runs.

## If the page doesn't open

- **Wait a bit longer.** The first start downloads Sanjuro.
- **Check the address:** `http`, not `https`. Chose another hostname? Use that one.
- **Check the network.** The Raspberry Pi and your computer must share one. Wrong Wi-Fi password? Write the card again, or use a cable.
- **Try the IP address.** Your router's device list shows the one your Raspberry Pi was given. Open that address in the browser, with `http://` in front.

## If Sanjuro hangs or slows down

- **Check the power supply.** Captions draw the most power, so a weak supply may seem fine until then.
- **No response at all?** Unplug the power, wait ten seconds, and plug back in. Sanjuro and the drive come back automatically.

## Supported drives

**Use ext4.** exFAT and FAT32 work too, but are more easily damaged. NTFS, XFS, Btrfs and HFS+ are also supported.

Windows and Macs can't open ext4 without extra software, but you can [copy videos over the network](docs/copying-videos.md).

## Source code

Pijuro is Raspberry Pi OS Lite plus two packages: the one in this repository (see `LICENSE`) and [Sanjuro's launcher](https://github.com/SanjuroTV/launcher).
Each release includes the source code of the whole image, in the `.tar` files. Licences for the other packages are on the image, in `/usr/share/doc`.

No Raspberry Pi? [Run Sanjuro with Docker](https://github.com/SanjuroTV/launcher#running-sanjuro).

Raspberry Pi is a trademark of Raspberry Pi Ltd. This project isn't made or endorsed by them.
