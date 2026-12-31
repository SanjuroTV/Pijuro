# The helper

`pijuro-helper` mounts drives for Sanjuro, and shows it the folder that was chosen, at `/var/lib/pijuro/videos`. It runs as root, and Sanjuro doesn't. Why it's
made this way is in the plan, `docs/plans/2026-12-30-17-30-00-raspberry-pi.md`.

It listens on `/run/pijuro/helper.sock`, which only Sanjuro's user and root can open. Each connection takes one question, a line of JSON of up to 16 KB, and gives one line back:
`{"ok": true, …}`, or `{"ok": false, "why": "…"}`. Anything that isn't on this list, or has something more in it, is refused.

| Question | What comes back |
|---|---|
| `{"ask": "places"}` | What is there (below) |
| `{"ask": "mount", "place": "drive:…", "read_only": true}` | `place`. Mounts the drive now and at each start. For a drive that the helper mounted already, it changes read-only |
| `{"ask": "folders", "place": "…", "folder": "Films"}` | `at`, the path; `folders`, each with its `name`, its `folder` to ask for next, and whether it's `closed` to Sanjuro; and `more` when there were over 2,000. An empty `folder` is the whole place |
| `{"ask": "use", "place": "…", "folder": "Films"}` | Nothing more. Sanjuro has the folder from then on |
| `{"ask": "zone", "zone": "Europe/Paris"}` | Nothing more. Sets the system's time zone |

A `place` is an ID from the last list. It's looked up each time, so one that's gone is refused.

## What is there

| | What's in it |
|---|---|
| `mounted` | `id`, `at`, `name` (the drive's own, often empty), `format` (`ext4`, `ntfs`, …), `kind` (`drive`, `elsewhere` for a network folder, or `other`), `usb`, `from` (a network folder's address), `size`, `free`, `read_only`, `ours` (the helper mounted it, so read-only can be changed), `comes_back` (after a restart), `unclean`, `only_read` |
| `not_mounted` | `id`, `name`, `format`, `size`, `usb`, `at` (where it would be), `theirs` (someone's own line in `/etc/fstab` says how it's mounted), `unclean`, `only_read`, and `problem`: `unreadable`, `damaged`, `twin` (two drives with the same ID) or null |
| `card` | `id`, `kind` (`card`, or `disk` when the system isn't on a memory card), `size`, `free` |
| `chosen` | null, or `kind` (with `card` too), `name`, `usb`, `size`, `from`, `place`, `folder`, `at`, and `available`: whether Sanjuro has it now. `place` is null while the drive is away |
| `power` | `ok`, `low`, or null when the computer can't say |
| `zone` | The system's time zone |
| `computer` | What to call the computer in a sentence: `Raspberry Pi` |

`unclean`: the drive wasn't unmounted, and while it's read-only its newest files may be missing. `only_read`: Linux won't write to it, so it's mounted read-only whatever was asked.

## Why something wasn't done

| `why` | What it means |
|---|---|
| `gone` | The drive, the place or the folder isn't there, or a link leads to it |
| `closed` | Sanjuro's user may not open the folder |
| `damaged` | The drive can't be mounted |
| `unreadable`, `twin` | As in `problem` |
| `busy` | Something is still using the drive. It stays as it was |
| `only-read` | Linux won't write to this drive |
| `slow` | The drive or the network folder didn't answer in time |
| `unknown-zone` | The system has no such time zone |
| `not-understood` | The question isn't on the list |
| `failed` | Anything else. `journalctl -u pijuro-helper` says what |
