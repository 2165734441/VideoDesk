# LumaDesk Studio

**A local-first video workbench for Windows.** Collect, enhance, analyse, subtitle and edit video in one desktop window and one web workspace. The interface is **English-first** and can switch to Simplified Chinese live, without restarting a task.

[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)
[![Platform: Windows 10/11 x64](https://img.shields.io/badge/Platform-Windows%2010%2F11%20x64-0078D4.svg)](#requirements)
[![Version](https://img.shields.io/badge/Version-3.4.0-2dd4bf.svg)](version.json)

## Download

- **Portable build (recommended):** [LumaDesk-Studio-3.4.0-Windows-x64-Portable.zip](https://github.com/2165734441/VideoDesk/releases/download/v3.4.0/LumaDesk-Studio-3.4.0-Windows-x64-Portable.zip) — about 1.95 GB. Unzip and double-click `Start LumaDesk.bat`. No Python, Node.js, FFmpeg or separate quality-engine installation is required.
- **Source snapshot:** [LumaDesk-Studio-3.4.0-Source.zip](https://github.com/2165734441/VideoDesk/releases/download/v3.4.0/LumaDesk-Studio-3.4.0-Source.zip) — for reading, auditing or building from source. The portable build additionally contains runtime engines and models that are not tracked in Git.
- **All releases:** [github.com/2165734441/VideoDesk/releases](https://github.com/2165734441/VideoDesk/releases)

SHA-256 checksums for every release asset are attached as `SHA256SUMS.txt` on the release page.

## What it does

| Workspace | Capabilities |
| --- | --- |
| **Enhance** | Image/video upscaling and frame interpolation, batch queues, live preview, automatic or manual model selection. Super-resolution/restoration and frame-interpolation engines are bundled; the exact list depends on the installed engine folder. |
| **Compress & Blur** | Batch image, video and audio compression; Gaussian blur for images and video; keep the audio track; export audio to MP3/M4A. |
| **Video Workbench** | Local import, link capture, frame extraction, subtitle-region capture, asset library and AI video understanding. |
| **Search & Automation** | Tool search, semantic media search (dialogue and on-screen text), custom tags and tag jumps, follow/watch plans, Douyin following-list import. |
| **Audio & Voiceover** | Batch text-to-speech with Windows system voices; optional local sherpa voices; preview, tags, rename and delete. |
| **AI Analysis Pack** | Storyboard, aligned transcript, evidence index and prompts. Attach Word/PDF/TXT/MD/spreadsheet/images as task context and export a package an AI can read. |
| **Editor** | Three-track timeline, split/trim/colour/text-sticker tools, project save and MP4 export. |
| **Subtitles & Speech** | Subtitle inspection, region screenshots, subtitle font replacement, speech recognition and local/online translation workflows. |
| **DLSS 5 experiment** | Entry points for external Veyra-NRVideo / NeuralScreen programs only. No third-party code, models or NVIDIA runtime are bundled. |

## Download center (3.4)

The default workspace is now a dedicated download center:

- **Bilibili quality:** resolves the account-visible formats up to 8K / 4K / HDR / Dolby when the signed-in account is entitled; without login the best public quality (usually 1080P) is used. The app never bypasses membership limits.
- **Batch and seasons:** paste up to 30 links; multi-part videos, `ugc_season` collections, collection pages and UP-hosted seasons are expanded into selectable episodes. Select all, select one, or download the whole season.
- **Choose exactly what is saved:** full video, separate audio, muted video, danmaku XML, comments (JSON/CSV), cover, subtitles, or a combined package. “Music only” saves just the audio file.
- **Background concurrency:** download jobs use a separate 3-worker pool (`VIDEO_DESK_DOWNLOAD_WORKERS`, max 6), so they no longer wait behind analysis or frame-extraction jobs.
- **Live queue:** each batch shows current / total bytes, per-episode progress, speed/stage, cancel and open-folder actions.
- **Before-download setup:** every option has a default; change it, start, or “Save as default”. Nothing is downloaded until **Resolve** is reviewed and **Start download** is pressed.
- **Multi-connection:** Bilibili direct media URLs and ordinary byte-range file servers are split into ranged segments when the server supports HTTP 206. Servers without range support fall back to a single stream. No access control, paywall or DRM is bypassed.

> **Bilingual subtitles:** the center downloads the subtitle tracks that the site exposes and merges Chinese + English tracks into `subtitles/bilingual.srt`. It does not machine-translate a video that has no target-language track, and it does not dub audio. Netdisk share pages that require a login or a paid membership are not parsed; only direct file URLs you are allowed to access can use the multi-connection path.

## English mode

The desktop shell and the web workspace share one language setting:

- **English is the default** on a fresh install.
- Switch between **English** and **简体中文** in Settings, or with the `Chinese / EN` button in the top-right of the web workspace.
- Open windows, tooltips, table headers, placeholders, validation messages, help pages and the web UI update live; running tasks are not interrupted. More than 2,000 UI strings and phrases are covered.
- The setting is stored per data directory, so the portable build and a source build can use different languages.

## Requirements

- Windows 10 or Windows 11, 64-bit.
- 8 GB RAM minimum; 16 GB+ recommended for upscaling and batch work.
- A GPU is optional. CPU processing works but is slower.
- The portable build is self-contained. Building from source requires Python 3.12, Git, Node.js 22 and Edge or Chrome.

## Run the portable build

1. Download and unzip `LumaDesk-Studio-3.4.0-Windows-x64-Portable.zip` to a local disk. Avoid running it directly from inside the ZIP.
2. Double-click **`Start LumaDesk.bat`**. It keeps all settings, caches, output and task data inside the package's `.local` folder, so the whole folder can be copied to another PC.
3. If you launch `LumaDeskStudio.exe` directly, data is stored under `%LOCALAPPDATA%\LumaDesk`.
4. The app listens on a local port and opens its own desktop window. Nothing is uploaded to a cloud service unless you explicitly choose an online feature.

> `LumaDeskStudio-cli.exe` is the headless quality worker used by the desktop app. It is not a second standalone product.

## Build from source

```powershell
git clone https://github.com/2165734441/VideoDesk.git
cd VideoDesk
.\install.cmd
.\start.cmd
```

The first install downloads Python/Node dependencies and runtime tools; later starts are offline. Open `http://127.0.0.1:18966` if the desktop window does not appear. Use `stop.cmd` to stop the background service.

Packaging instructions, engine layout and the PyInstaller environment are documented in [docs/BUILD.md](docs/BUILD.md).

## Repository layout

```text
app.py                  FastAPI service + web API
desktop/                PySide6 desktop shell, native quality UI and i18n layer
static/                 Web workspace (HTML/CSS/JS, English dictionary)
integrations/           Media, OCR, ASR, translation and crawler bridges
engines/                Runtime engines (not tracked; supplied in the portable build)
runtime-tools/          FFmpeg and other runtime binaries
docs/                   Build, architecture and testing notes
```

## Privacy and local-first design

- Tasks, media and generated files stay on the local disk by default.
- Online capture, cloud AI and translation features run only when selected by the user.
- Site cookies and browser login state are used only for the capture task you start.
- The portable package contains no telemetry agent. Check `NOTICE` and `THIRD_PARTY_NOTICES.md` for bundled third-party licences.

## Licence

Source code is released under the **Apache License 2.0**. Bundled engines, models, FFmpeg builds and other third-party components keep their own licences; see [NOTICE](NOTICE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). The licence does not grant rights to third-party models or trademarks.

## Acknowledgements

LumaDesk Studio builds on FastAPI, PySide6/Qt, FFmpeg, OpenCV, ONNX Runtime, sherpa-onnx and other open-source projects. See `THIRD_PARTY_NOTICES.md` for the full list.

---

**Formerly published as VideoDesk Studio.** The repository URL is kept for continuity; releases from v3.4.0 onward use the LumaDesk name.

