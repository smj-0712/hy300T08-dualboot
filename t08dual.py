#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 smj-0712
"""t08dual.py - Linux and the stock Android side by side on the eMMC of an HY300 T08 projector (Allwinner H713).

Runs on a Linux PC as root. The projector's eMMC has to be visible as a USB drive (FEL + u-boot-installer.bin).

  python3 t08dual.py check  --stock emmc-full.img     look at the stock dump, nothing else
  python3 t08dual.py backup                           back up the Linux on the projector (only reads it)
  python3 t08dual.py build  --stock emmc-full.img     put the new layout together on the PC and check it
  python3 t08dual.py write                            write it to the projector and compare (asks for YES)

  python3 t08dual.py switch linux|android             from the PC, when something went wrong: what starts next
  python3 t08dual.py undo                             back to the Linux-only state in the backup

The first boot loader, 32 KiB at LBA 16, decides what starts.
  LBA    16  the boot loader that runs (Linux SPL or stock boot0)
  LBA   256  copy of the stock boot0 (LBA 16 of the dump, 640 MHz); the boot ROM's second choice if LBA 16 is damaged
  LBA 14464  "next": what the stock U-Boot copies to LBA 16 on the way back from Android
  LBA 14528  copy of the Linux SPL
  LBA 14592  the setting for what comes after Android (h713-os after, or the Dual boot app); empty means Linux
The secure storage (LBA 12288-14335: HDCP keys, MAC addresses, serial number) is never written.
"""

import argparse
import errno
import fcntl
import hashlib
import json
import os
import re
import shutil
import signal
import struct
import subprocess
import sys
import time
import uuid
import zlib

VERSION = "1.6"
SECT = 512
MIB = 1 << 20
DISK = 15269888                     # sectors of the T08's eMMC (unit202311 in allwinner-h713-linux)
LAST_USABLE = DISK - 34
LOCK_FIRST, LOCK_LAST = 12288, 14335

STAGE_N = 64                        # first boot loader, 32 KiB
ACTIVE, BOOT0, NEXT, SPLCOPY = 16, 256, 14464, 14528
AFTER, AFTER_N = 14592, 8           # one sector is used; 8 are kept free, because the kernel writes 4 KiB at a time
UBOOT_LBA, UBOOT_N = 2048, 10240
ENV_LBA, ENV_N = 14336, 128
HEAD_N = 16384                      # the first 8 MiB go into the backup as they are
TAIL_LBA, TAIL_N = DISK - 33, 33

BLKFLSBUF, BLKRRPART = 0x1261, 0x125F

# The stock partition table, as in installer/h713/profiles/hy300_t08.py of allwinner-h713-linux (0 = up to the end)
STOCK_PARTS = [
    ("bootloader_a", 73728, 65536), ("bootloader_b", 139264, 65536), ("env_a", 204800, 512),
    ("env_b", 205312, 512), ("boot_a", 205824, 131072), ("boot_b", 336896, 131072),
    ("vendor_boot_a", 467968, 65536), ("vendor_boot_b", 533504, 65536), ("super", 599040, 6291456),
    ("misc", 6890496, 32768), ("vbmeta_a", 6923264, 256), ("vbmeta_b", 6923520, 256),
    ("vbmeta_system_a", 6923776, 128), ("vbmeta_system_b", 6923904, 128),
    ("vbmeta_vendor_a", 6924032, 128), ("vbmeta_vendor_b", 6924160, 128), ("frp", 6924288, 1024),
    ("empty", 6925312, 30720), ("metadata", 6956032, 32768), ("private", 6988800, 32768),
    ("dtbo_a", 7021568, 4096), ("dtbo_b", 7025664, 4096), ("media_data", 7029760, 32768),
    ("Reserve0", 7062528, 32768), ("UDISK", 7095296, 0),
]
UDISK_LBA = 7095296
# The Linux-only layout, as in installer/h713/layout.py
LINUX_BOOT = (16384, 262144)
LINUX_ROOT = (278528, 14991327)
LINUX_NAMES = ["hy310-spl", "hy310-uboot", "hy310-keys", "hy310-env", "hy310-boot", "hy310-rootfs"]

BOOT_NORMAL = "sunxi_flash read 45000000 boot;bootm 45000000"
# RTC GP5 = "RUN1" means that Linux sent us: clear the mark and start Android. Otherwise put the Linux SPL back and reset.
# So the first stage is the stock one while Android runs, and Android's "Power Off" ends in the stock standby.
# This U-Boot has no "if". "run a b c" stops at the first variable whose command fails, and that serves as the condition:
# _t did Linux send us, _m clear the mark, _r read the SPL (this also gives the RTC time to take the write), _n is the mark
# really gone, _b start Android. tests/boot_sim.py goes through what happens when one of them fails.
# boot_normal keeps its form because the stock U-Boot also cuts it into fields itself (at most 8 of 15 characters).
BACK_CMD = "mmc dev 2;run h713_t h713_m h713_r h713_n h713_b;run h713_r;mmc write 50000000 10 40;run h713_t h713_b;mw.l 7090114 52554e31;reset"
BACK_VARS = (("h713_t", "itest.l *7090114 == 52554e31"),
             ("h713_n", "itest.l *7090114 != 52554e31"),
             ("h713_m", "mw.l 7090114 0"),
             ("h713_r", "mmc read 50000000 3880 40"),
             ("h713_b", "bootm 45000000"))
BOOT_NORMAL_NEW = "sunxi_flash read 45000000 boot;run h713_back;bootm 45000000"

# What goes into the Linux root: file in projector/, path on the projector, mode
PROJECTOR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "projector")
ROOT_FILES = (
    ("h713-os", "/usr/local/sbin/h713-os", 0o755),
    ("10-t08dual.conf", "/etc/systemd/system/dev-disk-by\\x2dpartlabel-hy310\\x2dkeys.device.d/10-t08dual.conf", 0o644),
    ("h713-androidoff", "/usr/local/sbin/h713-androidoff", 0o755),
    ("h713-androidoff.service", "/etc/systemd/system/h713-androidoff.service", 0o644))
LAUNCHER = ("60-android.conf", "/etc/h713/launcher.d/60-android.conf", 0o644)


class Stop(Exception):
    """A reason to stop, shown to the user."""


def say(s=""):
    print(s, flush=True)


def good(s):
    say("  [ok] " + s)


def note(s):
    say("  [note] " + s)


def warn(s):
    say("  [warning] " + s)


def run(cmd, okay=(0,), show=False):
    env = dict(os.environ, LC_ALL="C")
    try:
        p = subprocess.run(cmd, stdout=None if show else subprocess.PIPE,
                           stderr=None if show else subprocess.STDOUT, env=env)
    except FileNotFoundError:
        raise Stop("Command not found: %s  (Debian, Ubuntu: apt install e2fsprogs f2fs-tools)" % cmd[0])
    out = (p.stdout or b"").decode("utf-8", "replace")
    if p.returncode not in okay:
        raise Stop("Failed: %s (exit code %d)\n%s" % (" ".join(cmd), p.returncode, out[-1500:]))
    return p.returncode, out


