#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 smj-0712
"""Fetch the seven files of the vendor's U-Boot source that boot_sim.py needs, and copy the functions under test out of them.

usage: vendor_parts.py FOLDER      writes FOLDER/parts.h

The source is a public mirror of Allwinner's BSP for this chip (GPL-2.0+). None of it is kept in this repository.
Without a network: H713_VENDOR_SRC=/path/to/a/clone/of/allwinner-uboot-2018
"""
import hashlib
import os
import sys
import urllib.request

URL = "https://raw.githubusercontent.com/dreamcmi/allwinner-uboot-2018/63937da038aba4f1928b13ebc98d836889d2835f/"
FILES = {
    "common/cli_simple.c": "db4960ff8362e1f66228d35f2f6e01b983c00694481872b4b8af5599d955a618",
    "common/cli.c": "80b62bdaaa26f3146706f3eafc93faebd4438182de136eff4fdb8fd817b3e894",
    "common/command.c": "dd11363c64be3f9fb026e1ab6bcbb61d68e1aabf6c87ef1c59184da648bf29a9",
    "cmd/itest.c": "57f38a1369dc42b4ee572a5ed2296decd2b7f03dcee4d1f3660cf5abbb382e94",
    "cmd/mem.c": "192dae769bccf83994fd9cf1ee1ebc7901cee7e5d4298aa1d7c6727dae075541",
    "cmd/mmc.c": "3f91e0a8a3c4deca79c6a5a517128f89c352f1d582a532e985a40361d3d4ae64",
    "board/sunxi/board_common.c": "3ea053d078d2719b8ab3c7a9804027bcecf15560db12143ad5a9c121ef05b38d",
}
FUNCTIONS = (
    ("common/cli_simple.c", "int cli_simple_parse_line("), ("common/cli_simple.c", "void cli_simple_process_macros("),
    ("common/cli_simple.c", "int cli_simple_run_command(const"), ("common/cli_simple.c", "int cli_simple_run_command_list("),
    ("common/cli.c", "int run_command(const"), ("common/cli.c", "int do_run("),
    ("common/command.c", "cmd_tbl_t *find_cmd_tbl("), ("common/command.c", "enum command_ret_t cmd_process("),
    ("cmd/itest.c", None),                      # the whole file between its includes and its U_BOOT_CMD
    ("cmd/mem.c", "static int do_mem_mw("),
    ("cmd/mmc.c", "static int do_mmc_read("), ("cmd/mmc.c", "static int do_mmc_write("),
    ("cmd/mmc.c", "static int do_mmc_dev("), ("cmd/mmc.c", "static struct mmc *init_mmc_device("),
    ("board/sunxi/board_common.c", "int sunxi_parsed_specific_string("),
)


def load(path, want):
    local = os.environ.get("H713_VENDOR_SRC")
    if local:
        with open(os.path.join(local, path), "rb") as f:
            data = f.read()
    else:
        with urllib.request.urlopen(URL + path, timeout=60) as r:
            data = r.read()
    if hashlib.sha256(data).hexdigest() != want:
        sys.exit("%s is not the expected version of the file" % path)
    return data.decode("latin1")


def main():
    try:
        src = {path: load(path, want) for path, want in FILES.items()}
    except OSError as e:
        sys.exit("cannot get the vendor source: %s\nsee H713_VENDOR_SRC in %s" % (e, sys.argv[0]))
    with open(os.path.join(sys.argv[1], "parts.h"), "w", encoding="latin1") as out:
        for path, start in FUNCTIONS:
            s = src[path]
            if start:
                i = s.index(start)
                part = s[i:s.index("\n}\n", i) + 3]
            else:
                part = s[s.index("#define EQ"):s.index("U_BOOT_CMD(")]
            out.write("/* %s */\n%s\n" % (path, part))


if __name__ == "__main__":
    main()
