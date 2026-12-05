/*
 * RenPy-Vita startup stage probe.
 *
 * Purpose: find out *where* a VitaSDK program stops executing on real
 * hardware when a crash dump shows a prefetch abort with a garbage PC and
 * less than one page of stack used (i.e. before main()).
 *
 * The probe writes one line per stage to a file, appending and closing on
 * every line, so nothing is lost when the process dies. It deliberately
 * avoids stdio and malloc: only sceIo* syscalls and hand-rolled formatting,
 * so it can run inside the first C constructor before the C library is fully
 * initialised.
 *
 * Stages, in execution order:
 *   S1  constructor(101)      - first user constructor, right after crtbegin's
 *   S2  constructor(65535)    - last user constructor
 *   S3  main()                - C runtime startup completed
 *   S4.. addresses, init_array contents, module info, firmware, bss sanity
 *
 * If S1 never appears the process died before or inside the first
 * constructor. If S1 appears but S2 does not, a constructor in between is at
 * fault. If S2 appears but S3 does not, the fault is between
 * __libc_init_array() and main().
 *
 * Build with -DBIG_IMAGE to pad the RX segment to roughly the size of the
 * CPython probe (~5.5 MB of .text) and add a 300 KB .bss array. That variant
 * separates "our image is too big / badly laid out" from "something in
 * CPython specifically".
 *
 * This file proves nothing on its own; a PASS requires reading stage.log on a
 * physical Vita.
 */

#include <stdint.h>

#include <psp2/io/fcntl.h>
#include <psp2/io/stat.h>
#include <psp2/kernel/modulemgr.h>
#include <psp2/types.h>

#define PROBE_LOG_DIR  "ux0:data/RenPy-Vita"
#define PROBE_LOG_PATH PROBE_LOG_DIR "/stage.log"

/* ------------------------------------------------------------------ */
/* Logging: append one whole line per flush, then close. No stdio.     */
/* ------------------------------------------------------------------ */

static char g_line[512];
static int g_len;
static const char *g_path;

static void put_ch(char c)
{
    if (g_len < (int)sizeof(g_line)) {
        g_line[g_len++] = c;
    }
}

static void put_str(const char *s)
{
    while (*s != '\0') {
        put_ch(*s++);
    }
}

static void put_hex(uint32_t v)
{
    static const char digits[] = "0123456789abcdef";
    int shift;

    put_str("0x");
    for (shift = 28; shift >= 0; shift -= 4) {
        put_ch(digits[(v >> shift) & 0xFu]);
    }
}

static void __attribute__((unused)) put_dec(uint32_t v)
{
    char tmp[11];
    int n = 0;

    if (v == 0) {
        put_ch('0');
        return;
    }
    while (v != 0 && n < (int)sizeof(tmp)) {
        tmp[n++] = (char)('0' + (v % 10u));
        v /= 10u;
    }
    while (n > 0) {
        put_ch(tmp[--n]);
    }
}

static void flush_line(void)
{
    SceUID fd;

    if (g_path == NULL || g_len <= 0) {
        g_len = 0;
        return;
    }

    fd = sceIoOpen(g_path, SCE_O_WRONLY | SCE_O_CREAT | SCE_O_APPEND, 0666);
    if (fd >= 0) {
        sceIoWrite(fd, g_line, g_len);
        sceIoClose(fd);
    }
    g_len = 0;
}

/* Pick the first writable location. Creates ux0:data/RenPy-Vita like the
 * renderer app does, so this probe exercises the same filesystem path. */
static void log_init(void)
{
    static const char *const candidates[] = {
        PROBE_LOG_PATH,
        "ux0:data/stage.log",
        "ur0:data/stage.log",
    };
    unsigned i;

    if (g_path != NULL) {
        return;
    }

    sceIoMkdir("ux0:data", 0777);
    sceIoMkdir(PROBE_LOG_DIR, 0777);
    sceIoMkdir("ur0:data", 0777);

    for (i = 0; i < sizeof(candidates) / sizeof(candidates[0]); ++i) {
        SceUID fd = sceIoOpen(candidates[i],
                              SCE_O_WRONLY | SCE_O_CREAT | SCE_O_TRUNC, 0666);
        if (fd >= 0) {
            sceIoClose(fd);
            g_path = candidates[i];
            return;
        }
    }
}

static void mark(const char *stage, const char *what)
{
    put_str(stage);
    put_ch(' ');
    put_str(what);
    put_ch('\n');
    flush_line();
}

static void mark_value(const char *stage, const char *what, uint32_t value)
{
    put_str(stage);
    put_ch(' ');
    put_str(what);
    put_ch('=');
    put_hex(value);
    put_ch('\n');
    flush_line();
}

/* ------------------------------------------------------------------ */
/* Optional size padding, to imitate the CPython probe's layout.       */
/* ------------------------------------------------------------------ */

#ifdef BIG_IMAGE
/* ~5.5 MB of zeros inside the read+execute segment. Compression in
 * vita-make-fself keeps the VPK small; the in-memory image is what matters. */
__asm__(
    ".section .text\n"
    ".balign 4\n"
    ".global probe_filler_blob\n"
    "probe_filler_blob:\n"
    ".space 5500000, 0\n"
    ".previous\n");

extern const unsigned char probe_filler_blob[];

/* ~300 KB of .bss, matching the CPython probe's uninitialised tail. */
volatile unsigned char probe_big_bss[300 * 1024];
#endif

/* ------------------------------------------------------------------ */
/* Stages                                                             */
/* ------------------------------------------------------------------ */

extern void (*__init_array_start[])(void);
extern void (*__init_array_end[])(void);

