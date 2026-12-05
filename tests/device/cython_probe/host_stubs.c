/*
 * Host implementation of the VitaSDK calls used by probe.c.
 *
 * sceIo* map onto the C library so the probe can keep its "open the log file,
 * write to it, also print to the console" behaviour unchanged. sceClibPrintf
 * and sceClibVsnprintf map onto vprintf/vsnprintf. sceKernelExitProcess is a
 * no-op because the host build returns from main normally.
 */

#include "host_stubs.h"

#include <stdio.h>

/* SceUID is an int on the Vita, so a FILE* cannot be smuggled through it on a
 * 64-bit host. Hand out small integer handles instead. */
#define HOST_STUB_MAX_FILES 8

static FILE *host_stub_files[HOST_STUB_MAX_FILES];

static FILE *host_stub_lookup(SceUID fd)
{
    if (fd < 0 || fd >= HOST_STUB_MAX_FILES) {
        return NULL;
    }
    return host_stub_files[fd];
}

SceUID sceIoOpen(const char *path, int flags, int mode)
{
    const char *open_mode;
    FILE *file;
    int slot;

    (void)mode;

    if (flags & SCE_O_RDONLY) {
        open_mode = "rb";
    } else if (flags & SCE_O_TRUNC) {
        open_mode = "wb";
    } else if (flags & SCE_O_WRONLY) {
        open_mode = "ab";
    } else {
        open_mode = "rb";
    }

    for (slot = 0; slot < HOST_STUB_MAX_FILES; slot++) {
        if (host_stub_files[slot] == NULL) {
            break;
        }
    }
    if (slot == HOST_STUB_MAX_FILES) {
        return -1;
    }

    file = fopen(path, open_mode);
    if (file == NULL) {
        return -1;
    }

    host_stub_files[slot] = file;
    return slot;
}

int sceIoClose(SceUID fd)
{
    FILE *file = host_stub_lookup(fd);

    if (file == NULL) {
        return -1;
    }
    host_stub_files[fd] = NULL;
    return fclose(file) == 0 ? 0 : -1;
}

int sceIoWrite(SceUID fd, const void *data, unsigned int size)
{
    FILE *file = host_stub_lookup(fd);

    if (file == NULL) {
        return -1;
    }
    return (int)fwrite(data, 1, size, file);
}

int sceIoMkdir(const char *path, int mode)
{
    (void)path;
    (void)mode;
    return 0;
}

int sceClibPrintf(const char *fmt, ...)
{
    va_list args;
    int result;

    va_start(args, fmt);
    result = vprintf(fmt, args);
    va_end(args);
    fflush(stdout);
    return result;
}

int sceClibVsnprintf(char *buffer, unsigned int size, const char *fmt, va_list args)
{
    return vsnprintf(buffer, size, fmt, args);
}

void sceKernelExitProcess(int status)
{
    (void)status;
}
