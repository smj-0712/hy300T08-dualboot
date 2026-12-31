// SPDX-License-Identifier: GPL-2.0-only
// Copyright (C) 2026 smj-0712
package com.smj0712.hy300t08.dualboot;

import android.app.Activity;
import android.content.res.ColorStateList;
import android.graphics.Typeface;
import android.graphics.drawable.Drawable;
import android.graphics.drawable.GradientDrawable;
import android.graphics.drawable.StateListDrawable;
import android.os.Bundle;
import android.util.Log;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup.LayoutParams;
import android.widget.LinearLayout;
import android.widget.RadioButton;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import java.io.IOException;

/** What comes after Android, and whether everything for the dual boot is in place. Made for the arrow keys of the remote. */
public final class SettingsActivity extends Activity {
    private static final String TAG = "DualBoot";
    private static final int WHITE = 0xFFFFFFFF, DIM = 0xFFAAB4BB, GOOD = 0xFF7BD88F, WARN = 0xFFFFD180, BAD = 0xFFFF8A80;

    private LinearLayout page, body;
    private Option linux, stay;
    private TextView problem, startsNext, loaders, advice;
    private boolean busy, shown;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        page = column(null);
        page.setPadding(dp(48), dp(22), dp(48), dp(22));
        text(page, R.string.app_name, 28, WHITE).setTypeface(Typeface.DEFAULT_BOLD);
        problem = text(page, 0, 16, BAD);
        problem.setPadding(0, dp(8), 0, 0);
        body = column(page);
        body.setVisibility(View.GONE);
        text(body, R.string.after, 16, DIM).setPadding(0, dp(8), 0, dp(2));
        linux = new Option(R.string.linux, R.string.linux_note, Boot.Target.LINUX);
        stay = new Option(R.string.android, R.string.android_note, Boot.Target.ANDROID);
        startsNext = state(R.string.starts_next, 12);
        loaders = state(R.string.saved_loaders, 2);
        advice = text(body, 0, 16, WARN);
        advice.setPadding(0, dp(4), 0, 0);
        text(body, R.string.no_updates, 15, DIM).setPadding(0, dp(12), 0, 0);

        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(0xFF12171B);
        scroll.setFocusable(false);     // the choices take the focus; without them there is nothing to scroll
        scroll.addView(page);
        setContentView(scroll);
    }

    @Override
    protected void onResume() {
        super.onResume();
        work(null);
    }

    /** Changes the setting, or only looks if there is nothing to set. Then shows what is on the eMMC. */
    private void work(final Boot.Target set) {
        if (busy) {
            return;
        }
        busy = true;
        new Thread("emmc") {
            @Override
            public void run() {
                Boot boot = null;
                String failed = null;
                try (Emmc emmc = new Emmc()) {
                    boot = new Boot(emmc);
                    if (set != null) {
                        try {
                            boot.setAfter(set);
                        } catch (IOException e) {
                            failed = e.getMessage();
                        }
                        boot = new Boot(emmc);
                    }
                } catch (IOException e) {
                    boot = null;
                    failed = e.getMessage();
                }
                Log.i(TAG, "set: " + set + ", error: " + failed + ", " + boot);
                final Boot now = boot;
                final String error = failed;
                runOnUiThread(new Runnable() {
                    @Override
                    public void run() {
                        busy = false;
                        show(now, error);
                        if (set != null && error == null) {
                            Toast.makeText(SettingsActivity.this, R.string.saved, Toast.LENGTH_SHORT).show();
                        }
                    }
                });
            }
        }.start();
    }

    private void show(Boot boot, String error) {
        boolean there = boot != null && boot.installed();
        put(problem, error != null ? getString(R.string.error, error) : there ? "" : getString(R.string.not_installed));
        body.setVisibility(there ? View.VISIBLE : View.GONE);
        if (!there) {
            return;
        }
        boolean fine = boot.boot0Ok && boot.splOk;
        Boot.Target chosen = boot.wayBack ? boot.after : Boot.Target.ANDROID;
        linux.show(chosen, fine && boot.wayBack);
        stay.show(chosen, fine && boot.wayBack);
        startsNext.setText(boot.startsNext == null ? R.string.unknown : boot.startsNext == Boot.Target.LINUX ? R.string.linux : R.string.android);
        startsNext.setTextColor(boot.startsNext == chosen ? WHITE : WARN);
        loaders.setText(fine ? getString(R.string.fine)
                : getString(R.string.damaged, boot.splOk ? "Android" : boot.boot0Ok ? "Linux" : "Linux, Android"));
        loaders.setTextColor(fine ? GOOD : BAD);
        put(advice, !fine ? getString(R.string.cannot_switch) : !boot.wayBack ? getString(R.string.way_back_off)
                : boot.startsNext != chosen ? getString(R.string.differs) : "");
        if (!shown) {
            (chosen == Boot.Target.LINUX ? linux : stay).row.requestFocus();
            shown = true;
        }
    }

    private static void put(TextView v, String s) {
        v.setText(s);
        v.setVisibility(s.isEmpty() ? View.GONE : View.VISIBLE);
    }

    /** One of the two choices. The whole row takes the focus. */
    private final class Option implements View.OnClickListener {
        final LinearLayout row = new LinearLayout(SettingsActivity.this);
        private final RadioButton dot = new RadioButton(SettingsActivity.this);
        private final Boot.Target target;

        Option(int title, int note, Boot.Target target) {
            this.target = target;
            row.setGravity(Gravity.CENTER_VERTICAL);
            row.setPadding(dp(12), dp(8), dp(16), dp(9));
            row.setFocusable(true);
            row.setOnClickListener(this);
            StateListDrawable back = new StateListDrawable();
            back.addState(new int[] {android.R.attr.state_focused}, box(0xFF24435F, 0xFF8AB8FF));
            back.addState(new int[] {android.R.attr.state_pressed}, box(0xFF24435F, 0xFF24435F));
            back.addState(new int[0], box(0xFF1D252B, 0xFF1D252B));
            row.setBackground(back);
            dot.setClickable(false);
            dot.setFocusable(false);
            dot.setButtonTintList(ColorStateList.valueOf(WHITE));
            row.addView(dot);
            LinearLayout words = column(null);
            words.setPadding(dp(10), 0, 0, 0);
            text(words, title, 20, WHITE);
            text(words, note, 14, DIM);
            row.addView(words, new LinearLayout.LayoutParams(0, LayoutParams.WRAP_CONTENT, 1));
            LinearLayout.LayoutParams place = new LinearLayout.LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT);
            place.topMargin = dp(6);
            body.addView(row, place);
        }

        void show(Boot.Target chosen, boolean usable) {
            dot.setChecked(chosen == target);
            row.setClickable(usable);
            row.setAlpha(usable ? 1 : 0.5f);
        }

        @Override
        public void onClick(View v) {
            work(target);
        }
    }

    private Drawable box(int fill, int line) {
        GradientDrawable d = new GradientDrawable();
        d.setColor(fill);
        d.setStroke(dp(2), line);
        d.setCornerRadius(dp(8));
        return d;
    }

    private LinearLayout column(LinearLayout parent) {
        LinearLayout v = new LinearLayout(this);
        v.setOrientation(LinearLayout.VERTICAL);
        if (parent != null) {
            parent.addView(v);
        }
        return v;
    }

    /** A line with a name and a value. */
    private TextView state(int name, int above) {
        LinearLayout row = new LinearLayout(this);
        row.setPadding(0, dp(above), 0, 0);
        body.addView(row);
        text(row, name, 16, DIM).setWidth(dp(190));
        return text(row, 0, 16, WHITE);
    }

    private TextView text(LinearLayout parent, int string, int sp, int color) {
        TextView v = new TextView(this);
        if (string != 0) {
            v.setText(string);
        }
        v.setTextSize(sp);
        v.setTextColor(color);
        parent.addView(v);
        return v;
    }

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }
}
