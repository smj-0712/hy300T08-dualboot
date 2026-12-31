# Changelog

[한국어](CHANGELOG.ko.md) · [README](README.md)

The version is that of `t08dual.py` (`python3 t08dual.py --version`). 1.5 was the first version in this repository. 1.0 to 1.4
were development versions on one projector and were not published.

## 1.6 (2027-01-01)

- Two Android apps: **Linux** restarts into Linux with one tap. **Dual boot** sets what comes after Android, when it is
  restarted or turned off: Linux (the default) or Android.
- New command `h713-os after linux|android` for the same setting. It is kept in the sector at LBA 14592, and
  `h713-os android` follows it.
- `t08dual.py switch` sets this setting along with the boot loaders.
- `t08dual.py check` also requires LBA 14592-14599 of the dump to be empty.
- The tests run the switching code of the apps on the model.

Coming from 1.5, no reinstallation is needed: replace `/usr/local/sbin/h713-os` in Linux and install the two apps.

## 1.5 (2026-12-27)

First published version. It behaves like 1.4 on the projector.

- All messages, comments and help texts are in English.
- The files that go onto the projector are separate files in `projector/` instead of text inside `t08dual.py`.
- Added tests that need no projector, and documentation in English and Korean.
- `build` no longer compares the dump with the checksum of the author's own dump; the `--no-hash` option is gone.

## 1.4 (2026-12-27)

- The way back from Android is a chain of `run` steps, which the stock U-Boot can execute. With it, "Power off" in Android
  turns the projector off.

## 1.3 (2026-12-27)

- The stock boot loader stays in place while Android runs, so that "Power off" does not start Linux first. It was written
  with `if`, which the stock U-Boot does not have; 1.4 replaced it before it went onto the projector.
- `switch android` stays until `switch linux`, instead of once.

## 1.2 (2026-12-27)

- "Power off" in Android ended in Linux. Linux now finishes turning the projector off (`h713-androidoff`).

## 1.1 (2026-12-27)

- `h713-os android` restarts into Android without a press of the power key.

## 1.0 (2026-12-27)

- First version: `check`, `backup`, `build`, `write`, `switch` and `undo`, the `h713-os` command, the Android entry in the
  Linux launcher and `to-linux.sh`. The stock U-Boot put the Linux boot loader back as soon as Android started.
