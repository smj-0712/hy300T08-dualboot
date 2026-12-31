# How it works

[한국어](how-it-works.ko.md) · [README](../README.md)

## Only 32 KiB decide what starts

After a reset the chip's boot ROM loads the first boot loader from LBA 16 of the eMMC (sectors of 512 bytes). Everything
after that is found by the boot loader itself. So two complete boot chains can lie on one eMMC, and switching means
exchanging these 32 KiB:

```
Linux     SPL   ─► U-Boot at LBA 2048 ─► /boot (partition 25)   ─► root (partition 26)
Android   boot0 ─► stock U-Boot       ─► environment and kernel ─► UDISK (partition 27)
```

## Layout of the eMMC

| LBA | Size | Content |
|---|---|---|
| 0 | 4.5 KiB | partition table for 27 partitions. It has 28 entries, because the usual 128 would run over LBA 16 |
| **16** | 32 KiB | **the first boot loader that runs**: Linux SPL or stock boot0 |
| 256 | 32 KiB | copy of the stock boot0 |
| 2048 | 5 MiB | Linux U-Boot |
| 12288 | 1 MiB | secure storage: HDCP keys, MAC addresses, serial number. Never written |
| 14336 | 64 KiB | environment of the Linux U-Boot |
| 14464 | 32 KiB | "next": what goes to LBA 16 on the way back from Android |
| 14528 | 32 KiB | copy of the Linux SPL |
| 14592 | 1 sector | the setting for what comes after Android; empty means Linux |
| 24576, 32800 | 1.2 MiB each | the two stock boot packages. The one at 32800 runs on this projector |
| 73728 | 3.35 GiB | stock partitions 1 to 24, unchanged except for `env_a` and `env_b` |
| 7095296 | 128 MiB | partition 25, `hy310-boot` |
| 7357440 | 2048 MiB | partition 26, `hy310-rootfs` |
| 11551744 | 1815 MiB | partition 27, `UDISK`: Android's data |

LBA 2048 to 14599 is empty in the stock layout, apart from the secure storage. UDISK was partition 25 and is now 27.
Android looks for it by name; `check` searches the stock system for `mmcblk0p25` to make sure of that.

`write` first writes everything from LBA 14336 on and compares it. Only then do the boot loaders and the partition tables
follow, in a few seconds.

## Two words in the RTC

The RTC has a few words that survive a reset, but not a power cut. Two of them control the start:

| Word | Value | Meaning |
|---|---|---|
| GP2 `0x07090108`, read by the stock boot chain | 0 | power was cut: wait for the power key |
| | 2 | Android was turned off: wait for the power key |
| | 0xf | start |
| GP5 `0x07090114`, read by the Linux U-Boot | `0x52554e31` ("RUN1") | start |
| | anything else | wait for the power key |

The Linux U-Boot writes RUN1 at every start. The stock boot chain does not use GP5, so the word tells whether Linux ran last.

## From Linux to Android

`h713-os android` writes the stock boot0 to LBA 16, and to "next" the Linux SPL, or boot0 again if the setting says Android.
It sets GP2 to 0xf so that the stock chain does not wait for the power key, and restarts.

## From Android to Linux

This happens in the stock U-Boot, through its environment. `boot_normal` gets one more command, `run h713_back`:

```
boot_normal=sunxi_flash read 45000000 boot;run h713_back;bootm 45000000

h713_t=itest.l *7090114 == 52554e31      is GP5 RUN1?
h713_m=mw.l 7090114 0                    clear GP5
h713_r=mmc read 50000000 3880 40         read "next" from the eMMC
h713_n=itest.l *7090114 != 52554e31      is GP5 no longer RUN1?
h713_b=bootm 45000000                    start Android
```

