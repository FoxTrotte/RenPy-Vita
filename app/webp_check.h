/* Launch self-check for WebP decoding; see webp_check.c (TEST_REPORT 7ba). */
#ifndef RENPYVITA_WEBP_CHECK_H
#define RENPYVITA_WEBP_CHECK_H

/* Logs one line per libwebp build linked into the app, and one for the
 * SDL_image path. Needs no renderer; SDL_image works without SDL_Init. */
void webp_check_log(void);

#endif
