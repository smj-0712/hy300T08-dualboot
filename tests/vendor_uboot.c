// SPDX-License-Identifier: GPL-2.0-only
// Copyright (C) 2026 smj-0712
/*
 * The stock U-Boot from "bootcmd" on, as a program for the PC.
 *
 * The command line parser and the commands run, itest, mw and mmc are the vendor's own code (parts.h, made by
 * vendor_parts.py). The eMMC and the RTC words are files, RAM is memory of this program, and starting Android's kernel
 * or resetting the chip ends it.
 *
 *   vendor_uboot EMMC MEM ENV_LBA      MEM: file that stands for physical addresses, the RTC is at 0x07090000
 *
 * FAULT in the environment, separated by commas, makes things fail:
 *   nodev readfail writefail noitest bootmfail resetfail    this command does not work
 *   noclear                                                 the RTC mark cannot be cleared
 *   slowrtc                                                 an RTC word shows a write only after the next eMMC access
 *   cut=N                                                   the power goes after N sectors of an eMMC write
 *
 * exit code: 10 kernel started, 11 reset, 12 power lost, 13 back at the prompt, anything else: something is wrong here
 */
#define _GNU_SOURCE
#include <ctype.h>
#include <fcntl.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>

/* ---- what the vendor's functions expect around them */
typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t u64;
typedef unsigned long ulong;

#define CONFIG_CMDLINE		1
#define CONFIG_MMC_SUNXI	1
#define CONFIG_SYS_CBSIZE	1024	/* include/configs/sunxi-common.h */
#define CONFIG_SYS_MAXARGS	16
#define __maybe_unused		__attribute__((unused))
#define ARRAY_SIZE(a)		(sizeof(a) / sizeof((a)[0]))
#define debug(...)		do {} while (0)
#define debug_parser(...)	do {} while (0)
#define DEBUG_PARSER		0
#define CMD_FLAG_ENV		4
#define MAP_WRBACK		0
#define PART_ACCESS_MASK	7
#define MMCPART_NOAVAILABLE	0xff
#define simple_strtoul		strtoul

enum command_ret_t { CMD_RET_SUCCESS, CMD_RET_FAILURE, CMD_RET_USAGE = -1 };

typedef struct cmd_tbl_s {
	char *name;
	int maxargs;
	int repeatable;
	int (*cmd)(struct cmd_tbl_s *, int, int, char *const[]);
	char *usage;
} cmd_tbl_t;

struct blk { int hwpart; };
struct mmc { int has_init; int part_config; struct blk blk; };

/* ---- the model */
#define RAM_BASE	0x40000000UL
#define RAM_SIZE	(1UL << 30)
#define RTC_PAGE	0x07090000UL
#define RTC_WORDS	(RTC_PAGE + 0x100)

static const char *faults;
static int emmc, cut_after = -1, kernel_loaded, curr_device = -1;
static struct mmc the_mmc;
static u8 *ram;
static u32 *rtc;		/* the words as last written */
static u32 rtc_seen[8];		/* the words as they read back */

static int fault(const char *name)
{
	return faults && strstr(faults, name) != NULL;
}

static void leave(int code)
{
	fflush(stdout);
	exit(code);
}

static void rtc_settle(void)
{
	if (fault("noclear") && rtc[5] == 0)
		rtc[5] = rtc_seen[5];
	memcpy(rtc_seen, rtc, sizeof(rtc_seen));
}

/* Reads see what has settled, writes go to the words. */
static void *map(unsigned long addr, unsigned long len, int writing)
{
	if (addr >= RTC_WORDS && addr + len <= RTC_WORDS + 32) {
		if (!fault("slowrtc"))
			rtc_settle();
		return (u8 *)(writing ? rtc : rtc_seen) + (addr - RTC_WORDS);
	}
	if (addr >= RAM_BASE && addr + len <= RAM_BASE + RAM_SIZE)
		return ram + (addr - RAM_BASE);
	printf("data abort at %lx\n", addr);
	leave(99);
	return NULL;
}

static void *map_physmem(unsigned long a, unsigned long n, int flags) { (void)flags; return map(a, n, 0); }	/* itest */
static void unmap_physmem(void *p, unsigned long n) { (void)p; (void)n; }
static void *map_sysmem(unsigned long a, unsigned long n) { return map(a, n, 1); }				/* mw */
static void unmap_sysmem(void *p) { (void)p; }
static unsigned long base_address;

