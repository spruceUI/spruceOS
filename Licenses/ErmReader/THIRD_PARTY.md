# Third-party components

This inventory describes the source dependencies and bundled assets used by the
current build recipe. Keep the upstream license and copyright files with any
redistributed source or binary package. The upstream license labels below are
summaries, not substitutes for the notices shipped with each component.

## MuPDF 1.28.7

- Project: https://mupdf.com/
- Source: https://mupdf.com/releases/
- Source archive: `mupdf-1.28.7-source.tar.gz`
- SHA-256: `4052527c5064dc15033f8c2d842665afd409be520c9f52945ef703e5dec9d3ea`
- License: GNU Affero General Public License version 3 (AGPL-3.0), or commercial licensing from Artifex.
- The build uses the source-only 1.28.7 release archive, verifies the checksum above before extraction, and builds static `libmupdf.a` and `libmupdf-third.a`. It sets `USE_SYSTEM_LIBS=no`, so MuPDF's bundled dependency sources are used rather than silently selecting host libraries.
- The install location is controlled by `MUPDF_PREFIX` (default: `mupdf/<architecture>/`).

The MuPDF 1.28.7 upstream third-party inventory lists these bundled components:

| Component | Upstream version | Purpose | Upstream license summary |
| --- | --- | --- | --- |
| FreeType | 2.14.3 | Font scaling and rendering | BSD-style |
| HarfBuzz | 6.0.0 (with patches) | Text shaping | MIT-style |
| libjpeg | 10.0 (with patches) | JPEG decoding | BSD-style |
| lcms2 (incompatible Artifex fork) | 2.16 (with patches) | ICC color management | MIT-style |
| OpenJPEG | 2.5.4 (upstream and local patches) | JPEG 2000 decoding | BSD-style |
| zlib | 1.3.2 | Deflate compression | zlib License |
| gumbo-parser | 0.10.1 (with patches) | HTML5 parsing | Apache 2.0 |
| Brotli | 1.2.1 (upstream and local patches) | Brotli compression | MIT-style |
| cmark-gfm | 0.29.0.gfm.13 (with patches) | Markdown-to-HTML conversion | MIT-style |
| jbig2dec | Bundled by MuPDF | JBIG2 image decoding | Artifex Software copyright; see MuPDF source notices |
| MuJS | Bundled by MuPDF | JavaScript engine | Artifex Software copyright; see MuPDF source notices |

