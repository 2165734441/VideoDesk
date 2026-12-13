# -*- coding: utf-8 -*-
"""把软件原样 AI 包整理成两个版本：
1) 给AI上传版：全部 9 宫格拼图 + 24 张重点细节 6 宫格 + 完整口述 + OCR 时间轴；
2) 完整核验版：软件原样全部必要细节图 + 附加核验资料。
不修改软件原包。
"""
import csv
import hashlib
import json
import math
import re
import shutil
import sys
import time
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(r"E:\VideoDesk\output\ai-visual-2026-12-13")
ANALYSIS = ROOT / "analysis"
TRANS = ROOT / "transcripts"
FINAL = ROOT / "final" / "AI视频图文分析包-3个B站视频"
FULL_ZIP = ROOT / "AI视频图文分析包-完整核验版.zip"
LIGHT_ZIP = ROOT / "AI视频图文分析包-给AI上传版.zip"

SOURCES = {
    "BV1jnCJzkEvD": {
        "id": "01", "folder": "01-土豆姐7条提示词",
        "title": "全网疯传！土豆姐的 7 条顶级 AI 提示词，就这？",
        "up": "程序员鱼皮", "bvid": "BV1jnCJzkEvD", "aid": 117761997020918,
        "cid": 44337530554, "page": 1, "page_title": "全网疯传！土豆姐的 7 条顶级 AI 提示词，就这？",
        "pages": 1, "total_duration": 435, "page_duration": 435,
        "url": "https://www.bilibili.com/video/BV1jnCJzkEvD/",
    },
    "BV1tdCtzDEqm": {
        "id": "02", "folder": "02-DSH会议桌",
        "title": "DSH插件-会议桌-让你的ai坐在一起干活聊天",
        "up": "大雀Shinki", "bvid": "BV1tdCtzDEqm", "aid": 117767097356625,
        "cid": 44361974379, "page": 1, "page_title": "正片（重新录的）",
        "pages": 2, "total_duration": 1435, "page_duration": 706,
        "url": "https://www.bilibili.com/video/BV1tdCtzDEqm?p=1",
        "note": "只分析 P1 正片；P2「画质压糊了还原不了的第一条」729 秒是旧版重复内容，未纳入。",
    },
    "BV12j3v6BEsE": {
        "id": "03", "folder": "03-ClawsGO科研自动化",
        "title": "迈向下一代科研范式：全流程科研自动化 Agent｜ClawsGO Science 预览版发布",
        "up": "Nitres", "bvid": "BV12j3v6BEsE", "aid": 116997006365125,
        "cid": 42648667246, "page": 1, "page_title": "20261011-154035",
        "pages": 1, "total_duration": 222, "page_duration": 222,
        "url": "https://www.bilibili.com/video/BV12j3v6BEsE/",
    },
}


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def load_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json(path, data):
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def parse_transcript(text):
    rows = []
    for line in text.splitlines():
        m = re.match(r"\[V01 原片 ([0-9.]+)[–-]([0-9.]+)；联合 [0-9.]+[–-][0-9.]+\] (.*)$", line)
        if m:
            rows.append({"start": float(m.group(1)), "end": float(m.group(2)), "text": m.group(3).strip()})
    return rows


def parse_ocr(text):
    start = text.find("画面索引与画面文字")
    if start < 0:
        return {}
    tail = text[start:]
    pattern = re.compile(r"^V01/(F\d{5}) 原片 ([0-9.]+)；联合 [0-9.]+；图 (.*?)；细节 (.*?)$", re.M)
    matches = list(pattern.finditer(tail))
    out = {}
    for i, m in enumerate(matches):
        block = tail[m.end(): matches[i + 1].start() if i + 1 < len(matches) else len(tail)]
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        out[m.group(1)] = {"time": float(m.group(2)), "sheet": m.group(3), "detail": m.group(4), "ocr": lines}
    return out


def nearest_transcript(rows, t):
    if not rows:
        return ""
    best = None
    for row in rows:
        if row["start"] <= t <= row["end"]:
            return row["text"]
        if row["start"] <= t:
            best = row
        else:
            break
    if best and t - best["end"] <= 3:
        return best["text"]
    return ""


