# LumaDesk Studio 3.4.0

**Release date:** 2026-12-10

## Highlights

- **New Download Center** is the default workspace: resolve links first, inspect titles/qualities/episodes, choose exactly what to save, then start.
- **Bilibili quality:** shows the account-visible formats up to 8K / 4K / HDR / Dolby when the signed-in account is entitled. Without login, the highest public format (usually 1080P) is used. Membership limits are never bypassed.
- **Batches and seasons:** up to 30 links per resolve; multi-part videos, `ugc_season`, collection pages, UP-hosted seasons and short `b23.tv` links expand into selectable episodes. Whole-season and single-episode selection both work.
- **Content picker:** full video, separate audio, muted video, danmaku XML, comments (JSON + CSV), cover, subtitle tracks, and a combined package. “Music only” saves only the audio file.
- **Independent download pool:** `DOWNLOADERS` defaults to 3 (environment `VIDEO_DESK_DOWNLOAD_WORKERS`, max 6), so downloads no longer queue behind analysis or frame extraction.
- **Live queue:** per-batch and per-episode progress, current / total bytes, speed, stage, cancel and open-folder actions.
- **Before-download settings:** every option has a default; “Save as default” persists the current choice, “Reset” clears it.
- **Multi-connection direct files:** Bilibili direct media and ordinary HTTP(S) files with byte-range support are split into ranged segments; servers without HTTP 206 fall back to one connection. No access control, paywall, DRM or membership limit is bypassed.
- **Existing-bilingual subtitles:** Chinese + English tracks exposed by the site are downloaded and merged into `subtitles/bilingual.srt`. A missing target-language track is reported as a warning; audio is not dubbed and no machine translation is invented.
- **UI refresh:** warm paper/orange download center, large link composer, result cards, episode checklist and a settings rail; English and Simplified Chinese switch without restarting the page.

## Performance notes

- General media/AI work still uses the conservative one-worker foreground pool; download jobs have their own pool.
- The shared `/api/state` poll backs off to 7 seconds when no job is active; the download center adds a 4-second queue refresh only while it is visible.
- The portable package is large because it bundles quality engines/models. Keep it on an SSD, exclude the package folder from real-time antivirus scanning, and avoid running from inside the ZIP.
- If the desktop starts slowly on a machine where `platform.machine()` blocks in the optional WMI backend, the desktop entry already disables WMI before importing platform.

## Packaging notes

- The desktop shell is a 3.4.0 PyInstaller `LumaDeskStudio.exe` overlaid on the tested 3.3.0 Qt/engine runtime tree, so the existing OCR/ASR/quality engines stay intact without a multi-hour rebuild.
- On this build host Python's `ssl.py` loads a `codex-rejected-cas.pem` file when creating an `SSLContext`. That file is copied into `_internal`; without it, frozen `requests` / `yt-dlp` / Bilibili metadata fail with `FileNotFoundError`. Both specs include it conditionally.

## Limits

- Netdisk **share pages** that require login, transfer or paid membership are not parsed. Only direct file URLs you are allowed to access can use the multi-connection path.
- Bilibili 4K/8K/HDR/Dolby depends on the actual account entitlement; the app cannot grant it.
- Bilingual mode merges tracks that exist. It does not translate an English-only video into Chinese, and does not create a dub.
- The reference project `MoyerZhang-Claude/link-downloader` is GPL-3.0; this implementation was written independently for the Apache-2.0 codebase and does not copy its source.
