from __future__ import annotations
import json
import re
import urllib.request
from datetime import datetime
from pathlib import Path

STATE_URL = "http://127.0.0.1:3879/api/state"
OUT = Path(r"E:\新建文件夹 (2)\B站合集-AI漫剧教程")
BVID = "BV1vryoz2ENo"
BASE = f"https://www.bilibili.com/video/{BVID}/"
TITLE = "【吊打付费】MiniMaxH3漫剧教程！AI漫剧完整制作流程，剧本分镜、人物统一、配音出片一步到位，解决角色崩坏，新手也能快速上手做可变现AI漫剧教程"


def clock(seconds: float) -> str:
    n = int(round(seconds or 0))
    h, m, s = n // 3600, (n % 3600) // 60, n % 60
    return (f"{h} 小时 {m} 分 {s} 秒" if h else f"{m} 分 {s} 秒" if m else f"{s} 秒")


def clean_title(value: str) -> str:
    value = " ".join(str(value or "").split())
    match = re.search(r"\bp\d{1,4}\b\s+(.+)$", value, re.I)
    return match.group(1).strip() if match and match.group(1).strip() else value


state = json.load(urllib.request.urlopen(STATE_URL, timeout=30))
jobs = state.get("jobs") or []
rows = {}
for job in jobs:
    if job.get("kind") != "download" or job.get("status") != "done":
        continue
    source = str(job.get("source") or "")
    if BVID not in source:
        continue
    match = re.search(r"(?:\?|&)p=(\d+)", source)
    if not match:
        continue
    part = int(match.group(1))
    if part < 1 or part > 17:
        continue
    if part not in rows or float(job.get("created") or 0) > float(rows[part].get("created") or 0):
        rows[part] = job

items = []
for part in range(1, 18):
    job = rows.get(part)
    if not job:
        continue
    directory = Path(job["directory"])
    video = directory / "video.mp4"
    if not video.is_file() or video.stat().st_size <= 0:
        continue
    info_path = directory / "video-info.json"
    info = json.loads(info_path.read_text(encoding="utf-8")) if info_path.is_file() else {}
    files = []
    for f in (job.get("files") or []):
        fp = directory / str(f.get("name") or "")
        if fp.is_file():
            files.append({"name": f.get("name"), "size": fp.stat().st_size})
    items.append({
        "part": part,
        "title": clean_title(job.get("title")),
        "duration_seconds": round(float(info.get("duration") or 0), 3),
        "duration_text": clock(info.get("duration") or 0),
        "job_id": job.get("id"),
        "directory": str(directory),
        "video": "video.mp4",
        "video_bytes": video.stat().st_size,
        "files": files,
    })

if len(items) != 17:
    missing = [p for p in range(1, 18) if p not in {x["part"] for x in items}]
    raise SystemExit(f"只找到 {len(items)}/17 集，缺少 {missing}")

OUT.mkdir(parents=True, exist_ok=True)
total_bytes = sum(x["video_bytes"] for x in items)
total_duration = sum(x["duration_seconds"] for x in items)
manifest = {
    "collection": {
        "title": TITLE,
        "bvid": BVID,
        "parts": 17,
        "source_url": BASE,
        "user_url": "https://www.bilibili.com/video/BV1vryoz2ENo/?p=14",
        "total_duration_seconds": round(total_duration, 3),
        "total_duration_text": clock(total_duration),
        "total_video_bytes": total_bytes,
        "total_video_mb": round(total_bytes / 1024 / 1024, 1),
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "software": "映格 Video Desk 2.9.5",
    },
    "items": items,
}
(OUT / "合集清单.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

csv_rows = ["集,标题,时长,任务ID,视频大小MB,目录"]
for x in items:
    csv_rows.append(f'{x["part"]},"{x["title"].replace(chr(34), chr(34)*2)}",{x["duration_text"]},{x["job_id"]},{x["video_bytes"]/1024/1024:.1f},{x["directory"]}')
(OUT / "合集清单.csv").write_text("\ufeff" + "\n".join(csv_rows) + "\n", encoding="utf-8-sig")

md = f"""# {TITLE}

- 来源：{BASE}
- 分集：17 个
- 总时长：{clock(total_duration)}
- 视频合计：{total_bytes / 1024 / 1024:.1f} MB
- 生成时间：{manifest['collection']['created_at']}

## 怎么用

1. 每个分集都是素材库里的一条独立下载任务，文件名是 `video.mp4`，旁边带有 `video-info.json`、`manifest.json` 和 `AI分析提示词.txt`。
2. 想给某一集生成 AI 包：打开「AI 看视频」→「已有素材」→ 选择对应任务 → 生成 AI 分镜 / 资料包。视频已经在本机，不会重新下载。
3. 想给整个合集做一份总览：可以逐集生成 AI 包后，用「资料合并」合并；合集清单里的任务 ID 和目录可用于核对，不会漏集。
4. B 站公开视频的合集下载默认免登录，避免登录 Cookie 过期导致个别分 P 失败；需要登录/会员才能看的视频，用单个下载并先手动登录。

## 分集清单

| 集 | 标题 | 时长 | 任务 | 大小 |
|---:|---|---:|---|---:|
""" + "\n".join(
    f'| {x["part"]} | {x["title"]} | {x["duration_text"]} | `{x["job_id"]}` | {x["video_bytes"]/1024/1024:.1f} MB |'
    for x in items
) + "\n"
(OUT / "00_合集说明.md").write_text(md, encoding="utf-8")
print(json.dumps({"items": len(items), "duration": clock(total_duration), "mb": round(total_bytes/1024/1024,1), "missing": []}, ensure_ascii=False))