This U-Boot has no `if`. But `run a b c` stops at the first variable whose command fails
([documented](https://docs.u-boot.org/en/stable/usage/cmdline.html)), and that serves as the condition. `h713_back` is one
line in the environment, with a semicolon after each step:

```
mmc dev 2
run h713_t h713_m h713_r h713_n h713_b   Linux ran last: clear the word and start Android
run h713_r                               else Android ran last, or power was cut:
mmc write 50000000 10 40                 "next" goes to LBA 16
run h713_t h713_b                        only if GP5 could not be cleared: Android after all
mw.l 7090114 52554e31                    RUN1, so Linux does not wait for the key again
reset                                    Linux starts
```

`h713_r` in the first `run` has a second use: it gives the RTC, which runs on a slow clock, the time to take the new value.

`boot_normal` has to keep its form, because the stock U-Boot also cuts this string into fields itself: at most eight, of at
most 15 characters.

```
reset or power on
└─ first boot loader at LBA 16?
   ├─ Linux SPL
   │  ├─ GP5 is RUN1 ───► Linux
   │  └─ GP5 is not ────► wait for the power key ─► Linux
   └─ stock boot0
      ├─ GP2 is 0 or 2 ──► wait for the power key, then as below
      └─ GP2 is 0xf
         ├─ GP5 is RUN1 ─► clear it ─► Android
         └─ GP5 is not ──► "next" to LBA 16, GP5 = RUN1, reset ─► Linux, or Android again if "next" is boot0
```

**Why not write the SPL back while Android starts?** The first version did. But Android turns the projector off by writing
2 to GP2 and resetting; the stock boot chain then goes into standby. With the Linux SPL already at LBA 16, "Power off"
started Linux instead. Now the stock loader stays in place while Android runs. `h713-androidoff` remains in Linux as a
safety net: if Linux starts and finds 2 in GP2, it turns the projector off.

`h713-os android --stay` writes boot0 to "next" as well, so the way back leads to Android again. `h713-os auto off` restores
the original `boot_normal` and removes the `h713_` variables.

## The setting and the Android apps

The stock U-Boot only copies "next" to LBA 16. So "Android comes after Android" needs nothing but the stock boot0 in "next";
a restart then passes through the boot loader twice. "next" cannot remember the choice, though, because the SPL has to go
there to get out of Android. That is what the sector at LBA 14592 is for: it holds `h713-os after=linux` or
`h713-os after=android`, padded with zeros. Neither the app nor `h713-os` overwrites it if it holds something else.

| Who | What it writes |
|---|---|
| `h713-os after ...` | the setting |
| Dual boot app, a choice | "next" (SPL or boot0) and the setting. LBA 16 gets the stock boot0 only if the loader there is damaged, or is the SPL although Android should come |
| Linux app | the SPL to "next", then it restarts. With the way back off, to LBA 16. Nothing if LBA 16 already has the SPL |
| `h713-os android` | boot0 to LBA 16, and "next" according to the setting |
| `t08dual.py switch` | "next", LBA 16 and the setting |

The apps use the same places as `h713-os`, read the stock environment to see whether the way back is on, and write nothing
if a saved boot loader is damaged. They open `/dev/block/mmcblk0` directly; this firmware allows that to every app.

## What happens when something fails

`tests/boot_sim.py` plays this through. It runs the environment with the command line code of the vendor's U-Boot source on a
model of the eMMC and the RTC.

| What goes wrong | What follows |
|---|---|
| power is cut while Android runs or is off | the projector waits for the power key, then Linux starts, or Android if that is the setting |
| power is cut while the SPL is written to LBA 16 | the same. The half-written loader is invalid, and the boot ROM takes the stock boot0 at LBA 256 |
| Android's kernel cannot be started | Linux comes back. With the setting on Android it does not; use `switch linux` from a PC |
| GP5 cannot be cleared | Android starts, but turning it off passes through Linux, where `h713-androidoff` finishes the job |
| the SPL cannot be read or written once | Android starts again; the start after that is Linux |

That the boot ROM falls back to LBA 256 was
[seen on an HY310](https://github.com/well0nez/allwinner-h713-linux/issues/7), not on this projector.

## Where the values come from

The stock partition table, the Linux layout and the meaning of GP5 are those of allwinner-h713-linux. The meaning of GP2 and
the splitting of `boot_normal` were read in the vendor's U-Boot source, and GP2 was confirmed on the projector. The serial
console showed the way to Android, Android's power off, and the way back:

```
rtc[2] value = 0x2                                                       Android was turned off: standby
MMC write: dev # 2, block # 16, count 64 ... 64 blocks written: OK       power key: the SPL goes to LBA 16
resetting ...
gate: warm start (GP5 52554e31), booting                                 Linux U-Boot: no second press
```