static int had_ctrlc(void) { return 0; }
static void clear_ctrlc(void) {}
static unsigned long get_timer(unsigned long base) { (void)base; return 0; }

static struct mmc *find_mmc_device(int dev) { return dev == 2 && !fault("nodev") ? &the_mmc : NULL; }
static int mmc_init(struct mmc *m) { m->has_init = 1; return 0; }
static int mmc_getwp(struct mmc *m) { (void)m; return 0; }
static struct blk *mmc_get_blk_desc(struct mmc *m) { return &m->blk; }
static struct mmc *init_mmc_device(int dev, bool force_init);

static u32 blk_dread(struct blk *b, u32 lba, u32 n, void *addr)
{
	(void)b;
	rtc_settle();
	if (fault("readfail"))
		return 0;
	return pread(emmc, map((unsigned long)addr, n * 512UL, 1), n * 512UL, lba * 512LL) / 512;
}

static u32 blk_dwrite(struct blk *b, u32 lba, u32 n, void *addr)
{
	int lost = cut_after >= 0;

	(void)b;
	rtc_settle();
	if (fault("writefail"))
		return 0;
	if (lost && (u32)cut_after < n)
		n = cut_after;
	n = pwrite(emmc, map((unsigned long)addr, n * 512UL, 0), n * 512UL, lba * 512LL) / 512;
	if (lost) {
		printf("power lost\n");
		leave(12);
	}
	return n;
}

static char *env_name[256], *env_value[256];
static int env_count;

static char *env_get(const char *name)
{
	for (int i = 0; i < env_count; i++)
		if (!strcmp(env_name[i], name))
			return env_value[i];
	return NULL;
}

static void env_set(const char *name, const char *value)
{
	for (int i = 0; i < env_count; i++)
		if (!strcmp(env_name[i], name)) {
			env_value[i] = strdup(value);
			return;
		}
	env_name[env_count] = strdup(name);
	env_value[env_count++] = strdup(value);
}

static int cmd_get_data_size(char *arg, int dflt)
{
	int len = strlen(arg);

	if (len > 2 && arg[len - 2] == '.')
		return arg[len - 1] == 'b' ? 1 : arg[len - 1] == 'w' ? 2 : arg[len - 1] == 'l' ? 4 : -1;
	return dflt;
}

static cmd_tbl_t *find_cmd(const char *name);
static int cmd_call(cmd_tbl_t *t, int flag, int argc, char *const argv[]) { return t->cmd(t, flag, argc, argv); }
static int cmd_usage(const cmd_tbl_t *t) { printf("%s - %s\n", t->name, t->usage); return 1; }
enum command_ret_t cmd_process(int flag, int argc, char *const argv[], int *repeatable, unsigned long *ticks);

#include "parts.h"

/* ---- the commands that are not the vendor's code here */
static cmd_tbl_t mmc_commands[] = {
	{ "read", 4, 1, do_mmc_read, "" }, { "write", 4, 0, do_mmc_write, "" }, { "dev", 3, 0, do_mmc_dev, "" },
};

static int do_mmc(cmd_tbl_t *t, int flag, int argc, char *const argv[])
{
	cmd_tbl_t *c = argc < 2 ? NULL : find_cmd_tbl(argv[1], mmc_commands, ARRAY_SIZE(mmc_commands));

	if (!c || argc - 1 > c->maxargs)
		return CMD_RET_USAGE;
	return c->cmd(t, flag, argc - 1, argv + 1);
}

static int do_setenv(cmd_tbl_t *t, int flag, int argc, char *const argv[])
{
	char value[4096] = "";

	(void)t; (void)flag;
	for (int i = 2; i < argc; i++) {
		strcat(value, i > 2 ? " " : "");
		strcat(value, argv[i]);
	}
	env_set(argv[1], value);
	return 0;
}

static int do_sunxi_flash(cmd_tbl_t *t, int flag, int argc, char *const argv[])
{
	(void)t; (void)flag;
	if (argc != 4 || strcmp(argv[1], "read") || strcmp(argv[2], "45000000") || strcmp(argv[3], "boot"))
		return CMD_RET_USAGE;
	kernel_loaded = 1;
	return 0;
}

