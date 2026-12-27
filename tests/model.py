# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 smj-0712
"""Model disks for the tests: the full dump of a stock T08, and a projector that has Linux alone.

Made without any code of t08dual.py, so that a mistake there cannot hide itself. Everything in them is made up:
random bytes with the right headers, sizes and checksums. Nothing comes from a real projector.
"""
import os
import random
import struct
import subprocess
import uuid
import zlib

S = 512
DISK = 15269888
SECURE = 12288                              # secure storage, 2048 sectors
STOCK_PARTS = [
    ("bootloader_a", 73728, 65536), ("bootloader_b", 139264, 65536), ("env_a", 204800, 512), ("env_b", 205312, 512),
    ("boot_a", 205824, 131072), ("boot_b", 336896, 131072), ("vendor_boot_a", 467968, 65536), ("vendor_boot_b", 533504, 65536),
    ("super", 599040, 6291456), ("misc", 6890496, 32768), ("vbmeta_a", 6923264, 256), ("vbmeta_b", 6923520, 256),
    ("vbmeta_system_a", 6923776, 128), ("vbmeta_system_b", 6923904, 128), ("vbmeta_vendor_a", 6924032, 128),
    ("vbmeta_vendor_b", 6924160, 128), ("frp", 6924288, 1024), ("empty", 6925312, 30720), ("metadata", 6956032, 32768),
    ("private", 6988800, 32768), ("dtbo_a", 7021568, 4096), ("dtbo_b", 7025664, 4096), ("media_data", 7029760, 32768),
    ("Reserve0", 7062528, 32768), ("UDISK", 7095296, 8174559)]
LINUX_PARTS = [
    ("hy310-spl", 16, 64), ("hy310-uboot", 2048, 10240), ("hy310-keys", 12288, 2048), ("hy310-env", 14336, 2048),
    ("hy310-boot", 16384, 262144), ("hy310-rootfs", 278528, 14991327)]
STOCK = {n: (a, c) for n, a, c in STOCK_PARTS}
STOCK_ENV = [
    ("earlyprintk", "sunxi-uart,0x02500000"), ("console", "ttyS0,115200"), ("bootdelay", "1"), ("slot_suffix", "_a"),
    ("setargs_nand", "setenv bootargs console=${console} root=${nand_root}"),
    ("setargs_mmc", "setenv bootargs console=${console} androidboot.slot_suffix=${slot_suffix}"),
    ("boot_normal", "sunxi_flash read 45000000 boot;bootm 45000000"),
    ("boot_recovery", "sunxi_flash read 45000000 recovery;bootm 45000000"),
    ("bootcmd", "run setargs_nand boot_normal")]
LINUX_ENV = [
    ("boot_emmc", "if ext4load mmc 1:5 0x60000000 h713-kernel.fit; then setenv bootargs root=PARTLABEL=hy310-rootfs rw; bootm 0x60000000; fi"),
    ("bootcmd", "run boot_emmc"), ("h713_mips_dev", "1#hy310-boot"), ("h713_project", "0x34"),
    ("not_a_partition", "mmc 1:50 stays, and so does mmc 1:5a"), ("root_part", "mmc 1:6")]


def crc(b):
    return zlib.crc32(b) & 0xFFFFFFFF


def noise(seed, n):
    return random.Random(seed).randbytes(n)


# ---- first boot loaders and environments

def first_stage(kind, mhz=640, seed=0):
    """32 KiB with a valid eGON header: 'linux' (SPL) or 'android' (boot0)."""
    b = bytearray(noise("%s %d %d" % (kind, mhz, seed), 32768))
    struct.pack_into("<I", b, 0, 0xEA000016)
    b[4:12] = b"eGON.BT0"
    struct.pack_into("<II", b, 12, 0x5F0A6C39, 32768)
    b[0x14:0x18] = b"SPL\x02" if kind == "linux" else b"\x30\0\0\0"
    struct.pack_into("<I", b, 0x38, mhz)
    struct.pack_into("<I", b, 12, sum(struct.unpack("<8192I", b)) & 0xFFFFFFFF)
    return bytes(b)


