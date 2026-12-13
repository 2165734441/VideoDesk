import json, re, shutil
from pathlib import Path

BASE = Path(r'E:\VideoDesk\output\ai-package')
META = json.loads(Path(r'E:\VideoDesk\.local\ai-meta.json').read_text(encoding='utf-8'))
JOBS = [
    ('01-土豆姐7条提示词', 'BV1jnCJzkEvD', r'E:\VideoDesk\.local\asr-01.json',
     r'E:\VideoDesk\output\ai-package\01-土豆姐7条提示词\20261212-184345_1085cb589555\全网疯传！土豆姐的 7 条顶级 AI 提示词，就这？.m4a'),
    ('02-DSH会议桌', 'BV1tdCtzDEqm', r'E:\VideoDesk\.local\asr-02.json',
     r'E:\VideoDesk\output\ai-package\02-DSH会议桌\20261212-184345_d34cf4c3502c\正片（重新录的）.m4a'),
    ('03-ClawsGO科研自动化', 'BV12j3v6BEsE', r'E:\VideoDesk\.local\asr-03.json',
     r'E:\VideoDesk\output\ai-package\03-ClawsGO科研自动化\20261212-184335_896a7822f0ae\迈向下一代科研范式：全流程科研自动化 Agent｜ClawsGO Science 预览版发布.m4a'),
]

FIXES = [
    ('close go science', 'ClawsGO Science'), ('cosco science', 'ClawsGO Science'),
    ('clawsgo science', 'ClawsGO Science'), ('close go', 'ClawsGO'), ('cosco', 'ClawsGO'),
    ('clawsgo', 'ClawsGO'), ('cloud code', 'Claude Code'), ('code code', 'Claude Code'),
    ('cloud opus五', 'Claude Opus 5'), ('cloud opus', 'Claude Opus'),
    ('gpt五点六so', 'GPT-5.6 Sol'), ('gpt五点六', 'GPT-5.6'),
    ('sotero', 'Zotero'), ('overlief', 'Overleaf'), ('无版图linux', 'Ubuntu Linux'),
    ('路普工程', 'Loop 工程'), ('graph工程', 'Graph 工程'),
]
def fix(s):
    for a, b in FIXES:
        s = re.sub(re.escape(a), b, s, flags=re.I)
    return s

def ts(sec):
    m, s = divmod(sec, 60)
    h, m = divmod(int(m), 60)
    return f'{h:02d}:{m:02d}:{s:05.2f}' if h else f'{m:02d}:{s:05.2f}'

for folder, bvid, asr_path, audio in JOBS:
    pkg = BASE / folder
    pkg.mkdir(parents=True, exist_ok=True)
    raw = json.loads(Path(asr_path).read_text(encoding='utf-8'))
    (pkg / 'transcript.raw.json').write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding='utf-8')
    Path(audio).parent.joinpath('AI分析提示词.txt').exists() and shutil.copy2(Path(audio).parent / 'AI分析提示词.txt', pkg / 'download-center-ai-prompt.txt')
    Path(audio).parent.joinpath('manifest.json').exists() and shutil.copy2(Path(audio).parent / 'manifest.json', pkg / 'download-manifest.json')

    subs = raw.get('subtitles') or []
    lines, clines = [], []
    for x in subs:
        t = ts(float(x.get('start_time') or 0))
        text = str(x.get('subtitle_text') or '').strip()
        lines.append(f'- [{t}] {text}')
        clines.append(f'- [{t}] {fix(text)}')
    (pkg / 'transcript.md').write_text(
        f'# 原始语音转写（ASR）\n\n来源：{bvid} · 时长 {raw.get("duration")} 秒\n\n'
        '> 机器识别原文，未做语义改写；同音错字保留，便于核对。\n\n' + '\n'.join(lines) + '\n',
        encoding='utf-8')
    (pkg / 'transcript.cleaned.md').write_text(
        f'# 语音转写（术语校正版）\n\n来源：{bvid} · 时长 {raw.get("duration")} 秒\n\n'
        '> 仅校正明显的同音术语（ClawsGO / Claude Code / Claude Opus / GPT-5.6 Sol / Zotero / Overleaf 等），'
        '时间戳与原文 JSON 保持一致；如需逐字核对请看 transcript.raw.json。\n\n' + '\n'.join(clines) + '\n',
        encoding='utf-8')

    m = META[bvid]
    pages = m.get('pages') or []
    meta = {
        'package_version': '1.0',
        'packaged_at': '2026-12-12',
        'source': {'platform': 'bilibili', 'bvid': bvid, 'url': f'https://www.bilibili.com/video/{bvid}/',
                   'title': m.get('title'), 'uploader': m.get('owner'), 'duration_seconds': m.get('duration'),
                   'description': m.get('desc'), 'tags': m.get('tags'), 'stats': m.get('stat'), 'pages': pages},
        'files': {
            'transcript_raw_json': 'transcript.raw.json',
            'transcript_timestamped': 'transcript.md',
            'transcript_cleaned': 'transcript.cleaned.md',
            'audio': Path(audio).name,
        },
        'notes': [
            '音频由 LumaDesk Studio 3.4.0 下载中心抓取，语音转写由 MediaKit ASR 生成。',
            'B 站未提供公开 CC 字幕，本包使用 ASR；专有名词可能有同音错字，cleaned 版本做了保守校正。',
        ],
    }
    (pkg / 'metadata.json').write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding='utf-8')
    print(folder, 'segments', len(subs))
print('done')
