# Pijuro

The Raspberry Pi image for [Sanjuro](https://github.com/SanjuroTV/Sanjuro). Only the image, this repository and the Pi's name on the
network (`pijuro.local`) are called Pijuro: the app on it is Sanjuro, with its own name, logo and pages.

- Plans live in `docs/plans/`, one file per feature, named `YYYY-MM-DD-HH-MM-SS-<topic>.md`, each with a task list. Keep them current: a pull
  request that does a step ticks it. What changes in Sanjuro itself is planned in Sanjuro's repository.
- No page for the Pi is built before its mockups have been looked at and one is chosen.

- `pijuro_helper/` is the program that mounts drives, and what it can be asked is in `docs/helper.md`. It runs as root, so it takes nothing but what's
  on that list, looks into folders only with Sanjuro's rights (`look.py`), and uses only Python's standard library and Debian's own programs.
- `bin/dev lint` and `bin/dev test` need Python. `bin/dev test-disks` needs Docker: it mounts real file systems, on disk images in a container.
  `bin/dev test-package` needs Docker too: it installs our package and the launcher's on a Debian with systemd, and updates
  them from a repository with a throwaway key. All four pass before a push.
- `packaging/` makes the Debian package `pijuro`: the helper, the services and the `sanjuro` command. `packaging/launcher` names the launcher's
  package that it's tested and published with, and that package's SHA-256.
- `packaging/repository` makes the package repository that Pis update from. The key that signs it is the secret `SIGNING_KEY` of the `packages` environment. It's never in a file here, a log or a
  message. Its public part is `packaging/pijuro/pijuro.pgp`.
- A tag such as `v0.1`, of a commit on `master`, publishes that repository and an image with the same packages (the **Publish** workflow).
- `image/` makes the image, with Raspberry Pi's own builder at the commit that `image/pi-gen` names. `bin/dev image` and `bin/dev test-image` need
  Docker on an ARM processor. `image/sources` gets the source code of everything on it, which is published beside it. Run both when something in `image/` changes. The **Image** workflow does too.
  Never run `test-image` and `test-disks` at the same time: each sees the other's disks.

Every change goes through a pull request.

This repository is public. The rules in `.cursor/rules/` apply to all agents, not only Cursor: read every file there before
working on a change, and follow them in files, commit messages and pull requests. They're copies of Sanjuro's: change them
there, then here. The **Check** workflow fails when they differ.
