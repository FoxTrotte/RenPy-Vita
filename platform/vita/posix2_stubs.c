/*
 * POSIX functions CPython 2.7.18 calls that the Vita's newlib lacks
 * (renpy7.bin only, D-068). Python 2's posixmodule.c and pwdmodule.c call
 * several of them without a configure guard (umask, ttyname, execv), and
 * configure detects others that do not link (symlink, dup2). The Vita has no
 * processes to start, no terminals and no user database, so each one fails
 * the way POSIX allows: -1 or NULL with errno set. Python then raises
 * OSError (or KeyError from pwd), which Ren'Py 7 and the stdlib handle.
 *
 * Not linked into eboot.bin: CPython 3.12's configure and posixmodule guard
 * these properly. waitpid (end of file) is the exception the other way:
 * enabled in configure so os.waitpid exists, with a stub behind it.
 */
#include <errno.h>
#include <pwd.h>
#include <reent.h>
#include <stdio.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>

FILE *popen(const char *command, const char *mode)
{
    (void)command;
    (void)mode;
    errno = ENOSYS;
    return NULL;
}

int pclose(FILE *stream)
{
    (void)stream;
    errno = ECHILD;
    return -1;
}

pid_t getppid(void)
{
    return 1;
}

int dup2(int oldfd, int newfd)
{
    (void)oldfd;
    (void)newfd;
    errno = ENOSYS;
    return -1;
}

mode_t umask(mode_t mask)
{
    (void)mask;
    return 022; /* nothing to change; report the usual default */
}

char *ttyname(int fd)
{
    (void)fd;
    errno = ENOTTY;
    return NULL;
}

int execv(const char *path, char *const argv[])
{
    (void)path;
    (void)argv;
    errno = ENOSYS;
    return -1;
}

int symlink(const char *target, const char *linkpath)
{
    (void)target;
    (void)linkpath;
    errno = ENOSYS;
    return -1;
}

struct passwd *getpwnam(const char *name)
{
    (void)name;
    errno = ENOENT;
    return NULL;
}

struct passwd *getpwuid(uid_t uid)
{
    (void)uid;
    errno = ENOENT;
    return NULL;
}

/* newlib's wait() calls the reentrant syscall _wait_r. */
int _wait_r(struct _reent *r, int *status)
{
    (void)status;
    r->_errno = ECHILD;
    return -1;
}

/* os.waitpid must exist: Python 2.7's subprocess.py binds it as a default
 * argument when the module is imported, and Ren'Py 7 imports subprocess at
 * start-up. There are never children to wait for. */
#include <sys/wait.h>

pid_t waitpid(pid_t pid, int *status, int options)
{
    (void)pid;
    (void)status;
    (void)options;
    errno = ECHILD;
    return -1;
}