The version and license summaries are taken from the [MuPDF 1.28.7 third-party
library inventory](https://mupdf.readthedocs.io/en/1.28.7/other/third-party.html).
That page notes specifically that jbig2dec and MuJS are included in
`thirdparty` and are copyright Artifex Software Inc.

### ermReader MuPDF build configuration

`build-mupdf.sh` builds the `libs` target with the following relevant
configuration:

- Enables libarchive integration, SVG, CBZ, image, HTML, and EPUB support.
  HTML support also provides the reflowable path used for plain-text files.
- Disables XPS, JavaScript, ICC colour management, OCR output, ODT output,
  and DOCX output.
- Enables MuPDF's ToFu fallback-font sets for CJK, emoji, historic scripts,
  and symbols.
- Uses the matching separately built libarchive library for ZIP/RAR/RAR5
  archive handling. The local MuPDF patch restricts archive-format
  registration to ZIP, RAR, and RAR5 while retaining generic decompression
  filters.

The source archive still contains components that this configuration disables.
In particular, `FZ_ENABLE_JS=0` disables the JavaScript feature and
`FZ_ENABLE_ICC=0` disables ICC support; their presence in the source archive
does not mean those features are enabled in ermReader.

### Local MuPDF patch and source identity

- Patch: [`patches/mupdf-1.28.7-libarchive-formats.patch`](patches/mupdf-1.28.7-libarchive-formats.patch)
- The patch changes MuPDF's libarchive integration to register only ZIP, RAR,
  and RAR5 formats. This avoids enabling every format provided by libarchive.
- The build is based on Artifex's source-only release archive, not a Git
  checkout, so there is no upstream Git commit SHA to record for this build.
  The archive filename and SHA-256 above identify the exact upstream source
  input; the patch and build flags in `build-mupdf.sh` identify the local
  changes and configuration.

## MuPDF bundled fonts

### URW Base-35

- Source project: https://github.com/ArtifexSoftware/urw-base35-fonts
- License: GNU Affero General Public License version 3, with the font-specific
  exception described in the upstream `LICENSE` file.
- MuPDF includes URW Base-35 font data for standard PDF font substitutions.
  The collection includes Nimbus Sans, Nimbus Roman, Nimbus Mono, and the
  other Base-35-compatible faces.
- Preserve the upstream `COPYING` and `LICENSE` notices when redistributing
  the font data. The exception permits embedding the font programs in
  PostScript/PDF documents containing text displayed or printed with them;
  it does not replace the software license for the font files themselves.

### Charis SIL

- Project: https://software.sil.org/charis/
- Font license: SIL Open Font License, version 1.1 (OFL-1.1).
- ermReader retains the bundled Charis SIL font used as the default serif
  face for EPUB/HTML content when the SIL fonts are enabled.
- Retain the font copyright and OFL notice with redistributed font software.
  See the official [Charis project](https://software.sil.org/charis/) and its
  [developer licensing notes](https://software.sil.org/charis/developer/).

## libarchive 3.8.11

- Project: https://www.libarchive.org/
- Source: https://github.com/libarchive/libarchive
- The main libarchive code is under the upstream New BSD (BSD-2-Clause)
  license. This is not the only notice relevant to the source distribution:
  upstream's `COPYING` explicitly says individual source-file headers control
  and identifies files with additional licensing notices.
- `build-libarchive.sh` downloads the 3.8.11 source release and verifies its
  pinned SHA-256 checksum before extraction.
- Libarchive is built as a static library for the selected target and
  installed under `libarchive/<architecture>/` by default. Unrelated archive
  utilities and optional compression/crypto dependencies are disabled; the
  RAR readers needed for CBR are part of libarchive itself. The application
  links the static library, so no libarchive shared object is required at
  runtime.

### Notices used by the ermReader build

MuPDF's `source/fitz/unlibarchive.c` calls
`archive_read_support_filter_all()`. Consequently the static link includes
the `.Z` compression-filter implementation from
`libarchive/archive_read_support_filter_compress.c`. That file contains both
the Tim Kientzle BSD-2-Clause notice and code derived from University of
California Regents software. The Regents notice has its third clause removed
at the Regents' request but retains the non-endorsement condition. It is
permissive and compatible with ermReader's distribution, provided its
copyright, conditions, and disclaimer are retained in binary notices.

The relevant Regents notice, reproduced from the 3.8.11 source file, is:

```text
Copyright (c) 1985, 1986, 1992, 1993
The Regents of the University of California. All rights reserved.

This code is derived from software contributed to Berkeley by
Diomidis Spinellis and James A. Woods, derived from original
work by Spencer Thomas and Joseph Orost.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:
1. Redistributions of source code must retain the above copyright notice,
   this list of conditions and the following disclaimer.
2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.
4. Neither the name of the University nor the names of its contributors may
   be used to endorse or promote products derived from this software without
   specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE REGENTS AND CONTRIBUTORS "AS IS" AND ANY
EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED
WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE REGENTS OR CONTRIBUTORS BE LIABLE FOR ANY
DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES
(INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES;
LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND
ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
(INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS
SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```

The same source file also carries this Tim Kientzle BSD-2-Clause
notice:

```text
Copyright (c) 2003-2007 Tim Kientzle
All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions are met:
1. Redistributions of source code must retain the above copyright notice,
   this list of conditions and the following disclaimer.
2. Redistributions in binary form must reproduce the above copyright notice,
   this list of conditions and the following disclaimer in the documentation
   and/or other materials provided with the distribution.

THIS SOFTWARE IS PROVIDED BY THE AUTHOR(S) "AS IS" AND ANY EXPRESS OR IMPLIED
WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF
MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO
EVENT SHALL THE AUTHOR(S) BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL,
SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO,
PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR
BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER
IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
POSSIBILITY OF SUCH DAMAGE.
```

For source distributions, retain the upstream `COPYING` file and the
individual source-file notices; do not treat the short license label here as
a replacement for them. For binary distributions, include the required
copyright notices, conditions, and disclaimers for the code actually linked
into the executable, including both notices reproduced above.

## Application and source-distribution notes

- ermReader is distributed under AGPL-3.0-only; the Green-derived source
  files retain their original GPL-3.0 notices. See `LICENSE` and the
  source-file headers.
- The build scripts, pinned source checksums, MuPDF patch, and this inventory
  are part of the source recipe. A binary release should make the exact
  corresponding application source, dependency source inputs, local patches,
  and required third-party notices available under the applicable licenses.
- Consult the upstream projects and the license files in their source
  archives for the complete terms and notices.
