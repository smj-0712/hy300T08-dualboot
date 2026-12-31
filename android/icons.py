#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Draws the icons and TV banners of both apps into their res folders. The results are in the repository; run it only to
change them (needs cairocffi). Plain PNGs on purpose: some vendor home screens accept no other icons."""
import math
import os

import cairocffi as cairo

HERE = os.path.dirname(os.path.abspath(__file__))
SIZES = {"mdpi": 48, "hdpi": 72, "xhdpi": 96, "xxhdpi": 144, "xxxhdpi": 192}


def rgb(c, hexa):
    c.set_source_rgb(*(int(hexa[i:i + 2], 16) / 255 for i in (0, 2, 4)))


def rounded(c, x, y, w, h, r):
    c.new_sub_path()
    for cx, cy, a in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0), (x + r, y + h - r, 90), (x + r, y + r, 180)):
        c.arc(cx, cy, r, math.radians(a), math.radians(a + 90))
    c.close_path()


def linux(c):
    """A command prompt, 100 x 100."""
    rgb(c, "1F2A30")
    rounded(c, 6, 6, 88, 88, 20)
    c.fill()
    rgb(c, "7BD88F")
    c.set_line_width(9)
    c.set_line_cap(cairo.LINE_CAP_ROUND)
    c.set_line_join(cairo.LINE_JOIN_ROUND)
    c.move_to(28, 32)
    c.line_to(46, 50)
    c.line_to(28, 68)
    c.stroke()
    c.move_to(54, 69)
    c.line_to(74, 69)
    c.stroke()


def dualboot(c):
    """A switch, 100 x 100."""
    rgb(c, "2F6FDE")
    rounded(c, 6, 6, 88, 88, 20)
    c.fill()
    rgb(c, "FFFFFF")
    rounded(c, 20, 32, 60, 36, 18)
    c.fill()
    rgb(c, "2F6FDE")
    c.arc(62, 50, 12.5, 0, 2 * math.pi)
    c.fill()


def save(path, w, h, draw):
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, w, h)
    draw(cairo.Context(s))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    s.write_to_png(path)


for app, icon, label in (("linux", linux, "Linux"), ("dualboot", dualboot, "Dual boot")):
    for density, px in SIZES.items():
        def draw(c):
            c.scale(px / 100, px / 100)
            icon(c)
        save(f"{HERE}/{app}/res/mipmap-{density}/icon.png", px, px, draw)

    def banner(c):
        rgb(c, "12171B")
        c.paint()
        c.select_font_face("Roboto", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        c.set_font_size(32)
        width = 90 + 14 + c.text_extents(label)[4]
        rgb(c, "FFFFFF")
        c.move_to((320 - width) / 2 + 104, 101)
        c.show_text(label)
        c.translate((320 - width) / 2, 45)
        c.scale(0.9, 0.9)
        icon(c)
    save(f"{HERE}/{app}/res/drawable-xhdpi/banner.png", 320, 180, banner)