/* ------------------------------------------------------------------ */
/* Rebase detector                                                    */
/* ------------------------------------------------------------------ */

/* Why: a Vita module is an ET_SCE_RELEXEC image, and the kernel relocates it
 * at load time. The relocation table (`.sce.rel`) is built by vita-elf-create
 * from the relocations left in the ELF, which only exist if the program was
 * linked with -Wl,-q (--emit-relocs). The official VitaSDK CMake toolchain
 * file always adds that flag; a hand-written arm-vita-eabi-gcc command line
 * does not.
 *
 * Without those relocations, every absolute address the compiler baked into
 * the code as a movw/movt immediate pair still points at the *link-time*
 * address. If the kernel loads the module somewhere else, the very first such
 * read (crt0 asking for __init_array_start) returns whatever happens to live
 * at the old address, and the first indirect call jumps into garbage.
 *
 * These two globals live in .data and are initialised with link-time
 * addresses. When relocations exist, the loader rewrites them and they end up
 * pointing at the module's real location. Comparing them with the address the
 * compiler computes inline therefore measures the rebase directly.
 *
 * When relocations are missing the loader cannot rewrite them, so both values
 * agree even if the image moved - in that case only S6 (the kernel's own
 * segment view) and the "immediate == nm output" comparison are meaningful.
 */

int main(void);

void *volatile probe_reloc_main = (void *)&main;
void (**volatile probe_reloc_init_array)(void) = __init_array_start;

__attribute__((constructor(101)))
static void probe_ctor_first(void)
{
    log_init();
    mark("S1", "ctor101-reached");
}

__attribute__((constructor(65535)))
static void probe_ctor_last(void)
{
    mark("S2", "ctor65535-reached");
}

#ifdef BIG_IMAGE
static uint32_t checksum(const volatile unsigned char *p, uint32_t n)
{
    uint32_t sum = 0;
    uint32_t i;

    for (i = 0; i < n; ++i) {
        sum = sum * 31u + p[i];
    }
    return sum;
}
#endif

int main(void)
{
    SceKernelModuleInfo info;
    SceKernelSystemSwVersion sw;
    SceUID modid;
    unsigned i;

    log_init();
    mark("S3", "main-reached");

    /* Rebase detector. imm_* values come from movw/movt immediates baked in at
     * link time and can never change; reloc_* values come from .data words the
     * loader rewrites when relocations exist. delta != 0 means the kernel
     * loaded this module somewhere other than its link address. */
    mark_value("S0", "imm_main", (uint32_t)(uintptr_t)&main);
    mark_value("S0", "reloc_main", (uint32_t)(uintptr_t)probe_reloc_main);
    mark_value("S0", "delta", (uint32_t)((uintptr_t)probe_reloc_main - (uintptr_t)&main));
    mark_value("S0", "imm_init_array", (uint32_t)(uintptr_t)__init_array_start);
    mark_value("S0", "reloc_init_array", (uint32_t)(uintptr_t)probe_reloc_init_array);

    /* Where did the image actually land? Compare against the link-time
     * addresses in the map/nm output. */
    mark_value("S4", "addr_main", (uint32_t)(uintptr_t)&main);
    mark_value("S4", "addr_log_init", (uint32_t)(uintptr_t)&log_init);
    mark_value("S4", "addr_ctor_first", (uint32_t)(uintptr_t)&probe_ctor_first);
    mark_value("S4", "addr_ctor_last", (uint32_t)(uintptr_t)&probe_ctor_last);
    mark_value("S4", "addr_init_array_start", (uint32_t)(uintptr_t)__init_array_start);
    mark_value("S4", "addr_init_array_end", (uint32_t)(uintptr_t)__init_array_end);


    /* What the kernel thinks this module looks like. */
    modid = sceKernelGetModuleIdByAddr((void *)&main);
    mark_value("S6", "modid", (uint32_t)modid);
    if (modid >= 0) {
        info.size = sizeof(info);
        if (sceKernelGetModuleInfo(modid, &info) >= 0) {
            mark_value("S6", "seg0_vaddr", (uint32_t)(uintptr_t)info.segments[0].vaddr);
            mark_value("S6", "seg0_memsz", info.segments[0].memsz);
            mark_value("S6", "seg1_vaddr", (uint32_t)(uintptr_t)info.segments[1].vaddr);
            mark_value("S6", "seg1_memsz", info.segments[1].memsz);
        } else {
            mark("S6", "sceKernelGetModuleInfo-failed");
        }
    }

    sw.size = sizeof(sw);
    if (sceKernelGetSystemSwVersion(&sw) >= 0) {
        put_str("S7 fw=");
        for (i = 0; i < sizeof(sw.versionString) && sw.versionString[i] != '\0'; ++i) {
            put_ch(sw.versionString[i]);
        }
        put_str(" code=");
        put_hex(sw.version);
        put_ch('\n');
        flush_line();
    }

#ifdef BIG_IMAGE
    /* If .bss is not zeroed by the loader this will not be 0. */
    mark_value("S8", "big_bss_checksum", checksum(probe_big_bss, sizeof(probe_big_bss)));
    mark_value("S8", "filler_byte", probe_filler_blob[0]);
#endif

    /* Contents of .init_array as the runtime sees them, read through the
     * loader-relocated pointer. Each entry should be an odd (Thumb) code
     * address inside this image. This is deliberately last: if the image was
     * rebased and no relocations exist, the read faults and the lines above
     * are still in the log. */
    for (i = 0; i < (unsigned)(__init_array_end - __init_array_start) && i < 8u; ++i) {
        mark_value("S5", "init_array", (uint32_t)(uintptr_t)probe_reloc_init_array[i]);
    }

    mark("S9", "done");
    return 0;
}
