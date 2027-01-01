# FrameForge Video Converter

A small local desktop GUI for FFmpeg on Windows and Linux. Add multiple videos, configure quality profiles per file, reorder the queue, start or pause after the current item, cancel or retry, and watch progress and the FFmpeg log. No network calls or media uploads.

## Install

Download the platform archive from the build workflow's artifacts (or releases when published), extract the entire folder, then run `FrameForge.exe` on Windows or `./FrameForge` on Linux. FFmpeg and ffprobe are external dependencies; the package does not redistribute them.

- Windows: install FFmpeg (for example `winget install --id Gyan.FFmpeg -e`), restart FrameForge. If needed, select ffmpeg.exe in Settings (ffprobe.exe must be in the same directory).
- Linux: install FFmpeg with the libx264/libx265 encoders through your distro or use an FFmpeg executable already installed. On Bazzite, select the host executable in Settings if it is not found on PATH. For a custom binary, keep ffprobe alongside it. The GUI build targets x86_64 and glibc-based Linux.

## Workflow

1. Pick a quality profile or choose a codec, quality mode, CRF and encoder speed. Save named presets to reuse later.
2. Click Add files and select as many videos as needed. Each queue item stores the chosen settings; select queued rows and Apply settings to selected to change them.
3. Reorder the queue. Set the default output directory in Settings (blank saves alongside the originals).
4. Start / resume queue. Each job runs sequentially; Pause after current finishes the active job but stops the queue. Cancel active stops the encode and pauses the queue. Retry failed or cancelled rows, or remove them.

### Quality profiles

- Archival x264 lossless (default): x264 QP 0, veryslow. Decoded frames are preserved when the source pixel format is supported. This is NOT a smaller-file guarantee.
- High quality x264 CRF 16 / Very high CRF 18 / Balanced 21 / Compact 24: increasingly lossy compression, lower CRF means larger files and typically higher quality.
- HEVC lossless or CRF 18: x265 equivalents (requires libx265).
- Remux: stream-copy without decoding or re-encoding. A Blu-ray remux already retains its source bitstream; use copy instead if the source is already suitable.

All original audio, subtitle and attachment tracks are stream-copied, as are chapters and compatible metadata. The video encoder rejects unsupported pixel formats rather than silently converting bit depth or subsampling. Re-encoding may not preserve HDR10+, Dolby Vision, HDR mastering metadata, or other bitstream side data. Keep original remuxes; use remux mode for exact original compressed streams. Lossless H.264 is not necessarily compatible with hardware players.

Outputs use a new filename, e.g. `Movie.x264-lossless.mkv`, never overwrite existing files or original media, and are only published on a successful encode. Very large lossless outputs may exhaust storage. For same-named files in a shared output folder, choose unique folders. Presets and settings persist locally; the active queue is session-only.

## Run from source

Python 3.11+ with Tkinter and FFmpeg 5.1+.

```sh
python app.py
python -m unittest discover -s tests -v
```

## Build

```sh
python -m pip install pyinstaller==6.11.1
python -m PyInstaller --noconfirm --clean --windowed --onedir --name FrameForge app.py
```

GitHub Actions builds a separate x86_64 archive for each operating system and runs unit/integration tests before packaging. Media tests use a synthetic test pattern, silent FLAC, SRT subtitles and a chapter, and compare decoded video/audio SHA256 hashes for the lossless encode. No actual movie files or personal settings are included.
