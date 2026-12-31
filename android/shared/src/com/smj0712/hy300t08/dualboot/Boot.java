// SPDX-License-Identifier: GPL-2.0-only
// Copyright (C) 2026 smj-0712
package com.smj0712.hy300t08.dualboot;

import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.IntBuffer;
import java.nio.charset.Charset;
import java.util.Arrays;
import java.util.List;
import java.util.zip.CRC32;

/**
 * The places on the eMMC that decide what starts, by the same rules as projector/h713-os. docs/how-it-works.md explains them.
 *
 * <p>Android runs while this is used, so what starts next is what comes after Android. No Android classes in here: the
 * tests run this file on a model of the eMMC.
 */
public final class Boot {
    /** The eMMC, in sectors of 512 bytes. */
    public interface Disk {
        byte[] read(int lba, int sectors) throws IOException;

        /** Returns when the data is on the eMMC. */
        void write(int lba, byte[] data) throws IOException;
    }

    public enum Target { LINUX, ANDROID }

    private static final int SECTOR = 512, STAGE = 64;
    /** The first boot loader that runs, the saved stock one, the one for the way back, the saved Linux one. */
    private static final int ACTIVE = 16, BOOT0 = 256, NEXT = 14464, SPL = 14528;
    /** One sector for the setting, with one of these two words. Empty means Linux. */
    private static final int AFTER = 14592;
    private static final byte[] AFTER_LINUX = word("linux"), AFTER_ANDROID = word("android");

    /** The two copies of the stock U-Boot environment, and what is in them when the automatic way back is on. */
    private static final int[] ENVS = {204800, 205312};
    private static final int[] ENV_SIZES = {0x20000, 0x10000, 0x40000, 0x8000, 0x4000};
    private static final List<String> WAY_BACK = Arrays.asList(
            "boot_normal=sunxi_flash read 45000000 boot;run h713_back;bootm 45000000",
            "h713_back=mmc dev 2;run h713_t h713_m h713_r h713_n h713_b;run h713_r;mmc write 50000000 10 40;"
                    + "run h713_t h713_b;mw.l 7090114 52554e31;reset",
            "h713_t=itest.l *7090114 == 52554e31",
            "h713_n=itest.l *7090114 != 52554e31",
            "h713_m=mw.l 7090114 0",
            "h713_r=mmc read 50000000 3880 40",
            "h713_b=bootm 45000000");

    private final Disk disk;
    private final byte[] active, next, boot0, spl;

    /** The setting. */
    public final Target after;
    /** What really starts next, or null if the boot loader for it is damaged. */
    public final Target startsNext;
    /** Whether the saved boot loaders are fine. Nothing is written if one is not. */
    public final boolean boot0Ok, splOk;
    /** Whether the stock U-Boot brings Linux back. h713-os auto off turns that off. */
    public final boolean wayBack;

    public Boot(Disk disk) throws IOException {
        this.disk = disk;
        active = disk.read(ACTIVE, STAGE);
        next = disk.read(NEXT, STAGE);
        boot0 = disk.read(BOOT0, STAGE);
        spl = disk.read(SPL, STAGE);
        boot0Ok = target(boot0) == Target.ANDROID;
        splOk = target(spl) == Target.LINUX;
        wayBack = wayBack();
        after = Arrays.equals(disk.read(AFTER, 1), AFTER_ANDROID) ? Target.ANDROID : Target.LINUX;
        // A damaged active loader counts as the stock one: the boot ROM then takes the copy at BOOT0
        startsNext = target(active) == Target.LINUX ? Target.LINUX : wayBack ? target(next) : Target.ANDROID;
    }

    /** Whether this is a projector with the dual boot at all. No other has the way back or a Linux loader. */
    public boolean installed() {
        return wayBack || splOk || target(next) == Target.LINUX || target(active) == Target.LINUX;
    }

    @Override
    public String toString() {
        return "after Android: " + after + ", starts next: " + startsNext + ", way back: " + wayBack + ", saved boot0: " + boot0Ok
                + ", saved SPL: " + splOk;
    }

