# What can replace the Homebrew ffmpeg for previews

Research for `.scratch/mac-app/issues/02-ways-to-make-previews-without-homebrew-ffmpeg.md`. Checked on 2026-12-27.

## Short answer

Both options can replace the Homebrew copy.

- **AVFoundation** covers H.264, HEVC and ProRes with nothing to bundle and no open source licence duties. It can also read Blackmagic RAW if Blackmagic's own extensions are installed on the Mac. It does not read MXF on the Mac I checked.
- **A minimal LGPL ffmpeg** covers H.264, HEVC, ProRes and MXF, and keeps the current command almost unchanged. It cannot read Blackmagic RAW. It adds a source code offer, notices, a build to maintain and extra code to sign.

The evidence favours AVFoundation if Blackmagic RAW matters more than MXF. It favours ffmpeg if MXF matters more. No preview was made with either option, so test the Panasonic files before ticket 09 is decided.

## How to read the evidence

- **Documented**: stated in a primary source.
- **Queried**: returned by a system call or a tool's own list on one Mac (M2, macOS 27.2.1). No media file was opened.
- **Untested**: inferred, or not run.

## Comparison

| | Minimal LGPL ffmpeg | AVFoundation |
| --- | --- | --- |
| H.264 10-bit 4:2:2 in MOV | Yes, in software. Documented in source | Apple documents hardware decoding of 10-bit and 4:2:2 on Apple silicon. Real Panasonic file untested |
| HEVC | Yes, software or VideoToolbox. Documented in source | Yes. M2 reports hardware decoding. Queried |
| ProRes 422 and 4444 | Yes, software or VideoToolbox | Yes. M2 reports hardware decoding for ProRes 422. Queried |
| Blackmagic RAW | No decoder in 8.0.1, 9.1 or master | Not built in. Works through Blackmagic's extensions, or by bundling their SDK. Untested |
| MXF | Yes, a demuxer exists | Not in the list of supported types. Queried |
| Output: H.264 and AAC MP4, small size, trimmed range | Yes, the same command as today | Yes, with an export session or a reader and writer |
| Licence duties | LGPL source, notices and licence text | None found for calling the system framework |
| Added size | Under 17 MB. Exact size untested | Only the Swift code. The Blackmagic RAW SDK would add 12 MB |
| Signing | Sign ffmpeg and each library, plus the app | Sign the app and any helper |
| Work in Savinci | Build and update ffmpeg | Write a small Swift helper |

## What the current code needs

`Previews._start` in `select_tool.py` does this:

- It seeks to the start of the range and reads for its duration.
- It takes the first video track and the first audio track, if there is one.
- It fits the picture inside 960 by 960 with even dimensions, in 8-bit 4:2:0.
- It encodes H.264 with VideoToolbox at 3 Mbit/s and stereo AAC.
- It writes an MP4 with its index at the front.
- `Previews.want` stops a running job by terminating the process.

A Swift command line helper that takes a path, a range and an output path could keep the queue, the cache and the termination logic. This is a design inference, not a tested result.

## Findings: minimal LGPL ffmpeg

### The Homebrew copy cannot ship as it is

`ffmpeg -version` reports 8.0.1 with `--enable-gpl --enable-version3 --enable-libx264 --enable-libx265`. `ffmpeg -L` reports GPL version 3 or later. `otool -L` shows links into `/opt/homebrew` for its own libraries and for x264, x265, libvpx, dav1d, lame, opus and SVT-AV1.

### An LGPL build has every part the current command uses

- FFmpeg is LGPL 2.1 or later by default. GPL parts need `--enable-gpl`. [LICENSE.md][ff-license]
- `scale`, `format`, the AAC encoder and the VideoToolbox encoder are not in the list of GPL parts. [LICENSE.md][ff-license]
- `h264_videotoolbox` depends on the macOS framework, not on x264. [configure][ff-configure]
- The native `h264`, `hevc` and `prores` decoders are built in. [allcodecs.c][ff-codecs]
- `--disable-everything` turns off all components, so each needed part is enabled by name. `--disable-autodetect` stops the build from picking up libraries on the build Mac. [configure][ff-configure]

The current stable release is 9.1, not Homebrew's 8.0.1. [ffmpeg.org/download.html][ff-download]

A starting point for the build, untested:

```sh
./configure --disable-everything --disable-autodetect --disable-network --disable-doc \
  --disable-ffplay --disable-ffprobe --disable-static --enable-shared \
  --enable-videotoolbox \
  --enable-protocol=file --enable-demuxer=mov,mxf --enable-muxer=mp4 \
  --enable-decoder=h264,hevc,prores,aac,pcm_s16le,pcm_s16be,pcm_s24le,pcm_s24be \
  --enable-parser=h264,hevc,aac \
  --enable-hwaccel=h264_videotoolbox,hevc_videotoolbox,prores_videotoolbox \
  --enable-encoder=h264_videotoolbox,aac \
  --enable-filter=scale,format,aresample
```

