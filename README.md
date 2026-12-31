# hy300T08-dualboot

[한국어](README.ko.md) · [Changelog](CHANGELOG.md)

Stock Android and mainline Linux side by side on the internal eMMC of the HY300 T08 projector (Allwinner H713). A launcher
entry or a command in Linux and an app in Android switch between them. A PC is needed for the installation only.

> [!WARNING]
> The installation rewrites the whole eMMC, boot loaders included. So far it has run on one projector. Without a full
> dump of your stock eMMC there is no way back to Android.

| You | The projector |
|---|---|
| choose **Android** in the Linux launcher, or run `h713-os android` | restarts into Android |
| open the **Linux** app in Android | restarts into Linux |
| restart Android | starts Linux \* |
| turn Android off | turns off; the next start is Linux \* |
| restart Linux, or turn it off and on | starts Linux |

\* Or Android again, if you set that in the **Dual boot** app.

## Which projector

This is made for one combination of hardware and firmware:

- HY300 with the board marking `HY300_T08_QZ713_V3`, 1280x720, 1 GB DDR3 at 640 MHz
- eMMC with 15,269,888 sectors (a full dump has 7,818,182,656 bytes)
- stock Android 11, build of 22 July 2024, with its 25 partitions
- known as `hy300-t08`, variant `unit202311`, in [allwinner-h713-linux](https://github.com/well0nez/allwinner-h713-linux)

`t08dual.py check` looks at the size, partition table, boot loaders and environment in your dump and stops at the first
difference. Other H713 projectors are refused, and so are T08 units with a smaller eMMC.

## What you need

- The projector with Linux from allwinner-h713-linux installed and working:
  [image for the T08](https://github.com/well0nez/allwinner-h713-linux/releases/tag/hy300-t08-test1).
- `sunxi-fel` and `u-boot-installer.bin` from the same page. The `sunxi-fel` of Linux distributions does not know this chip.
- `emmc-full.img`, the full dump of the stock eMMC, made before Linux was installed. If Android is still on the
  projector, ADB can read it, without root on this firmware: `adb exec-out "cat /dev/block/mmcblk0" > emmc-full.img`
  (on Linux; Windows PowerShell would damage the file). It must have exactly 7,818,182,656 bytes.
- A Linux PC with root and about 18 GB of free space, the dump included. Debian 12, Ubuntu 24.04 and newer have the right
  versions of everything (Python 3.7, e2fsprogs 1.47): `sudo apt install e2fsprogs f2fs-tools`
- A USB A-to-A cable. If the PC does not accept the projector directly, put a USB 2.0 hub in between; that was necessary here.

## Installation

Linux keeps its files and settings. Android starts empty, as after a factory reset.

**1. Connect the eMMC to the PC.** Bring the projector into FEL mode: hold the button in the pinhole while you plug in the
A-to-A cable and the power, or run `h713-fel --yes` in its Linux with the cable plugged in. Then, on the PC:

```bash
sudo ./sunxi-fel ver                              # AWUSBFEX soc=00001860(H713) ...
sudo ./sunxi-fel uboot ./u-boot-installer.bin     # lsblk shows a drive of 7.3G a few seconds later
```

If your desktop mounts partitions of that drive, unmount them.

**2. Back up, build, write.**

```bash
git clone https://github.com/smj-0712/hy300T08-dualboot.git
cd hy300T08-dualboot
sudo python3 t08dual.py check --stock ~/emmc-full.img   # the right firmware?
sudo python3 t08dual.py backup                          # copies Linux to the PC, 3 minutes
sudo python3 t08dual.py build --stock ~/emmc-full.img   # prepares everything, 5 minutes
sudo python3 t08dual.py write                           # asks for YES first, 30 minutes
```

**3. Start it.** Unplug the cable and the power, plug in the power alone and press the power key. Linux starts.

**4. Install the Android apps** (optional). Get the two APKs from
[Releases](https://github.com/smj-0712/hy300T08-dualboot/releases), go to Android, turn ADB on there and run:

```bash
adb install hy300t08-linux.apk
adb install hy300t08-dualboot.apk
```

If something does not go as described: [troubleshooting](docs/troubleshooting.md).

## Use

In Linux, choose **Android** in the launcher; it restarts at once, without asking. Or use the command:

```
h713-os status                what starts next, and whether the saved boot loaders are fine
h713-os android               restart into Android; what comes after it is the setting
h713-os after linux|android   the setting: what comes after Android. Linux unless changed
h713-os android --stay        restart into Android and stay there until you change it back, whatever the setting says
h713-os linux                 Linux next (takes "android" back)
h713-os auto off|on           switch the automatic way back to Linux off or on
```

In Android, open the **Linux** app, or restart Android while the setting is Linux. After `--stay` or `auto off` a restart is
not enough; use the Linux app. Without the apps, run [`to-linux.sh`](projector/to-linux.sh) there:

```bash
adb push projector/to-linux.sh /data/local/tmp/
adb shell sh /data/local/tmp/to-linux.sh
```

It needs write access to the eMMC from the ADB shell and has not been run on the projector yet. If it fails, the way back is
`switch linux` from the PC, see below.

## Android apps

| App | What it does |
|---|---|
| **Linux** | restarts into Linux as soon as you open it, without asking |
| **Dual boot** | sets what comes after Android, when you restart it or turn it off: Linux (the default) or Android. It also shows what starts next and whether the saved boot loaders are fine |

Both are in English and Korean.

- With the setting on **Android**, Android takes a few seconds longer to start, and nothing brings Linux back by itself if
  Android ever stops starting. Then you need a PC: `switch linux`, see below.
- The apps ask for no permission, because this firmware lets every app write to the eMMC. That goes for any app you install,
  not only these.
- If your dual boot was installed with version 1.5 or older of the script, replace `h713-os` in Linux first, or the setting
  is undone on every visit to Linux: `scp projector/h713-os root@<address>:/usr/local/sbin/h713-os`

To build them yourself, on Debian or Ubuntu:

```bash
sudo apt install aapt apksigner zipalign dalvik-exchange libandroid-23-java default-jdk-headless
bash android/build.sh      # android/build/hy300t08-linux.apk and hy300t08-dualboot.apk
```

The script signs them with a key of your own. Android does not update an app with one signed with another key; uninstall
the old one first.

## Rescue and undo

Connect the eMMC as in step 1 of the installation. FEL mode is part of the chip and works whatever is on the eMMC.

| You want | Command |
|---|---|
| Linux at the next start, because you cannot get out of Android | `sudo python3 t08dual.py switch linux`, which also sets the setting back to Linux |
| Linux alone again, as it was when you ran `backup` | `sudo python3 t08dual.py undo` |
| Android alone again, as it is in the dump | `h713-install restore emmc-full.img` from allwinner-h713-linux |

## Good to know

- Do not install Android system updates, and do not run `h713-install install` over the dual boot. Both overwrite parts of
  it. For a newer Linux image: `undo`, install the image, then `backup --force`, `build` and `write` again.
- Android has 1815 MiB for apps and data instead of 3991 MiB. `build --root-mib N` divides the space differently; the
  default gives Linux 2048 MiB, or more if it holds more. A later change means `build` and `write` again. That empties
  Android and returns Linux to the state of the backup.
- A factory reset in Android's settings has not been tried. With the setting on Linux it probably does not work, because it
  restarts the projector, and a restart leads to Linux.
- The Wi-Fi of this board does not start with the T08 image as it is. The fix is
  [pull request 31](https://github.com/well0nez/allwinner-h713-linux/pull/31). Without Wi-Fi there is no SSH, but the
  launcher entry works without it.
- The dump and the working folder `~/t08-dual` contain keys, MAC addresses and the serial number of your projector. Do
  not share them.

## What has been tested

| On the projector, December 2026 and January 2027 | Only on a model, see [`tests/`](tests) |
|---|---|
| installation, with everything read back and compared | `--stay`, `auto off`, `to-linux.sh` |
| Linux and Android start, Android keeps its data | `switch`, `undo` |
| `h713-os android` and the launcher entry | power cuts, failed reads and writes |
| the Linux app: Linux starts without the power key | |
| setting Android in the Dual boot app: Android again after a restart, and after off and on | |
| setting Linux there again: a restart of Android leads to Linux | |
| Android turned off with the setting on Linux: it stays off, and the next start is Linux | |

The projector was installed with version 1.0 of the script; the present boot logic and `h713-os` were put on it afterwards.
Version 1.6 as a whole has run only on the model.

```bash
bash tests/run.sh             # the boot logic with the vendor's own U-Boot code, and the apps (needs javac); under a minute
sudo bash tests/run.sh all    # the whole installation as well; some minutes, 12 GB
```

[How it works](docs/how-it-works.md) explains the layout, the way back from Android and what happens when a step fails.

## Credits

- [well0nez/allwinner-h713-linux](https://github.com/well0nez/allwinner-h713-linux): Linux for these projectors, the FEL
  tools, and most of what is known about the boot chain
- [cstenger/allwinner-h713-mainline](https://github.com/cstenger/allwinner-h713-mainline): the idea of keeping both boot
  chains and exchanging only the first 32 KiB (`tools/boot-switch.sh`)
- [dreamcmi/allwinner-uboot-2018](https://github.com/dreamcmi/allwinner-uboot-2018): public copy of the vendor's U-Boot
  source, used by the tests

This is not part of those projects. Please report problems with the dual boot here, not there.

## License

[GPL-2.0-only](LICENSE)
