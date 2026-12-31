# Troubleshooting

[한국어](troubleshooting.ko.md) · [README](../README.md)

As long as the chip works, FEL mode works. No state of the eMMC can lock you out for good: connect the eMMC again as in the
README and run `write`, `switch linux` or `undo`.

## On the PC

**`sunxi-fel` finds nothing.** `lsusb` should list `1f3a:efe8`. If it does not, take away all power, the A-to-A cable
included, because the projector also runs from USB. Then hold the button in the pinhole and plug cable and power in again.
`sunxi-fel` needs `libusb-1.0-0`, and it has to be the one from the T08 release page.

**`sunxi-fel uboot` works, but no 7.3G drive appears.** If `dmesg` repeats `device not accepting address`, put a USB 2.0 hub
in between and start again with FEL mode. Leave the projector's own power plugged in.

**The script says `is in use by another program`.** The desktop has mounted partitions of the projector. Unmount them; do not eject the drive.

**`backup` says `does not have the Linux-only layout`.** It only accepts the layout of the T08 image, not a dual boot
that is already there. Your earlier backup in `~/t08-dual/backup` is still valid.

**`write` says `The secure storage ... is not the one of the backup`.** Either this is another projector, or Android has changed the
secure storage since the backup. Add `--same-device` only if you are sure that it is the same projector.

**`write` was interrupted.** The projector may not start anything now. Go into FEL mode, connect the eMMC and run `write`
again; `build` is not needed again.

## On the projector

**Nothing happens after plugging in the power.** That is normal. Press the power key.

**Linux comes back at once instead of Android, or Android hangs while it starts.** Turn the automatic way back off and try
again:

```bash
h713-os auto off
h713-os android
```

If Android starts now, the Linux app or [`to-linux.sh`](../projector/to-linux.sh) is the way back to Linux. `h713-os auto on` turns the
automatic way on again.

**Android starts again although you restarted it.** With the setting on Android (Dual boot app; `h713-os status` shows
`after Android : Android`) that is intended: open the Linux app, or choose Linux. It is also intended after
`h713-os android --stay` or `h713-os auto off`; the Linux app or `to-linux.sh` is the way back. Otherwise restart it once more.
If that does not help either, use `switch linux` from the PC.

**Android does not start and the setting is Android.** Nothing brings Linux back by itself. Connect the eMMC and run
`sudo python3 t08dual.py switch linux` with version 1.6 or newer of the script, which also sets the setting back to Linux.

**The setting is gone after a visit to Linux.** `h713-os` in Linux is older than the apps. Replace it with
[`projector/h713-os`](../projector/h713-os).

**An app says that a saved boot loader is damaged.** Nothing is written then. Check with `h713-os status` in Linux. To repair
it, connect the eMMC and run `write` again; that empties Android and returns Linux to the state of the backup.

**`adb install` says `INSTALL_FAILED_UPDATE_INCOMPATIBLE`.** The installed app was signed with another key. Run
`adb uninstall com.smj0712.hy300t08.dualboot` (the Linux app: `...dualboot.linux`) and install again.

**`to-linux.sh` says `write refused`.** Android does not let the ADB shell write to the eMMC. Nothing was changed; use
`switch linux` from the PC.

**The screen stays dark after the Linux app or `to-linux.sh`.** Press the power key once. The Linux boot loader waits for it, because it does not
know that this was a restart.

**The log of Linux says `Timed out waiting for device ... hy310-keys`.** This is expected. The dual boot has no such partition;
Linux then looks for the HDCP key on the eMMC itself.

**Linux takes longer to start after Android.** The stock boot loader runs first and hands over; that was about 7 seconds.

## Serial console

The UART runs at 115200 baud and shows both boot chains. These lines tell where it stands:

| Line | Meaning |
|---|---|
| `gate: warm start (GP5 52554e31), booting` | Linux starts without waiting |
| `gate: waiting for power key` | Linux waits for the power key |
| `MMC write: dev # 2, block # 16, count 64` | the stock U-Boot puts Linux back |
| `[SCP] :sunxi-arisc driver v1.10 is starting` as the last line | stock standby, waits for the power key |

At the prompt of the Linux U-Boot, `run fel` goes into FEL mode. `run android` should start Android, possibly after a press of
the power key; nobody has tried that yet.
