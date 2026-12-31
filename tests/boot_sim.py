#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 smj-0712
"""What starts when, on a model: h713-os writes the real environment into it, and the vendor's own command line code runs
that environment (vendor_uboot.c). The Android apps take part with their own code too (AppCli.java). Called by run.sh.

usage: boot_sim.py FOLDER      FOLDER holds the compiled vendor_uboot and, if there is a Java compiler, AppCli.class

Modelled here, as docs/how-it-works.md describes them: the boot ROM, the stock standby (RTC GP2), the power gate of the
Linux U-Boot (RTC GP5), and what Android does to the RTC when it restarts or turns off.
"""
import os
import struct
import subprocess
import sys

from model import DISK, S, STOCK, STOCK_ENV, boot_package, env_pack, env_read, first_stage, get, put, stage_kind

WORK = sys.argv[1]
TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "projector")
EMMC, MEM = os.path.join(WORK, "emmc.img"), os.path.join(WORK, "mem")
RUN1, KEY, OFF = 0x52554E31, 0xF, 2         # GP5 of a running Linux; GP2 after the power key; GP2 for "turn off"
ACTIVE, FALLBACK, NEXT, COPY, SETTING = 16, 256, 14464, 14528, 14592
SPL, BOOT0 = first_stage("linux"), first_stage("android")
ENV = dict(os.environ, H713_OS_DEV=EMMC, H713_OS_MEM=MEM, TMPDIR=WORK, PATH=WORK + "/bin:" + os.environ["PATH"], PYTHONDONTWRITEBYTECODE="1")
passed = 0


def read(lba, n=64):
    with open(EMMC, "rb") as f:
        return get(f, lba, n)


def write(lba, data):
    with open(EMMC, "r+b") as f:
        put(f, lba, data)


def stock_env(name="env_b"):
    return env_read(read(STOCK[name][0], 256), 0x20000, 1)


class Projector:
    """Every method returns what ends up running: linux, android, or what it waits in."""

    def __init__(self):
        self.log, self.passes = "", 0           # output of the stock U-Boot, and how often it ran

    def gp(self, i, value=None):
        with open(MEM, "r+b") as f:
            f.seek(0x07090100 + 4 * i)
            if value is None:
                return struct.unpack("<I", f.read(4))[0]
            f.write(struct.pack("<I", value))

    def first_stage(self):
        return stage_kind(read(ACTIVE)) or stage_kind(read(FALLBACK)) + " (LBA 256)"

    def reset(self, fault="", once=False):
        """From a reset on. fault: see vendor_uboot.c; it hits every pass, or with once only the first."""
        self.log, self.passes = "", 0
        while True:
            if self.first_stage() == "linux":
                return "linux" if self.gp(5) == RUN1 else "linux gate"
            if self.gp(2) == 0:                 # a cold start counts as "off" for the stock firmware
                self.gp(2, OFF)
            if self.gp(2) == OFF:
                return "stock standby"
            self.passes += 1
            if self.passes > 5:
                sys.exit("boot loop:\n" + self.log)
            p = subprocess.run([WORK + "/vendor_uboot", EMMC, MEM, str(STOCK["env_b"][0])], capture_output=True, text=True,
                               env=dict(os.environ, FAULT="" if once and self.passes > 1 else fault))
            self.log += p.stdout
            what = {10: "android", 11: "reset", 12: "power lost", 13: "prompt"}.get(p.returncode)
            if not what:
                sys.exit("vendor_uboot: exit code %d\n%s%s" % (p.returncode, p.stdout, p.stderr))
            if what != "reset":
                return what

    def power_key(self, **k):
        if self.first_stage() == "linux":
            self.gp(5, RUN1)
        else:
            self.gp(2, KEY)
        return self.reset(**k)

    def android_off(self, **k):
        self.gp(2, OFF)
        return self.reset(**k)

    def android_restart(self, **k):
        self.gp(2, KEY)
        return self.reset(**k)

    def plug_pulled(self, **k):
        for i in range(8):
            self.gp(i, 0)
        return self.reset(**k)

    def linux(self):
        """Bring it back to a running Linux, whatever the state."""
        if self.reset() != "linux" and self.power_key() != "linux":
            tool("linux")
            self.power_key()


def tool(*args):
    p = subprocess.run([sys.executable, TOOLS + "/h713-os", *args], env=ENV, capture_output=True, text=True)
    if p.returncode:
        sys.exit("h713-os %s: %s%s" % (" ".join(args), p.stdout, p.stderr))
    return p.stdout.strip()