def need_tools(*names):
    missing = [n for n in names if not shutil.which(n)]
    if missing:
        raise Stop("Missing tools: %s\n  Debian, Ubuntu: apt install e2fsprogs f2fs-tools" % ", ".join(missing))


def crc32(b):
    return zlib.crc32(b) & 0xFFFFFFFF


def sha(b):
    return hashlib.sha256(b).hexdigest()


def projector_file(name):
    try:
        with open(os.path.join(PROJECTOR, name), encoding="utf-8") as f:
            return f.read()
    except OSError:
        raise Stop("projector/%s is missing. t08dual.py needs the projector folder of its repository next to it." % name)


# ------------------------------------------------------------------ reading and writing

class Src:
    """A file or block device, read in sectors. Past the end it reads as zeros."""

    def __init__(self, path, writable=False):
        self.path = path
        flags = os.O_RDWR | os.O_EXCL if writable else os.O_RDONLY
        for left in range(10, -1, -1):
            try:
                self.fd = os.open(path, flags)
                break
            except OSError as e:
                if e.errno == errno.EBUSY and left:
                    time.sleep(0.5)         # udev holds a drive for a moment when it has just appeared
                    continue
                if e.errno == errno.EBUSY:
                    raise Stop("%s is in use by another program (mounted?). Unmount it and run this again." % path)
                raise Stop("Cannot open %s: %s" % (path, e.strerror))
        self.size = os.lseek(self.fd, 0, os.SEEK_END)

    def pread(self, off, n):
        parts, left = [], n
        while left:
            b = os.pread(self.fd, min(left, 8 * MIB), off)
            if not b:
                parts.append(b"\0" * left)
                break
            parts.append(b)
            off += len(b)
            left -= len(b)
        return b"".join(parts)

    def read(self, lba, n):
        return self.pread(lba * SECT, n * SECT)

    def write(self, lba, data):
        if len(data) % SECT:
            raise Stop("Internal error: write that is not whole sectors")
        end = lba + len(data) // SECT - 1
        if lba <= LOCK_LAST and end >= LOCK_FIRST:
            raise Stop("Internal error: stopped a write to the secure storage (LBA %d-%d)" % (LOCK_FIRST, LOCK_LAST))
        if lba < 0 or end >= DISK:
            raise Stop("Internal error: write outside the disk")
        off, view = lba * SECT, memoryview(data)
        while view:
            n = os.pwrite(self.fd, view[:4 * MIB], off)
            off += n
            view = view[n:]

    def flush(self):
        """Write everything out and make the next read come from the device, not from the cache."""
        os.fsync(self.fd)
        try:
            fcntl.ioctl(self.fd, BLKFLSBUF)
        except OSError:
            pass
        try:
            os.posix_fadvise(self.fd, 0, 0, os.POSIX_FADV_DONTNEED)
        except OSError:
            pass

    def close(self):
        os.close(self.fd)


def file_sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(8 * MIB)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


# ------------------------------------------------------------------ GPT

class Entry:
    def __init__(self, raw):
        self.raw = bytes(raw)
        self.first, self.last, self.attr = struct.unpack_from("<QQQ", raw, 32)
        self.name = raw[56:128].decode("utf-16-le", "replace").split("\0")[0]

    @property
    def used(self):
        return any(self.raw[:16])

    @property
    def sectors(self):
        return self.last - self.first + 1


