/* GIL holder sampling for the hang watchdog (gilwatch.c, TEST_REPORT 7bk). */
#ifndef RENPYVITA_GILWATCH_H
#define RENPYVITA_GILWATCH_H

typedef struct GilSample {
    int locked;
    unsigned long switch_number;
    unsigned long holder_ident; /* threading.get_ident() of the holder, 0 if none */
} GilSample;

/* Returns 0 before the interpreter exists. Safe from any native thread. */
int gilwatch_sample(GilSample *out);

#endif
