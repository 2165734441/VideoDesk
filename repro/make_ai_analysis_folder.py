# -*- coding: utf-8 -*-
import json
from pathlib import Path

base = Path(r"C:\Users\21657\Doubao\chats\2026-12-12\new-chat-9\AI视频分析包-3个B站视频")
folders = sorted(p for p in base.iterdir() if p.is_dir() and p.name[:2] in {"01", "02", "03"})

parts = [
    "# 三个 B 站视频完整文字稿合集",
    "",
    "> 这份文件可以直接单独上传给其他 AI。它包含 3 个视频的来源信息、简介和带时间戳的 ASR 文字稿。",
    "> 文字稿由语音识别生成，可能存在同音错字；关键术语已做保守校正，但不能当作逐字人工字幕。",
    "",
    "---",
    "",
]

manifest = []
for i, folder in enumerate(folders, 1):
    meta = json.loads((folder / "metadata.json").read_text(encoding="utf-8"))
    src = meta.get("source", {})
    title = src.get("title", folder.name)
    bvid = src.get("bvid", "")
    url = src.get("url", "")
    uploader = src.get("uploader", "")
    duration = src.get("duration_seconds", 0)
    pages = src.get("pages", [])
    desc = (src.get("description") or "").strip()
    transcript = (folder / "transcript.cleaned.md").read_text(encoding="utf-8")
    # 从转写文件头读取实际转写音频时长
    transcribed = 0.0
    for line in transcript.splitlines()[:8]:
        if "时长" in line and "秒" in line:
            try:
                transcribed = float(line.split("时长", 1)[1].split("秒", 1)[0].strip().replace("约", ""))
            except Exception:
                pass
    # 去掉转写文件自己的标题和来源行，保留时间戳正文
    lines = transcript.splitlines()
    body_start = 0
    for idx, line in enumerate(lines):
        if line.startswith("- ["):
            body_start = idx
            break
    body = "\n".join(lines[body_start:]).strip()
    total_mm, total_ss = divmod(int(duration), 60)
    tr_mm, tr_ss = divmod(int(transcribed), 60)
    scope = ""
    if len(pages) > 1:
        p1 = pages[0].get("part", "P1")
        scope = f"本包只转写 P1「{p1}」（音频约 {tr_mm} 分 {tr_ss:02d} 秒）；视频共有 {len(pages)} 个分 P，总时长约 {total_mm} 分 {total_ss:02d} 秒。"
    segments = len([l for l in body.splitlines() if l.startswith('- [')])
    duration_label = f"{tr_mm}分{tr_ss:02d}秒" + ("（P1）" if len(pages) > 1 else "")
    manifest.append((title, bvid, uploader, duration_label, segments))
    parts += [
        f"## 视频 {i}：{title}",
        "",
        f"- BVID：{bvid}",
        f"- 链接：{url}",
        f"- UP 主：{uploader}",
        f"- 视频总时长（B 站元数据）：{duration} 秒（约 {total_mm} 分 {total_ss:02d} 秒）",
        f"- 本包音频/转写：约 {transcribed:.1f} 秒（{tr_mm} 分 {tr_ss:02d} 秒）",
    ]
    if pages:
        page_text = "；".join(f"P{p.get('page')} {p.get('part')}（{p.get('duration')} 秒）" for p in pages)
        parts.append(f"- 分 P：{page_text}")
    if scope:
        parts.append(f"- 本包转写范围：{scope}")
    parts += [
        "",
        "### 视频简介（发布者原文）",
        "",
        desc if desc else "（无简介）",
        "",
        "### 带时间戳文字稿（ASR 校正版）",
        "",
        body,
        "",
        "---",
        "",
    ]

parts += [
    "## 使用提醒",
    "",
    "- 这是 3 个视频的语音内容，不包含画面 OCR；屏幕上出现的代码、图表、提示词原文可能没有被转写。",
    "- 03 是 ClawsGO Science 的预览宣传片，产品能力、价格和“免费”等表述属于发布方说法，不是独立验证结论。",
    "- 02 涉及第三方插件、账号和自动化权限，实际使用应遵守平台条款。",
    "",
]
(base / "三个视频完整文字稿合集.md").write_text("\n".join(parts), encoding="utf-8")

manifest_lines = [
    "# 视频清单",
    "",
    "| 编号 | 视频 | BVID | UP 主 | 本包音频时长 | 文字稿段数 |",
    "|---|---|---|---|---|---|",
]
for i, (title, bvid, uploader, dur, seg) in enumerate(manifest, 1):
    manifest_lines.append(f"| {i:02d} | {title} | {bvid} | {uploader} | {dur} | {seg} |")
manifest_lines += [
    "",
    "每套子文件夹都有：`README.md` 内容摘要、`skill.md` 可复用方法、`transcript.md` 带时间戳原文、`transcript.cleaned.md` 术语校正版、`transcript.raw.json` 机器可读分段、`metadata.json` 来源信息。",
    "",
]
(base / "视频清单.md").write_text("\n".join(manifest_lines), encoding="utf-8")
print("wrote consolidated + manifest")
for row in manifest:
    print(row)
