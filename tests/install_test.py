#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 smj-0712
"""The whole installation on a model projector: check, backup, build, write, undo, and what t08dual.py has to refuse.
Called by run.sh. Needs root, because images are mounted.

usage: install_test.py FOLDER      FOLDER is filled with several GB
"""
import contextlib
import hashlib
import os
import re
import signal
import subprocess
import sys
import time

from model import DISK, S, STOCK, STOCK_ENV, STOCK_PARTS, env_read, get, gpt_read, make_linux, make_stock, noise, stage_kind

WORK = sys.argv[1]
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DUMP, LINUX, EMMC, DUAL = (os.path.join(WORK, x) for x in ("stock.img", "linux.img", "emmc.img", "work"))
UDISK_OLD = STOCK["UDISK"][0]
LINUX_BOOT, LINUX_ROOT = (16384, 262144), (278528, 14991327)
passed = 0


def sh(*cmd):
    return subprocess.run(cmd, check=True, stdout=subprocess.PIPE, text=True).stdout.strip()


def check(what, okay, more=""):
    global passed
    print("%-5s %s" % ("ok" if okay else "FAIL", what), flush=True)
    if not okay:
        sys.exit(str(more)[-3000:])
    passed += 1


def t08(*args, answer=""):
    p = subprocess.run([sys.executable, REPO + "/t08dual.py", *args], input=answer, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return p.returncode, p.stdout


def works(what, *args, says="", **k):
    code, out = t08(*args, **k)
    check(what, code == 0 and says in out, out)
    return out


def refuses(what, says, *args, **k):
    code, out = t08(*args, **k)
    check("refuses: " + what, code == 1 and "[stopped]" in out and says in out, out)


@contextlib.contextmanager
def changed(path, *places):
    """(offset, bytes) ... in a file or device, put back at the end."""
    with open(path, "r+b", buffering=0) as f:
        old = []
        for at, data in places:
            f.seek(at)
            old.append((at, f.read(len(data))))
            f.seek(at)
            f.write(data)
        os.fsync(f.fileno())
        try:
            yield
        finally:
            for at, data in old:
                f.seek(at)
                f.write(data)
            os.fsync(f.fileno())


def same(a, lba_a, b, lba_b, n):
    with open(a, "rb") as fa, open(b, "rb") as fb:
        return all(get(fa, lba_a + i, min(8192, n - i)) == get(fb, lba_b + i, min(8192, n - i)) for i in range(0, n, 8192))


@contextlib.contextmanager
def mounted(disk, lba, n, options="ro"):
    d = os.path.join(WORK, "mnt")
    os.makedirs(d, exist_ok=True)
    sh("mount", "-t", "ext4", "-o", "%s,loop,offset=%d,sizelimit=%d" % (options, lba * S, n * S // 4096 * 4096), disk, d)
    try:
        yield d
    finally:
        sh("umount", d)


def listing(top):
    """{path: everything about it}, without lost+found and folder times."""
    out, inodes = {}, {}
    for folder, dirs, files in os.walk(top):
        dirs.sort()
        for n in sorted(dirs + files):
            p = os.path.join(folder, n)
            st = os.lstat(p)
            kind = st.st_mode & 0o170000
            what = [oct(st.st_mode), st.st_uid, st.st_gid, st.st_rdev, sorted((k, os.getxattr(p, k, follow_symlinks=False)) for k in os.listxattr(p, follow_symlinks=False))]
            if kind != 0o040000:
                what += [int(st.st_mtime), st.st_nlink]
            if kind == 0o120000:
                what.append(os.readlink(p))
            if kind == 0o100000:
                with open(p, "rb") as f:
                    what.append(hashlib.sha256(f.read()).hexdigest())
                what.append(inodes.setdefault(st.st_ino, os.path.relpath(p, top)) if st.st_nlink > 1 else None)
            out[os.path.relpath(p, top)] = what
    out.pop("lost+found", None)
    return out


def make_trees():
    """A small Linux root with one of everything, and its /boot."""
    root, boot = os.path.join(WORK, "root"), os.path.join(WORK, "boot")
    for d in ("etc/h713/launcher.d", "etc/systemd/system", "usr/local/sbin", "usr/bin", "root", "home/me", "tmp", "var/empty"):
        os.makedirs(os.path.join(root, d))
    os.makedirs(boot + "/mips")

    def new(name, data, mode=0o644, owner=0):
        p = os.path.join(root, name)
        with open(p, "wb") as f:
            f.write(data)
        os.chown(p, owner, owner)
        os.chmod(p, mode)
        return p
    new("etc/fstab", b"PARTLABEL=hy310-rootfs / ext4 defaults,x-systemd.growfs 0 1\nPARTLABEL=hy310-boot /boot ext4 defaults 0 2\n")
    new("root/key", b"secret\n", 0o600)
    new("usr/bin/setuid", noise("setuid", 50000), 0o4755)
    new("home/me/a file with spaces", noise("file", 3 << 20), 0o640, 1000)
    new("home/me/\ud55c\uae00", b"name in UTF-8\n", owner=1000)
    os.link(root + "/usr/bin/setuid", root + "/usr/bin/hardlink")
    os.symlink("../usr/bin/setuid", root + "/etc/link")
    os.symlink("/nowhere", root + "/etc/dangling")
    os.mkfifo(root + "/tmp/fifo")
    os.setxattr(new("home/me/xattr", b"x", owner=1000), "user.note", b"kept")
    os.chmod(root + "/tmp", 0o1777)
    for i in range(300):
        new("var/empty/%d" % i, noise(i, i * 100))
    for n in ("mips/display.bin", "h713-kernel.fit", "bootlogo.bmp"):
        with open(os.path.join(boot, n), "wb") as f:
            f.write(noise(n, 2 << 20))
    return root, boot


def verify_dual(dev, dump, linux, tree, launcher=True, broken_env=None):
    """Compare the written device with the dump and the old Linux, without any code of t08dual.py."""
    with open(dev, "rb") as f, open(dump, "rb") as fd, open(linux, "rb") as fl:
        parts, stock = gpt_read(f), gpt_read(fd)
        changed_parts = [n for n, a, c in STOCK_PARTS[:24] if parts[n] != stock[n] or not same(dump, a, dev, a, c)]
        check("stock partitions 1 to 24 are where they were and unchanged, except the environments",
              changed_parts == [n for n in ("env_a", "env_b") if n != broken_env], changed_parts)
        check("the raw stock areas around them are unchanged", all(same(dump, a, dev, a, b - a) for a, b in ((80, 256), (320, 2048), (14592, 73728))))
        check("three new partitions fill the rest", list(parts)[24:] == ["hy310-boot", "hy310-rootfs", "UDISK"] and parts["hy310-boot"][0] == UDISK_OLD
              and parts["hy310-rootfs"][0] == parts["hy310-boot"][1] + 1 and parts["UDISK"][0] == parts["hy310-rootfs"][1] + 1 and parts["UDISK"][1] == DISK - 34, parts)
        spl, boot0 = get(fl, 16, 64), get(fd, 16, 64)
        check("first stages: Linux starts now, both copies are there", [get(f, x, 64) for x in (16, 256, 14464, 14528)] == [spl, boot0, spl, spl])
        check("Linux U-Boot as before", same(linux, 2048, dev, 2048, 10240))
        old, new = env_read(get(fl, 14336, 128), 0x10000, 0), env_read(get(f, 14336, 128), 0x10000, 0)
        check("Linux environment: only the partition numbers and the android command", new == dict(
            old, boot_emmc=old["boot_emmc"].replace("mmc 1:5 ", "mmc 1:19 "), root_part="mmc 1:1a", android="run switch_vendor; reset"), new)
        for name in ("env_a", "env_b"):
            if name != broken_env:
                env = env_read(get(f, STOCK[name][0], 256), 0x20000, 1)
                own = {k: v for k, v in env.items() if k.startswith("h713_")}
                check("%s: only boot_normal and the helper variables" % name, {k: v for k, v in env.items() if k not in own} == dict(
                    STOCK_ENV, boot_normal="sunxi_flash read 45000000 boot;run h713_back;bootm 45000000") and len(own) == 6, env)
    out = subprocess.run([sys.executable, REPO + "/projector/h713-os", "status"], env=dict(os.environ, H713_OS_DEV=dev), capture_output=True, text=True).stdout
    check("h713-os status agrees", re.findall(r": (.*)", out) == ["Linux", "Linux", "stock boot0 ok, Linux SPL ok"], out)
    a, b = parts["hy310-boot"]
    with mounted(dev, a, b - a + 1) as new:
        check("/boot has the same files", listing(new) == listing(os.path.join(WORK, "boot")))
    a, b = parts["hy310-rootfs"]
    with mounted(dev, a, b - a + 1) as new:
        got = listing(new)
        mine = [p for p in got if p not in tree]
        check("the Linux root has the same files", all(got.get(p) == tree[p] for p in tree), [p for p in tree if got.get(p) != tree[p]])
        want = ["usr/local/sbin/h713-os", "usr/local/sbin/h713-androidoff", "etc/systemd/system/h713-androidoff.service"]
        with open(new + "/usr/local/sbin/h713-os") as f1, open(REPO + "/projector/h713-os") as f2:
            check("  plus the switch tools", all(p in mine for p in want) and ("etc/h713/launcher.d/60-android.conf" in mine) == launcher and f1.read() == f2.read()
                  and os.path.exists(new + "/etc/systemd/system/sysinit.target.wants/h713-androidoff.service"), mine)
    a, b = parts["UDISK"]
    image = os.path.join(WORK, "udisk.check")
    sh("dd", "if=" + dev, "of=" + image, "bs=1M", "iflag=skip_bytes,count_bytes", "skip=%d" % (a * S), "count=%d" % ((b - a + 1) * S), "status=none")
    p = subprocess.run(["fsck.f2fs", "--dry-run", image], capture_output=True, text=True)
    os.unlink(image)
    check("Android's new data partition passes fsck.f2fs, old data underneath or not", p.returncode == 0 and "[Fail]" not in p.stdout and "[Ok" in p.stdout, p.stdout)


def main():
    root, boot = make_trees()
    tree = listing(root)
    make_stock(DUMP)
    make_linux(LINUX, root, boot)
    sh("cp", "--sparse=always", LINUX, EMMC)
    dev = sh("losetup", "--show", "-f", EMMC)
    device = ("--dev", dev, "--work", DUAL)
    build = ("build", "--stock", DUMP, "--work", DUAL)
    try:
        # ---- the dump
        works("check takes a good dump", "check", "--stock", DUMP, says="No problems found.")
        with open(WORK + "/small.img", "wb") as f:
            f.truncate(1 << 30)
        refuses("a dump of the wrong size", "bytes", "check", "--stock", WORK + "/small.img")
        env_a, env_b = STOCK["env_a"][0] * S + 50, STOCK["env_b"][0] * S + 50
        for what, says, places in (
                ("another partition table", "Partition table", [(2 * S + 60, b"X")]),
                ("a damaged boot0", "boot0", [(16 * S + 9000, b"XXXX")]),
                ("damaged environments", "environment", [(env_a, b"X"), (env_b, b"X")]),
                ("a U-Boot without a command that is needed", "lacks a command", [(32800 * S + 0x9000, b"\0" * 200 + b"MMC write: dev sunxi_flash")]),
                ("data where the Linux U-Boot goes", "is not empty", [(3000 * S, b"data")]),
                ("data where the copies go", "is not empty", [(14500 * S, b"data")]),
                ("data where the setting goes", "is not empty", [(14599 * S, b"data")]),
                ("a data partition without f2fs", "No f2fs", [(UDISK_OLD * S + 1024, b"\0\0\0\0")]),
                ("a dump without Android's kernel", "is empty", [(STOCK["boot_a"][0] * S, b"\0" * 8)]),
                ("a system that uses partition number 25", "mmcblk0p25", [((73728 + 16384 * 40) * S - 5, b"mmcblk0p25 ")])):
            with changed(DUMP, *places):
                refuses(what, says, "check", "--stock", DUMP)
        with changed(DUMP, ((STOCK["super"][0] + 1000) * S, b"mmcblk0p250")):
            works("mmcblk0p250 is not mmcblk0p25", "check", "--stock", DUMP)

        # ---- backup and build
        refuses("build without a backup", "Backup not found", *build)
        works("backup", "backup", *device, says="Backup finished")
        check("  wrote nothing to the projector", same(LINUX, 0, EMMC, 0, DISK))
        refuses("a second backup without --force", "There is a backup already", "backup", *device)
        refuses("write before build", "Result of build not found", "write", *device, "--yes")
        refuses("a Linux root that is too small", "needs at least", *build, "--root-mib", "100")
        refuses("a Linux root that leaves too little for Android", "would be left", *build, "--root-mib", "3500")
        check("  nothing stays mounted", WORK not in open("/proc/mounts").read())
        out = works("build", *build, says="Ready:")

        # ---- what write has to refuse
        small = sh("losetup", "--show", "-f", WORK + "/small.img")
        refuses("a drive of the wrong size", "does not have the size", "write", "--dev", small, "--work", DUAL, "--yes")
        sh("losetup", "-d", small)
        held = os.open(dev, os.O_RDWR | os.O_EXCL)      # the claim that mounting one of its partitions makes
        refuses("a drive that is mounted", "in use", "write", *device, "--yes")
        os.close(held)
        with changed(DUAL + "/dual/env_a.bin", (100, b"X")):
            refuses("a built file that was changed", "has changed since build", "write", *device, "--yes")
        refuses("anything but YES", "Cancelled", "write", *device, answer="yes\n")
        with changed(dev, (12400 * S, b"new item")):
            refuses("another secure storage", "not the one of the backup", "write", *device, "--yes")
            check("  still nothing written", same(LINUX, 0, dev, 0, 12400) and same(LINUX, 12401, dev, 12401, DISK - 12401))

            # ---- write, first killed in the middle
            p = subprocess.Popen([sys.executable, REPO + "/t08dual.py", "write", *device, "--yes", "--same-device"], stdout=subprocess.DEVNULL)
            while same(LINUX, UDISK_OLD, dev, UDISK_OLD, 2048) and p.poll() is None:
                time.sleep(0.2)
            p.send_signal(signal.SIGKILL)
            p.wait()
            check("write is killed in the middle: loader and partition table are still the old ones", same(LINUX, 0, dev, 0, 12288))
            works("write again, with --same-device", "write", *device, "--yes", "--same-device", says="secure storage unchanged")
            with open(dev, "rb") as f:
                check("  the changed secure storage was left alone", get(f, 12400, 1)[:8] == b"new item")
        verify_dual(dev, DUMP, LINUX, tree)
        refuses("a backup of the dual boot layout", "Linux-only layout", "backup", "--dev", dev, "--work", WORK + "/work2")
        for to, first in (("android", "android"), ("linux", "linux")):
            works("switch " + to, "switch", to, *device)
            with open(dev, "rb") as f:
                check("  first stage and next", [stage_kind(get(f, x, 64)) for x in (16, 14464)] == [first, first])
                check("  the setting for what comes after Android", get(f, 14592, 1) == (b"h713-os after=%s\n" % to.encode()).ljust(S, b"\0"))

        # ---- undo
        works("undo", "undo", *device, "--yes", says="Linux alone again")
        check("  loaders, environment, /boot and the partition table are the old bytes", same(LINUX, 0, dev, 0, 278528) and same(LINUX, DISK - 33, dev, DISK - 33, 33))
        with mounted(dev, *LINUX_ROOT) as d:
            check("  the root has the old files and nothing else", listing(d) == tree)
        refuses("switch without the dual boot layout", "not the dual boot layout", "switch", "linux", *device)
    finally:
        sh("losetup", "-d", dev)

    # ---- a second projector: slot b, one damaged environment, Linux unplugged while running, no launcher
    for p in (EMMC, DUMP):
        os.unlink(p)
    sh("rm", "-rf", DUAL)
    make_stock(DUMP, "b")
    with open(DUMP, "r+b") as f:
        f.seek(STOCK["env_a"][0] * S + 60)
        f.write(b"X")
    with mounted(LINUX, *LINUX_ROOT, "rw") as d:
        sh("rm", "-r", d + "/etc/h713/launcher.d")
        tree = listing(d)
    with mounted(LINUX, *LINUX_ROOT, "rw") as d, open(d + "/last", "w") as f:
        f.write("written before the plug was pulled\n")
        f.flush()
        os.fsync(f.fileno())
        os.sync()
        sh("cp", "--sparse=always", LINUX, EMMC)
    device = ("--dev", EMMC, "--work", DUAL)
    works("backup of a Linux that was not shut down", "backup", *device, says="was not shut down cleanly")
    out = works("build for slot b with one damaged environment", *build, says="Android boot slot: _b")
    check("  says what it found", "env_a is empty or has a wrong CRC" in out and "repairing a copy" in out and "no launcher folder" in out, out)
    works("write to a plain file", "write", *device, "--yes")
    with mounted(EMMC, UDISK_OLD + LINUX_BOOT[1], 2048 * 2048) as d:
        check("  the last file before the plug was pulled is there", open(d + "/last").read().startswith("written before"))
    verify_dual(EMMC, DUMP, LINUX, tree, launcher=False, broken_env="env_a")
    print("installation: all %d checks passed" % passed)


if __name__ == "__main__":
    main()
