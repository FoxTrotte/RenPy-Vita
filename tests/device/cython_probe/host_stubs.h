/*
 * Minimal host stand-ins for the VitaSDK calls used by probe.c.
 *
 * The probe driver is shared between the Vita build and a host build so that
 * the exact code path that runs on the device can be exercised where an
 * exception or crash is readable. Only the handful of VitaSDK symbols the
 * probe touches are provided here; nothing in this file ships in the VPK.
 */

#ifndef RENPY_VITA_CYTHON_PROBE_HOST_STUBS_H
#define RENPY_VITA_CYTHON_PROBE_HOST_STUBS_H

#include <stdarg.h>

typedef int SceUID;

#define SCE_O_RDONLY 0x0001
#define SCE_O_WRONLY 0x0002
#define SCE_O_CREAT  0x0200
#define SCE_O_TRUNC  0x0400

SceUID sceIoOpen(const char *path, int flags, int mode);
int sceIoClose(SceUID fd);
int sceIoWrite(SceUID fd, const void *data, unsigned int size);
int sceIoMkdir(const char *path, int mode);
int sceClibPrintf(const char *fmt, ...);
int sceClibVsnprintf(char *buffer, unsigned int size, const char *fmt, va_list args);
void sceKernelExitProcess(int status);

#endif /* RENPY_VITA_CYTHON_PROBE_HOST_STUBS_H */