    /** Changes the setting and applies it to the next start. */
    public void setAfter(Target what) throws IOException {
        check();
        if (!wayBack) {
            throw new IOException("the automatic way back is off");
        }
        byte[] now = disk.read(AFTER, 1);
        if (!Arrays.equals(now, new byte[SECTOR]) && !Arrays.equals(now, AFTER_LINUX) && !Arrays.equals(now, AFTER_ANDROID)) {
            throw new IOException("LBA " + AFTER + " is in use for something else");
        }
        put(NEXT, what == Target.LINUX ? spl : boot0);
        Target runs = target(active);
        if (runs != Target.ANDROID && runs != what) {   // damaged, or Linux although Android should come
            put(ACTIVE, boot0);
        }
        put(AFTER, what == Target.LINUX ? AFTER_LINUX : AFTER_ANDROID);
    }

    /**
     * Makes Linux start next. The setting stays; h713-os applies it again on the way to Android.
     *
     * @return false if Linux may wait for the power key: only the way back tells it for sure that this is a restart
     */
    public boolean linuxNext() throws IOException {
        check();
        if (target(active) == Target.LINUX) {
            return false;
        }
        put(wayBack ? NEXT : ACTIVE, spl);
        return wayBack;
    }

    private void check() throws IOException {
        if (!boot0Ok || !splOk) {
            throw new IOException("the saved " + (splOk ? "stock boot0 (LBA " + BOOT0 : "Linux SPL (LBA " + SPL) + ") is damaged");
        }
    }

    /** Writes only what is different, and reads it back. */
    private void put(int lba, byte[] data) throws IOException {
        for (int i = 0; i < 4; i++) {
            if (Arrays.equals(disk.read(lba, data.length / SECTOR), data)) {
                return;
            }
            if (i < 3) {
                disk.write(lba, data);
            }
        }
        throw new IOException("LBA " + lba + " reads back differently");
    }

    /** What this first boot loader starts, or null if its checksum is wrong. */
    private static Target target(byte[] b) {
        if (!"eGON.BT0".equals(ascii(b, 4, 8))) {
            return null;
        }
        IntBuffer w = ByteBuffer.wrap(b).order(ByteOrder.LITTLE_ENDIAN).asIntBuffer();
        int stored = w.get(3), length = w.get(4);
        if (length % 4 != 0 || length < 1024 || length > b.length) {
            return null;
        }
        int sum = 0x5F0A6C39 - stored;
        for (int i = 0; i < length / 4; i++) {
            sum += w.get(i);
        }
        if (sum != stored) {
            return null;
        }
        return "SPL".equals(ascii(b, 0x14, 3)) ? Target.LINUX : Target.ANDROID;
    }

    /** On if every environment with a valid checksum has it, and there is one. */
    private boolean wayBack() throws IOException {
        boolean found = false;
        for (int lba : ENVS) {
            byte[] b = disk.read(lba, 512);
            for (int size : ENV_SIZES) {
                CRC32 crc = new CRC32();
                crc.update(b, 4, size - 4);
                if ((int) crc.getValue() == ByteBuffer.wrap(b).order(ByteOrder.LITTLE_ENDIAN).getInt()) {
                    int start = b[4] == 0 ? 5 : 4;
                    String text = ascii(b, start, size - start);
                    int end = text.indexOf("\0\0");
                    if (!Arrays.asList((end < 0 ? text : text.substring(0, end)).split("\0")).containsAll(WAY_BACK)) {
                        return false;
                    }
                    found = true;
                    break;
                }
            }
        }
        return found;
    }

    private static byte[] word(String s) {
        return Arrays.copyOf(("h713-os after=" + s + "\n").getBytes(Charset.forName("US-ASCII")), SECTOR);
    }

    private static String ascii(byte[] b, int from, int length) {
        return new String(b, from, length, Charset.forName("ISO-8859-1"));
    }
}