It leaves out `--enable-gpl` and `--enable-nonfree`. Library install names also have to point inside the app bundle. Other cameras may need more decoders, such as DNxHD.

### Panasonic 10-bit 4:2:2 H.264

- The software decoder has a 10-bit 4:2:2 output format. [h264_slice.c][ff-h264]
- The same function offers VideoToolbox for 10-bit H.264, with no check that excludes 4:2:2. It does so in 8.0.1 and in 9.1. [h264_slice.c][ff-h264]
- FFmpeg asks VideoToolbox to require hardware for H.264. [videotoolbox.c][ff-vt]
- A comment in `select_tool.py` says the M2 does not decode these files in hardware. Apple's release note below says 10-bit and 4:2:2 content does use hardware. This conflict is not resolved. The current code avoids it by decoding MOV files in software.

### Blackmagic RAW

FFmpeg has no Blackmagic RAW decoder. I searched the [decoder list][ff-codecs] and the [MOV tag table][ff-tags] in 8.0.1, 9.1 and master, and found no entry. The only "Blackmagic" matches are for DeckLink capture cards.

### Licence duties

FFmpeg's checklist is guidance from the project. The licence text is what binds. The checklist asks for these things, among others: [ffmpeg.org/legal.html][ff-legal]

- Build without `--enable-gpl` and `--enable-nonfree`.
- Use dynamic linking.
- Publish the exact matching source, any changes and the configure line, on the same server as the app.
- Credit FFmpeg and link to its source beside every download link, in the about box and in the EULA.
- Do not forbid reverse engineering in the EULA.

LGPL 2.1 section 4 covers sharing the library in executable form. It requires the complete matching source. Offering the source from the same place as the download satisfies this. [LGPL 2.1][lgpl]

Savinci would run ffmpeg as a separate program, not link to it. My reading is that Savinci's own code would then not fall under the LGPL. This is not legal advice.

FFmpeg says its authors do not know whether it uses patented algorithms, and that H.264 may be covered by patents in some countries. It warns about commercial products. It does not address a free public app. [ffmpeg.org/legal.html][ff-legal]

### Size

Homebrew's `ffmpeg` program and its seven FFmpeg libraries total about 16.8 MB for arm64, without the external libraries. That build has all components turned on, so a minimal build should be smaller. The real size is untested.

## Findings: AVFoundation

### Formats

- Apple's macOS 14.6 release notes say that on Apple silicon the hardware decoder will be used if H.264 content is 10-bit, 4:2:2 or 4:4:4. The same note says 8-bit 4:2:0 content above 4096 pixels in either direction falls back to software. [macOS 14.6 release notes][ap-146]
- On the M2, `VTIsHardwareDecodeSupported` returned true for H.264, HEVC and ProRes 422. The call takes a codec only, so it says nothing about 4:2:2. Queried.
- `AVURLAsset.isPlayableExtendedMIMEType` returned true in a QuickTime container for H.264 High 4:2:2 (`avc1.7A0033`), HEVC range extensions (`hvc1.4.10`) and ProRes 422 (`apcn`). Queried. This is a claim by the system, not a decode test.
- `AVURLAsset.audiovisualContentTypes` contains `.mov`, `.mp4` and `.avi`. It does not contain `.mxf`, `.mkv`, `.r3d`, `.mts`, `.crm` or `.ari`. Queried.

### Making the preview

There are two routes:

- **`AVAssetExportSession`** has a time range property. Its 960 by 540 preset writes H.264 and AAC and does not scale small sources up. [Export session][ap-export], and `AVAssetExportSession.h` in the macOS 27.3 SDK. It can also place the index at the front of the file. [shouldOptimizeForNetworkUse][ap-network]
- **`AVAssetReader` with `AVAssetWriter`** also has a time range on the reader. [AVAssetReader][ap-reader] This route takes more code but sets the bitrate and size directly.

The preset does not match today's output exactly. The current code allows up to 960 pixels on either side, so vertical video keeps more height. How the preset treats vertical or rotated clips is untested.

### Blackmagic RAW through Blackmagic's extensions

- Media Extensions let an app add format readers and video decoders to macOS. After the user installs and runs the host app, any app that opts in can use them. Apple lists the framework for macOS 15 and later. [MediaExtension][ap-mediaext]
- An app opts in with two calls: `MTRegisterProfessionalVideoWorkflowFormatReaders` and `VTRegisterProfessionalVideoWorkflowVideoDecoders`. Documented in `MTProfessionalVideoWorkflow.h` and `VTProfessionalVideoWorkflow.h` in the macOS SDK. Apple does not recommend them for network-facing apps such as browsers and mail clients.
- Blackmagic says its RAW software added support for Apple Media Extensions. [Blackmagic RAW downloads][bmd-sdk]
- Blackmagic RAW Player 6.1 on this Mac contains a format reader, a video decoder and a RAW processor. Their property lists require macOS 15. They are registered with the system. Queried.
- After the two calls, AVFoundation on this Mac lists `.braw` as a supported type. Queried. No `.braw` file was opened.

