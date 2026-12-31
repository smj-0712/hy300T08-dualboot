// SPDX-License-Identifier: GPL-2.0-only
// Copyright (C) 2026 smj-0712

import com.smj0712.hy300t08.dualboot.Boot;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.RandomAccessFile;

/**
 * The part of the Android apps that decides and writes, on a model of the eMMC. Used by boot_sim.py.
 *
 * <p>java AppCli IMAGE, then one command per line: state, linux, after linux, after android. "cut N command" loses the power
 * after N written sectors. Every answer is one line: what was written as LBA+sectors, then the result.
 */
public final class AppCli {
    private static int left;
    private static StringBuilder written;

    public static void main(String[] args) throws IOException {
        final RandomAccessFile image = new RandomAccessFile(args[0], "rw");
        Boot.Disk disk = new Boot.Disk() {
            @Override
            public byte[] read(int lba, int sectors) throws IOException {
                byte[] b = new byte[sectors * 512];
                image.seek(lba * 512L);
                image.readFully(b);
                return b;
            }

            @Override
            public void write(int lba, byte[] data) throws IOException {
                int n = Math.min(left, data.length / 512);
                left -= n;
                written.append(lba).append('+').append(n).append(' ');
                image.seek(lba * 512L);
                image.write(data, 0, n * 512);
                if (n < data.length / 512) {
                    throw new IllegalStateException("power lost");
                }
            }
        };
        BufferedReader in = new BufferedReader(new InputStreamReader(System.in));
        for (String line; (line = in.readLine()) != null; ) {
            String[] w = line.split(" ");
            int i = w[0].equals("cut") ? 2 : 0;
            left = i == 0 ? Integer.MAX_VALUE : Integer.parseInt(w[1]);
            written = new StringBuilder();
            String result;
            try {
                Boot boot = new Boot(disk);
                if (w[i].equals("linux")) {
                    result = boot.linuxNext() ? "starts alone" : "may wait for the key";
                } else if (w[i].equals("after")) {
                    boot.setAfter(w[i + 1].equals("linux") ? Boot.Target.LINUX : Boot.Target.ANDROID);
                    result = "set";
                } else {
                    result = "installed: " + boot.installed() + ", " + boot;
                }
            } catch (IOException e) {
                result = "refused: " + e.getMessage();
            } catch (IllegalStateException e) {
                result = e.getMessage();
            }
            System.out.println(written + result);
        }
    }
}
