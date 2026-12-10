# LumaDesk Studio 3.4.0 — Portable Build

Windows 10/11 x64 · self-contained · no installation required.

## Start

1. Extract the whole ZIP to a local disk (for example `D:\LumaDesk-Studio`). Do not run it directly from inside the ZIP.
2. Double-click **`Start LumaDesk.bat`**.
3. The desktop window opens in English. Use **Settings → Language** or the **Chinese / EN** button in the top-right of the web workspace to switch to Simplified Chinese at any time.

## New in 3.4

The default workspace is a download center for Bilibili and ordinary direct links.

- Resolve first, review the title/quality/episodes, then press **Start download**. Nothing downloads during resolve.
- Paste up to 30 links; multi-part videos, seasons, collection pages and UP-hosted seasons expand into a selectable episode list.
- Choose full video, separate audio, muted video, danmaku, comments, cover, subtitles, or a combined package; “Music only” saves just the audio.
- Download jobs use their own 3-worker pool, so they do not wait behind analysis or frame extraction.
- Each batch shows current / total bytes, per-episode progress, speed and stage.
- Bilibili 4K/8K/HDR/Dolby requires an entitled signed-in account. No membership limit is bypassed.
- Direct HTTP(S) files that support byte ranges use multi-connection acceleration; servers without range support use one connection.
- Bilingual subtitles merge existing Chinese + English tracks. No machine translation or dubbing is invented.
- Netdisk share pages requiring login/transfer/paid membership are not parsed; direct file URLs you can access are supported.

Data, caches and downloads stay inside this folder under `.local` and `output`. Keep the folder on an SSD and exclude it from real-time antivirus scanning if startup feels slow; do not run from inside the ZIP.