def stage_kind(b):
    """'linux', 'android', or None if the boot ROM would not take it."""
    if b[4:12] != b"eGON.BT0":
        return None
    want, length = struct.unpack_from("<II", b, 12)
    words = struct.unpack("<%dI" % (length // 4), b[:length])
    if (sum(words) - want + 0x5F0A6C39) & 0xFFFFFFFF != want:
        return None
    return "linux" if b[0x14:0x17] == b"SPL" else "android"


def env_pack(items, size, lead=b""):
    body = (lead + b"\0".join(("%s=%s" % kv).encode() for kv in items) + b"\0\0").ljust(size - 4, b"\0")
    return struct.pack("<I", crc(body)) + body


def env_read(raw, size, lead):
    assert struct.unpack_from("<I", raw)[0] == crc(raw[4:size]), "wrong CRC in an environment"
    return dict(x.decode().split("=", 1) for x in raw[4 + lead:size].split(b"\0\0")[0].split(b"\0"))


# ---- disks

def put(f, lba, data):
    f.seek(lba * S)
    f.write(data)


def get(f, lba, n):
    f.seek(lba * S)
    return f.read(n * S)


def gpt_write(f, parts, entries, first_usable, kind, attr, guid):
    tab = b"".join(uuid.UUID(kind).bytes_le + guid(i).bytes_le + struct.pack("<QQQ", a, a + c - 1, attr) + n.encode("utf-16-le").ljust(72, b"\0")
                   for i, (n, a, c) in enumerate(parts)).ljust(entries * 128, b"\0")
    sectors = (len(tab) + S - 1) // S

    def header(my, other, table):
        h = bytearray(92)
        h[:8] = b"EFI PART"
        struct.pack_into("<II", h, 8, 0x10000, 92)
        struct.pack_into("<QQQQ", h, 24, my, other, first_usable, DISK - 34)
        h[56:72] = uuid.UUID(int=713).bytes_le
        struct.pack_into("<QIII", h, 72, table, entries, 128, crc(tab))
        struct.pack_into("<I", h, 16, crc(bytes(h)))
        return bytes(h).ljust(S, b"\0")
    put(f, 0, (b"\0" * 446 + b"\0\0\2\0\xee\xff\xff\xff" + struct.pack("<II", 1, 0xFFFFFFFF)).ljust(510, b"\0") + b"\x55\xaa")
    put(f, 1, header(1, DISK - 1, 2))
    put(f, 2, tab.ljust(sectors * S, b"\0"))
    put(f, DISK - 1 - sectors, tab.ljust(sectors * S, b"\0"))
    put(f, DISK - 1, header(DISK - 1, 1, DISK - 1 - sectors))


def gpt_read(f):
    """{name: (first, last)}; both copies have to be valid and the same."""
    tables = []
    for lba in (1, DISK - 1):
        h = bytearray(get(f, lba, 1))
        size, want = struct.unpack_from("<II", h, 12)
        h[16:20] = b"\0" * 4
        table, n, _size, tab_crc = struct.unpack_from("<QIII", h, 72)
        tab = get(f, table, (n * 128 + S - 1) // S)[:n * 128]
        assert h[:8] == b"EFI PART" and crc(bytes(h[:size])) == want and crc(tab) == tab_crc, "damaged GPT at LBA %d" % lba
        tables.append(tab)
    assert tables[0] == tables[1], "the two GPT copies differ"
    out = {}
    for i in range(0, len(tables[0]), 128):
        e = tables[0][i:i + 128]
        if any(e[:16]):
            out[e[56:].decode("utf-16-le").rstrip("\0")] = struct.unpack_from("<QQ", e, 32)
    return out


def secure_storage():
    return noise("secure storage", 112 * S).ljust(2048 * S, b"\0")


def lay_in(image, disk, lba):
    """Copy a file system image into the disk, leaving holes, and delete it."""
    subprocess.run(["dd", "if=" + image, "of=" + disk, "bs=1M", "oflag=seek_bytes", "seek=%d" % (lba * S), "conv=notrunc,sparse", "status=none"], check=True)
    os.unlink(image)


def boot_package(version):
    text = (b"\0" + version + b"\0\nMMC read: dev # %d, block # %d, count %d ... \0\nMMC write: dev # %d, block # %d, count %d ... \0"
            b"sunxi_flash\0return true/false on integer compare\0memory write (fill)\0Perform RESET of the CPU\0")
    b = bytearray(noise(version.decode(), 2432 * S))
    b[:16] = b"sunxi-package\0\0\0"
    b[0x9000:0x9000 + len(text)] = text
    return bytes(b)


def make_stock(path, slot="a"):
    with open(path, "wb") as f:
        f.truncate(DISK * S)
        gpt_write(f, STOCK_PARTS, 25, 73728, "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7", 1 << 63, lambda i: uuid.UUID(int=(25 << 64) + i))
        put(f, 16, first_stage("android"))
        put(f, 256, first_stage("android", 792))
        put(f, SECURE, secure_storage())
        put(f, 24576, boot_package(b"U-Boot 2018.05-model-1"))
        put(f, 32800, boot_package(b"U-Boot 2018.05-model-2"))
        for n, a, c in STOCK_PARTS:                 # something to recognise in every partition
            if n not in ("env_a", "env_b", "super", "UDISK"):
                put(f, a, noise(n, 65536))
                put(f, a + c - 1, (n + " ends here").encode())
        put(f, STOCK["env_a"][0], env_pack(STOCK_ENV, 0x20000, b"\0"))
        put(f, STOCK["env_b"][0], env_pack(STOCK_ENV, 0x20000, b"\0"))
        put(f, STOCK["boot_" + slot][0], b"ANDROID!" + noise("kernel", 8 << 20))
        put(f, STOCK["vendor_boot_" + slot][0], b"VNDRBOOT" + b"androidboot.selinux=permissive".rjust(300, b"\0") + noise("ramdisk", 1 << 20))
        put(f, STOCK["super"][0], b"\0" * 4096 + b"gDla" + noise("super", 4096))
        for i in range(20):
            put(f, STOCK["super"][0] + 20000 + i * 300000, noise("super %d" % i, 2 << 20))
        control = bytearray(32)                     # Android's A/B control block: this slot first
        struct.pack_into("<4sIBB", control, 0, ("_" + slot).encode(), 0x42414342, 1, 2)
        control[12], control[14] = (0x9F, 0x9E) if slot == "a" else (0x9E, 0x9F)
        struct.pack_into("<I", control, 28, crc(bytes(control[:28])))
        put(f, STOCK["misc"][0], b"\0" * 2048 + bytes(control) + b"\0" * 2016)
    tmp = path + ".f2fs"
    with open(tmp, "wb") as f:
        f.truncate(STOCK["UDISK"][1] * S)
    subprocess.run(["mkfs.f2fs", "-f", "-g", "android", tmp], check=True, stdout=subprocess.DEVNULL)
    lay_in(tmp, path, STOCK["UDISK"][0])


def make_linux(path, root_tree, boot_tree):
    """Linux alone, laid over old random data: nothing on a real eMMC is zero by luck."""
    old = noise("old data", 1 << 20)
    with open(path, "wb") as f:
        f.truncate(DISK * S)
        for mib in list(range(64)) + list(range(3400, 3700)) + list(range(5000, 7400, 7)):
            put(f, mib * 2048, old)
        gpt_write(f, LINUX_PARTS, 26, 16, "0fc63daf-8483-4772-8e79-3d69d8477de4", 0, lambda i: uuid.UUID(int=(26 << 64) + i))
        put(f, 16, first_stage("linux"))
        put(f, 2048, (b"\xd0\x0d\xfe\xed" + noise("u-boot", 800000)).ljust(10240 * S, b"\0"))
        put(f, SECURE, secure_storage())
        put(f, 14336, env_pack(LINUX_ENV, 0x10000).ljust(2048 * S, b"\0"))
    for (_n, a, c), tree in zip(LINUX_PARTS[4:], (boot_tree, root_tree)):
        tmp = path + ".ext4"
        with open(tmp, "wb") as f:
            f.truncate(c * S // 4096 * 4096)
        subprocess.run(["mke2fs", "-q", "-F", "-t", "ext4", "-m", "1", "-O", "metadata_csum_seed,orphan_file", "-d", tree, tmp], check=True)
        lay_in(tmp, path, a)
