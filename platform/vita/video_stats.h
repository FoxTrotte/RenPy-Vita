/*
 * Movie decoding cost on the device (TEST_REPORT 7bu, D-055).
 *
 * Ren'Py plays movies through its ffmedia.c: one decode thread per movie
 * runs avcodec_send_packet/avcodec_receive_frame, then converts each frame it
 * keeps to RGBA with sws_scale; a frame that is already late is dropped
 * before that conversion. So, over each 10 s with video activity, the log
 * gets one "video:" line with
 *   - frames decoded and the decoder time per frame (send + receive, video
 *     streams only),
 *   - frames converted (= frames handed to Ren'Py to show) and the
 *     conversion time per frame,
 *   - the difference: frames decoded too late and dropped;
 * and a line for each new video stream: codec, size, pixel format and the
 * decoder's thread count.
 */
#ifndef RENPYVITA_VIDEO_STATS_H
#define RENPYVITA_VIDEO_STATS_H

#include <stdint.h>

/* From the avcodec_send_packet/avcodec_receive_frame wrappers (stall_diag.c):
 * the call on avctx took us microseconds; got_frame when it returned one. */
void video_stats_decode(const void *avctx, uint64_t us, int got_frame);

/* Once a second (hang watchdog): writes the 10 s summary when it is due. */
void video_stats_tick(void);

/* Totals since start, for per-clip numbers (_renpyvita.video_stats(),
 * tests/fixtures/video_game). */
typedef struct {
    uint64_t decoded, decode_us, shown, convert_us;
} VideoStatsTotals;

void video_stats_totals(VideoStatsTotals *out);

#endif
