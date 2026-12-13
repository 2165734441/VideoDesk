#!/usr/bin/env python3
"""Build lossless, verified replay packages from VideoDesk phone replays.

Design goals:
- never modify or delete the source recording;
- hard-link source segments when possible, so the package costs almost no disk;
- detect overlapping/gap segments and expose a recommended continuous playlist;
- keep every original segment available in a "备用与重叠" folder;
- produce a human index, an HTML sequential player, a machine manifest and checksums.

The script is deliberately standalone: it can be copied to another Windows machine
without importing the VideoDesk server.
"""
from __future__ import annotations

import csv
import hashlib
import html
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(os.environ.get("VIDEODESK_ROOT", r"E:\VideoDesk"))
SOURCE_ROOT = Path(os.environ.get("VIDEODESK_REPLAY_SOURCE", r"E:\新建文件夹 (2)\手机录播"))
OUTPUT_ROOT = Path(os.environ.get("VIDEODESK_REPLAY_PACKAGES", r"E:\新建文件夹 (2)\直播回放包"))
FFMPEG = Path(os.environ.get("VIDEODESK_FFMPEG", ""))
if not FFMPEG.is_file():
    candidate = ROOT / "runtime-tools" / "ffmpeg.exe"
    FFMPEG = candidate if candidate.is_file() else Path("ffmpeg")
FFPROBE = Path(os.environ.get("VIDEODESK_FFPROBE", str(ROOT / "runtime-tools" / "ffprobe.exe")))


def run(cmd, timeout=300):
    return subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)


def probe(path: Path) -> dict:
    out = run([str(FFPROBE), "-v", "error", "-show_entries",
               "format=duration,size,bit_rate:stream=codec_name,width,height,r_frame_rate,bit_rate",
               "-of", "json", str(path)], timeout=120)
    data = json.loads(out.stdout or "{}")
    streams = data.get("streams") or []
    video = next((s for s in streams if s.get("codec_name")), {})
    audio = next((s for s in streams if s.get("codec_type") == "audio"), {})
    fmt = data.get("format") or {}
    fps = video.get("r_frame_rate", "")
    try:
        if "/" in fps:
            num, den = fps.split("/", 1)
            fps = round(float(num) / float(den), 2) if float(den) else 0
        else:
            fps = round(float(fps), 2)
    except Exception:
        fps = 0
    return {
        "duration": round(float(fmt.get("duration") or 0), 3),
        "size": int(fmt.get("size") or path.stat().st_size),
        "bit_rate": int(fmt.get("bit_rate") or 0),
        "codec": video.get("codec_name", ""),
        "width": int(video.get("width") or 0),
        "height": int(video.get("height") or 0),
        "fps": fps,
        "audio": audio.get("codec_name", ""),
    }


