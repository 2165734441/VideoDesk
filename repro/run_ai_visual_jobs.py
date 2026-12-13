# -*- coding: utf-8 -*-
import json
import sys
import time
from pathlib import Path

import requests

BASE = "http://127.0.0.1:18966"
OUT = Path(r"E:\VideoDesk\output\ai-visual-2026-12-13")
OUT.mkdir(parents=True, exist_ok=True)
SRT = OUT / "transcripts"
LOG = OUT / "run.log"
STATE = OUT / "run-state.json"

ITEMS = [
    {
        "key": "01",
        "title": "全网疯传！土豆姐的 7 条顶级 AI 提示词，就这？",
        "url": "https://www.bilibili.com/video/BV1jnCJzkEvD/",
        "bvid": "BV1jnCJzkEvD",
        "aid": 117761997020918,
        "cid": 44337530554,
        "index": 77,
        "duration": 435.0,
        "thumbnail": "http://i0.hdslb.com/bfs/archive/f994341ceaf3345747eb3782832918b9cd96b9c5.jpg",
        "scan_seconds": 3,
        "max_visuals": 120,
    },
    {
        "key": "02",
        "title": "DSH插件-会议桌-让你的ai坐在一起干活聊天",
        "url": "https://www.bilibili.com/video/BV1tdCtzDEqm?p=1",
        "bvid": "BV1tdCtzDEqm",
        "aid": 117767097356625,
        "cid": 44361974379,
        "index": 1,
        "duration": 706.0,
        "thumbnail": "http://i1.hdslb.com/bfs/archive/71fd16b071611d4a3c527c63544f3071cc6f1471.jpg",
        "scan_seconds": 3,
        "max_visuals": 180,
    },
    {
        "key": "03",
        "title": "迈向下一代科研范式：全流程科研自动化 Agent｜ClawsGO Science 预览版发布",
        "url": "https://www.bilibili.com/video/BV12j3v6BEsE/",
        "bvid": "BV12j3v6BEsE",
        "aid": 116997006365125,
        "cid": 42648667246,
        "index": 1,
        "duration": 222.0,
        "thumbnail": "http://i0.hdslb.com/bfs/archive/406bfaa7c317ca696d1321bbd9c74b09494b06bb.jpg",
        "scan_seconds": 2,
        "max_visuals": 100,
    },
]


def log(msg):
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def token():
    return requests.get(BASE + "/api/state", timeout=20).json()["token"]


TOKEN = token()
HEAD = {"X-App-Token": TOKEN, "Content-Type": "application/json"}


def post(path, payload):
    r = requests.post(BASE + path, headers=HEAD, json=payload, timeout=60)
    if not r.ok:
        raise RuntimeError(f"POST {path} {r.status_code}: {r.text[:1200]}")
    return r.json()


def status(jid):
    r = requests.get(BASE + f"/api/jobs/{jid}/status", headers=HEAD, timeout=20)
    if not r.ok:
        raise RuntimeError(f"GET status {jid} {r.status_code}: {r.text[:800]}")
    return r.json()


def wait(jid, label, timeout=5400):
    start = time.time()
    last = None
    while True:
        st = status(jid)
        message = f"{label} {st['status']} {st.get('progress', 0)}% {st.get('message', '')}"
        if message != last:
            log(message)
            last = message
        if st["status"] in ("done", "error", "cancelled", "interrupted"):
            return st
        if time.time() - start > timeout:
            raise TimeoutError(f"{label} timed out")
        time.sleep(5)


def download_one(item):
    payload = {
        "items": [{
            "url": item["url"], "title": item["title"], "platform": "bilibili",
            "bvid": item["bvid"], "aid": item["aid"], "cid": item["cid"],
            "index": item["index"], "duration": item["duration"], "size": 0,
            "thumbnail": item["thumbnail"],
        }],
        "output": str(OUT / "downloads"),
        "login": False,
        "cookie_id": "",
        "max_height": 1080,
        "codec": "H.264",
        "connections": 8,
        "content": {
            "video": True, "audio": True, "mute": False, "danmaku": False,
            "comments": False, "cover": True, "subtitles": "off",
            "audio_format": "m4a", "comments_limit": 10,
        },
    }
    return post("/api/download-center/start", payload)["ids"][0]


