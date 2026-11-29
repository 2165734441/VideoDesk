"""画面分析：清晰度 / 噪点 / 重复帧 / 场景切换 + 参数推荐。

桌面画质页和网页画质页共用，避免两边给出不同结论。
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".jfif",
             ".avif", ".heic", ".heif", ".psd"}
ANIM_EXT = {".gif", ".apng", ".webp"}
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".wmv", ".flv", ".m4v",
             ".mpg", ".mpeg", ".ts", ".3gp"}

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def recommend(width: int, height: int, sharp: float, noise: float, anime: bool = False) -> dict:
    pixels = max(1, width * height)
    if sharp < 40:
        level = "偏低"
    elif sharp < 120:
        level = "一般"
    else:
        level = "清晰"
    if anime:
        engine, model, scale, denoise = "Real-CUGAN", "models-se", 2, min(3, max(0, int(noise // 8)))
        reason = "检测到线条/大面积色块，优先动漫模型"
    elif noise >= 18:
        engine, model, scale, denoise = "SRMD", "models-srmd", 2, min(10, max(3, int(noise // 3)))
        reason = "噪点明显，先用 SRMD 降噪再放大"
    elif pixels <= 1280 * 720:
        engine, model, scale, denoise = "Real-ESRGAN", "realesrgan-x4plus", 2, 0
        reason = "低分辨率写实图，Real-ESRGAN 2x 通用模型"
    else:
        engine, model, scale, denoise = "Real-ESRGAN", "realesrgan-x4plus", 2, 1
        reason = "分辨率已较高，2x 轻降噪即可"
    return {
        "engine": engine, "model": model, "scale": scale, "noise": denoise,
        "preset": f"{engine} · {model} · {scale}x · 降噪 {denoise}",
        "reason": reason, "sharpness_level": level,
    }


def image_metrics(im) -> dict:
    import numpy as np
    from PIL import Image as _Image
    g = im.convert("L")
    arr = np.asarray(g, dtype=np.float32)
    h, w = arr.shape[:2]
    if max(h, w) > 640:
        ratio = 640.0 / max(h, w)
        arr = np.asarray(g.resize((max(1, int(w * ratio)), max(1, int(h * ratio))), _Image.LANCZOS), dtype=np.float32)
    laplace = (
        -4 * arr
        + np.roll(arr, 1, 0) + np.roll(arr, -1, 0)
        + np.roll(arr, 1, 1) + np.roll(arr, -1, 1)
    )[1:-1, 1:-1]
    sharp = float(laplace.var())
    pad = np.pad(arr, 1, mode="edge")
    blur = sum(pad[i:i + arr.shape[0], j:j + arr.shape[1]] for i in range(3) for j in range(3)) / 9.0
    noise = float(np.mean(np.abs(arr - blur)))
    return {
        "width": int(w), "height": int(h),
        "brightness": round(float(arr.mean()), 1),
        "contrast": round(float(arr.std()), 1),
        "sharpness": round(sharp, 1),
        "noise": round(noise, 2),
    }


def analyze_image(p: Path) -> dict:
    from PIL import Image
    with Image.open(p) as im:
        im.load()
        metrics = image_metrics(im)
        alpha = None
        if im.mode in ("RGBA", "LA"):
            a = im.getchannel("A")
            alpha = round(sum(a.getdata()) / (255.0 * max(1, a.size[0] * a.size[1])) * 100, 1)
    rec = recommend(metrics["width"], metrics["height"], metrics["sharpness"], metrics["noise"])
    return {"kind": "image", "path": str(p), "name": p.name, **metrics, "alpha_coverage": alpha, "recommend": rec}


def analyze_anim(p: Path) -> dict:
    from PIL import Image, ImageSequence
    frames, durations = [], []
    with Image.open(p) as im:
        for fr in ImageSequence.Iterator(im):
            frames.append(fr.convert("RGB").copy())
            durations.append(int(fr.info.get("duration", 100)))
            if len(frames) >= 40:
                break
    metrics = image_metrics(frames[0]) if frames else {"width": 0, "height": 0, "sharpness": 0, "noise": 0, "brightness": 0, "contrast": 0}
    dup = 0
    for i in range(1, len(frames)):
        a = frames[i - 1].resize((32, 32)).convert("L")
        b = frames[i].resize((32, 32)).convert("L")
        diff = sum(abs(x - y) for x, y in zip(a.getdata(), b.getdata())) / 1024
        if diff < 2:
            dup += 1
    rec = recommend(metrics.get("width", 0), metrics.get("height", 0),
                    metrics.get("sharpness", 0), metrics.get("noise", 0))
    return {"kind": "gif", "path": str(p), "name": p.name, **metrics,
            "frames": len(frames), "fps": round(1000 / max(20, sum(durations) / max(1, len(durations))), 2),
            "duplicate_frames": dup, "recommend": rec}


def probe_video(ffmpeg: Path, p: Path) -> dict:
    ffprobe = ffmpeg.with_name("ffprobe.exe")
    exe = ffprobe if ffprobe.exists() else ffmpeg
    if ffprobe.exists():
        cmd = [str(exe), "-hide_banner", "-show_entries",
               "stream=width,height,r_frame_rate,duration,codec_name",
               "-show_entries", "format=duration", "-of", "json", str(p)]
    else:
        cmd = [str(exe), "-hide_banner", "-i", str(p)]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="ignore",
                             timeout=20, creationflags=CREATE_NO_WINDOW)
        if ffprobe.exists() and out.stdout.strip().startswith("{"):
            data = json.loads(out.stdout)
            stream = next((s for s in data.get("streams", []) if s.get("width")), {})
            rate = str(stream.get("r_frame_rate", "0/1"))
            try:
                num, den = rate.split("/")
                fps = float(num) / max(1.0, float(den))
            except Exception:
                fps = 0.0
            return {"width": int(stream.get("width") or 0), "height": int(stream.get("height") or 0),
                    "fps": round(fps, 2), "duration": round(float(data.get("format", {}).get("duration") or 0), 2),
                    "codec": stream.get("codec_name", "")}
        txt = out.stderr or ""
        m = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", txt)
        dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0
        m2 = re.search(r"(\d+(?:\.\d+)?)\s*fps", txt)
        m3 = re.search(r",\s(\d{2,5})x(\d{2,5})", txt)
        return {"width": int(m3.group(1)) if m3 else 0, "height": int(m3.group(2)) if m3 else 0,
                "fps": round(float(m2.group(1)), 2) if m2 else 0, "duration": round(dur, 2), "codec": ""}
    except Exception:
        return {"width": 0, "height": 0, "fps": 0, "duration": 0, "codec": ""}


def analyze_video(p: Path, samples: int, ffmpeg: Path) -> dict:
    from PIL import Image
    info = probe_video(ffmpeg, p)
    dur = float(info.get("duration") or 0)
    tmp = Path(tempfile.mkdtemp(prefix="vd_qanalyze_"))
    stats = []
    try:
        n = max(1, int(samples))
        offsets = [max(0.05, dur * (i + 1) / (n + 1)) for i in range(n)] if dur > 0 else [0]
        for idx, t in enumerate(offsets):
            out = tmp / f"{idx}.png"
            subprocess.run([str(ffmpeg), "-hide_banner", "-loglevel", "error", "-y",
                            "-ss", f"{t:.3f}", "-i", str(p), "-frames:v", "1", "-vf", "scale=640:-1",
                            str(out)], capture_output=True, timeout=30, creationflags=CREATE_NO_WINDOW)
            if out.exists():
                with Image.open(out) as im:
                    stats.append(image_metrics(im))
        scene = 0
        prev = None
        for s in stats:
            if prev is not None and abs(s["brightness"] - prev["brightness"]) > 35:
                scene += 1
            prev = s
        avg_sharp = sum(s["sharpness"] for s in stats) / max(1, len(stats))
        avg_noise = sum(s["noise"] for s in stats) / max(1, len(stats))
        rec = recommend(info.get("width") or 0, info.get("height") or 0, avg_sharp, avg_noise)
        return {"kind": "video", "path": str(p), "name": p.name, **info,
                "samples": len(stats), "sharpness": round(avg_sharp, 1), "noise": round(avg_noise, 2),
                "scene_changes": scene, "recommend": rec}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def analyze_file(p: Path, samples: int, ffmpeg: Path) -> dict:
    ext = p.suffix.lower()
    if ext in VIDEO_EXT:
        return analyze_video(p, samples, ffmpeg)
    if ext in ANIM_EXT:
        return analyze_anim(p)
    return analyze_image(p)