def sha256(path: Path, chunk=8 * 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            block = f.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def link_or_copy(src: Path, dst: Path) -> str:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        return "existing"
    try:
        os.link(src, dst)
        return "hardlink"
    except OSError:
        shutil.copy2(src, dst)
        return "copy"


def fmt_clock(ts: datetime) -> str:
    return ts.strftime("%m-%d %H:%M:%S")


def fmt_duration(seconds: float) -> str:
    seconds = max(0, round(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}小时{m:02d}分{s:02d}秒"
    return f"{m}分{s:02d}秒"


def human_size(size: int) -> str:
    return f"{size / (1024 ** 3):.2f} GB" if size >= 1024 ** 3 else f"{size / (1024 ** 2):.1f} MB"


def load_segments(room_dir: Path) -> list[dict]:
    rows = []
    for session in sorted(p for p in room_dir.iterdir() if p.is_dir()):
        mp4 = session / "phone-replay.mp4"
        replay = session / "replay.json"
        if not mp4.is_file() or not replay.is_file():
            continue
        data = json.loads(replay.read_text(encoding="utf-8"))
        seg = (data.get("segments") or [{}])[0]
        started = float(seg.get("started") or 0)
        ended = float(seg.get("ended") or 0)
        start_dt = datetime.fromtimestamp(started) if started else datetime.strptime(session.name[:15], "%Y%m%d-%H%M%S")
        info = probe(mp4)
        rows.append({
            "session": session.name,
            "source": mp4,
            "started": start_dt,
            "recorded_end": datetime.fromtimestamp(ended) if ended else start_dt + timedelta(seconds=info["duration"]),
            "duration": info["duration"],
            "wall_end": start_dt + timedelta(seconds=info["duration"]),
            "size": info["size"],
            "sha256": data.get("sha256") or "",
            "complete": bool(seg.get("complete")),
            "probe": info,
        })
    rows.sort(key=lambda r: r["started"])
    return rows


def classify(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """Return main rows (with optional trim) and held-back rows.

    A row fully inside the previous row's wall-clock span is a duplicate. A row that
    starts before the previous end but ends after it is a partial overlap; trim its
    head so the recommended playlist remains continuous. Very short opening scraps
    stay in the backup folder.
    """
    main, archive = [], []
    previous_end = None
    for i, row in enumerate(rows):
        row = dict(row)
        row["index"] = i + 1
        row["trim_head"] = 0.0
        row["note"] = ""
        if previous_end is None:
            if row["duration"] < 5:
                row["note"] = "开场残留，时长不足 5 秒；放入备用文件夹"
                archive.append(row)
                previous_end = row["wall_end"]
                continue
            main.append(row)
            previous_end = row["wall_end"]
            continue
        if row["started"] <= previous_end:
            overlap = (previous_end - row["started"]).total_seconds()
            if row["wall_end"] <= previous_end + timedelta(seconds=5):
                row["note"] = f"整段被上一段覆盖 {fmt_duration(overlap)}，判定为重复录制；放入备用文件夹"
                archive.append(row)
                continue
            if overlap > 1:
                row["trim_head"] = round(overlap, 3)
                row["note"] = f"与上一段重叠 {fmt_duration(overlap)}；建议从 {fmt_duration(overlap)} 后开始播放"
            main.append(row)
            previous_end = row["wall_end"]
            continue
        gap = (row["started"] - previous_end).total_seconds()
        if gap > 1:
            row["note"] = f"与上一段之间有 {fmt_duration(gap)} 空档（可能断流或换段）"
        main.append(row)
        previous_end = row["wall_end"]
    return main, archive


def extract_trimmed(src: Path, dst: Path, trim: float) -> str:
    if dst.is_file():
        return "existing"
    dst.parent.mkdir(parents=True, exist_ok=True)
    # -ss after -i is accurate but can be slow; this is only used for one short overlap.
    result = run([str(FFMPEG), "-hide_banner", "-loglevel", "error", "-y",
                  "-i", str(src), "-ss", f"{trim:.3f}", "-c", "copy",
                  "-avoid_negative_ts", "make_zero", str(dst)], timeout=1800)
    if result.returncode != 0 or not dst.is_file():
        raise RuntimeError(f"裁剪失败：{src.name}\n{result.stderr[-1000:]}")
    return "trim"


def make_cover(src: Path, dst: Path, at=8):
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.is_file():
        return
    run([str(FFMPEG), "-hide_banner", "-loglevel", "error", "-y",
         "-ss", str(at), "-i", str(src), "-frames:v", "1",
         "-vf", "scale=540:-2", str(dst)], timeout=120)


def make_player(package: Path, main_rows: list[dict], title: str) -> str:
    items = []
    for r in main_rows:
        file_name = r["package_file"]
        start = f"#{r['trim_head']:.1f}" if r.get("trim_head") else ""
        items.append({"name": file_name, "title": f"{r['index']:02d} · {r['started']:%m-%d %H:%M} · {fmt_duration(r['duration'] - r.get('trim_head', 0))}", "note": r.get("note", "")})
    payload = json.dumps(items, ensure_ascii=False).replace("</", "<\\/")
    body = f"""<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><title>{html.escape(title)} · 连续回放</title>
<style>
:root{{color-scheme:dark;--bg:#0d1213;--card:#151d1e;--line:#263335;--text:#e9f0ec;--muted:#8ea3a0;--accent:#62d3b2}}
*{{box-sizing:border-box}}body{{margin:0;background:linear-gradient(160deg,#0b1011,#111a19 60%,#0d1514);color:var(--text);font:15px/1.6 "Microsoft YaHei",system-ui,sans-serif}}
.wrap{{max-width:1180px;margin:0 auto;padding:28px 22px 56px}}h1{{font-size:clamp(24px,4vw,42px);line-height:1.2;margin:0 0 8px}}
.sub{{color:var(--muted);margin:0 0 24px}}.player{{background:#000;border-radius:16px;overflow:hidden;box-shadow:0 20px 60px #0008}}
video{{display:block;width:100%;max-height:78vh;background:#000}}.bar{{display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:16px 0}}
button{{background:var(--accent);color:#07110e;border:0;border-radius:9px;padding:10px 16px;font-weight:700;cursor:pointer}}
button.ghost{{background:transparent;color:var(--text);border:1px solid var(--line)}}select{{background:var(--card);color:var(--text);border:1px solid var(--line);border-radius:9px;padding:9px 12px}}
.list{{display:grid;gap:8px;margin-top:18px}}.item{{display:flex;gap:12px;align-items:flex-start;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 14px;cursor:pointer}}
.item:hover{{border-color:#3c5d57}}.item.active{{border-color:var(--accent);box-shadow:0 0 0 1px var(--accent) inset}}.num{{color:var(--accent);font-weight:800;min-width:28px}}
.item small{{display:block;color:var(--muted)}}.note{{color:#e8bd7a;font-size:12px;margin-top:4px}}
</style>
<body><div class="wrap"><div style="color:var(--accent);letter-spacing:.18em;font-size:12px">VIDEODESK · REPLAY PACKAGE</div>
<h1>{html.escape(title)}</h1><p class="sub">按原片顺序连续播放；遇到重叠段会从建议位置开始。原始文件均在 <b>01_主回放</b> 与 <b>99_备用与重叠</b>，未改动。</p>
<div class="player"><video id="v" controls playsinline preload="metadata"></video></div>
<div class="bar"><button id="play">▶ 从头连续播放</button><button class="ghost" id="prev">上一段</button><button class="ghost" id="next">下一段</button><span id="now" style="color:var(--muted)"></span></div>
<div class="list" id="list"></div></div>
<script>
const items={payload};
let at=0;const v=document.getElementById('v'),list=document.getElementById('list'),now=document.getElementById('now');
function load(i,autoplay=true){{at=Math.max(0,Math.min(items.length-1,i));const it=items[at];v.src='01_主回放/'+encodeURI(it.name);now.textContent=it.title;document.querySelectorAll('.item').forEach((x,k)=>x.classList.toggle('active',k===at));if(autoplay)v.play().catch(()=>{{}});}}
list.innerHTML=items.map((it,i)=>`<div class="item" data-i="${{i}}"><div class="num">${{String(i+1).padStart(2,'0')}}</div><div><b>${{it.title}}</b><small>${{it.name}}</small>${{it.note?`<div class="note">${{it.note}}</div>`:''}}</div></div>`).join('');
list.onclick=e=>{{const x=e.target.closest('.item');if(x)load(+x.dataset.i);}};
v.onended=()=>{{if(at<items.length-1)load(at+1);}};
document.getElementById('play').onclick=()=>load(0);
document.getElementById('prev').onclick=()=>load(at-1);
document.getElementById('next').onclick=()=>load(at+1);
load(0,false);
</script></body></html>"""
    (package / "打开回放.html").write_text(body, encoding="utf-8")
    return "打开回放.html"


def build(room: str, title: str, rows: list[dict]) -> dict:
    main, archive = classify(rows)
    total_duration = sum(r["duration"] for r in rows)
    main_duration = sum(r["duration"] - r.get("trim_head", 0) for r in main)
    package = OUTPUT_ROOT / f"{title}"
    package.mkdir(parents=True, exist_ok=True)
    main_dir = package / "01_主回放"
    archive_dir = package / "99_备用与重叠"
    meta_dir = package / "02_时间轴与清单"
    check_dir = package / "03_校验"
    for d in (main_dir, archive_dir, meta_dir, check_dir):
        d.mkdir(parents=True, exist_ok=True)

    ordered = []
    for n, r in enumerate(rows, 1):
        r = dict(r)
        r["index"] = n
        r["package_file"] = ""
        r["package_role"] = ""
        r["package_method"] = ""
        ordered.append(r)

    # Main files: use a stable 3-digit prefix so Explorer/VLC sort correctly.
    for n, r in enumerate(main, 1):
        base = f"{n:03d}_{r['started']:%Y%m%d-%H%M%S}_{r['session'].split('-')[-1]}"
        if r.get("trim_head"):
            dst = main_dir / (base + "_去重叠.mp4")
            method = extract_trimmed(r["source"], dst, r["trim_head"])
        else:
            dst = main_dir / (base + ".mp4")
            method = link_or_copy(r["source"], dst)
        r["package_file"] = dst.name
        r["package_role"] = "main"
        r["package_method"] = method
        r["package_sha256"] = r["sha256"] if method == "hardlink" else sha256(dst)
        r["package_size"] = dst.stat().st_size

    for r in archive:
        base = f"{r['index']:03d}_{r['started']:%Y%m%d-%H%M%S}_{r['session'].split('-')[-1]}_备用"
        dst = archive_dir / (base + ".mp4")
        method = link_or_copy(r["source"], dst)
        r["package_file"] = dst.name
        r["package_role"] = "archive"
        r["package_method"] = method
        r["package_sha256"] = r["sha256"] if method == "hardlink" else sha256(dst)
        r["package_size"] = dst.stat().st_size

    # Keep the ordered manifest rows in sync with the constructed file names.
    by_session = {r["session"]: r for r in ordered}
    for r in main + archive:
        target = by_session.get(r["session"])
        if target is not None:
            target.update({k: r.get(k) for k in ("package_file", "package_role", "package_method",
                                                 "package_sha256", "package_size", "trim_head", "note")})

    # Cover and player
    cover_source = main[0]["source"] if main else rows[0]["source"]
    make_cover(cover_source, package / "封面.jpg", 8)
    make_player(package, main, title)

    # CSV
    with (meta_dir / "分段清单.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["序号", "会话", "开始时间", "实际时长(秒)", "结束时间", "建议角色", "包内文件", "裁剪头部(秒)", "文件大小(字节)", "SHA256", "说明"])
        for r in ordered:
            w.writerow([r["index"], r["session"], r["started"].strftime("%Y-%m-%d %H:%M:%S"), f"{r['duration']:.3f}",
                        r["wall_end"].strftime("%Y-%m-%d %H:%M:%S"), r["package_role"] or "未入包",
                        r["package_file"], f"{r.get('trim_head', 0):.3f}", r.get("package_size", ""),
                        r.get("package_sha256") or r["sha256"], r.get("note", "")])

    # Machine manifest
    manifest = {
        "schema": "videodesk.replay-package.v1",
        "kind": "live-replay-package",
        "title": title,
        "room": room,
        "created": datetime.now().astimezone().isoformat(timespec="seconds"),
        "strategy": "lossless-hardlink + overlap-detection + curated playlist",
        "source_root": str(SOURCE_ROOT / room),
        "segment_count": len(rows),
        "main_count": len(main),
        "archive_count": len(archive),
        "total_duration_seconds": round(total_duration, 3),
        "recommended_duration_seconds": round(main_duration, 3),
        "total_video_bytes": sum(r["size"] for r in rows),
        "segments": [{
            "index": r["index"], "session": r["session"], "started": r["started"].isoformat(),
            "duration": r["duration"], "wall_end": r["wall_end"].isoformat(),
            "complete": r["complete"], "sha256": r["sha256"],
            "role": r["package_role"], "file": r["package_file"], "trim_head": r.get("trim_head", 0),
            "note": r.get("note", ""), "probe": r["probe"]
        } for r in ordered],
        "recommended_playlist": [r["package_file"] for r in main],
        "archive_files": [r["package_file"] for r in archive],
        "readme": "00_先看这里.md",
        "html_player": "打开回放.html",
        "checksums": "03_校验/SHA256SUMS.txt"
    }
    (package / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    # Checksums of package files (not source-hardlink identity ambiguity)
    checks = []
    for p in sorted(package.rglob("*")):
        if p.is_file() and p.name != "SHA256SUMS.txt" and p.suffix.lower() in (".mp4", ".jpg", ".json", ".csv", ".html", ".md"):
            checks.append(f"{sha256(p)}  {p.relative_to(package).as_posix()}")
    (check_dir / "SHA256SUMS.txt").write_text("\n".join(checks) + "\n", encoding="utf-8")

    # Human README
    overlap_lines = [f"- 第 {r['index']} 段（{r['started']:%m-%d %H:%M}）：{r['note']}" for r in ordered if r.get("note")]
    readme = f"""# {title} · 直播回放包

## 先看这里

这是一份**不改原片、可直接播放、可校验、适合交接**的直播回放包。播放请双击 `打开回放.html`，或把 `01_主回放` 里的视频按文件名顺序拖进播放器。

- 原始分段：{len(rows)} 段，总时长约 **{fmt_duration(total_duration)}**，原始体积 **{human_size(manifest['total_video_bytes'])}**
- 推荐连续回放：{len(main)} 段，约 **{fmt_duration(main_duration)}**（已按时间轴处理重叠）
- 备用/重叠：{len(archive)} 段，放在 `99_备用与重叠`，未删除
- 包内视频默认使用**硬链接**，不额外占用与原片相同的空间；移动包时请整包移动，不要只移动单个文件
- 每个文件都有 SHA-256，见 `03_校验/SHA256SUMS.txt`

## 时间轴处理

{chr(10).join(overlap_lines) if overlap_lines else '- 未发现明显重叠或断档。'}

## 目录

- `01_主回放/`：按时间顺序排列，推荐播放
- `99_备用与重叠/`：被判定为重复或过短的段，保留备查
- `02_时间轴与清单/分段清单.csv`：每段真实时长、起止时间、裁剪、哈希
- `03_校验/SHA256SUMS.txt`：包内文件校验
- `manifest.json`：机器可读索引（schema `videodesk.replay-package.v1`）
- `打开回放.html`：不依赖服务器，双击即可连续播放
- `封面.jpg`：第一段画面截帧

## 注意

单段时长来自视频容器实际时长，不用“文件修改时间”猜测；因此如果录制曾断流，时间轴会显示空档或重叠。重叠段默认只保留一份主回放，备用段不删除。
"""
    (package / "00_先看这里.md").write_text(readme, encoding="utf-8")

    # AI handoff note
    ai_note = f"""# 给 AI 的阅读说明

这是 `{title}` 的**直播回放原片包**，不是已经语音识别、抽帧、OCR 的 AI 资料包。

## 推荐使用方式

1. 先读 `00_先看这里.md`、`manifest.json`、`02_时间轴与清单/分段清单.csv`，了解分段、断档和重叠。
2. 需要理解内容时，**不要把 {human_size(manifest['total_video_bytes'])} 的原片直接上传给模型**。用 VideoDesk 的“AI 看懂视频”功能生成 `AI资料包`：它会输出完整台词、带编号的画面、时间索引和缺口说明。
3. 若只需要快速定位，可先看 `01_主回放` 的对应时间段，再让 VideoDesk 生成该时间段的 AI 资料包。
4. `99_备用与重叠` 只用于核对，不建议作为主素材重复上传。

## 已知边界

- 本包未做语音识别，因此没有 `完整台词.txt`。
- 本包没有抽帧、OCR 或 AI 摘要；不要把它当作“AI 已读懂”的证据。
- 画面与音频均为原始手机录制，未重新编码；播放器兼容性取决于原片编码（H.264/AAC）。
"""
    (package / "给AI的阅读说明.md").write_text(ai_note, encoding="utf-8")

    # Quick index text for the room list
    index = f"""# {title}

- 包目录：`{package}`
- 原始：{len(rows)} 段 / {fmt_duration(total_duration)} / {human_size(manifest['total_video_bytes'])}
- 推荐回放：{len(main)} 段 / {fmt_duration(main_duration)}
- 重叠/备用：{len(archive)} 段
- 打开：`打开回放.html`
"""
    (package / "目录索引.txt").write_text(index, encoding="utf-8")
    return {"package": str(package), "manifest": manifest, "main": main, "archive": archive}


def main():
    rooms = {
        "胡说老王": "20261125-26_胡说老王_直播回放包",
        "一世芳华": "20261125-26_一世芳华_直播回放包",
    }
    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    results = []
    for room, title in rooms.items():
        room_dir = SOURCE_ROOT / room
        if not room_dir.is_dir():
            print(f"跳过：找不到 {room_dir}")
            continue
        rows = load_segments(room_dir)
        if not rows:
            print(f"跳过：{room} 没有可用分段")
            continue
        print(f"开始：{room}，{len(rows)} 段")
        result = build(room, title, rows)
        results.append({"room": room, **result})
        m = result["manifest"]
        print(f"完成：{result['package']} | 推荐 {m['main_count']} 段 / {fmt_duration(m['recommended_duration_seconds'])} | 备用 {m['archive_count']} 段")
    summary = {
        "schema": "videodesk.replay-package-set.v1",
        "created": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_root": str(SOURCE_ROOT),
        "output_root": str(OUTPUT_ROOT),
        "packages": [{"room": r["room"], "path": r["package"], "manifest": r["manifest"]} for r in results],
        "notes": [
            "视频默认硬链接，移动包时请整包移动",
            "本包是回放原片包，不是 AI 资料包",
            "重叠段保留在 99_备用与重叠，不删除",
        ],
    }
    (OUTPUT_ROOT / "直播回放包索引.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    (OUTPUT_ROOT / "00_两个包怎么用.md").write_text(
        "# 两个直播回放包\n\n"
        "每个 room 文件夹都可独立播放、独立交接。\n\n"
        + "\n".join(f"- **{r['room']}**：`{r['package']}`，推荐 {fmt_duration(r['manifest']['recommended_duration_seconds'])}，原始 {human_size(r['manifest']['total_video_bytes'])}" for r in results)
        + "\n\n播放：打开各包内的 `打开回放.html`。\n\n注意：这是回放原片包，不是 AI 资料包；需要台词/抽帧/OCR 请用 VideoDesk 的“AI 看懂视频”。\n",
        encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
