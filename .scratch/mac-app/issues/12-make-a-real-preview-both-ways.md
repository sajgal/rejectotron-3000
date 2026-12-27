# Do both preview makers work on real footage?

Type: task
Label: wayfinder:task
Status: resolved

## Question

Make a preview of the same trimmed ranges with AVFoundation and with ffmpeg, from real Panasonic 10-bit 4:2:2 MOV files and any other formats in the project. Compare speed, sound, the first and last frame, and rotation. Read the footage only, and write the results outside `data/`. Say which formats could not be tested for lack of a file.

## Answer

Yes for the footage in the project. AVFoundation and today's ffmpeg command both made a usable preview of all ten test clips. AVFoundation was faster on every clip.

Tested on 2026-12-27 on an M2 with macOS 27.2 and Homebrew ffmpeg 8.0.1. The open project (Taiwan) uses 755 files: 638 Panasonic MOV (H.264 10-bit 4:2:2, 3840x2160, 24 fps, PCM sound) and 117 DJI Osmo MP4 (HEVC 10-bit, AAC sound). The test used four MOV and six MP4 trimmed ranges, each made twice. Two ranges were cut to 12 seconds to keep the test short. The AVFoundation helper is [avpreview.swift](../assets/preview-comparison/avpreview.swift), a test tool of about 80 lines.

| | ffmpeg, today's command | AVFoundation |
| --- | --- | --- |
| Panasonic, 7.0 to 7.7 s ranges | 3.3 to 3.6 s, about 20 s of processor time | 1.0 to 1.1 s, about 0.3 s of processor time |
| DJI 3840x2160, 4 to 12 s ranges | 1.2 to 2.8 s | 0.7 to 1.7 s |
| DJI 5120x3840, 12 s range | 4.2 s | 3.3 s |
| Frame count | Right on all ten | Right on all ten |
| First and last frame | One Panasonic clip starts and ends one frame late, the rest match | Match on eight. Clips 0310 and 0237 barely move, so the test could not tell neighbouring frames apart |
| Rotation | Turned pixels, 540x960 | A rotation flag. A WebKit view shows it as 540x960 |
| Sound, Panasonic | In sync, 3 dB quieter than the source track | In sync, same level as the source track |
| Sound, DJI | In sync with ffmpeg's own reading of the source | 44 ms earlier than ffmpeg's reading |

What the later tickets need to know:

- **Hardware decoding.** macOS decodes the Panasonic files in hardware on this M2. The comment in `select_tool.py` holds only for ffmpeg: with `-hwaccel videotoolbox`, ffmpeg kept 14 of 168 frames and still reported success. Other chips were not tested.
- **Late frame in ffmpeg.** The command rounds the start to four decimals. 76/24 becomes 3.1667, which is after the frame starts, so ffmpeg skips it. More decimals or rounding down should fix it. The fix was not tested.
- **44 ms on DJI sound.** The two tools treat the start of the AAC track differently. The test does not show which one matches Resolve. It is about one frame.
- **Sound track.** Both use only the first of the Panasonic's four mono tracks, as the tool does today.
- **Brightness.** AVFoundation's Panasonic previews are about 2 levels out of 255 darker. The pictures look the same side by side.
- **macOS 27 deprecations.** The reader and writer calls in the helper still work, but macOS 27 marks several as deprecated.

Files outside the project, two seconds each:

- **ProRes 422** (4096x2160 MOV without sound): both work. AVFoundation took 0.5 s and ffmpeg 2.1 s.
- **Blackmagic RAW** (Blackmagic's sample file and one of the user's files): ffmpeg has no decoder. AVFoundation stops with "Media Extension Disabled" (error -11886), because Blackmagic's extension is off in System Settings. The app can detect that error and explain it. The preview itself is still untested, see [Does a Blackmagic RAW preview work with the extension on?](15-blackmagic-raw-with-the-extension-on.md)

Not tested, because a Spotlight search found no file: MXF, R3D, Canon RAW, Nikon RAW and ARRI RAW. ProRes 4444 and HEVC 4:2:2 were not searched for. A minimal LGPL ffmpeg build was not made, so the ffmpeg results come from the Homebrew copy.

The footage was only read, no timeline was changed, and nothing was written to `data/`.