def find_mp4(directory):
    root = Path(directory)
    files = [p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in (".mp4", ".mkv", ".webm", ".mov")]
    if not files:
        raise RuntimeError(f"没有找到视频文件：{root}")
    return max(files, key=lambda p: p.stat().st_size)


def analyze_one(item, video):
    payload = {
        "input": str(video),
        "output": str(OUT / "analysis"),
        "title": item["title"],
        "mode": "cache",
        "login": False,
        "cookie_id": "",
        "strategy": "compact",
        "pick": "mid",
        "start": 0,
        "duration": 0,
        "max_frames": 80,
        "max_sheets": 6,
        "max_cells_per_sheet": 9,
        "batch_seconds": 300,
        "max_height": 1080,
        "transcript": "auto",
        "transcript_file": str(SRT / f"{item['key']}.srt"),
        "language": "auto",
        "detail": "med",
        "ocr": False,
        "keep_frames": True,
        "audio": True,
        "scan_gap": 0,
        "integral": True,
        "integral_seconds": 6,
        "kind": "board",
        "ai_package": {
            "enabled": True,
            "combined": False,
            "screen_text": True,
            "ocr_threads": 2,
            "scan_seconds": item["scan_seconds"],
            "scene_threshold": 0.003,
            "max_visuals": item["max_visuals"],
            "batch_files": 10,
        },
    }
    return post("/api/analysis", payload)["id"]


def main():
    state_path = STATE
    state = json.loads(state_path.read_text("utf-8")) if state_path.is_file() else {"items": {}}
    # Phase 1: downloads (idempotent)
    for item in ITEMS:
        rec = state["items"].setdefault(item["key"], {})
        if rec.get("download_id") and rec.get("video") and Path(rec["video"]).is_file():
            log(f"{item['key']} 已有视频，跳过下载")
            continue
        jid = download_one(item)
        rec["download_id"] = jid
        rec["download_status"] = "queued"
        state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), "utf-8")
        log(f"{item['key']} 下载任务 {jid} 已提交")
        st = wait(jid, f"{item['key']} 下载", timeout=2400)
        if st["status"] != "done":
            rec["download_status"] = st["status"]
            rec["download_error"] = st.get("message", "")
            state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), "utf-8")
            raise RuntimeError(f"{item['key']} 下载失败：{st.get('message')}")
        rec["download_status"] = "done"
        rec["download_dir"] = st["directory"]
        rec["video"] = str(find_mp4(st["directory"]))
        state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), "utf-8")
        log(f"{item['key']} 下载完成：{rec['video']}")

    # Phase 2: video analysis + AI package
    for item in ITEMS:
        rec = state["items"].setdefault(item["key"], {})
        if rec.get("analysis_id") and rec.get("analysis_status") == "done" and rec.get("package"):
            log(f"{item['key']} 已有 AI 包，跳过分析")
            continue
        jid = analyze_one(item, Path(rec["video"]))
        rec["analysis_id"] = jid
        rec["analysis_status"] = "queued"
        state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), "utf-8")
        log(f"{item['key']} 分析任务 {jid} 已提交")
        st = wait(jid, f"{item['key']} 分析", timeout=7200)
        rec["analysis_status"] = st["status"]
        rec["analysis_message"] = st.get("message", "")
        rec["analysis_dir"] = st.get("directory", "")
        state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), "utf-8")
        if st["status"] != "done":
            log(f"{item['key']} 分析失败：{st.get('message')}")
            continue
        package = Path(st["directory"]) / "AI包" / "一起上传给AI"
        if not package.is_dir():
            # Fallback: search under the final directory.
            found = list(Path(st["directory"]).rglob("一起上传给AI"))
            if found:
                package = found[0]
        rec["package"] = str(package)
        state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), "utf-8")
        log(f"{item['key']} AI 包：{package}")
    log("ALL_STAGE_DONE")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        log(f"FATAL: {exc}")
        raise
