#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 smj-0712
# All tests, on model files in a temporary folder. They need no projector and touch none.
#
#   bash tests/run.sh             the boot logic. Needs python3, gcc and the network, and javac for the apps; under a minute
#   sudo bash tests/run.sh all    the installation as well. Needs root, e2fsprogs 1.47, f2fs-tools and 12 GB free; some minutes
#
# TMPDIR says where the temporary folder goes (default /var/tmp). Without a network see vendor_parts.py.
set -euo pipefail
cd "$(dirname "$0")"
export PYTHONDONTWRITEBYTECODE=1

work=$(mktemp -d -p "${TMPDIR:-/var/tmp}" t08dual-test.XXXXXX)
trap 'rm -rf "$work"' EXIT
if [ "${1:-}" = all ]; then
	[ "$(id -u)" = 0 ] || { echo "The installation test needs root: sudo bash tests/run.sh all"; exit 1; }
	[ "$(df --output=avail -BG "$work" | tail -1 | tr -dc 0-9)" -ge 12 ] || { echo "The installation test needs 12 GB free in ${TMPDIR:-/var/tmp}"; exit 1; }
fi

mkdir "$work/boot" "$work/install"
python3 vendor_parts.py "$work/boot"
gcc -std=gnu11 -O1 -Wall -I "$work/boot" -o "$work/boot/vendor_uboot" vendor_uboot.c
if command -v javac >/dev/null; then
	javac -encoding UTF-8 -d "$work/boot" AppCli.java ../android/shared/src/com/smj0712/hy300t08/dualboot/Boot.java
fi
python3 boot_sim.py "$work/boot"
if [ "${1:-}" = all ]; then
	python3 install_test.py "$work/install"
fi
echo "All tests passed."
