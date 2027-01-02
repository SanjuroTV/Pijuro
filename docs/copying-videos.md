# Copying videos over the network

You can copy videos onto the drive while it stays connected to the Raspberry Pi. This uses SSH, so it's for those who have used a terminal before.

1. **Turn on SSH** in Raspberry Pi Imager's settings when you write the card, and make a user there, such as `maya`.
   Card written with `dd`? Connect a screen and keyboard to the Raspberry Pi: it asks you to make a user. Then sign in and run `sudo raspi-config` to turn on SSH,
   under **Interface Options**.
2. **Let the Raspberry Pi write to the drive:** in Sanjuro, open **Library → Videos folder** and uncheck **Mount it read-only**. Sanjuro itself still
   can't change your videos.
3. **Copy them** from your computer. The page shows where the drive is, such as `/media/Movies`:

   ```
   scp "My Film (2001).mp4" maya@pijuro.local:/media/Movies/Films/
   ```

   Sanjuro finds the new videos by itself.

Don't unplug the drive or the power while something is being copied: that can damage what's on the drive. Check **Mount it read-only** again when you're done, and you can
unplug it at any time.

**If you aren't allowed to write there,** the folder belongs to another user, as it can on drives formatted as ext4, XFS or Btrfs. Sign in with `ssh maya@pijuro.local` and make it yours:

```
sudo chown -R maya: /media/Movies/Films
```

**Without a drive,** videos can go on the memory card, in `/srv/videos`. It belongs to the system, so make it yours first, in the same way.
