"""English help copy for the native shell (shown when the UI language is English)."""

FEATURE_GUIDE_EN = """
<style>
body{background:#14161b;color:#dfe6ef;font-family:'Segoe UI','Microsoft YaHei';font-size:13px;line-height:1.7;}
h3{color:#f0b95a;margin:14px 0 4px;} li{margin:3px 0;} .muted{color:#9fb0c4;}
</style>
<h3>1. Enhance (native, offline)</h3>
<ul>
<li>Image, animated GIF and video super-resolution, plus RIFE video frame interpolation. All 12 engines run locally.</li>
<li>Ten art styles: live action, 2D animation, anime video, 3D game CG, old photos, landscape and architecture, text screenshots, low-quality video and slow refinement.</li>
<li>Batch queue, drag and drop, before/after comparison, automatic image analysis and recommended settings, alpha channel, ICC to sRGB conversion, output format and encoder controls.</li>
<li>Continuous Reading scans a folder only while its tab is visible and pauses automatically when you switch away, so it does not waste CPU.</li>
</ul>
<h3>2. Video Workbench (embedded local service)</h3>
<ul>
<li>Import or capture video, batch frame extraction, AI video understanding, subtitle-region capture, asset library and task history.</li>
<li>Live recording, host monitoring, mobile companion, replay and Q&amp;A. The web workspace and native window share the same local data.</li>
</ul>
<h3>3. Editor (native three-track timeline)</h3>
<ul>
<li>Import video, images and audio into the media library. Main video track, sticker and text track, and audio track share one timeline.</li>
<li>Split (S), drag-trim edges, four-point crop (C), rotate, scale, position, opacity, colour presets, speed, volume and fade in/out.</li>
<li>Text and image overlays, project save/open, undo/redo, cut/copy/paste, loop preview, timeline zoom, snapping and horizontal scrolling.</li>
<li>Use the keyboard-shortcut tool to change, clear or restore every shortcut. Conflicts are reported and settings persist.</li>
<li>Shortcuts: Space play, S split, C crop, Delete remove, Ctrl+Z/Y undo/redo, Ctrl+C/V copy/paste, Ctrl+E export.</li>
<li>MP4 export shows a progress bar, percentage, elapsed/remaining time and a Cancel button. Segments are normalized, joined, overlaid and mixed.</li>
</ul>
<h3>4. External subtitle font replacement</h3>
<ul>
<li>Open Subtitle in the top bar, choose a video, an SRT/ASS subtitle and a font file, then burn a new video.</li>
<li>Only the external subtitle track changes. The original video and any text already burned into the picture are untouched.</li>
<li>English-to-Chinese subtitle production is no longer built in; use an external workbench for that workflow.</li>
</ul>
<h3>5. Preview and appearance</h3>
<ul>
<li>Preview supports images, video and audio without changing the source file. Open in system player hands the file to the default player.</li>
<li>Daytime/Night toggles the shell and the native quality page. Night is the default and the choice is remembered.</li>
<li>Settings in the top-right corner controls the start page, tray behaviour and window memory. Quality parameters live under Settings on the quality page.</li>
</ul>
<h3>6. External limitations</h3>
<ul class="muted">
<li>RTX VSR requires the NVIDIA Maxine SDK. It is never shown as available when it is not installed.</li>
<li>RAM disk caching and additional UI languages are not implemented.</li>
<li>Subtitle font replacement only affects external subtitle tracks; text burned into the picture needs OCR or removal first.</li>
<li>English-to-Chinese subtitle production and voice cloning are not built in.</li>
<li>The editor does not yet include keyframes, curve speed, transition templates or multicamera editing.</li>
</ul>
"""

