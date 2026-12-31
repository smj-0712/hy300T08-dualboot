// SPDX-License-Identifier: GPL-2.0-only
// Copyright (C) 2026 smj-0712
package com.smj0712.hy300t08.dualboot;

import android.system.ErrnoException;
import android.system.Os;
import android.system.OsConstants;

import java.io.Closeable;
import java.io.FileDescriptor;
import java.io.IOException;

/** The eMMC of the projector. The stock firmware lets every app open it, so no root is needed. */
public final class Emmc implements Boot.Disk, Closeable {
    private static final String DEVICE = "/dev/block/mmcblk0";
    private final FileDescriptor fd;

    public Emmc() throws IOException {
        try {
            fd = Os.open(DEVICE, OsConstants.O_RDWR, 0);
        } catch (ErrnoException e) {
            throw new IOException(DEVICE + ": " + e.getMessage(), e);
        }
    }

    @Override
    public byte[] read(int lba, int sectors) throws IOException {
        byte[] b = new byte[sectors * 512];
        try {
            for (int done = 0, n; done < b.length; done += n) {
                n = Os.pread(fd, b, done, b.length - done, lba * 512L + done);
                if (n <= 0) {
                    throw new IOException("the eMMC ends before LBA " + (lba + sectors));
                }
            }
        } catch (ErrnoException e) {
            throw new IOException("reading LBA " + lba + ": " + e.getMessage(), e);
        }
        return b;
    }

    @Override
    public void write(int lba, byte[] data) throws IOException {
        try {
            for (int done = 0; done < data.length; ) {
                done += Os.pwrite(fd, data, done, data.length - done, lba * 512L + done);
            }
            Os.fsync(fd);
        } catch (ErrnoException e) {
            throw new IOException("writing LBA " + lba + ": " + e.getMessage(), e);
        }
    }

    @Override
    public void close() {
        try {
            Os.close(fd);
        } catch (ErrnoException ignored) {
            // every write was already flushed
        }
    }
}
