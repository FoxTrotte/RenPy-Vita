RenPy-Vita - licences of the software it contains
==================================================

RenPy-Vita is free software under the GNU General Public License,
version 3 or later (LICENSE.txt in this folder of the app; LICENSE at the
top of the source code). Its source code, the patches it applies to the
projects below, and the scripts that build them are published with each
release.

The app contains, or is linked with, the following software. Each one is
used under its own licence, whose text is in this folder.

Ren'Py engines
  Ren'Py 8.5.3 (tag 8.5.3.26051504)        RenPy-8.5.3-license.txt
  Ren'Py 7.8.7 (tag 8.3.7.25031702)        RenPy-7.8.7-license.txt
  pygame_sdl2 (in both engines)            pygame_sdl2-COPYING.ZLIB.txt,
                                           pygame_sdl2-COPYING.LGPL21.txt
  libhydrogen (in both engines)            libhydrogen-LICENSE.txt

Python
  CPython 3.12.8                           CPython-3.12.8-LICENSE.txt
  CPython 2.7.18                           CPython-2.7.18-LICENSE.txt
  Expat (in both CPythons)                 expat-COPYING.txt
  six 1.17.0, ecdsa 0.19.1                 py3-*-LICENSE.txt
  six 1.12.0, ecdsa 0.18.0, future 0.18.3,
  typing 3.10.0.0, rsa 3.4.2, pyasn1 0.4.2 py2-*-LICENSE.txt

Graphics, video and sound
  VitaGL (Rinnegatamante)                  VitaGL-COPYING.LESSER.txt, LGPL-3.0.txt
  vitaShaRK (Rinnegatamante)               LGPL-3.0.txt
  SceShaccCgExt 1.0.1 (bythos14)           LICENSE.txt (GPL-3.0)
  libmathneon                              libmathneon-LICENSE.txt
  SDL2, SDL2_image                         SDL2-LICENSE.txt, SDL2_image-LICENSE.txt
  FFmpeg 9.0.2 (built with --enable-gpl)   FFmpeg-LICENSE.txt, GPL-2.0.txt, LGPL-2.1.txt
  x264                                     x264-COPYING.txt
  HarfBuzz 14.5.0                          HarfBuzz-COPYING.txt
  FreeType 2.14.3                          FreeType-FTL.txt
  FriBidi 1.0.16                           FriBidi-COPYING.txt
  libwebp 1.6.0                            libwebp-COPYING.txt
  libpng 1.6.58                            libpng-LICENSE.txt
  libjpeg-turbo 3.2.0                      libjpeg-turbo-LICENSE.txt
  libogg 1.3.6, libvorbis 1.3.7            libogg-COPYING.txt, libvorbis-COPYING.txt
  Opus 1.6.1                               opus-COPYING.txt
  FLAC 1.3.4                               FLAC-COPYING.Xiph.txt

Compression
  zlib 1.3.2                               zlib-LICENSE.txt
  bzip2 1.0.8                              bzip2-LICENSE.txt
  liblzma (XZ Utils 5.8.4)                 xz-liblzma-0BSD.txt
  libzip 1.11.4                            libzip-LICENSE.txt

Other
  stb_image (Sean Barrett)                 public domain (its own choice of
                                           licence, stated in the header)
  Montserrat font                          ../fonts/Montserrat-OFL.txt
  Portions of this software are copyright (C) The FreeType Project
  (www.freetype.org). All rights reserved.

Where the GPL version 2 or later applies (FFmpeg as built here, x264),
RenPy-Vita uses it under version 3, the licence of the whole app.

THIRD_PARTY_NOTICES.md (in this folder of the app, and in third_party/ in
the source code) records the exact versions, commits and download
checksums.

libshacccg.suprx, the Vita's shader compiler, is not part of RenPy-Vita and
is never distributed with it.
