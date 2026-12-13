# -*- coding: utf-8 -*-
import json, re
from pathlib import Path

src = Path(r"C:\Users\21657\Doubao\chats\2026-12-12\new-chat-9\AI视频分析包-3个B站视频")
out = Path(r"E:\VideoDesk\output\ai-visual-2026-12-13\transcripts")
out.mkdir(parents=True, exist_ok=True)

folders = ["01-土豆姐7条提示词", "02-DSH会议桌", "03-ClawsGO科研自动化"]
for idx, folder in enumerate(folders, 1):
    raw = json.loads((src / folder / "transcript.raw.json").read_text(encoding="utf-8"))
    raw_items = raw.get("subtitles") or raw.get("segments") or []
    cleaned_lines = (src / folder / "transcript.cleaned.md").read_text(encoding="utf-8").splitlines()
    entries = []
    for line in cleaned_lines:
        m = re.match(r"- \[([0-9]{2}):([0-9]{2})\.([0-9]{2})\]\s*(.*)$", line)
        if not m:
            continue
        start = int(m.group(1)) * 60 + int(m.group(2)) + int(m.group(3)) / 100
        text = m.group(4).strip()
        # 从原始 JSON 找同一 start 的结束时间
        end = None
        for item in raw_items:
            rs = float(item.get("start_time", item.get("from", -1)))
            if abs(rs - start) < 0.03:
                end = float(item.get("end_time", item.get("to", start + 2)))
                break
        if end is None or end <= start:
            end = start + 2.0
        entries.append((start, end, text))

    def ts(sec):
        h = int(sec // 3600)
        m = int((sec % 3600) // 60)
        s = int(sec % 60)
        ms = int(round((sec - int(sec)) * 1000))
        if ms == 1000:
            s += 1
            ms = 0
            if s == 60:
                m += 1
                s = 0
        return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

    blocks = []
    for i, (start, end, text) in enumerate(entries, 1):
        blocks.append(f"{i}\n{ts(start)} --> {ts(end)}\n{text}\n")
    path = out / f"{idx:02d}.srt"
    path.write_text("\n".join(blocks), encoding="utf-8")
    print(path, len(entries), path.stat().st_size)
