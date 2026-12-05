#include "app/diagnostics.h"

#include <stdint.h>

#include <psp2/io/fcntl.h>
#include <psp2/io/stat.h>
#include <psp2/kernel/modulemgr.h>
#include <psp2/types.h>

#include "platform/platform.h"

#define EARLY_DIR  "ux0:data/RenPy-Vita"
#define EARLY_PATH EARLY_DIR "/startup.log"

/*
 * The constructors deliberately avoid stdio, malloc and varargs formatting:
 * they run inside __libc_init_array(), which is exactly the window that the
 * hardware crashes were happening in. Only sceIo* and a hand-rolled length
 * loop are used.
 */

extern void (*__init_array_start[])(void);
extern void (*__init_array_end[])(void);

static int g_ctor_first_ran;
static int g_ctor_last_ran;

static size_t early_strlen(const char *s)
{
    size_t n = 0;
    while (s[n] != '\0') {
        ++n;
    }
    return n;
}

static void early_write(const char *text, int truncate)
{
    int flags = SCE_O_WRONLY | SCE_O_CREAT;
    SceUID fd;

    flags |= truncate ? SCE_O_TRUNC : SCE_O_APPEND;

    fd = sceIoOpen(EARLY_PATH, flags, 0666);
    if (fd < 0) {
        return;
    }
    sceIoWrite(fd, text, (SceSize)early_strlen(text));
    sceIoClose(fd);
}

__attribute__((constructor(101)))
static void diagnostics_ctor_first(void)
{
    sceIoMkdir("ux0:data", 0777);
    sceIoMkdir(EARLY_DIR, 0777);

    /* Truncates, so a run that reaches this point cannot inherit the previous
     * run's markers. */
    early_write("S1 ctor101-reached\n", 1);
    g_ctor_first_ran = 1;
}

__attribute__((constructor(65535)))
static void diagnostics_ctor_last(void)
{
    early_write("S2 ctor65535-reached\n", 0);
    g_ctor_last_ran = 1;
}

/*
 * Rebase detector.
 *
 * `&diagnostics_anchor` is computed by the compiler as a link-time constant
 * (movw/movt), so it never changes. g_reloc_anchor is a .data word initialised
 * with the same address, which the loader rewrites if relocations exist and
 * the module was loaded somewhere else. A non-zero delta therefore proves the
 * kernel relocated the module.
 *
 * When relocations are missing the loader cannot rewrite the .data word, so
 * both values agree even after a rebase; that case is caught by the delta
 * being zero while the module info in S6 shows a different load address.
 */

static void diagnostics_anchor(void)
{
}

static void *volatile g_reloc_anchor = (void *)&diagnostics_anchor;
static void (**volatile g_reloc_init_array)(void) = __init_array_start;
static void (**volatile g_reloc_init_array_end)(void) = __init_array_end;

/* Copy startup.log into log.txt so the user has one file to read. */
static void flush_early_log(void)
{
    char buffer[256];
    SceUID fd;
    int total;
    char *line;

    fd = sceIoOpen(EARLY_PATH, SCE_O_RDONLY, 0);
    if (fd < 0) {
        platform_log("startup: no startup.log - the constructors did not run");
        return;
    }

    total = (int)sceIoRead(fd, buffer, (SceSize)(sizeof(buffer) - 1));
    sceIoClose(fd);

    if (total <= 0) {
        platform_log("startup: startup.log exists but is empty");
        return;
    }

    buffer[total] = '\0';
    line = buffer;
    while (*line != '\0') {
        char *newline = line;
        while (*newline != '\0' && *newline != '\n') {
            ++newline;
        }
        if (*newline == '\n') {
            *newline = '\0';
            platform_log("startup: %s", line);
            line = newline + 1;
        } else {
            platform_log("startup: %s", line);
            break;
        }
    }
}

static void log_module_info(void)
{
    SceKernelModuleInfo info;
    SceUID modid;
    int i;

    modid = sceKernelGetModuleIdByAddr((void *)&diagnostics_anchor);
    if (modid < 0) {
        platform_log("S6 module id lookup failed: 0x%08X", (unsigned)modid);
        return;
    }

    info.size = sizeof(info);
    if (sceKernelGetModuleInfo(modid, &info) < 0) {
        platform_log("S6 sceKernelGetModuleInfo failed for module 0x%08X", (unsigned)modid);
        return;
    }

    platform_log("S6 modid=0x%08X name=%s", (unsigned)modid, info.module_name);
    for (i = 0; i < 3; ++i) {
        platform_log("S6 seg%d vaddr=0x%08X memsz=0x%08X",
                     i,
                     (unsigned)(uintptr_t)info.segments[i].vaddr,
                     (unsigned)info.segments[i].memsz);
    }
}

static void log_firmware(void)
{
    SceKernelSystemSwVersion sw;
    char version[32];
    unsigned i;

    sw.size = sizeof(sw);
    if (sceKernelGetSystemSwVersion(&sw) < 0) {
        platform_log("S7 firmware: query failed");
        return;
    }

    for (i = 0; i < sizeof(sw.versionString) && i < sizeof(version) - 1 &&
                sw.versionString[i] != '\0'; ++i) {
        version[i] = sw.versionString[i];
    }
    version[i] = '\0';

    platform_log("S7 firmware=%s code=0x%08X", version, (unsigned)sw.version);
}

void diagnostics_log_startup(void)
{
    uintptr_t imm_anchor = (uintptr_t)&diagnostics_anchor;
    uintptr_t rel_anchor = (uintptr_t)g_reloc_anchor;
    uintptr_t start = (uintptr_t)g_reloc_init_array;
    uintptr_t end = (uintptr_t)g_reloc_init_array_end;
    PlatformMemoryInfo mem;

    flush_early_log();

    platform_log("S3 main-reached (constructors: first=%s last=%s)",
                 g_ctor_first_ran ? "ran" : "MISSING",
                 g_ctor_last_ran ? "ran" : "MISSING");

    platform_log("S0 imm_anchor=0x%08X reloc_anchor=0x%08X delta=%d",
                 (unsigned)imm_anchor, (unsigned)rel_anchor,
                 (int)(rel_anchor - imm_anchor));
    if (rel_anchor == imm_anchor) {
        platform_log("S0 image loaded at its link address (or no relocations exist)");
    } else {
        platform_log("S0 image WAS relocated by %d bytes; relocations are required",
                     (int)(rel_anchor - imm_anchor));
    }

    platform_log("S5 init_array start=0x%08X end=0x%08X count=%d",
                 (unsigned)start, (unsigned)end,
                 (int)((end - start) / (int)sizeof(void *)));

    /* Deliberately not dereferencing the array. If relocations are missing and
     * the kernel rebased the module, both .data words above still hold their
     * link-time values, so start/end look valid while pointing at unmapped
     * memory; reading them would fault here and destroy the evidence we are
     * collecting. The count is a link-time constant and is enough. */

    log_module_info();
    log_firmware();

    platform_get_memory_info(&mem);
    platform_log("S8 memory available=%d size=%d ram_free=0x%08X cdram_free=0x%08X phycont_free=0x%08X",
                 mem.available, mem.size,
                 (unsigned)mem.user_free, (unsigned)mem.cdram_free,
                 (unsigned)mem.phycont_free);
}

int diagnostics_startup_markers_ok(void)
{
    return g_ctor_first_ran && g_ctor_last_ran;
}