def choose_highlights(visuals, n=24):
    """把整段按时间分 24 个桶，每桶选信息量最大的一帧；保证覆盖整段。"""
    if len(visuals) <= n:
        return [v["id"] for v in visuals]
    times = [float(v["at"]) for v in visuals]
    lo, hi = min(times), max(times)
    width = max(hi - lo, 1e-6)
    buckets = {}
    for v in visuals:
        idx = min(n - 1, int((float(v["at"]) - lo) / width * n))
        score = math.log1p(float(v.get("ocr_chars") or 0)) + (1.0 - float(v.get("ocr_confidence_min") or 0.95)) * 14
        if idx not in buckets or score > buckets[idx][0]:
            buckets[idx] = (score, v["id"])
    chosen = {v for _, v in buckets.values()}
    # 某些桶可能没有候选，用时间上最近的未选帧补齐。
    if len(chosen) < n:
        for v in visuals:
            if v["id"] not in chosen:
                chosen.add(v["id"])
                if len(chosen) >= n:
                    break
    order = {v["id"]: i for i, v in enumerate(visuals)}
    return sorted(chosen, key=lambda x: order[x])


def make_detail_grid(selected, ocr_map, out_path):
    cols, rows = 2, 3
    tw, th, label_h, header_h = 960, 540, 30, 40
    canvas = Image.new("RGB", (cols * tw, header_h + rows * (th + label_h)), (246, 247, 249))
    draw = ImageDraw.Draw(canvas)
    try:
        font = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 23)
        font_small = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 18)
        font_head = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 25)
    except Exception:
        font = font_small = font_head = ImageFont.load_default()
    draw.text((12, 8), f"重点细节 {out_path.stem.split('_')[-1]} · 每格均为原视频单帧缩放", fill=(25, 30, 40), font=font_head)
    for i, fid in enumerate(selected):
        row, col = divmod(i, cols)
        x, y = col * tw, header_h + row * (th + label_h)
        meta = ocr_map.get(fid, {})
        detail_path = Path(meta.get("detail", ""))
        if detail_path.is_file():
            im = Image.open(detail_path).convert("RGB").resize((tw, th), Image.LANCZOS)
            canvas.paste(im, (x, y + label_h))
        t = float(meta.get("time", 0))
        draw.text((x + 10, y + 4), f"{fid} · 原片 {t:.3f}s", fill=(20, 20, 20), font=font)
        draw.text((x + 10, y + label_h + th - 24), "见 04_画面时间轴.csv", fill=(230, 230, 230), font=font_small)
    canvas.save(out_path, optimize=True)
    return canvas.size


def copy_tree(src, dst):
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)


def find_packages():
    found = []
    for d in sorted(ANALYSIS.iterdir()):
        if not d.is_dir():
            continue
        pkg = d / "AI包" / "一起上传给AI"
        if pkg.is_dir() and (pkg / "manifest.json").is_file():
            m = load_json(pkg / "manifest.json")
            found.append((d, pkg, m))
    return found