GLOSSARY_EN = """
<style>
body{background:#14161b;color:#dfe6ef;font-family:'Segoe UI','Microsoft YaHei';font-size:13px;line-height:1.85;}
h3{color:#f0b95a;margin:16px 0 6px;border-bottom:1px solid #2a2f38;padding-bottom:5px;}
b{color:#8ee6c8;} .en{color:#7f8b9c;font-size:11px;}
li{margin:4px 0;} .grid{margin:0 0 10px 18px;}
</style>
<p>You do not need to memorise abbreviations. Read each entry as “what problem does it solve?”</p>
<h3>Enhance</h3>
<ul>
<li><b>Upscale</b>: enlarge a low-resolution image or video while adding detail, rather than simply stretching it.</li>
<li><b>Frame interpolation</b>: create new frames between existing frames to make motion smoother and raise the frame rate.</li>
<li><b>Denoise</b>: remove noise, grain and compression artifacts. Higher levels are cleaner but can lose fine detail.</li>
<li><b>Sharpen</b>: increase edge contrast so the image looks clearer. Too much looks harsh.</li>
<li><b>TTA mode</b>: infer from several directions and combine the results for steadier detail; it is several times slower.</li>
<li><b>Model</b>: the algorithm file that determines the look and detail. Different models suit live action, animation or old photos.</li>
<li><b>Engine</b>: the offline program that performs the upscale (for example Real-ESRGAN or Real-CUGAN). A model is one parameter set inside an engine.</li>
<li><b>Art style</b>: a one-click model and parameter preset for a material type, such as live action, 2D animation or old-photo restoration. It runs locally, not as an online filter.</li>
<li><b>Sampling / frame extraction</b>: take frames at intervals for analysis or preview, not to export the whole video.</li>
<li><b>Output format / container</b>: MP4 is the most compatible; MKV can carry multiple subtitle tracks; GIF/APNG/WebP are animated images; MOV is common for editing intermediates.</li>
<li><b>CRF</b>: the balance between video quality and size. Lower numbers are clearer and larger; 18–26 is common.</li>
<li><b>Bitrate</b>: how much data is written per second. Higher is clearer and larger; use a fixed bitrate when a platform requires it.</li>
<li><b>Hardware encoding (NVENC / AMF / QSV)</b>: compress video with dedicated GPU circuitry. It is fast and light on the CPU, but less compatible than software encoding.</li>
<li><b>Pixel format / colour space</b>: how colour is recorded. 4:2:0 is the most compatible; 10-bit/HDR suits high-dynamic-range material but may not play on ordinary platforms.</li>
<li><b>GOP / B-frames</b>: video compression grouping and inter-frame prediction. Larger GOP and more B-frames usually mean a smaller file but less precise editing and seeking.</li>
</ul>
<h3>Editor</h3>
<ul>
<li><b>Timeline / track</b>: the horizontal workspace for clips. Video, sticker/text and audio tracks each hold one layer; upper layers cover lower ones.</li>
<li><b>Playhead</b>: the vertical current-position line. Preview and splitting start at the playhead.</li>
<li><b>Crop</b>: cut away the edges without shrinking the whole picture. It is different from scaling.</li>
<li><b>Scale</b>: enlarge or shrink the whole picture proportionally; this may reveal empty canvas.</li>
<li><b>Position X / Y</b>: X moves left/right, Y moves up/down, in pixels.</li>
<li><b>Opacity</b>: 100% is fully opaque, 0% is invisible.</li>
<li><b>Brightness / contrast / saturation</b>: control lightness, tonal contrast and colour intensity; higher values produce stronger effects.</li>
<li><b>Fade in / out</b>: start or end audio gradually instead of cutting it abruptly.</li>
<li><b>Canvas</b>: the final output size, for example 1920×1080 landscape or 1080×1920 portrait.</li>
<li><b>Frame rate (fps)</b>: frames played per second. 30 fps is common; 60 fps is smoother but larger.</li>
<li><b>Snapping</b>: while dragging, clips align to the playhead or clip edges. Turn it off when you need exact placement.</li>
</ul>
<h3>AI analysis and subtitles</h3>
<ul>
<li><b>ASR</b>: speech recognition, turning spoken English into English subtitles.</li>
<li><b>OCR</b>: optical character recognition, reading text that appears in the picture.</li>
<li><b>TTS</b>: text-to-speech, turning translated text into a voice track.</li>
<li><b>Hard subtitles</b>: text already burned into the picture. Its font cannot be changed like an external track; it must be removed or regenerated first.</li>
<li><b>External subtitles</b>: a separate SRT/ASS file that can be detached, restyled and burned into a new video.</li>
</ul>
<p style="color:#7f8b9c">When you meet an unfamiliar term, read it as “what problem does it solve?”. The “!” next to a specific option gives a shorter, option-level explanation.</p>
"""