Savinci would not have to bundle anything for this route. The user would need Blackmagic RAW Player installed. Whether every Resolve Studio install includes it is not checked. macOS has a specific error for a disabled extension, `AVErrorMediaExtensionDisabled`, so Savinci could explain the problem. Documented in `AVError.h`.

### Blackmagic RAW through the SDK

This works beside either option, because it is a separate library.

- The SDK reads, decodes and processes single frames, at full, half, quarter or eighth size, and it reads clip audio. Its trim job writes another `.braw` file, not an MP4. Savinci would still have to encode the result. [SDK manual][bmd-manual]
- The SDK licence allows sharing the API libraries in object code as part of an app, royalty free. It is revocable, and the software must be compatible with Blackmagic's products. Clauses 1.1(b) and 1.1(d) of `License.rtf` in the SDK's Documents folder.
- Codec patent licences stay the app maker's responsibility under clause 4.4. Clause 6 limits how the Blackmagic names may be used.
- `BlackmagicRawAPI.framework` in SDK 6.1 takes 12 MB on disk.

### Licence duties and size

AVFoundation is part of macOS, so there is nothing to bundle and no source to offer. I found no notice duty, but I did not review the macOS licence or Apple's developer agreement for H.264 terms.

## Findings: signing

Signing applies to both options if Savinci is notarised.

- Apple requires a Developer ID certificate, valid signatures on every executable, and the hardened runtime for apps and command line tools. [Notarizing macOS software][ap-notary]
- Nested code is signed from the inside out. A nested command line tool needs its own identifier. [Creating distribution-signed code][ap-sign]
- With ffmpeg, that means signing the program and each of its libraries with Savinci's certificate. With AVFoundation, it means signing the app and the helper, if there is one.
- Reading Blackmagic's installed extensions should need no Media Extension entitlement. The SDK headers ask for that entitlement when an app builds its own extension. That an app with the hardened runtime can use them is untested.

## Open questions

1. Does AVFoundation make a correct preview from a real Panasonic 10-bit 4:2:2 MOV, with sound, and how fast is it compared with ffmpeg?
2. Is that file decoded in hardware on M1, M2, M3 and later chips? This would settle the conflict between the code comment and Apple's note.
3. Does a real `.braw` file open through the extensions from a signed app? Are its colours acceptable without Resolve's settings?
4. Does Resolve Studio's installer always add Blackmagic RAW Player, and must the user open it once?
5. Do the first users have MXF, R3D, Canon RAW or other files that AVFoundation does not list?
6. Which macOS version will Savinci require? The extension route needs macOS 15.
7. Do trim points match ffmpeg's to the frame, including variable frame rate and rotated clips?
8. What is the real size of the minimal ffmpeg build, and does the configure line above work?
9. Do H.264 patent terms place any duty on a free app that uses Apple's encoder? No primary source was reviewed for this.

[ff-legal]: https://ffmpeg.org/legal.html
[ff-download]: https://ffmpeg.org/download.html
[ff-license]: https://github.com/FFmpeg/FFmpeg/blob/n9.1/LICENSE.md
[ff-configure]: https://github.com/FFmpeg/FFmpeg/blob/n9.1/configure
[ff-codecs]: https://github.com/FFmpeg/FFmpeg/blob/n9.1/libavcodec/allcodecs.c
[ff-tags]: https://github.com/FFmpeg/FFmpeg/blob/n9.1/libavformat/isom_tags.c
[ff-h264]: https://github.com/FFmpeg/FFmpeg/blob/n9.1/libavcodec/h264_slice.c
[ff-vt]: https://github.com/FFmpeg/FFmpeg/blob/n8.0.1/libavcodec/videotoolbox.c
[lgpl]: https://www.gnu.org/licenses/old-licenses/lgpl-2.1.txt
[ap-146]: https://developer.apple.com/documentation/macos-release-notes/macos-14_6-release-notes
[ap-export]: https://developer.apple.com/documentation/avfoundation/avassetexportsession
[ap-network]: https://developer.apple.com/documentation/avfoundation/avassetexportsession/shouldoptimizefornetworkuse
[ap-reader]: https://developer.apple.com/documentation/avfoundation/avassetreader
[ap-mediaext]: https://developer.apple.com/documentation/mediaextension
[ap-notary]: https://developer.apple.com/documentation/security/notarizing-macos-software-before-distribution
[ap-sign]: https://developer.apple.com/documentation/xcode/creating-distribution-signed-code-for-the-mac
[bmd-sdk]: https://www.blackmagicdesign.com/developer/products/braw/sdk-and-software
[bmd-manual]: https://documents.blackmagicdesign.com/DeveloperManuals/BlackmagicRAW-SDK.pdf
