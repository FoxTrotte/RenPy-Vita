/*
 * Minimal reproducer for the HarfBuzz 14.5.0 self-deadlock that hung the
 * Vita (TEST_REPORT 7an): the same calls Ren'Py's hbfont.pyx makes.
 *
 *   FT_Open_Face(FT_OPEN_STREAM) -> hb_ft_font_create -> hb_ft_font_set_funcs
 *   -> hb_shape -> hb_font_destroy
 *
 * With unpatched 14.5.0, hb_font_destroy() never returns: the internal
 * FT_Face's finalizer frees the last reference to a stream-synthesised blob
 * while static_ft_library_mutex is held, and the blob's destroy_ft_library()
 * re-locks it. Upstream fix: harfbuzz cb995b5754 (#6300), backported in
 * third_party/patches/harfbuzz-14.5.0-ft-stream-deadlock.patch.
 *
 * Host build (link against the HarfBuzz under test):
 *   cc hb_stream_deadlock_repro.c -o repro $(pkg-config --cflags freetype2 harfbuzz) \
 *      -L<hb-build-dir> -lharfbuzz $(pkg-config --libs freetype2)
 *   timeout 10 ./repro <font.ttf>     # 0 = fixed; killed by timeout = deadlock
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <ft2build.h>
#include FT_FREETYPE_H
#include <hb.h>
#include <hb-ft.h>

static unsigned long stream_read(FT_Stream stream, unsigned long offset, unsigned char *buffer,
                                 unsigned long count)
{
    FILE *f = (FILE *)stream->descriptor.pointer;

    if (fseek(f, (long)offset, SEEK_SET) != 0) {
        return count ? 0 : 1; /* FreeType: nonzero means error for count 0 */
    }
    return count ? fread(buffer, 1, count, f) : 0;
}

static void stream_close(FT_Stream stream)
{
    (void)stream;
}

int main(int argc, char **argv)
{
    FT_Library lib;
    FT_Face face;
    FT_StreamRec stream;
    FT_Open_Args args;
    FILE *f;
    hb_font_t *font;
    hb_buffer_t *buf;

    if (argc != 2) {
        fprintf(stderr, "usage: %s font.ttf\n", argv[0]);
        return 2;
    }
    f = fopen(argv[1], "rb");
    if (!f) {
        perror(argv[1]);
        return 2;
    }
    fseek(f, 0, SEEK_END);

    memset(&stream, 0, sizeof(stream));
    stream.size = (unsigned long)ftell(f);
    stream.descriptor.pointer = f;
    stream.read = stream_read;
    stream.close = stream_close;

    memset(&args, 0, sizeof(args));
    args.flags = FT_OPEN_STREAM;
    args.stream = &stream;

    if (FT_Init_FreeType(&lib) || FT_Open_Face(lib, &args, 0, &face)) {
        fprintf(stderr, "FreeType could not open %s\n", argv[1]);
        return 2;
    }
    FT_Set_Char_Size(face, 0, 56 * 64, 0, 0);

    font = hb_ft_font_create(face, NULL);
    hb_ft_font_set_funcs(font);

    buf = hb_buffer_create();
    hb_buffer_add_utf8(buf, "RenPy-Vita", -1, 0, -1);
    hb_buffer_guess_segment_properties(buf);
    hb_shape(font, buf, NULL, 0);
    printf("shaped %u glyphs; destroying font...\n", hb_buffer_get_length(buf));
    fflush(stdout);
    hb_buffer_destroy(buf);

    hb_font_destroy(font); /* deadlocks with unpatched 14.5.0 */

    printf("hb_font_destroy returned\n");
    FT_Done_Face(face);
    FT_Done_FreeType(lib);
    fclose(f);
    return 0;
}
