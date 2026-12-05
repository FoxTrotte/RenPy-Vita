/*
 * POSIX functions that newlib for the Vita declares but does not provide.
 *
 * posix_memalign: declared in <stdlib.h>, absent from libc.a (checked against
 * VitaSDK 2026.08.1-1). Needed by upstream Ren'Py src/ffmedia.c (movie
 * decoding). Implemented on newlib's memalign(), whose blocks are released
 * with free() as POSIX requires.
 */
#include <errno.h>
#include <malloc.h>
#include <stddef.h>
#include <stdlib.h>

int posix_memalign(void **memptr, size_t alignment, size_t size)
{
    void *p;

    /* POSIX: alignment must be a power of two multiple of sizeof(void *). */
    if (alignment < sizeof(void *) || (alignment & (alignment - 1)) != 0)
        return EINVAL;

    p = memalign(alignment, size ? size : 1);
    if (p == NULL)
        return ENOMEM;

    *memptr = p;
    return 0;
}

/*
 * pthread_create without attributes gets a 1 MiB stack (D-059, TEST_REPORT
 * 7bz). The Vita's pthreads default to 32 KiB, which FFmpeg's decoder
 * threads (VP8/VP9 frame threading) and x264's threads overflow: the movie
 * converter crashed in the second movie. Both libraries create their threads
 * with NULL attributes; callers that pass attributes (CPython sets its own
 * stack size) are unchanged. Linked with --wrap=pthread_create.
 */
#include <pthread.h>

#define RENPYVITA_PTHREAD_STACK (1024 * 1024)

int __real_pthread_create(pthread_t *thread, const pthread_attr_t *attr, void *(*fn)(void *), void *arg);

int __wrap_pthread_create(pthread_t *thread, const pthread_attr_t *attr, void *(*fn)(void *), void *arg)
{
    pthread_attr_t big;
    int r;

    if (attr != NULL) {
        return __real_pthread_create(thread, attr, fn, arg);
    }
    if (pthread_attr_init(&big) != 0) {
        return __real_pthread_create(thread, NULL, fn, arg);
    }
    pthread_attr_setstacksize(&big, RENPYVITA_PTHREAD_STACK);
    r = __real_pthread_create(thread, &big, fn, arg);
    pthread_attr_destroy(&big);
    return r;
}
