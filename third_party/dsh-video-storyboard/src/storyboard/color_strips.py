#!/usr/bin/env python3
"""按目标颜色逐帧定位硬字幕并裁成条带。

用法：
  python color_strips.py #RRGGBB strip_width fallback_y0 fallback_y1 outdir image...
输出：JSON {"ok": true, "boxes": [[x,y,w,h] | null, ...]}
坐标均为 0–1 归一化。找不到目标颜色时用 fallback_y0/fallback_y1 全宽裁切。
"""
import json
import os
import sys

try:
    from PIL import Image
    import numpy as np
except Exception as exc:  # pragma: no cover - environment probe
    print(json.dumps({"ok": False, "error": f"missing PIL/numpy: {exc}"}, ensure_ascii=False))
    raise SystemExit(0)


def parse_color(text):
    text = (text or "").strip().lstrip("#")
    if len(text) != 6:
        raise ValueError("color must be #RRGGBB")
    return tuple(int(text[i:i + 2], 16) for i in (0, 2, 4))


def detect_box(im, rgb):
    """Return normalized (x, y, w, h) or None.

    Heuristics:
      * exact-ish color mask with per-channel tolerance;
      * group contiguous rows whose mask count is meaningful;
      * reject tall groups (background) and very narrow groups;
      * prefer lower half, compact rows and denser text.
    """
    arr = np.asarray(im.convert("RGB")).astype(np.int16)
    h, w = arr.shape[:2]
    target = np.array(rgb, dtype=np.int16)
    # per-channel tolerance; anti-aliased subtitles are usually within 30–55.
    mask = (np.abs(arr - target).max(axis=2) <= 58)
    if mask.sum() < max(12, w * h * 0.00005):
        return None
    rows = mask.sum(axis=1)
    threshold = max(4, int(w * 0.004))
    groups = []
    start = None
    last = None
    for y, count in enumerate(rows):
        if count >= threshold:
            if start is None:
                start = y
            last = y
        elif start is not None and last is not None and y - last > 3:
            groups.append((start, last + 1))
            start = None
    if start is not None:
        groups.append((start, (last if last is not None else h - 1) + 1))

    best = None
    best_score = -1.0
    for y0, y1 in groups:
        # merge one-row holes: keep groups at least 4 px tall
        if y1 - y0 < 4:
            continue
        band_mask = mask[y0:y1]
        xs = np.where(band_mask.any(axis=0))[0]
        if not len(xs):
            continue
        x0, x1 = int(xs[0]), int(xs[-1]) + 1
        bw, bh = x1 - x0, y1 - y0
        if bw < max(24, int(w * 0.06)) or bh > h * 0.38:
            continue
        density = float(band_mask.sum()) / max(1, bw * bh)
        if density < 0.006:
            continue
        # subtitle text is usually a compact horizontal band in the lower or upper area.
        score = bw / w * 1.7 + min(density, 0.35) * 2.2 + (0.45 if (y0 + y1) / 2 > h * 0.5 else 0.1)
        score -= (bh / h) * 0.9
        if score > best_score:
            best_score = score
            best = (x0, y0, x1, y1)

    if best is None:
        return None
    x0, y0, x1, y1 = best
    pad_y = max(2, int((y1 - y0) * 0.14))
    pad_x = max(2, int((x1 - x0) * 0.035))
    x0 = max(0, x0 - pad_x)
    x1 = min(w, x1 + pad_x)
    y0 = max(0, y0 - pad_y)
    y1 = min(h, y1 + pad_y)
    return (x0 / w, y0 / h, (x1 - x0) / w, (y1 - y0) / h)


def crop_and_save(im, box, out_path, width):
    if box:
        x, y, w, h = box
        px0, py0 = int(x * im.width), int(y * im.height)
        px1, py1 = int((x + w) * im.width), int((y + h) * im.height)
        crop = im.crop((px0, py0, px1, py1))
    else:
        crop = im
    if crop.width < 2 or crop.height < 2:
        return
    if crop.width != width:
        height = max(2, int(round(crop.height * width / crop.width)))
        crop = crop.resize((width, height), Image.Resampling.LANCZOS)
    crop.save(out_path, "PNG", optimize=True)


def main():
    if len(sys.argv) < 7:
        print(json.dumps({"ok": False, "error": "usage"}))
        return
    color = parse_color(sys.argv[1])
    width = int(sys.argv[2])
    fallback = (float(sys.argv[3]), float(sys.argv[4]))
    outdir = sys.argv[5]
    os.makedirs(outdir, exist_ok=True)
    images = sys.argv[6:]
    boxes = []
    for i, path in enumerate(images):
        box = None
        try:
            im = Image.open(path).convert("RGB")
            box = detect_box(im, color)
            if box is None:
                # fallback: full width, requested y band
                box = (0.0, fallback[0], 1.0, max(0.01, fallback[1] - fallback[0]))
            out_path = os.path.join(outdir, f"s{i:03d}.png")
            crop_and_save(im, box, out_path, width)
            boxes.append(list(box))
        except Exception:
            # write a dark 1-px placeholder so the parent can still report the frame
            try:
                Image.new("RGB", (width, 12), (12, 18, 22)).save(os.path.join(outdir, f"s{i:03d}.png"))
            except Exception:
                pass
            boxes.append(None)
    print(json.dumps({"ok": True, "boxes": boxes}, ensure_ascii=False))


if __name__ == "__main__":
    main()