class Gpt:
    def __init__(self, rd, backup=False):
        h = rd(DISK - 1 if backup else 1, 1)
        if h[:8] != b"EFI PART":
            raise ValueError("no GPT signature")
        hsz, hcrc = struct.unpack_from("<II", h, 12)
        self.my, self.alt, self.first, self.last = struct.unpack_from("<QQQQ", h, 24)
        self.table, self.n, self.esz, tcrc = struct.unpack_from("<QIII", h, 72)
        if not 92 <= hsz <= SECT or self.esz != 128 or not 1 <= self.n <= 128 or self.table >= DISK:
            raise ValueError("strange values in the GPT header")
        hh = bytearray(h[:hsz])
        hh[16:20] = b"\0" * 4
        if crc32(bytes(hh)) != hcrc:
            raise ValueError("wrong CRC of the GPT header")
        tab = rd(self.table, (self.n * 128 + SECT - 1) // SECT)[:self.n * 128]
        if crc32(tab) != tcrc:
            raise ValueError("wrong CRC of the GPT table")
        self.header, self.hsz = h, hsz
        self.entries = [Entry(tab[i * 128:(i + 1) * 128]) for i in range(self.n)]
        self.parts = {e.name: (e.first, e.sectors) for e in self.entries if e.used}
        self.names = [e.name for e in self.entries if e.used]


def gpt_entry(template, name, first, last, uniq=None, attr=None):
    e = bytearray(template)
    if uniq is not None:
        e[16:32] = uuid.UUID(uniq).bytes_le
    struct.pack_into("<QQ", e, 32, first, last)
    if attr is not None:
        struct.pack_into("<Q", e, 48, attr)
    e[56:128] = name.encode("utf-16-le").ljust(72, b"\0")
    return bytes(e)


def gpt_sectors(stock, entries):
    """A table with 28 entries (LBA 2-8) from the stock header. The usual 128 entries would run over the boot loader at LBA 16."""
    if len(entries) > 28:
        raise Stop("Internal error: more than 28 GPT entries")
    tab = b"".join(entries).ljust(28 * 128, b"\0")

    def header(my, alt, table):
        h = bytearray(stock.header)
        struct.pack_into("<QQ", h, 24, my, alt)
        struct.pack_into("<QIII", h, 72, table, 28, 128, crc32(tab))
        struct.pack_into("<I", h, 16, 0)
        struct.pack_into("<I", h, 16, crc32(bytes(h[:stock.hsz])))
        return bytes(h)

    btab = DISK - 1 - 7
    return {1: header(1, DISK - 1, 2) + tab, btab: tab + header(DISK - 1, 1, btab)}


# ------------------------------------------------------------------ boot loaders and environments

def egon(b):
    """What the 32 KiB of a first boot loader are: 'linux' (SPL), 'android' (stock boot0), or None if the checksum is wrong."""
    if len(b) < STAGE_N * SECT or b[4:12] != b"eGON.BT0":
        return None
    stored, length = struct.unpack_from("<II", b, 12)
    if length % 4 or not 1024 <= length <= STAGE_N * SECT:
        return None
    words = struct.unpack("<%dI" % (length // 4), b[:length])
    if (sum(words) - words[3] + 0x5F0A6C39) & 0xFFFFFFFF != stored:
        return None
    return "linux" if b[0x14:0x17] == b"SPL" else "android"


class Env:
    """U-Boot environment: CRC32 in the first 4 bytes, then k=v\\0 ... \\0\\0. The stock ones have a zero as fifth byte."""

    def __init__(self, raw, sizes):
        for size in sizes:
            if len(raw) >= size and struct.unpack_from("<I", raw, 0)[0] == crc32(raw[4:size]):
                self.size = size
                break
        else:
            raise ValueError("wrong CRC")
        self.tail = raw[self.size:]
        self.lead = b"\0" if raw[4] == 0 else b""
        body = raw[4 + len(self.lead):self.size]
        self.items = []
        for x in body.split(b"\0\0", 1)[0].split(b"\0"):
            if x:
                k, _, v = x.partition(b"=")
                self.items.append([k.decode("latin1"), v.decode("latin1")])
        if not self.items:
            raise ValueError("empty")

    def get(self, key):
        return next((v for k, v in self.items if k == key), None)

    def set(self, key, value):
        for it in self.items:
            if it[0] == key:
                it[1] = value
                return
        self.items.append([key, value])

    def pack(self):
        body = self.lead + b"\0".join(("%s=%s" % (k, v)).encode("latin1") for k, v in self.items) + b"\0\0"
        if len(body) > self.size - 4:
            raise Stop("The environment is too large")
        body = body.ljust(self.size - 4, b"\0")
        return struct.pack("<I", crc32(body)) + body + self.tail


STOCK_ENV_SIZES = (0x20000, 0x10000, 0x40000, 0x8000, 0x4000)


def f2fs_used(rd, lba):
    """(MiB in use, MiB in total) or None, from the newer one of the two checkpoints."""
    s = rd(lba, 8)[1024:]
    if struct.unpack_from("<I", s, 0)[0] != 0xF2F52010:
        return None
    segblk = 1 << struct.unpack_from("<I", s, 20)[0]
    total, = struct.unpack_from("<Q", s, 36)
    cp, = struct.unpack_from("<I", s, 76)
    best = None
    for blk in (cp, cp + segblk):
        ver, _user, valid = struct.unpack_from("<QQQ", rd(lba + blk * 8, 1), 0)
        if valid <= total and (best is None or ver > best[0]):
            best = (ver, valid)
    return (best[1] * 4096 // MIB, total * 4096 // MIB) if best else None


def misc_slot(b):
    """The slot ('a' or 'b') that the A/B control block in the misc partition points to, or None."""
    c = b[2048:2080]
    if len(c) < 32 or struct.unpack_from("<I", c, 4)[0] != 0x42414342 or crc32(c[:28]) != struct.unpack_from("<I", c, 28)[0]:
        return None
    best = None
    for i in range(2):
        s = c[12 + 2 * i]
        prio, tries, okay = s & 15, (s >> 4) & 7, s >> 7
        if prio and (okay or tries) and (best is None or prio > best[0]):
            best = (prio, i)
    return "ab"[best[1]] if best else None


# ------------------------------------------------------------------ the stock dump

class Stock:
    def __init__(self, path):
        self.path = os.path.abspath(os.path.expanduser(path))
        self.src = Src(self.path)
        self.read = self.src.read


def check_stock(st, ignore_p25=False):
    """Does the dump match everything this script takes for granted? Stops at the first thing that does not."""
    say("Checking the stock dump: %s" % st.path)
    if st.src.size != DISK * SECT:
        raise Stop("The dump has %d bytes. A full dump of this T08 has %d bytes." % (st.src.size, DISK * SECT))
    try:
        g = st.gpt = Gpt(st.read)
    except ValueError as e:
        raise Stop("Partition table of the dump: %s" % e)
    want = [(n, a, c or LAST_USABLE - a + 1) for n, a, c in STOCK_PARTS]
    have = [(e.name, e.first, e.sectors) for e in g.entries if e.used]
    if have != want:
        raise Stop("The partition table of the dump is not the stock one of this T08 (25 partitions): %r" % (have,))
    if g.first != 73728 or g.last != LAST_USABLE or g.table != 2:
        raise Stop("Unexpected GPT header in the dump (first %d, last %d, table %d)" % (g.first, g.last, g.table))
    good("size and all 25 partitions as on the stock T08")

    st.boot0 = st.read(ACTIVE, STAGE_N)
    if egon(st.boot0) != "android":
        raise Stop("LBA 16 of the dump is not a valid stock boot0")
    clk = struct.unpack_from("<I", st.boot0, 0x38)[0]
    other = st.read(BOOT0, STAGE_N)
    clk2 = struct.unpack_from("<I", other, 0x38)[0] if egon(other) else None
    good("stock boot0 (LBA 16): checksum fine, DRAM %d MHz" % clk)
    if clk != 640:
        raise Stop("The boot0 at LBA 16 sets the DRAM to %d MHz instead of 640. The dump may be from another model." % clk)
    if clk2 and clk2 != clk:
        note("the boot0 at LBA 256 is for %d MHz and is not used; a copy of the one at LBA 16 goes there" % clk2)

    st.envs = {}
    for name in ("env_a", "env_b"):
        lba, n = g.parts[name]
        raw = st.read(lba, n)
        try:
            env = Env(raw, STOCK_ENV_SIZES)
        except ValueError:
            note("%s is empty or has a wrong CRC and stays as it is" % name)
            continue
        if env.get("boot_normal") != BOOT_NORMAL:
            raise Stop("boot_normal in %s is not the expected one: %r" % (name, env.get("boot_normal")))
        st.envs[name] = env
    if not st.envs:
        raise Stop("Could not read any stock environment")
    good("stock environment readable: %s (size 0x%x)" % (", ".join(st.envs), list(st.envs.values())[0].size))

    for lba in (24576, 32800):
        pkg = st.read(lba, 2432)
        m = re.search(rb"U-Boot 2018\.05[ -~]{0,60}", pkg)
        if b"MMC write: dev" not in pkg or b"sunxi_flash" not in pkg:
            raise Stop("No mmc write command in the stock U-Boot at LBA %d" % lba)
        for w in (b"return true/false on integer compare", b"memory write (fill)", b"Perform RESET of the CPU"):
            if w not in pkg:
                raise Stop("The stock U-Boot at LBA %d lacks a command that is needed: %r" % (lba, w))
        good("stock U-Boot at LBA %d has all commands needed (%s)" % (lba, m.group().decode() if m else "no version string"))

    lba, _n = g.parts["misc"]
    st.slot = misc_slot(st.read(lba, 8))
    slot = st.slot or "a"
    if st.slot:
        good("Android boot slot: _%s" % slot)
    else:
        note("no A/B data in misc, taking slot _a")
    if st.read(g.parts["boot_" + slot][0], 1)[:8] != b"ANDROID!" or \
       st.read(g.parts["vendor_boot_" + slot][0], 1)[:8] != b"VNDRBOOT" or \
       st.read(g.parts["super"][0] + 8, 1)[:4] != b"gDla":
        raise Stop("One of Android's images is empty (boot_%s, vendor_boot_%s, super)" % (slot, slot))
    if "env_" + slot not in st.envs:
        raise Stop("Could not read env_%s, the environment of the boot slot" % slot)
    good("boot_%s, vendor_boot_%s and super are there" % (slot, slot))
    vb = st.read(g.parts["vendor_boot_" + slot][0], 8)
    note("SELinux: %s" % ("Android starts permissive" if b"androidboot.selinux=permissive" in vb else "no permissive flag in vendor_boot"))

    for a, b, what in ((UBOOT_LBA, LOCK_FIRST, "Linux U-Boot"), (ENV_LBA, AFTER + AFTER_N, "Linux environment, saved copies and the setting")):
        if any(st.read(a, b - a)):
            raise Stop("LBA %d-%d is not empty in the dump, but the new layout needs it (%s)." % (a, b - 1, what))
    good("LBA 2048-12287 and 14336-14599, where the Linux boot loader goes, are empty in the stock layout")

    st.udisk = f2fs_used(st.read, UDISK_LBA)
    if not st.udisk:
        raise Stop("No f2fs in UDISK. If this firmware encrypts the whole data partition, this method does not fit it.")
    note("Android's data in the dump: %d of %d MiB in use (not copied, Android starts empty)" % st.udisk)

    # UDISK moves from partition 25 to 27. Say so if anything looks for it by number instead of by name.
    hits, tail, lba = [], b"", 73728
    while lba < UDISK_LBA:
        n = min(16384, UDISK_LBA - lba)
        buf = tail + st.read(lba, n)
        for m in re.finditer(rb"mmcblk0p25(?![0-9])", buf):
            text = re.sub(rb"[^ -~]+", b" ", buf[max(0, m.start() - 60):m.end() + 40]).decode()
            hits.append((lba + (m.start() - len(tail)) // SECT, text.strip()))
        tail = buf[-10:]
        lba += n
    if hits:
        warn("the stock system uses partition number 25 (mmcblk0p25) in %d places:" % len(hits))
        for at, text in hits[:8]:
            say("      LBA %d: %s" % (at, text))
        if not ignore_p25:
            raise Stop("UDISK becomes number 27, so Android may not find its data partition. Look at the places above first.\n"
                       "  Add --ignore-p25 only when you know that they do not matter.")
    else:
        good("nothing in the stock system looks for UDISK by its number (mmcblk0p25)")


# ------------------------------------------------------------------ finding and opening the projector

def find_dev(given):
    if given:
        return given
    hits = []
    for name in sorted(os.listdir("/sys/block")):
        if not name.startswith("sd"):
            continue
        try:
            with open("/sys/block/%s/size" % name) as f:
                if int(f.read()) == DISK:
                    hits.append("/dev/" + name)
        except (OSError, ValueError):
            pass
    if len(hits) == 1:
        return hits[0]
    if not hits:
        raise Stop("The projector's eMMC is not visible.\n"
                   "  In FEL mode: ./sunxi-fel uboot ./u-boot-installer.bin  (a USB 2.0 hub in between can help)\n"
                   "  Run this again when lsblk shows a drive of 7.3G.")
    raise Stop("More than one drive has the right size: %s  Name the projector's one with --dev." % ", ".join(hits))


def open_dev(path, writable=False):
    dev = Src(path, writable)
    if dev.size != DISK * SECT:
        raise Stop("%s does not have the size of the T08's eMMC (%d sectors, expected %d)" % (path, dev.size // SECT, DISK))
    return dev


def lock_sha(rd):
    return sha(rd(LOCK_FIRST, LOCK_LAST - LOCK_FIRST + 1))


def load_json(path, what):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        raise Stop("%s not found: %s" % (what, path))


def save_json(path, d):
    with open(path + ".tmp", "w") as f:
        json.dump(d, f, indent=1, ensure_ascii=False)
    os.replace(path + ".tmp", path)


def free_space(path, need_mib):
    st = os.statvfs(path)
    have = st.f_bavail * st.f_frsize // MIB
    if have < need_mib:
        raise Stop("Not enough free space in %s: %d MiB needed, %d MiB left" % (path, need_mib, have))


def ext4_dirty(path):
    """True if it was not shut down cleanly. e2fsck -n skips a journal it would have to replay and still returns 0, so look at the flag too."""
    with open(path, "rb") as f:
        f.seek(1024)
        s = f.read(1024)
    if s[0x38:0x3A] != b"\x53\xEF":
        raise Stop("Not an ext4 file system: %s" % path)
    recover = struct.unpack_from("<I", s, 0x60)[0] & 4
    code, out = run(["e2fsck", "-fn", path], okay=(0, 4, 8, 12))
    if "unsupported feature" in out or "newer version of e2fsck" in out:
        raise Stop("The e2fsprogs on this PC are too old: 1.47 or newer is needed.")
    return bool(recover or code)


# ------------------------------------------------------------------ backup

def cmd_backup(a):
    need_tools("e2image", "e2fsck")
    work = a.work
    bdir = os.path.join(work, "backup")
    if os.path.exists(os.path.join(bdir, "backup.json")) and not a.force:
        raise Stop("There is a backup already: %s\n  --force makes a new one in its place." % bdir)
    path = find_dev(a.dev)
    dev = open_dev(path)
    try:
        g = Gpt(dev.read)
    except ValueError as e:
        raise Stop("Partition table of the projector: %s" % e)
    if g.names != LINUX_NAMES or g.parts["hy310-boot"] != LINUX_BOOT or g.parts["hy310-rootfs"] != LINUX_ROOT:
        raise Stop("The projector does not have the Linux-only layout: %s" % ", ".join(g.names))
    say("Backing up Linux: %s -> %s (nothing is written to the projector)" % (path, bdir))
    os.makedirs(bdir, mode=0o700, exist_ok=True)
    free_space(bdir, 3072)

    head = dev.read(0, HEAD_N)
    at = lambda lba, n: head[lba * SECT:(lba + n) * SECT]
    if egon(at(ACTIVE, STAGE_N)) != "linux":
        raise Stop("LBA 16 of the projector is not a Linux SPL")
    if at(UBOOT_LBA, 1)[:4] != b"\xd0\x0d\xfe\xed":
        raise Stop("No Linux U-Boot at LBA 2048 of the projector")
    try:
        env = Env(at(ENV_LBA, ENV_N), (ENV_N * SECT,))
    except ValueError as e:
        raise Stop("Environment of the Linux U-Boot: %s" % e)
    if "mmc 1:5 " not in (env.get("boot_emmc") or ""):
        raise Stop("boot_emmc in the Linux environment is not the expected one: %r" % env.get("boot_emmc"))
    good("SPL, U-Boot and environment are fine (h713_project=%s)" % env.get("h713_project"))
    files = {"head.bin": head, "tail.bin": dev.read(TAIL_LBA, TAIL_N)}
    for name, data in files.items():
        with open(os.path.join(bdir, name), "wb") as f:
            f.write(data)
        os.chmod(os.path.join(bdir, name), 0o600)

    say("  Copying /boot, 128 MiB ...")
    boot = os.path.join(bdir, "boot.raw")
    with open(boot, "wb") as f:
        lba, n = LINUX_BOOT
        for i in range(0, n, 8192):
            f.write(dev.read(lba + i, min(8192, n - i)))
    dev.close()

    root = os.path.join(bdir, "rootfs.raw")
    if os.path.exists(root):
        os.unlink(root)
    say("  Copying the root file system, only the blocks in use ...")
    run(["e2image", "-ra", "-p", "-o", str(LINUX_ROOT[0] * SECT), path, root], show=True)
    say()
    with open(root, "r+b") as f:
        f.truncate(LINUX_ROOT[1] * SECT)
    for p in (boot, root):
        if ext4_dirty(p):
            warn("%s was not shut down cleanly; build will repair a copy of it" % os.path.basename(p))
        else:
            good("%s is a clean file system" % os.path.basename(p))
    meta = {"version": VERSION, "time": time.strftime("%Y-%m-%d %H:%M:%S"), "lock_sha256": lock_sha(lambda l, n: at(l, n)),
            "sha256": {n: file_sha(os.path.join(bdir, n)) for n in ("head.bin", "tail.bin", "boot.raw")}}
    save_json(os.path.join(bdir, "backup.json"), meta)
    say("Backup finished. Next: python3 t08dual.py build --stock emmc-full.img")


def load_backup(work):
    bdir = os.path.join(work, "backup")
    meta = load_json(os.path.join(bdir, "backup.json"), "Backup")
    for n, h in meta["sha256"].items():
        if file_sha(os.path.join(bdir, n)) != h:
            raise Stop("A file of the backup has changed: %s" % n)
    if os.path.getsize(os.path.join(bdir, "rootfs.raw")) != LINUX_ROOT[1] * SECT:
        raise Stop("rootfs.raw in the backup has the wrong size")
    with open(os.path.join(bdir, "head.bin"), "rb") as f:
        head = f.read()
    return bdir, meta, head


# ------------------------------------------------------------------ build

def put_file(root, path, text, mode):
    full = root + path
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(full, mode)
    os.chown(full, 0, 0)


class Mounts:
    """Mounts image files for a moment and unmounts all of them at the end, whatever happens."""

    def __init__(self, base):
        self.base, self.dirs = base, []

    def add(self, img, name, opts):
        d = os.path.join(self.base, name)
        os.makedirs(d, exist_ok=True)
        run(["mount", "-t", "ext4", "-o", "loop," + opts, img, d])
        self.dirs.append(d)
        return d

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        os.sync()
        for d in reversed(self.dirs):
            run(["umount", d])
            os.rmdir(d)


def same_tree(a, b):
    """Are two folders the same: types, modes, owners, times, links, extended attributes and contents? Returns the number of entries."""
    count, todo, links = 0, [""], {}
    while todo:
        rel = todo.pop()
        names = sorted(os.listdir(a + rel))
        if names != sorted(os.listdir(b + rel)):
            raise Stop("The copy differs in the list of files: %s" % (rel or "/"))
        for n in names + ([""] if not rel else []):
            r = rel + "/" + n if n else rel
            pa, pb = a + r, b + r
            x, y = os.lstat(pa or "/"), os.lstat(pb or "/")
            d = (x.st_mode & 0o170000) == 0o040000
            if (x.st_mode, x.st_uid, x.st_gid, x.st_rdev, x.st_mtime_ns) != (y.st_mode, y.st_uid, y.st_gid, y.st_rdev, y.st_mtime_ns) \
                    or not d and (x.st_size, x.st_nlink) != (y.st_size, y.st_nlink):
                raise Stop("The copy differs in mode, owner, time or size: %s" % (r or "/"))
            xa, xb = (dict((k, os.getxattr(q, k, follow_symlinks=False)) for k in os.listxattr(q, follow_symlinks=False)) for q in (pa, pb))
            if xa != xb:
                raise Stop("The copy differs in the extended attributes: %s" % (r or "/"))
            kind = x.st_mode & 0o170000
            if kind == 0o120000 and os.readlink(pa) != os.readlink(pb):
                raise Stop("The copy differs in a link: %s" % r)
            if kind == 0o100000:
                if x.st_nlink > 1 and links.setdefault(x.st_ino, y.st_ino) != y.st_ino:
                    raise Stop("The copy differs in a hard link: %s" % r)
                with open(pa, "rb") as fa, open(pb, "rb") as fb:
                    while True:
                        ca, cb = fa.read(MIB), fb.read(MIB)
                        if ca != cb:
                            raise Stop("The copy differs in the contents: %s" % r)
                        if not ca:
                            break
            count += 1
            if d and n:
                todo.append(r)
    return count


def build_root(raw, img, work, root_mib):
    """Move the root in the backup to a new, smaller ext4 and add the switch tools. Returns its size in MiB."""
    src = raw
    if ext4_dirty(raw):
        note("the root file system was not shut down cleanly; repairing a copy of it")
        src = os.path.join(work, "fixed.raw")
        run(["cp", "--sparse=always", "--reflink=auto", raw, src])
        run(["e2fsck", "-fy", src], okay=(0, 1))
    with open(src, "rb") as f:
        f.seek(1024 + 0x68)
        fsid = str(uuid.UUID(bytes=f.read(16)))
    room = (LAST_USABLE - UDISK_LBA + 1 - LINUX_BOOT[1]) * SECT // MIB
    with Mounts(work) as m:
        old = m.add(src, "mnt-old", "ro")
        v = os.statvfs(old)
        used = (v.f_blocks - v.f_bfree) * v.f_frsize // MIB + 1
        least = used + 100 + 128                # about 100 MiB for journal and tables of the new file system, 128 MiB to spare
        want = root_mib or max(2048, -(-(used + 100 + 300) // 64) * 64)
        if want < least:
            raise Stop("The Linux root needs at least %d MiB (it holds %d MiB now)" % (least, used))
        if room - want < 1024:
            raise Stop("Only %d MiB would be left for Android's data; at least 1024 are needed. Delete something in Linux or set a smaller --root-mib.\n"
                       "  Linux holds %d MiB now, its root needs at least %d MiB, and both systems share %d MiB." % (room - want, used, least, room))
        with open(img, "wb") as f:
            f.truncate(want * MIB)
        run(["mke2fs", "-q", "-F", "-t", "ext4", "-b", "4096", "-L", "hy310-rootfs", "-U", fsid, "-m", "1",
             "-E", "lazy_itable_init=0,lazy_journal_init=0", img])
        new = m.add(img, "mnt-new", "rw")
        say("  Copying the Linux root and comparing it (%d MiB) ..." % used)
        run(["cp", "-a", old + "/.", new + "/"])
        good("%d files of the Linux root are the same as before, contents and permissions" % same_tree(old, new))
        with open(new + "/etc/fstab", encoding="utf-8") as f:
            fstab = f.read()
        if "PARTLABEL=hy310-rootfs" not in fstab or "PARTLABEL=hy310-boot" not in fstab:
            raise Stop("/etc/fstab does not use PARTLABEL. This script cannot handle an fstab that was changed by hand.")
        for name, path, mode in ROOT_FILES:
            put_file(new, path, projector_file(name), mode)
        wants = new + "/etc/systemd/system/sysinit.target.wants"
        os.makedirs(wants, exist_ok=True)
        if not os.path.islink(wants + "/h713-androidoff.service"):
            os.symlink("../h713-androidoff.service", wants + "/h713-androidoff.service")
        launcher = os.path.isdir(new + "/etc/h713/launcher.d")
        if launcher:
            put_file(new, LAUNCHER[1], projector_file(LAUNCHER[0]), LAUNCHER[2])
        v = os.statvfs(new)
        free = v.f_bavail * v.f_frsize // MIB
    run(["e2fsck", "-fn", img])
    if src != raw:
        os.unlink(src)
    good("Linux root %d MiB (%d MiB free)" % (want, free))
    good("added h713-os" + (" and the launcher entry Android" if launcher else " (no launcher folder, so no launcher entry)"))
    return want


PATTERN = bytes((i * 37 + 0xA5) & 0xFF for i in range(4096))


def make_udisk(path, sectors):
    """Make an empty f2fs and return the 4 KiB blocks that mkfs really wrote.

    The file is filled with a pattern first: a block that still shows it was not touched by mkfs. Blocks that mkfs sets
    to zero on purpose are found too. So writing just these blocks over old data on the eMMC gives the same file system
    as running mkfs there.
    """
    blocks = sectors * SECT // 4096
    chunk = PATTERN * 256
    with open(path, "wb") as f:
        left = blocks
        while left:
            n = min(left, 256)
            f.write(chunk[:n * 4096])
            left -= n
    run(["mkfs.f2fs", "-f", "-t", "0", "-g", "android", "-l", "UDISK", path])
    _code, out = run(["fsck.f2fs", "--dry-run", path])
    if "[Fail]" in out:
        raise Stop("The new f2fs failed its check:\n" + out[-1500:])
    ext, start = [], None
    with open(path, "rb") as f:
        for i in range(0, blocks, 256):
            n = min(256, blocks - i)
            b = f.read(n * 4096)
            if b == chunk[:n * 4096]:
                if start is not None:
                    ext.append((start, i - start))
                    start = None
                continue
            for k in range(n):
                touched = b[k * 4096:(k + 1) * 4096] != PATTERN
                if touched and start is None:
                    start = i + k
                elif not touched and start is not None:
                    ext.append((start, i + k - start))
                    start = None
    if start is not None:
        ext.append((start, blocks - start))
    return ext


def cmd_build(a):
    need_tools("e2fsck", "mke2fs", "mkfs.f2fs", "fsck.f2fs", "mount", "umount", "cp")
    if os.geteuid():
        raise Stop("Run this as root (it has to mount images)")
    for f in ROOT_FILES + (LAUNCHER,):
        projector_file(f[0])
    st = Stock(a.stock)
    check_stock(st, a.ignore_p25)
    say("Checking the Linux backup")
    bdir, meta, head = load_backup(a.work)
    at = lambda lba, n: head[lba * SECT:(lba + n) * SECT]
    if lock_sha(st.read) == meta["lock_sha256"]:
        good("the dump and the projector have the same secure storage (same unit)")
    else:
        warn("the secure storage of the dump differs from the projector's. The projector keeps its own; the one in the dump is not used.")

    out = os.path.join(a.work, "dual")
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out, mode=0o700)
    free_space(out, 6144)

    root = os.path.join(out, "rootfs.img")
    want = build_root(os.path.join(bdir, "rootfs.raw"), root, out, a.root_mib)

    boot = os.path.join(out, "boot.img")
    run(["cp", "--reflink=auto", os.path.join(bdir, "boot.raw"), boot])
    if ext4_dirty(boot):
        note("/boot was not shut down cleanly; repairing a copy of it")
        run(["e2fsck", "-fy", boot], okay=(0, 1))

    # --- the new partition table
    boot_lba = UDISK_LBA
    root_lba = boot_lba + LINUX_BOOT[1]
    root_n = want * MIB // SECT
    ud_lba = root_lba + root_n
    ud_n = LAST_USABLE - ud_lba + 1
    old = [e.raw for e in st.gpt.entries if e.used]
    ents = old[:24] + [
        gpt_entry(old[24], "hy310-boot", boot_lba, root_lba - 1, "f6d66c6c-2079-4e06-b550-4f37e6c5ab84", 1 << 63),
        gpt_entry(old[24], "hy310-rootfs", root_lba, ud_lba - 1, "45f95906-692a-4dcf-94e5-10bf1672909d", 1 << 63),
        gpt_entry(old[24], "UDISK", ud_lba, LAST_USABLE)]
    gpt = gpt_sectors(st.gpt, ents)

    # --- an empty data partition for Android
    say("  Making Android's data partition (f2fs) ...")
    ud_ext = make_udisk(os.path.join(out, "udisk.img"), ud_n)
    good("Android data %d MiB" % (ud_n * SECT // MIB))

    # --- boot loaders and environments
    spl = at(ACTIVE, STAGE_N)
    env = Env(at(ENV_LBA, ENV_N), (ENV_N * SECT,))
    for it in env.items:                # U-Boot reads partition numbers as hex: 25 = 0x19, 26 = 0x1a
        it[1] = re.sub(r"\bmmc 1:5(?![0-9a-fA-F])", "mmc 1:19", it[1])
        it[1] = re.sub(r"\bmmc 1:6(?![0-9a-fA-F])", "mmc 1:1a", it[1])
    env.set("h713_mips_dev", "1#hy310-boot")
    env.set("android", "run switch_vendor; reset")
    if "ext4load mmc 1:19 " not in (env.get("boot_emmc") or ""):
        raise Stop("Could not point the Linux boot command to the new partition: %r" % env.get("boot_emmc"))
    parts = {"gpt": (1, gpt[1]), "spl": (ACTIVE, spl), "boot0": (BOOT0, st.boot0),
             "uboot": (UBOOT_LBA, at(UBOOT_LBA, UBOOT_N)), "env": (ENV_LBA, env.pack()),
             "next": (NEXT, spl), "splcopy": (SPLCOPY, spl), "gpt2": (DISK - 8, gpt[DISK - 8])}
    for name, e in st.envs.items():
        e.set("boot_normal", BOOT_NORMAL_NEW)
        e.set("h713_back", BACK_CMD)
        for k, v in BACK_VARS:
            e.set(k, v)
        parts[name] = (st.gpt.parts[name][0], e.pack())
    segs = []
    for name, (lba, data) in parts.items():
        with open(os.path.join(out, name + ".bin"), "wb") as f:
            f.write(data)
        os.chmod(os.path.join(out, name + ".bin"), 0o600)
        segs.append({"name": name, "lba": lba, "n": len(data) // SECT, "file": name + ".bin"})
    segs.append({"name": "hy310-boot", "lba": boot_lba, "n": LINUX_BOOT[1], "file": "boot.img"})
    segs.append({"name": "hy310-rootfs", "lba": root_lba, "n": root_n, "file": "rootfs.img"})
    segs.append({"name": "UDISK", "lba": ud_lba, "n": ud_n, "file": "udisk.img"})

    main = [[ENV_LBA, ud_lba - ENV_LBA]]
    for b, n in ud_ext:
        main.append([ud_lba + b * 8, n * 8])
    plan = {"version": VERSION, "stock": st.path, "stock_mtime": os.stat(st.path).st_mtime_ns, "lock_sha256": meta["lock_sha256"],
            "segs": segs, "main": main, "last": [[0, LOCK_FIRST], [TAIL_LBA, TAIL_N]],
            "root_mib": want, "android_mib": ud_n * SECT // MIB,
            "sha256": {s["file"]: file_sha(os.path.join(out, s["file"])) for s in segs}}
    save_json(os.path.join(out, "plan.json"), plan)
    self_check(Image(a.work, plan), plan)
    total = sum(n for _l, n in plan["main"] + plan["last"]) * SECT / MIB
    say("Ready: Linux root %d MiB, Android data %d MiB, %d MiB to write" % (want, plan["android_mib"], total))
    say("Next, with the projector visible as a drive: python3 t08dual.py write")


# ------------------------------------------------------------------ the new disk: the stock dump with pieces laid over it

class Image:
    def __init__(self, work, plan):
        self.base = Src(plan["stock"])
        d = os.path.join(work, "dual")
        self.segs = [(s["lba"], s["n"], Src(os.path.join(d, s["file"]))) for s in plan["segs"]]

    def read(self, lba, n):
        out = bytearray(self.base.read(lba, n))
        for a, c, src in self.segs:
            lo, hi = max(a, lba), min(a + c, lba + n)
            if lo < hi:
                out[(lo - lba) * SECT:(hi - lba) * SECT] = src.read(lo - a, hi - lo)
        return bytes(out)


def self_check(img, plan):
    """Read the finished layout again from the start and check it."""
    segs = sorted((s["lba"], s["lba"] + s["n"], s["name"]) for s in plan["segs"])
    for (_a, b, n1), (c, _d, n2) in zip(segs, segs[1:]):
        if b > c:
            raise Stop("Internal error: %s and %s overlap" % (n1, n2))
    for a, n in plan["main"] + plan["last"]:
        if a <= LOCK_LAST and a + n > LOCK_FIRST or a + n > DISK:
            raise Stop("Internal error: write range %d+%d" % (a, n))
    g, b = Gpt(img.read), Gpt(img.read, backup=True)
    if [e.raw for e in g.entries] != [e.raw for e in b.entries] or (g.my, g.alt, b.my, b.alt) != (1, DISK - 1, DISK - 1, 1):
        raise Stop("Internal error: the two partition tables differ")
    if g.table * SECT + g.n * 128 > ACTIVE * SECT:
        raise Stop("Internal error: the partition table reaches LBA 16")
    if g.names != [p[0] for p in STOCK_PARTS[:24]] + ["hy310-boot", "hy310-rootfs", "UDISK"]:
        raise Stop("Internal error: partition names %r" % g.names)
    prev = 73727
    for e in g.entries:
        if e.used:
            if e.first <= prev or e.last > LAST_USABLE:
                raise Stop("Internal error: place of partition %s" % e.name)
            prev = e.last
    if [egon(img.read(x, STAGE_N)) for x in (ACTIVE, BOOT0, NEXT, SPLCOPY)] != ["linux", "android", "linux", "linux"]:
        raise Stop("Internal error: places of the boot loaders")
    env = Env(img.read(ENV_LBA, ENV_N), (ENV_N * SECT,))
    if "mmc 1:19 " not in env.get("boot_emmc") or env.get("h713_mips_dev") != "1#hy310-boot":
        raise Stop("Internal error: Linux environment")
    n = 0
    for name in ("env_a", "env_b"):
        lba, c = g.parts[name]
        try:
            e = Env(img.read(lba, c), STOCK_ENV_SIZES)
        except ValueError:
            continue
        if e.get("boot_normal") != BOOT_NORMAL_NEW or e.get("h713_back") != BACK_CMD or any(e.get(k) != v for k, v in BACK_VARS):
            raise Stop("Internal error: %s" % name)
        n += 1
    if not n:
        raise Stop("Internal error: stock environment")
    tool = projector_file("h713-os")
    for text in [k + "=" + v for k, v in BACK_VARS] + [BOOT_NORMAL, BOOT_NORMAL_NEW, BACK_CMD, "ACTIVE, BOOT0, NEXT, SPL = %d, %d, %d, %d" % (ACTIVE, BOOT0, NEXT, SPLCOPY), "AFTER = %d" % AFTER]:
        if text not in tool:
            raise Stop("Internal error: projector/h713-os does not fit this layout")
    good("the finished layout passed its check")


# ------------------------------------------------------------------ write and undo

def chunks(ranges, step=8192):
    for lba, n in ranges:
        while n:
            k = min(step - lba % step, n)
            yield lba, k
            lba += k
            n -= k


class Progress:
    def __init__(self, what, ranges):
        self.what, self.total, self.done = what, sum(n for _l, n in ranges), 0
        self.t0 = self.t = time.time()

    def add(self, n):
        self.done += n
        now = time.time()
        if now - self.t >= 10 or self.done == self.total:
            self.t = now
            rate = self.done * SECT / MIB / max(now - self.t0, 0.001)
            left = (self.total - self.done) * SECT / MIB / max(rate, 0.01)
            say("  %s %3d%%  %.1f MB/s  about %d min left" % (self.what, self.done * 100 // self.total, rate, -(-left // 60)))


def write_ranges(dev, img, ranges, what):
    p, since = Progress(what + ": writing", ranges), 0
    for lba, n in chunks(ranges):
        try:
            dev.write(lba, img.read(lba, n))
            since += n
            if since >= 131072:
                os.fdatasync(dev.fd)
                since = 0
        except OSError as e:
            raise Stop("Writing failed (LBA %d): %s\n  Check the cable and the hub, start again from FEL and run write again." % (lba, e.strerror))
        p.add(n)
    dev.flush()


def verify_ranges(dev, img, ranges, what):
    p, bad = Progress(what + ": comparing", ranges), []
    for lba, n in chunks(ranges):
        try:
            if dev.read(lba, n) != img.read(lba, n):
                bad.append((lba, n))
        except OSError as e:
            raise Stop("Reading failed (LBA %d): %s\n  Start again from FEL and run write again." % (lba, e.strerror))
        p.add(n)
    return bad


def put_ranges(dev, img, ranges, what):
    write_ranges(dev, img, ranges, what)
    for _ in range(3):
        bad = verify_ranges(dev, img, ranges, what)
        if not bad:
            good("%s: read back, everything matches" % what)
            return
        warn("%s: %d places differ, writing them again (the first is LBA %d)" % (what, len(bad), bad[0][0]))
        write_ranges(dev, img, bad, what)
    raise Stop("%s: still different after writing it several times. Try another cable or hub." % what)


def confirm(a, text):
    say(text)
    if a.yes:
        return
    if input("  Type YES to go on: ").strip() != "YES":
        raise Stop("Cancelled. Nothing was written.")


def open_target(a, lock):
    path = find_dev(a.dev)
    dev = open_dev(path, writable=True)
    now = lock_sha(dev.read)
    if now == lock:
        good("%s is the projector of the backup" % path)
    elif a.same_device:
        warn("the secure storage is not the one of the backup; going on because of --same-device (it is never written)")
    else:
        raise Stop("The secure storage of %s is not the one of the backup. This may be another projector, so nothing was written.\n"
                   "  If you are sure that it is the same one and Android ran on it after the backup, add --same-device." % path)
    return path, dev, now


def finish(dev, before):
    if lock_sha(dev.read) != before:
        raise Stop("The secure storage has changed! Do not cut the power, and save this output.")
    good("secure storage unchanged")
    try:
        fcntl.ioctl(dev.fd, BLKRRPART)
    except OSError:
        pass
    dev.close()


def cmd_write(a):
    d = os.path.join(a.work, "dual")
    plan = load_json(os.path.join(d, "plan.json"), "Result of build")
    if plan["version"] != VERSION:
        raise Stop("This was built by another version of t08dual.py. Run build again.")
    if not os.path.exists(plan["stock"]) or os.stat(plan["stock"]).st_mtime_ns != plan["stock_mtime"]:
        raise Stop("The dump has changed since build, or it is gone: %s" % plan["stock"])
    say("Checking the built files ...")
    for n, h in plan["sha256"].items():
        if file_sha(os.path.join(d, n)) != h:
            raise Stop("A file has changed since build: %s  Run build again." % n)
    img = Image(a.work, plan)
    self_check(img, plan)
    path, dev, before = open_target(a, plan["lock_sha256"])
    confirm(a, "\nAll of %s will be overwritten with the dual boot layout.\n"
               "  Linux root %d MiB, Android data %d MiB (empty)\n"
               "  backup of Linux: %s/backup   stock Android: %s"
               % (path, plan["root_mib"], plan["android_mib"], a.work, plan["stock"]))
    # The bulk goes first and is compared. Only then the boot loaders and the partition table change; Ctrl+C is ignored for these seconds.
    put_ranges(dev, img, plan["main"], "data")
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    put_ranges(dev, img, plan["last"], "boot loaders and partition table")
    finish(dev, before)
    say("""
Done. Unplug the A-to-A cable and the power, then plug in the power alone.
  1. The projector waits for its power key, as before. Press it: Linux starts. To see what is set: h713-os status
  2. To Android: Android in the launcher (Home), or h713-os android over SSH
     (its data partition is new, so the first start takes longer)
  3. Restart Android, or turn it off and on again: Linux should come back
  If Android comes up again in step 3: adb push %s /data/local/tmp/ ; adb shell sh /data/local/tmp/to-linux.sh
  If Linux comes back in step 2 without Android: h713-os auto off, then h713-os android
  Do not install Android system updates (they overwrite the boot loader) or run h713-install (it removes the dual boot).""" % os.path.join(PROJECTOR, "to-linux.sh"))


class Backup:
    """For undo: the Linux-only layout in the backup."""

    def __init__(self, bdir):
        self.segs = [(0, HEAD_N, Src(os.path.join(bdir, "head.bin"))), (LINUX_BOOT[0], LINUX_BOOT[1], Src(os.path.join(bdir, "boot.raw"))),
                     (LINUX_ROOT[0], LINUX_ROOT[1], Src(os.path.join(bdir, "rootfs.raw"))), (TAIL_LBA, TAIL_N, Src(os.path.join(bdir, "tail.bin")))]

    def read(self, lba, n):
        out = bytearray(n * SECT)
        for a, c, src in self.segs:
            lo, hi = max(a, lba), min(a + c, lba + n)
            if lo < hi:
                out[(lo - lba) * SECT:(hi - lba) * SECT] = src.read(lo - a, hi - lo)
        return bytes(out)


def cmd_undo(a):
    say("Checking the Linux backup")
    bdir, meta, _head = load_backup(a.work)
    path, dev, before = open_target(a, meta["lock_sha256"])
    confirm(a, "\n%s goes back to Linux alone, as it was backed up on %s. Android will be erased." % (path, meta["time"]))
    img = Backup(bdir)
    put_ranges(dev, img, [[ENV_LBA, TAIL_LBA - ENV_LBA]], "data")
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    put_ranges(dev, img, [[0, LOCK_FIRST], [TAIL_LBA, TAIL_N]], "boot loaders and partition table")
    finish(dev, before)
    say("Done. The projector has Linux alone again.")


def cmd_switch(a):
    path = find_dev(a.dev)
    dev = open_dev(path, writable=True)
    try:
        names = Gpt(dev.read).names
    except ValueError as e:
        raise Stop("Partition table: %s" % e)
    if "hy310-rootfs" not in names or "UDISK" not in names:
        raise Stop("This is not the dual boot layout")
    spl, boot0 = dev.read(SPLCOPY, STAGE_N), dev.read(BOOT0, STAGE_N)
    if egon(spl) != "linux" or egon(boot0) != "android":
        raise Stop("The saved boot loaders are damaged. Run write again.")
    first = spl if a.to == "linux" else boot0
    setting = ("h713-os after=%s\n" % a.to).encode().ljust(SECT, b"\0")
    for lba, data in ((NEXT, first), (ACTIVE, first), (AFTER, setting)):
        dev.write(lba, data)
        dev.flush()
        if dev.read(lba, len(data) // SECT) != data:
            raise Stop("LBA %d reads back differently" % lba)
    dev.close()
    say("Next start: %s" % ("Linux" if a.to == "linux" else "Android (until switch linux)"))


def cmd_check(a):
    st = Stock(a.stock)
    check_stock(st, a.ignore_p25)
    say("No problems found.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=VERSION)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn, dev=False, stock=False, yes=False):
        p = sub.add_parser(name)
        p.set_defaults(fn=fn)
        p.add_argument("--work", default=os.path.expanduser("~/t08-dual"), help="working folder (default: ~/t08-dual)")
        if dev:
            p.add_argument("--dev", help="the projector's eMMC (default: found by its size)")
        if stock:
            p.add_argument("--stock", required=True, help="full dump of the stock eMMC, emmc-full.img")
            p.add_argument("--ignore-p25", action="store_true", help=argparse.SUPPRESS)
        if yes:
            p.add_argument("--yes", action="store_true", help="do not ask for YES")
            p.add_argument("--same-device", action="store_true", help="go on although the secure storage is not the one of the backup")
        return p

    add("check", cmd_check, stock=True)
    add("backup", cmd_backup, dev=True).add_argument("--force", action="store_true", help="replace an existing backup")
    p = add("build", cmd_build, stock=True)
    p.add_argument("--root-mib", type=int, help="size of the Linux root in MiB (default: 2048, or more if it holds more)")
    add("write", cmd_write, dev=True, yes=True)
    add("undo", cmd_undo, dev=True, yes=True)
    add("switch", cmd_switch, dev=True).add_argument("to", choices=("linux", "android"))
    a = ap.parse_args()
    a.work = os.path.abspath(os.path.expanduser(a.work))
    try:
        a.fn(a)
    except Stop as e:
        say("\n[stopped] %s" % e)
        return 1
    except KeyboardInterrupt:
        say("\n[stopped] by the user")
        return 130
    return 0


if __name__ == "__main__":
    sys.exit(main())
