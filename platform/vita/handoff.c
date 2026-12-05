/*
 * Hand-off between eboot.bin and renpy7.bin; see handoff.h (D-068).
 */
#include "platform/vita/handoff.h"

#include <string.h>

#include <psp2/appmgr.h>
#include <psp2/io/fcntl.h>
#include <psp2/io/stat.h>
#include <psp2/kernel/threadmgr.h>

#include "platform/platform.h"

static int exists(const char *path)
{
    SceIoStat st;

    return sceIoGetstat(path, &st) >= 0;
}

int handoff_pending(void)
{
    return exists(HANDOFF_TO_RENPY7) || exists(HANDOFF_TO_PICKER) || exists(HANDOFF_EBOOT_GAME);
}

int handoff_is_return(void)
{
    int relaunch = exists(HANDOFF_RELAUNCH);

    if (relaunch) {
        sceIoRemove(HANDOFF_RELAUNCH);
    }
    return relaunch || exists(HANDOFF_TO_PICKER) || exists(HANDOFF_EBOOT_GAME);
}

void handoff_mark_relaunch(void)
{
    SceUID fd;

    sceIoMkdir("ux0:data", 0777);
    sceIoMkdir("ux0:data/RenPy-Vita", 0777);
    fd = sceIoOpen(HANDOFF_RELAUNCH, SCE_O_WRONLY | SCE_O_CREAT | SCE_O_TRUNC, 0666);
    if (fd >= 0) {
        sceIoWrite(fd, "relaunch\n", 9);
        sceIoClose(fd);
    }
}

int handoff_take(const char *path, char *buf, size_t size)
{
    SceUID fd = sceIoOpen(path, SCE_O_RDONLY, 0);
    int n;

    if (size == 0) {
        return -1;
    }
    buf[0] = '\0';
    if (fd < 0) {
        return -1;
    }
    n = sceIoRead(fd, buf, (SceSize)(size - 1));
    sceIoClose(fd);
    sceIoRemove(path);
    if (n < 0) {
        n = 0;
    }
    buf[n] = '\0';
    while (n > 0 && (buf[n - 1] == '\n' || buf[n - 1] == '\r')) {
        buf[--n] = '\0';
    }
    return n;
}

int handoff_exec(const char *self_path, const char *path, const char *text)
{
    static char *const argv[] = {"--handoff", NULL};
    SceUID fd;
    int r;

    sceIoMkdir("ux0:data", 0777);
    sceIoMkdir("ux0:data/RenPy-Vita", 0777);
    fd = sceIoOpen(path, SCE_O_WRONLY | SCE_O_CREAT | SCE_O_TRUNC, 0666);
    if (fd < 0) {
        platform_log("handoff: cannot write %s: 0x%08x", path, (unsigned)fd);
        return fd;
    }
    sceIoWrite(fd, text, strlen(text));
    sceIoClose(fd);
    platform_log("handoff: %s -> %s (request: %.*s)", path, self_path, (int)strcspn(text, "\n"), text);
    platform_log_flush();
    r = sceAppMgrLoadExec(self_path, argv, NULL);
    if (r >= 0) {
        /* Accepted. Vita3K returns 0 here and switches a moment later, so
         * keep the request and wait instead of carrying on (TEST_REPORT
         * 7cl); the device is expected not to return at all. */
        int i;

        platform_log("handoff: sceAppMgrLoadExec(%s) accepted (0x%08x); waiting for the switch", self_path,
                     (unsigned)r);
        platform_log_flush();
        for (i = 0; i < 100; i++) {
            sceKernelDelayThread(100000);
        }
        platform_log("handoff: still running 10 s after sceAppMgrLoadExec(%s)", self_path);
        r = -1;
    } else {
        platform_log("handoff: sceAppMgrLoadExec(%s) failed: 0x%08x", self_path, (unsigned)r);
    }
    sceIoRemove(path);
    return r;
}
