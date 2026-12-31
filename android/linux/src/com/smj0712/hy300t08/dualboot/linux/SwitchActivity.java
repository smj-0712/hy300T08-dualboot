// SPDX-License-Identifier: GPL-2.0-only
// Copyright (C) 2026 smj-0712
package com.smj0712.hy300t08.dualboot.linux;

import android.app.Activity;
import android.content.Intent;
import android.os.Bundle;
import android.util.Log;
import android.view.Gravity;
import android.view.WindowManager;
import android.widget.TextView;

import com.smj0712.hy300t08.dualboot.Boot;
import com.smj0712.hy300t08.dualboot.Emmc;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;

/** The whole app: makes Linux start next and restarts, without asking. */
public final class SwitchActivity extends Activity {
    private static final String TAG = "DualBoot";
    /** Both only on the UI thread. Static, because the icon can be chosen again while an attempt still runs. */
    private static boolean running;
    private static TextView text;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        text = new TextView(this);
        text.setGravity(Gravity.CENTER);
        text.setTextSize(24);
        text.setTextColor(0xFFFFFFFF);
        text.setBackgroundColor(0xFF12171B);
        int margin = Math.round(48 * getResources().getDisplayMetrics().density);
        text.setPadding(margin, margin, margin, margin);
        setContentView(text);
        begin();
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        begin();
    }

    private void begin() {
        text.setText(R.string.switching);
        if (running) {
            return;
        }
        running = true;
        new Thread("switch") {
            @Override
            public void run() {
                String problem;
                try {
                    problem = switchToLinux();
                } catch (Exception e) {
                    problem = e.getMessage();
                }
                Log.e(TAG, "not switched: " + problem);
                show(getString(R.string.failed) + "\n\n" + problem, false);
            }
        }.start();
    }

    /** Returns only if it did not work. */
    private String switchToLinux() throws Exception {
        boolean alone;
        try (Emmc emmc = new Emmc()) {
            alone = new Boot(emmc).linuxNext();
        }
        if (!alone) {
            show(getString(R.string.switching) + "\n\n" + getString(R.string.press_key), true);
            Thread.sleep(6000);
        }
        // The command and not PowerManager.reboot(), which is for system apps only. The stock firmware lets apps run it
        Process p = new ProcessBuilder("/system/bin/reboot").redirectErrorStream(true).start();
        String answer = null;
        for (int i = 0; i < 300 && answer == null; i++) {
            Thread.sleep(100);
            try {
                answer = "reboot: " + p.exitValue() + " " + new BufferedReader(new InputStreamReader(p.getInputStream())).readLine();
            } catch (IllegalThreadStateException accepted) {
                // it waits for the end
            }
        }
        p.destroy();
        return getString(R.string.restart_refused) + "\n" + (answer == null ? "reboot: no effect" : answer);
    }

    private void show(final String s, final boolean stillRunning) {
        runOnUiThread(new Runnable() {
            @Override
            public void run() {
                running = stillRunning;
                text.setText(s);
            }
        });
    }
}
