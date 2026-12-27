#!/system/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 smj-0712
# to-linux.sh - run in Android: Linux starts next (only for the dual boot layout made by t08dual.py).
# Normally not needed: restarting Android is enough. It is the way back after "h713-os android --stay" or "h713-os auto off".
#   adb push to-linux.sh /data/local/tmp/ ; adb shell sh /data/local/tmp/to-linux.sh
D=${H713_OS_DEV:-/dev/block/mmcblk0}
T=${TMPDIR:-/data/local/tmp}/h713-spl.$$
fail() { echo "error: $1"; rm -f "$T" "$T.2"; exit 1; }
get() { dd if="$D" of="$2" bs=512 skip="$1" count=64 2>/dev/null; }

get 14528 "$T" || fail "cannot read the eMMC"
[ "$(dd if="$T" bs=1 skip=4 count=8 2>/dev/null)" = "eGON.BT0" ] || fail "no saved Linux SPL"
[ "$(dd if="$T" bs=1 skip=20 count=3 2>/dev/null)" = "SPL" ] || fail "the saved copy is not a Linux SPL"
for lba in 14464 16; do
	dd if="$T" of="$D" bs=512 seek=$lba count=64 conv=notrunc,fsync 2>/dev/null || fail "LBA $lba: write refused"
	get $lba "$T.2"
	cmp -s "$T" "$T.2" || fail "LBA $lba reads back differently"
done
rm -f "$T" "$T.2"
sync
echo "next start: Linux (press the power key once if the screen stays dark)"
[ "$1" = "--no-reboot" ] || reboot