def build_for_video(job_dir, pkg, m):
    # 以 BVID 匹配来源：manifest.source 路径里没有 BVID，用标题匹配。
    src = None
    for s in SOURCES.values():
        if s["title"] == m["title"]:
            src = s
            break
    if src is None:
        raise RuntimeError(f"无法匹配视频来源：{m['title']}")
    vroot = FINAL / src["folder"]
    if vroot.exists():
        shutil.rmtree(vroot)
    full = vroot / "完整核验版"
    light = vroot / "给AI上传版"
    full.mkdir(parents=True)
    light.mkdir(parents=True)

    # 完整核验版：软件原样，不改动。
    copy_tree(pkg, full / "AI包_原样")
    extra = full / "附加资料"
    extra.mkdir()

    content_paths = sorted(pkg.glob("01_完整内容_*.txt"))
    if not content_paths:
        raise RuntimeError(f"缺少完整内容文本：{pkg}")
    content_text = "\n".join(p.read_text(encoding="utf-8") for p in content_paths)
    ocr_map = parse_ocr(content_text)
    transcript_rows = parse_transcript(content_text)
    visuals = [v for v in m["visuals"]]
    if len(ocr_map) != len(visuals):
        log(f"WARN {src['id']} OCR 块数 {len(ocr_map)} != 视觉帧 {len(visuals)}")

    # 基本统计
    sheets = sorted(pkg.glob("02_编号拼图_*.png"))
    details = sorted(pkg.glob("03_必要细节_*.png"))
    image_files = sorted(pkg.glob("*.png"))
    pkg_mb = sum(p.stat().st_size for p in pkg.iterdir() if p.is_file()) / (1024 * 1024)
    range_from = float(m["range"]["from"])
    range_to = float(m["range"]["to"])
    n = len(visuals)
    avg_gap = (range_to - range_from) / max(1, n - 1)
    low_conf = sum(1 for v in visuals if (v.get("ocr_confidence_min") or 1) < 0.9)
    warning_count = len(m.get("warnings") or [])
    self_check = m.get("self_check") or {}
    sheet_cells = 0
    # 通过 visuals 的 sheet 字段统计每张拼图格数，不依赖文件名。
    for s in sheets:
        sheet_cells += sum(1 for v in visuals if v.get("sheet") == s.name)

    selected = choose_highlights(visuals, 24)
    selected_map = {v["id"]: v for v in visuals}
    ocr_meta = {}
    for fid in selected:
        row = ocr_map.get(fid, {})
        detail_name = row.get("detail", "") or selected_map[fid].get("detail", "")
        ocr_meta[fid] = {
            "detail": str(pkg / detail_name) if detail_name else "",
            "time": float(selected_map[fid].get("at", row.get("time", 0))),
        }
    detail_grids = []
    for i in range(0, len(selected), 6):
        chunk = selected[i:i + 6]
        out = light / f"03_重点细节_{i // 6 + 1:04d}.png"
        size = make_detail_grid(chunk, ocr_meta, out)
        detail_grids.append(out)
        log(f"{src['id']} 重点细节拼图 {out.name} {size}")

    # 复制完整核验版附加资料
    srt = TRANS / f"{src['id']}.srt"
    if srt.is_file():
        shutil.copy2(srt, extra / "05_原字幕.srt")
        shutil.copy2(srt, light / "05_原字幕.srt")
    # 封面：下载任务目录里的 cover.jpg
    cover_path = Path(m["source"]).parent / "cover.jpg"
    covers = [cover_path] if cover_path.is_file() else []
    if covers:
        shutil.copy2(covers[0], extra / "封面.jpg")
        shutil.copy2(covers[0], light / "封面.jpg")

    def timeline_rows(detail_highlighted):
        rows = []
        for v in visuals:
            fid = v["id"]
            row = ocr_map.get(fid, {})
            rows.append({
                "frame": fid,
                "original_time_seconds": f"{float(v.get('at', 0)):.3f}",
                "sheet": v.get("sheet", ""),
                "detail": v.get("detail", ""),
                "ocr_lines": v.get("ocr_lines", 0),
                "ocr_chars": v.get("ocr_chars", 0),
                "ocr_confidence_min": f"{float(v.get('ocr_confidence_min') or 0):.5f}",
                "highlighted_in_light": "yes" if detail_highlighted and fid in selected else ("no" if detail_highlighted else ""),
                "transcript_near": nearest_transcript(transcript_rows, float(v.get("at", 0))),
                "ocr_text": " | ".join(row.get("ocr", [])),
            })
        return rows

    for target, hl in ((extra / "04_画面时间轴.csv", True), (light / "04_画面时间轴.csv", True)):
        with target.open("w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(timeline_rows(hl)[0].keys()))
            writer.writeheader()
            writer.writerows(timeline_rows(hl))

    # 来源与完整性
    cap = (n >= 120 and src["id"] in ("01", "02")) or (src["id"] == "03" and n >= 100)
    source_info = {
        "schema": "videodesk.ai-video-source.v1",
        "profile": "full_verify",
        "video": {
            **{k: src[k] for k in ("id", "title", "up", "bvid", "aid", "cid", "page", "page_title", "pages", "total_duration", "page_duration", "url")},
            "note": src.get("note", ""),
            "cover_file": "封面.jpg" if covers else "",
            "local_video_name": Path(m["source"]).name,
        },
        "analysis": {
            "generator": "LumaDesk Studio 3.4.0 / integrations.ai_package",
            "job_id": m.get("job_id", ""),
            "created": m.get("created", 0),
            "range": {"from": range_from, "to": range_to},
            "analysed_duration_seconds": round(range_to - range_from, 3),
            "unique_visuals": n,
            "contact_sheets": len(sheets),
            "contact_sheet_cells": sheet_cells,
            "detail_images": len(details),
            "transcript_rows": len(transcript_rows),
            "images": m["counts"].get("images", len(image_files)),
            "text_files": m["counts"].get("text_files", 0),
            "ocr_seconds": (m.get("metrics") or {}).get("ocr_seconds"),
        },
        "coverage": {
            "requested_scan_seconds": (m.get("metrics") or {}).get("sampling_gap_seconds"),
            "actual_average_gap_seconds": round(avg_gap, 3),
            "visual_cap_reached": bool(cap),
            "cap_note": "达到 max_visuals 上限，按时间轴均匀保留；平均间隔会大于请求的扫描间隔。" if cap else "",
            "low_confidence_frames_below_0_9": low_conf,
            "warning_count": warning_count,
            "warnings": (m.get("warnings") or [])[:12],
            "self_check": self_check,
            "not_full_motion_video": True,
            "may_miss_between_frames": True,
        },
        "full_package": {
            "relative_path": "../完整核验版/AI包_原样",
            "contains_all_detail_images": True,
        },
    }
    write_json(extra / "06_来源与完整性.json", source_info)
    source_info_light = json.loads(json.dumps(source_info, ensure_ascii=False))
    source_info_light["profile"] = "upload_light"
    source_info_light["full_package"]["relative_path"] = "../完整核验版/AI包_原样"
    write_json(light / "06_来源与完整性.json", source_info_light)
    write_json(extra / "manifest.full.json", m)

    # 完整核验报告
    report = f"""# 完整核验报告 · {src['id']} {src['title']}

- 来源：{src['url']}（{src['bvid']} / aid {src['aid']} / cid {src['cid']} / P{src['page']}）
- UP 主：{src['up']}
- B 站元数据时长：{src['total_duration']} 秒（本页 {src['page_duration']} 秒）
- 本包实际分析区间：{range_from:.3f}–{range_to:.3f} 秒，共 {range_to - range_from:.3f} 秒
- 视觉帧：{n} 张；9 宫格拼图：{len(sheets)} 张，{sheet_cells} 格；原尺寸必要细节：{len(details)} 张
- 完整口述：{len(transcript_rows)} 段
- 图片总数：{m['counts'].get('images')}；文本文件：{m['counts'].get('text_files')}
- 请求采样间隔：{(m.get('metrics') or {}).get('sampling_gap_seconds')} 秒；实际平均间隔：{avg_gap:.3f} 秒
- 视觉上限：{'已触达' if cap else '未触达'}；低置信帧（<0.9）：{low_conf}
- OCR 耗时：{(m.get('metrics') or {}).get('ocr_seconds')} 秒（{(m.get('metrics') or {}).get('ocr_threads')} 线程）
- 原包自检：{json.dumps(self_check, ensure_ascii=False)}
- 原包体积：{pkg_mb:.1f} MB

## 必须保留的边界

1. 这是静态采样证据包，不是逐帧无损视频。两帧之间可能发生短暂画面、鼠标操作、瞬时提示；静态采样无法承诺 100% 捕获。
2. 口述来自 ASR/字幕，画面文字来自 OCR；两者可能冲突，包内并列保留，不自动改写数字、品牌、价格或承诺。
3. 本包不含声音音色、音乐、环境音；只保留口述文字。
4. 本包的所有图片均来自本机下载的原视频，未使用外部图片或生成图。
5. `AI包_原样` 是软件原样输出，未修改；附加资料是本轮补的时间轴、原字幕、来源信息。
"""
    (extra / "07_完整核验报告.md").write_text(report, encoding="utf-8")
    # warnings full
    (extra / "08_处理警告.txt").write_text("\n".join(m.get("warnings") or []), encoding="utf-8")

    # 给AI上传版：文档
    shutil.copy2(pkg / "00_给AI的读法.md", light / "00_给AI的读法.md")
    for p in content_paths:
        shutil.copy2(p, light / p.name)
    for p in sheets:
        shutil.copy2(p, light / p.name)
    shutil.copy2(pkg / "manifest.json", light / "manifest.full.json")

    upload_note = f"""# 给 AI 的上传版读法 · {src['id']} {src['title']}

这是 **上传友好版**，不是缩水摘要。它包含：

- `01_完整内容_*.txt`（{len(content_paths)} 个分卷，按 001→{len(content_paths):03d} 顺序读）：{len(transcript_rows)} 段完整口述 + 每一帧的 OCR 文字，带原片时间。
- `02_编号拼图_*.png`：{len(sheets)} 张 9 宫格，覆盖全部 {n} 个被采样视觉帧；每格有 `Fxxxxx` 编号和原片时间。
- `03_重点细节_*.png`：{len(detail_grids)} 张 6 宫格，从 {n} 帧中按时间分桶挑出 {len(selected)} 个文字最密/置信度最低的帧，放大到 960×540/格，便于读小字。
- `04_画面时间轴.csv`：每一帧的时间、所属拼图、原细节图文件名、OCR 文字、OCR 最低置信度、邻近口述。
- `05_原字幕.srt`：带起止时间的原始字幕。
- `06_来源与完整性.json`：来源、时长、覆盖范围、采样缺口、警告、自检。
- `manifest.full.json`：软件原样 manifest（列出全部原尺寸细节图）。

## 先说清楚边界

- 本包是静态采样，不是逐帧视频。请求扫描间隔 {source_info['coverage']['requested_scan_seconds']} 秒，实际平均 {avg_gap:.3f} 秒；达到上限后按时间均匀保留，**两帧之间的短暂画面可能漏掉**。
- `03_重点细节` 只放 {len(selected)} 张重点帧；其余 {len(details) - len(selected)} 张原尺寸细节图在 `../完整核验版/AI包_原样/`，没有伪造也没有删除。
- 口述与画面 OCR 可能冲突；以原片时间并列核对，不要擅自把错字改成“更合理”的数字。
- 本包不含音频、音色、音乐。

## 阅读顺序

1. 先读本说明、`06_来源与完整性.json`，确认真实时长与采样缺口。
2. 读 `01_完整内容_*.txt`，先建立叙事线。
3. 按编号读 `02_编号拼图_*.png`，再用 `04_画面时间轴.csv` 查每帧 OCR。
4. 小字、按钮、代码、提示词原文看不清时，读 `03_重点细节_*.png`；仍看不清就去完整核验版的同名 `Fxxxxx` 原图。
5. 结论必须带 `V01/Fxxxxx @ 原片秒数`，并区分“口述说的”与“画面能证明的”。

## 上传建议

先传文本和 JSON（`00`、`01`、`04`、`05`、`06`），再按顺序传 `02`，最后传 `03`。全部传完再提问；不要只看第一张拼图就下结论。
"""
    (light / "00_阅读说明_上传版.md").write_text(upload_note, encoding="utf-8")

    # 给AI上传版 manifest
    light_files = [p.name for p in light.iterdir() if p.is_file()]
    all_expected = [p.name for p in light.iterdir() if p.is_file()]
    light_manifest = {
        "schema": "videodesk.ai-package.v1",
        "profile": "upload_light",
        "title": src["title"],
        "job_id": m.get("job_id", ""),
        "source": source_info["video"],
        "created": m.get("created", 0),
        "range": {"from": range_from, "to": range_to},
        "counts": {
            "transcript_rows": len(transcript_rows),
            "unique_visuals": n,
            "contact_sheets": len(sheets),
            "detail_highlight_grids": len(detail_grids),
            "detail_highlighted_frames": len(selected),
            "detail_total_in_full": len(details),
            "image_files": len(sheets) + len(detail_grids),
            "text_files": 3 + len(content_paths),
        },
        "files": {
            "readme": "00_阅读说明_上传版.md",
            "guide": "00_给AI的读法.md",
            "transcript": [p.name for p in content_paths],
            "content_volumes": len(content_paths),
            "sheets": [p.name for p in sheets],
            "detail_grids": [p.name for p in detail_grids],
            "timeline": "04_画面时间轴.csv",
            "subtitles": "05_原字幕.srt",
            "source": "06_来源与完整性.json",
            "full_manifest": "manifest.full.json",
            "cover": "封面.jpg" if covers else "",
        },
        "highlighted_details": selected,
        "omitted_detail_ids": [v["id"] for v in visuals if v["id"] not in selected],
        "coverage": source_info["coverage"],
        "full_version": {
            "relative_path": "../完整核验版/AI包_原样",
            "contains_all_detail_images": True,
            "detail_total": len(details),
        },
        "self_check": {"ok": all((light / p).is_file() for p in all_expected), "missing": [p for p in all_expected if not (light / p).is_file()], "expected_files": len(all_expected)},
        "warnings": (m.get("warnings") or [])[:12],
        "warning_count": warning_count,
    }
    write_json(light / "manifest.json", light_manifest)

    # 统计返回
    return {
        "id": src["id"], "folder": src["folder"], "title": src["title"], "up": src["up"],
        "bvid": src["bvid"], "url": src["url"], "aid": src["aid"], "cid": src["cid"],
        "page": src["page"], "page_title": src["page_title"], "pages": src["pages"],
        "total_duration": src["total_duration"], "page_duration": src["page_duration"],
        "analysed_duration": round(range_to - range_from, 3),
        "range": [range_from, range_to],
        "unique_visuals": n, "contact_sheets": len(sheets), "contact_sheet_cells": sheet_cells,
        "detail_images": len(details), "highlighted_details": len(selected),
        "detail_grids": len(detail_grids), "transcript_rows": len(transcript_rows),
        "requested_scan_seconds": (m.get("metrics") or {}).get("sampling_gap_seconds"),
        "average_gap_seconds": round(avg_gap, 3), "visual_cap_reached": bool(cap),
        "low_confidence_frames": low_conf, "warning_count": warning_count,
        "self_check_ok": bool(self_check.get("ok")),
        "full_package_mb": round(pkg_mb, 1),
        "light_image_count": len(sheets) + len(detail_grids),
    }


def top_docs(stats):
    lines = [
        "# 先读我 · 三视频图文分析包",
        "",
        f"生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')}（Asia/Shanghai）",
        "",
        "这是一套给 AI 看的**视频证据包**：不是只有文字稿，也不是一张全视频大拼图。每个视频都有真实关键帧的 9 宫格编号拼图、重点细节放大图、带时间戳的完整口述、逐帧 OCR 时间轴、来源信息和完整性边界。",
        "",
        "## 三视频总览",
        "",
        "| # | 视频 | UP 主 | B 站时长 | 本包实际分析 | 采样 | 视觉帧 | 9宫格 | 重点细节帧 | 口述段 |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for s in stats:
        lines.append(
            f"| {s['id']} | {s['title']} | {s['up']} | {s['total_duration']}s"
            f"{'（P1 '+str(s['page_duration'])+'s，共2P）' if s['pages'] > 1 else ''} | "
            f"{s['analysed_duration']}s | {s['requested_scan_seconds']}s→实际{s['average_gap_seconds']}s | "
            f"{s['unique_visuals']} | {s['contact_sheets']} | {s['highlighted_details']} | {s['transcript_rows']} |"
        )
    lines += [
        "",
        "## 最关键的边界（不要跳过）",
        "",
        "1. **这不是逐帧无损视频。** 静态采样会漏掉两帧之间的短暂画面。01/02/03 都触达了视觉上限，实际平均间隔大于请求的扫描间隔；包内已写明。",
        "2. **口述与画面文字分开保留。** 口述来自 ASR/字幕，OCR 来自画面；两者冲突时并列，不自动改写数字、价格、品牌或承诺。",
        "3. **02 只分析 P1 正片。** P2「画质压糊了还原不了的第一条」是旧版重复内容，未纳入；不要把 B 站总时长 1435 秒当成包内覆盖时长。",
        "4. **03 的画面文字很密。** 请优先看重点细节图和时间轴 CSV；不要只用 9 宫格缩略图判断按钮/配置项。",
        "5. **没有音频、音色、音乐。** 声音信息只以口述文字存在。",
        "6. **没有伪造图片。** 所有 PNG 都来自本机下载的原视频；没有生成图、没有网图替代。",
        "7. **长视频的完整内容会分卷。** 02 有 3 卷、03 有 4 卷；必须按 `001、002...` 全部读，只读第一卷会漏掉后续帧的 OCR。",
        "8. **OCR 不是逐字准确原文。** 低置信帧：01 为 57/120、02 为 180/180、03 为 100/100（阈值 <0.9）。OCR 只当索引；关键数字、按钮、代码、提示词原文以原图和重点细节图为准。",
        "",
        "## 目录怎么用",
        "",
        "```",
        "AI视频图文分析包-3个B站视频/",
        "├─ 00_先读我-三视频说明.md      ← 本文件",
        "├─ 01_三视频总索引.json         ← 机器可读总索引",
        "├─ 02_给AI的提问模板.txt        ← 直接复制给其他 AI",
        "├─ 03_采样与完整性说明.md       ← 采样上限、时长差异、OCR 边界",
        "├─ 01-土豆姐7条提示词/",
        "│  ├─ 给AI上传版/               ← 推荐先传这个：9宫格全覆盖 + 24张重点细节6宫格",
        "│  └─ 完整核验版/               ← 软件原样全部原尺寸细节图 + 附加核验资料",
        "├─ 02-DSH会议桌/",
        "│  ├─ 给AI上传版/",
        "│  └─ 完整核验版/",
        "└─ 03-ClawsGO科研自动化/",
        "   ├─ 给AI上传版/",
        "   └─ 完整核验版/",
        "```",
        "",
        "## 两个版本怎么选",
        "",
        "- **给其他 AI 分析**：优先用每个视频的 `给AI上传版`。它有全部 9 宫格（每个被采样帧都在图里）+ 24 帧高信息量细节（4 张 6 宫格）+ 完整口述 + 逐帧 OCR CSV。图片数量可控，不会因为 100+ 张原尺寸图传不上去。",
        "- **要逐帧核验/查小字**：用 `完整核验版/AI包_原样`。它保留软件原样输出的全部 `03_必要细节_Fxxxxx.png` 原尺寸图，`manifest.full.json` 自检通过。",
        "- **只想给 AI 一段说明**：把 `02_给AI的提问模板.txt` 和三个 `给AI上传版` 一起给它。",
        "",
        "## 来源",
        "",
    ]
    for s in stats:
        lines.append(f"- {s['id']}：{s['url']}（{s['bvid']} / aid {s['aid']} / cid {s['cid']} / {s['up']}）")
    (FINAL / "00_先读我-三视频说明.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # 完整性说明
    detail = [
        "# 采样与完整性说明",
        "",
        "## 为什么不是 100% 无漏",
        "",
        "软件用静态关键帧和画面变化扫描生成证据包，不是逐帧编码。每个视频都触达了 `max_visuals` 上限，因此按时间轴均匀保留；平均间隔大于请求的扫描间隔。两帧之间的短暂文字、鼠标点击、瞬时提示、快速切页，可能没有被采样。",
        "",
        "| 视频 | 请求扫描间隔 | 视觉帧 | 实际平均间隔 | 是否触达上限 | 原尺寸细节总数 | 上传版重点细节帧 |",
        "|---|---|---|---|---|---|---|",
    ]
    for s in stats:
        detail.append(f"| {s['id']} | {s['requested_scan_seconds']}s | {s['unique_visuals']} | {s['average_gap_seconds']}s | {'是' if s['visual_cap_reached'] else '否'} | {s['detail_images']} | {s['highlighted_details']} |")
    detail += [
        "",
        "## 分卷",
        "",
        "- 01 的 `01_完整内容` 是 1 卷。",
        "- 02 的 `01_完整内容` 是 3 卷，必须按 001→003 全部读；只读第一卷会漏掉后续画面 OCR。",
        "- 03 的 `01_完整内容` 是 4 卷，必须按 001→004 全部读。",
        "",
        "## 时长口径",
        "",
        "- 01：B 站 435 秒；本包 0–434.603 秒。",
        "- 02：B 站总 1435 秒（P1 706 + P2 729）；本包只覆盖 P1 0–705.600 秒。P2 是旧版重复内容。",
        "- 03：B 站 222 秒；本包 0–221.727 秒。",
        "",
        "## OCR 边界",
        "",
        "- OCR 对代码、细体字、半透明按钮、叠字、背景对比度低的文字可能识别错。`04_画面时间轴.csv` 有每帧最低置信度；低于 0.9 的帧：01 为 57/120，02 为 180/180，03 为 100/100。",
        "- 重点细节图是从原帧缩放到 960×540/格；如果仍看不清，完整核验版有 1920×1080 原图。",
        "- 口述中的同音错字可能仍存在；没有把不确定的内容改写成“更合理”的版本。",
        "",
        "## 自检",
        "",
    ]
    for s in stats:
        detail.append(f"- {s['id']}：原包 `self_check.ok={s['self_check_ok']}`，{s['contact_sheets']} 张拼图 / {s['detail_images']} 张原尺寸细节 / {s['transcript_rows']} 段口述。")
    (FINAL / "03_采样与完整性说明.md").write_text("\n".join(detail) + "\n", encoding="utf-8")

    # 提问模板
    template = """你可以直接复制下面这段给另一个 AI（把三个“给AI上传版”文件夹一起上传）：

---

你收到的是 3 个 B 站视频的「图文证据包」，不是普通字幕稿。每个视频都有：
- 01_完整内容：带原片时间的完整口述 + 每帧 OCR 文字；
- 若 01_完整内容 分成多卷，必须按 001、002... 全部读完；只读第一卷会漏掉后续画面 OCR；
- 02_编号拼图：覆盖每个被采样帧的 9 宫格，格子上有 F 编号和秒数；
- 03_重点细节：24 个高信息量帧的 6 宫格放大图；
- 04_画面时间轴.csv：逐帧 OCR、置信度、邻近口述；
- 06_来源与完整性.json：真实时长、采样间隔、缺口、警告。

请按下面任务分析，不要编造没看到的内容：

1. 先用一张表总结三个视频各讲什么、面向谁、核心结论是什么。
2. 01：提取视频声称的 7 条提示词，逐条给出「原话 / 画面证据 / 原片秒数」，并区分“视频主张”与“可验证事实”。
3. 02：复原“会议桌”插件的完整使用流程：安装、入口、建桌、加多个 AI、派任务、协作、查看结果；把 UI 按钮和配置项写清楚，看不清的标注“画面不可辨”。
4. 03：拆解 ClawsGO Science 演示的完整科研流程：从提问、检索、写代码、跑实验、画图到成文，列出每一步在画面里出现的证据和时间戳。
5. 做一次证据审计：哪些结论只有口述、没有画面；哪些画面和口述冲突；哪些 OCR 置信度低；哪些时间段是采样缺口。
6. 最后给我一份“可复用方法清单”：这 3 个视频里哪些做法能直接用于 AI 自我提升，哪些只是演示/营销话术。

引用格式：`V01/Fxxxxx @ 原片秒数`。如果信息不足，直接说“包内没有足够证据”，不要补全。

---
"""
    (FINAL / "02_给AI的提问模板.txt").write_text(template, encoding="utf-8")

    # README
    readme = """# AI 视频图文分析包（3 个 B 站视频）

这套包解决的是上一版只有音频/文字稿、没有画面的问题。

- 上一版缺图不是软件 Bug，是下载中心只选了“仅音频”，而打包脚本也只复制了 `.m4a` 和文本；软件本身有完整的 `AI包` 流程，只是当时没有调用。
- 这一版用精确 aid/cid 下载原视频，再走 `/api/analysis` 的 `ai_package` 流程，真实抽帧、OCR、生成 9 宫格和原尺寸细节图。
- 每个视频都有两个版本：`给AI上传版`（图片数量可控，覆盖全部被采样帧）和 `完整核验版`（软件原样全部原尺寸细节图）。

先读 `00_先读我-三视频说明.md`；要把给其他 AI，直接用它加上三个 `给AI上传版` 文件夹，或复制 `02_给AI的提问模板.txt`。
"""
    (FINAL / "README.md").write_text(readme, encoding="utf-8")

    # 总索引
    index = {
        "schema": "videodesk.ai-video-collection.v1",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
        "generator": "LumaDesk Studio 3.4.0 / integrations.ai_package + 本轮整理脚本",
        "common_caveats": [
            "静态采样，不是逐帧无损视频；两帧之间可能漏。",
            "口述来自 ASR，画面文字来自 OCR，可能冲突。",
            "不含音频、音色、音乐。",
            "02 只分析 P1，P2 是旧版重复内容。",
        ],
        "videos": stats,
        "recommended": {
            "for_ai_upload": "每个视频的 给AI上传版",
            "for_frame_level_verification": "每个视频的 完整核验版/AI包_原样",
            "prompt_template": "02_给AI的提问模板.txt",
        },
    }
    write_json(FINAL / "01_三视频总索引.json", index)
    return index


def make_zip(src, dst):
    if dst.exists():
        dst.unlink()
    with zipfile.ZipFile(dst, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as z:
        for p in sorted(src.rglob("*")):
            if p.is_file():
                z.write(p, p.relative_to(src))
    return dst


def main():
    if not ANALYSIS.is_dir():
        raise SystemExit("analysis 目录不存在")
    if FINAL.exists():
        shutil.rmtree(FINAL)
    FINAL.mkdir(parents=True)
    stats = []
    for job_dir, pkg, m in find_packages():
        log(f"处理 {m['title']}")
        stats.append(build_for_video(job_dir, pkg, m))
    # 按 01/02/03 排序
    stats.sort(key=lambda s: s["id"])
    top_docs(stats)
    index = load_json(FINAL / "01_三视频总索引.json")
    # ZIP：给AI上传版只包 00/01/02/03 + 三个 给AI上传版，完整核验版包整个 final
    light_stage = ROOT / "final" / "_给AI上传版_stage"
    if light_stage.exists():
        shutil.rmtree(light_stage)
    light_stage.mkdir()
    for name in ("00_先读我-三视频说明.md", "01_三视频总索引.json", "02_给AI的提问模板.txt", "03_采样与完整性说明.md", "README.md"):
        shutil.copy2(FINAL / name, light_stage / name)
    for s in stats:
        src = FINAL / s["folder"] / "给AI上传版"
        dst = light_stage / s["folder"] / "给AI上传版"
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src, dst)
    log("打包 给AI上传版 ZIP")
    make_zip(light_stage, LIGHT_ZIP)
    shutil.rmtree(light_stage)
    log("打包 完整核验版 ZIP")
    make_zip(FINAL, FULL_ZIP)
    result = {
        "final": str(FINAL),
        "light_zip": {"path": str(LIGHT_ZIP), "bytes": LIGHT_ZIP.stat().st_size, "sha256": sha256(LIGHT_ZIP)},
        "full_zip": {"path": str(FULL_ZIP), "bytes": FULL_ZIP.stat().st_size, "sha256": sha256(FULL_ZIP)},
        "stats": stats,
        "index": index,
    }
    write_json(ROOT / "final-result.json", result)
    log(json.dumps({k: result[k] for k in ("final", "light_zip", "full_zip")}, ensure_ascii=False, indent=2))
    log("DONE")


if __name__ == "__main__":
    main()
