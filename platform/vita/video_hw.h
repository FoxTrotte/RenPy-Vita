/*
 * Hardware H.264 decoding for Ren'Py's movies (D-058, TEST_REPORT 7by).
 *
 * Ren'Py's ffmedia opens every decoder with avcodec_find_decoder() +
 * avcodec_open2(), which gives FFmpeg's software h264. stall_diag.c's
 * avcodec_open2 wrapper hands H.264 decoders to video_hw_open2(), which
 * opens "h264_vita" (platform/vita/ffmpeg/vitaavcdec.c, inside our FFmpeg)
 * instead and falls back to the software decoder when the hardware refuses
 * the stream. Decoders FFmpeg opens while probing a file (inside
 * avformat_open_input/avformat_find_stream_info) keep the software one, so
 * the hardware is held only by Ren'Py's own playback.
 *
 * Output format (D-066): YUV 4:2:0 when a self-test before the first movie
 * shows the hardware's YUV bytes equal to FFmpeg's software decoder's for one
 * picture (H.264 decoding is exact), otherwise RGBA. YUV is 0.78 MB to copy
 * out of the decoder's uncached memory per 960x540 picture instead of 2 MB.
 *
 * Switches, for tests (files in ux0:data/RenPy-Vita/):
 *   video-hw-off.txt   never use the hardware decoder;
 *   video-hw-rgba.txt  RGBA output, no self-test;
 *   video-hw-yuv.txt   YUV 4:2:0 output, no self-test (Vita3K emulates only
 *                      that output).
 */
#ifndef RENPYVITA_VIDEO_HW_H
#define RENPYVITA_VIDEO_HW_H

/* avcodec_open2 with the policy above; probing: the calling thread is inside
 * avformat_open_input/avformat_find_stream_info. */
int video_hw_open2(void *avctx, const void *codec, void **options, int probing);

#endif