static int do_bootm(cmd_tbl_t *t, int flag, int argc, char *const argv[])
{
	(void)t; (void)flag;
	if (argc != 2 || strcmp(argv[1], "45000000") || !kernel_loaded) {
		printf("bootm without a kernel\n");
		leave(98);
	}
	if (fault("bootmfail"))
		return 1;
	printf("Starting kernel ...\n");
	rtc_settle();
	leave(10);
	return 0;
}

static int do_reset(cmd_tbl_t *t, int flag, int argc, char *const argv[])
{
	(void)t; (void)flag; (void)argc; (void)argv;
	printf("resetting ...\n");
	if (fault("resetfail"))
		return 1;
	rtc_settle();
	leave(11);
	return 0;
}

static cmd_tbl_t commands[] = {
	{ "run", 16, 1, do_run, "run commands in an environment variable" },
	{ "itest", 4, 0, do_itest, "return true/false on integer compare" },
	{ "mw", 4, 1, do_mem_mw, "memory write (fill)" },
	{ "mmc", 29, 1, do_mmc, "MMC sub system" },
	{ "setenv", 16, 0, do_setenv, "set environment variables" },
	{ "sunxi_flash", 6, 1, do_sunxi_flash, "sunxi_flash sub-system" },
	{ "bootm", 16, 1, do_bootm, "boot application image from memory" },
	{ "reset", 1, 0, do_reset, "Perform RESET of the CPU" },
};

static cmd_tbl_t *find_cmd(const char *name)
{
	if (fault("noitest") && !strncmp(name, "itest", 5))
		return NULL;
	return find_cmd_tbl(name, commands, ARRAY_SIZE(commands));
}

/* The vendor code cuts boot_normal into 8 fields of 15 characters without checking and takes the third as load address. */
static void check_boot_normal(void)
{
	char field[8][16];
	int fields = 1, len = 0;

	for (char *s = env_get("boot_normal"); *s; s++) {
		len = *s == ' ' ? 0 : len + 1;
		fields += *s == ' ';
		if (fields > 8 || len > 15) {
			printf("boot_normal does not fit into the vendor's buffer\n");
			leave(96);
		}
	}
	sunxi_parsed_specific_string(env_get("boot_normal"), field, ' ', 0);
	if (strtoul(field[2], NULL, 16) != 0x45000000) {
		printf("the vendor code would read a wrong load address from boot_normal\n");
		leave(95);
	}
}

int main(int argc, char **argv)
{
	static char env[0x20000 + 2];
	char cmd[256], *p;
	int mem;

	faults = getenv("FAULT");
	if (faults && (p = strstr(faults, "cut=")))
		cut_after = atoi(p + 4);
	if (argc != 4 || (emmc = open(argv[1], O_RDWR)) < 0 || (mem = open(argv[2], O_RDWR)) < 0)
		return 97;
	rtc = (u32 *)((u8 *)mmap(NULL, 4096, PROT_READ | PROT_WRITE, MAP_SHARED, mem, RTC_PAGE) + 0x100);
	memcpy(rtc_seen, rtc, sizeof(rtc_seen));
	ram = mmap(NULL, RAM_SIZE, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE, -1, 0);

	if (pread(emmc, env, 0x20000, atol(argv[3]) * 512LL) != 0x20000)
		return 94;
	for (p = env + 5; *p; p += strlen(p) + 1) {
		char *eq = strchr(p, '=');

		*eq = 0;
		env_set(p, eq + 1);
		p = eq + 1;
	}
	check_boot_normal();

	/* the vendor code replaces "nand" in bootcmd by the storage it started from */
	snprintf(cmd, sizeof(cmd), "%s", env_get("bootcmd"));
	p = strstr(cmd, "setargs_nand");
	if (p) {
		char rest[128];

		snprintf(rest, sizeof(rest), "%s", p + strlen("setargs_nand"));
		sprintf(p, "setargs_mmc%s", rest);
	}
	cli_simple_run_command_list(cmd, 0);
	printf("=> \n");
	rtc_settle();
	return 13;
}