class Apps:
    """app("linux") is a tap on the Linux app, up to its restart; app("after android") a choice in the Dual boot app."""

    def __init__(self):
        self.p = subprocess.Popen(["java", "-cp", WORK, "AppCli", EMMC], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def __call__(self, line):
        self.p.stdin.write(line + "\n")
        self.p.stdin.flush()
        return self.p.stdout.readline().strip()


def check(what, got, want):
    global passed
    print("%-5s %s" % ("ok" if got == want else "FAIL", what), flush=True)
    if got != want:
        sys.exit("      got %r, expected %r\n%s" % (got, want, p.log))
    passed += 1


def to_android(*args, **k):
    """h713-os android, then the restart it would do."""
    tool("android", "--no-reboot", *args)
    return p.reset(**k)


# ---- a projector after "t08dual.py write"
with open(EMMC, "wb") as f:
    f.truncate(DISK * S)
with open(MEM, "wb") as f:
    f.truncate(0x07091000)
os.makedirs(WORK + "/bin", exist_ok=True)
with open(WORK + "/bin/systemctl", "w") as f:
    f.write('#!/bin/sh\necho "$@" >> "%s/systemctl.log"\n' % WORK)
os.chmod(WORK + "/bin/systemctl", 0o755)
for lba, data in ((ACTIVE, SPL), (FALLBACK, BOOT0), (NEXT, SPL), (COPY, SPL), (24576, boot_package(b"model")),
                  (STOCK["env_a"][0], env_pack(STOCK_ENV, 0x20000, b"\0")), (STOCK["env_b"][0], env_pack(STOCK_ENV, 0x20000, b"\0"))):
    write(lba, data)
p = Projector()
tool("auto", "on")
check("both copies of the stock environment are the same", read(STOCK["env_a"][0], 512) == read(STOCK["env_b"][0], 512), True)
check("status: Linux after Android", "after Android : Linux" in tool("status"), True)
p.gp(5, RUN1)
p.gp(2, KEY)
check("Linux is running", p.reset(), "linux")

# ---- daily use
check("h713-os android: Android, in one pass", (to_android(), p.passes), ("android", 1))
check("  the first stage stays the stock one while Android runs", p.first_stage(), "android")
check("  the mark is gone, nothing was written to the eMMC", (p.gp(5), "MMC write" in p.log), (0, False))
check("Android, Power Off: stock standby, Linux does not start in between", (p.android_off(), p.passes), ("stock standby", 0))
check("  power key: Linux, without a second key press", (p.power_key(), p.passes), ("linux", 1))
check("h713-os android again", to_android(), "android")
check("  Android restarts: Linux", (p.android_restart(), p.passes), ("linux", 1))
to_android()
check("mains lost while Android runs: standby, then Linux with the key", (p.plug_pulled(), p.power_key()), ("stock standby", "linux"))
to_android()
p.android_off()
check("mains lost in the stock standby: the same", (p.plug_pulled(), p.power_key()), ("stock standby", "linux"))
check("mains lost while Linux runs: gate, then Linux with the key", (p.plug_pulled(), p.power_key()), ("linux gate", "linux"))
tool("android", "--no-reboot")
check("mains lost right after h713-os android: Linux with the key", (p.plug_pulled(), p.power_key()), ("stock standby", "linux"))
tool("android", "--no-reboot")
p.gp(2, 0)
check("the standby could not be skipped: Android with the key", (p.reset(), p.power_key()), ("stock standby", "android"))
check("  Android restarts: Linux", p.android_restart(), "linux")

# ---- --stay, linux, auto off, to-linux.sh
check("h713-os android --stay", to_android("--stay"), "android")
for _ in range(2):
    check("  off and on: still Android", (p.android_off(), p.power_key()), ("stock standby", "android"))
check("  restart: still Android", p.android_restart(), "android")
subprocess.run(["sh", TOOLS + "/to-linux.sh", "--no-reboot"], env=ENV, check=True, stdout=subprocess.DEVNULL)
check("  to-linux.sh: Linux, after one press of the key", (p.android_restart(), p.power_key()), ("linux gate", "linux"))
to_android("--stay")
check("  a normal h713-os android after --stay comes back again", (tool("linux") and p.power_key(), to_android(), p.android_restart()), ("linux", "android", "linux"))
tool("android", "--no-reboot")
tool("linux")
check("h713-os linux takes h713-os android back", p.reset(), "linux")
tool("auto", "off")
check("auto off: the stock boot command is back, the helper variables are gone", stock_env(), dict(STOCK_ENV))
check("  Android stays", (to_android(), p.android_off(), p.power_key(), p.android_restart()), ("android", "stock standby", "android", "android"))
subprocess.run(["sh", TOOLS + "/to-linux.sh", "--no-reboot"], env=ENV, check=True, stdout=subprocess.DEVNULL)
check("  to-linux.sh: Linux", p.android_restart(), "linux")
tool("auto", "on")
check("auto on: back to Linux after Android again", (to_android(), p.android_off(), p.power_key()), ("android", "stock standby", "linux"))

# ---- things that go wrong: no single failure may end in a loop or in a dead projector
check("an RTC word shows a write late: still Android, then Linux", (to_android(fault="slowrtc"), p.android_restart(fault="slowrtc")), ("android", "linux"))
check("the mark cannot be cleared: Android runs, the first stage is Linux's", (to_android(fault="noclear"), p.first_stage()), ("android", "linux"))
check("  Power Off passes through Linux", (p.android_off(), p.gp(2)), ("linux", OFF))
subprocess.run([sys.executable, TOOLS + "/h713-androidoff"], env=ENV, check=True)
with open(WORK + "/systemctl.log") as f:
    check("  h713-androidoff turns it off there", (f.read(), p.gp(2)), ("--no-block poweroff\n", 0))
subprocess.run([sys.executable, TOOLS + "/h713-androidoff"], env=ENV, check=True)
with open(WORK + "/systemctl.log") as f:
    check("  and only once", f.read(), "--no-block poweroff\n")
p.linux()
check("no itest command: Linux comes back, Android does not start", to_android(fault="noitest"), "linux")
check("Android's kernel does not start: Linux comes back", to_android(fault="bootmfail", once=True), "linux")
to_android()
check("the way back cannot write: Android again, loader as before", (p.android_restart(fault="writefail", once=True), read(ACTIVE) == BOOT0), ("android", True))
check("  and Linux at the next restart", p.android_restart(), "linux")
for fault, what in (("readfail", "cannot read"), ("nodev", "does not find the eMMC")):
    to_android()
    check("the way back %s: Android again" % what, p.android_restart(fault=fault, once=True), "android")
    check("  and Linux at the next restart", p.android_restart(), "linux")
for cut in range(65):
    p.linux()
    write(NEXT, SPL)
    if to_android() != "android" or p.android_restart(fault="cut=%d" % cut, once=True) != "power lost":
        sys.exit("power cut test does not work")
    waits, then = p.plug_pulled(), p.power_key()
    if waits not in ("stock standby", "linux gate") or then != "linux":
        sys.exit("power lost after %d sectors: %s, %s" % (cut, waits, then))
check("power lost after any of the 64 sectors of the write back: Linux with the key", then, "linux")

# ---- the setting for what comes after Android
p.linux()
check("nothing set: Linux after Android", "after Android : Linux" in tool("status"), True)
check("h713-os after android", (tool("after", "android"), "after Android : Android" in tool("status")), ("after Android: Android", True))
check("  Android, and Android again when it restarts", (to_android(), p.android_restart()), ("android", "android"))
check("  off and on: Android", (p.android_off(), p.power_key()), ("stock standby", "android"))
check("  mains lost: Android with the key", (p.plug_pulled(), p.power_key()), ("stock standby", "android"))
tool("linux")
p.power_key()
check("  it lasts: the next h713-os android does the same", (to_android(), p.android_restart()), ("android", "android"))
tool("linux")
p.power_key()
check("h713-os after linux: Linux comes again", (tool("after", "linux"), to_android(), p.android_restart()), ("after Android: Linux", "android", "linux"))
write(SETTING, b"something else".ljust(S, b"\0"))
refused = subprocess.run([sys.executable, TOOLS + "/h713-os", "after", "android"], env=ENV, capture_output=True, text=True)
check("something else in the place of the setting: not overwritten, counts as Linux", (refused.returncode, read(SETTING, 1)[:14], "after Android : Linux" in tool("status")),
      (1, b"something else", True))
write(SETTING, bytes(S))

# ---- the Android apps
if not os.path.exists(WORK + "/AppCli.class"):
    print("boot logic: all %d checks passed; the Android apps were left out, because there is no javac" % passed)
    sys.exit(0)
app = Apps()
FINE = "installed: true, after Android: %s, starts next: %s, way back: true, saved boot0: true, saved SPL: true"
to_android()
check("the apps see the same", app("state"), FINE % ("LINUX", "LINUX"))
check("Linux app: writes nothing, Linux starts without the key", (app("linux"), p.android_restart()), ("starts alone", "linux"))
to_android()
check("Dual boot app, Android: writes only \"next\" and the setting", (app("after android"), app("state")), ("14464+64 14592+1 set", FINE % ("ANDROID", "ANDROID")))
check("  restart, off and on: Android", (p.android_restart(), p.android_off(), p.power_key()), ("android", "stock standby", "android"))
check("  Linux app: writes only \"next\", Linux starts without the key", (app("linux"), p.android_restart()), ("14464+64 starts alone", "linux"))
check("  h713-os knows the setting", "after Android : Android" in tool("status"), True)
check("  and follows it: Android stays again", (to_android(), app("state"), p.android_restart()), ("android", FINE % ("ANDROID", "ANDROID"), "android"))
check("  the same choice again writes nothing", app("after android"), "set")
check("Dual boot app, Linux: Linux comes again", (app("after linux"), p.android_restart()), ("14464+64 14592+1 set", "linux"))
tool("after", "android")
to_android()
write(NEXT, SPL)
check("an h713-os that does not know the setting: the app shows the difference", app("state"), FINE % ("ANDROID", "LINUX"))
check("  and the same choice again puts it right", (app("after android"), p.android_restart()), ("14464+64 set", "android"))
app("after linux")
p.android_restart()

tool("auto", "off")
to_android()
check("auto off: the Dual boot app sees it and changes nothing", (app("state"), app("after android")),
      ((FINE % ("LINUX", "ANDROID")).replace("back: true", "back: false"), "refused: the automatic way back is off"))
check("  Linux app: Linux", (app("linux"), p.android_restart()), ("16+64 may wait for the key", "linux"))
to_android()
p.plug_pulled()
p.power_key()
check("  after a power cut Linux waits for one press of the key", (app("linux"), p.android_restart(), p.power_key()), ("16+64 may wait for the key", "linux gate", "linux"))
tool("auto", "on")
to_android(fault="noclear")
check("Android runs with the first stage of Linux: the Dual boot app puts the stock one back", (p.first_stage(), app("after android"), p.android_restart()),
      ("linux", "14464+64 16+64 14592+1 set", "android"))
app("after linux")
for lba, data, name in ((COPY, SPL, "Linux SPL (LBA 14528)"), (FALLBACK, BOOT0, "stock boot0 (LBA 256)")):
    write(lba + 7, b"damaged")
    check("damaged %s: the apps change nothing" % name, (app("linux"), app("after android")), ("refused: the saved %s is damaged" % name,) * 2)
    write(lba, data)
write(SETTING, b"something else")
check("something else in the place of the setting: the app does not overwrite it", app("after android"), "refused: LBA 14592 is in use for something else")
write(SETTING, bytes(S))

for start, action, sectors in (("linux", "after android", 65), ("android", "after linux", 65), ("android", "linux", 64)):
    ends = set()
    for cut in range(sectors + 1):
        p.linux()
        tool("after", start)
        if to_android() != "android":
            sys.exit("power cut test does not work")
        app("cut %d %s" % (cut, action))
        waits, then = p.plug_pulled(), p.power_key()
        if waits != "stock standby" or then not in ("linux", "android"):
            sys.exit("%s, power lost after %d sectors: %s, %s" % (action, cut, waits, then))
        ends.add(then)
        if then == "android":               # whatever is left behind, the apps have to be able to put it right
            app("after linux")
            if p.android_restart() != "linux":
                sys.exit("%s, power lost after %d sectors: no way to Linux" % (action, cut))
    check("power lost after any sector of \"%s\": something starts, and the apps still work" % action, ends <= {"linux", "android"}, True)
tool("after", "linux")

blank = os.path.join(WORK, "blank.img")
with open(blank, "wb") as f:
    f.truncate(DISK * S)
EMMC, dual = blank, EMMC
app = Apps()
check("a device without the dual boot: the apps see that and change nothing", (app("state").split(",")[0], app("linux")[:7], app("after android")[:7]),
      ("installed: false", "refused", "refused"))
with open(blank, "rb") as f:
    check("  nothing was written", any(any(get(f, lba, 128)) for lba in (0, 256, 14464, 14528, 14592)), False)
print("boot logic: all %d checks passed" % passed)
