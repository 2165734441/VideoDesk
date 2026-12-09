"""Global discovery: feature search, feature tags, and local material search.

The material half deliberately stays local.  It combines the existing FTS5
transcript/OCR index with a small synonym expansion table and job metadata, so
"找咖啡卖点" can still hit a package that only says "这款饮品适合控糖".  No
content or query leaves the machine.
"""
from __future__ import annotations

import re
import time
from pathlib import Path

from . import library_index


FEATURES = [
    {'id': 'import', 'title': '采集与发现', 'group': '采集', 'page': 'download',
     'keywords': ['导入', '链接', '下载', '采集', '视频来源', '粘贴链接'],
     'hint': '链接、平台、直播、网页录制、搜索和追更，都在这一页。', 'selector': '#page-collect'},
    {'id': 'capture', 'title': '网页录制与截图', 'group': '采集', 'page': 'capture',
     'keywords': ['录制', '录屏', '截图', '直播', '网页采集', '共享标签页'],
     'hint': '选择浏览器标签页，录制画面/声音或定时截图。', 'selector': '#page-capture'},
    {'id': 'download', 'title': '批量视频链接', 'group': '采集', 'page': 'download',
     'keywords': ['批量下载', '抖音链接', 'B站', 'YouTube', '保存视频', '抽帧'],
     'hint': '粘贴多条链接，保存原片或直接抽帧。', 'selector': '#page-download'},
    {'id': 'crawler', 'title': '平台内容采集', 'group': '采集', 'page': 'crawler',
     'keywords': ['关键词采集', '博主主页', '我的喜欢', '收藏夹', '评论', '搜索'],
     'hint': '按关键词、作者、喜欢或收藏读取清单。', 'selector': '#page-crawler'},
    {'id': 'search', 'title': '搜索与标签', 'group': '采集', 'page': 'search',
     'keywords': ['搜索', '标签', '找功能', '搜素材', '搜索台词', '快捷跳转'],
     'hint': '搜功能、台词和画面文字，并给常用功能贴标签。', 'selector': '#hubQuery'},
    {'id': 'followup', 'title': '追更与关注', 'group': '采集', 'page': 'follow',
     'keywords': ['追更', '订阅', '定时采集', '更新', '监控', '新视频', '关注'],
     'hint': '给关键词或主页设定周期，自动只处理新增视频；也能读取抖音关注。', 'selector': '#hub-follow'},
    {'id': 'live', 'title': '直播采集', 'group': '采集', 'page': 'live',
     'keywords': ['直播', '采集', '录播', '回放', '关注主播', '开播提醒', '录制直播', '手机录制'],
     'hint': '查看关注主播、电脑或手机录制直播，并切回放片段。', 'selector': '#page-live'},
    {'id': 'dedup', 'title': '照片与截图去重', 'group': '素材', 'page': 'dedup',
     'keywords': ['去重', '重复图片', '相似图片', '整理截图', 'ImageHash'],
     'hint': '找完全相同或相似的图片，保留一张或隔离重复项。', 'selector': '#page-dedup'},
    {'id': 'extract', 'title': '视频抽帧', 'group': '分析', 'page': 'extract',
     'keywords': ['抽帧', '截图', '逐帧', '导出图片', '频率'],
     'hint': '按秒、按帧或全帧导出图片。', 'selector': '#page-extract'},
    {'id': 'analysis', 'title': 'AI 看懂视频', 'group': '分析', 'page': 'analysis',
     'keywords': ['AI 分析', '分镜', '台词', '字幕识别', '分析包', '看懂视频'],
     'hint': '生成分镜、台词、证据索引和 AI 包。', 'selector': '#page-analysis'},
    {'id': 'analysis-start', 'title': '开始 AI 分析', 'group': '分析', 'page': 'analysis',
     'keywords': ['开始分析', '生成分镜', 'AI 任务', '处理视频'],
     'hint': '选好来源后从这里提交分析任务。', 'selector': '#analysisStart'},
    {'id': 'subtitles', 'title': '字幕区域截图长图', 'group': '分析', 'page': 'subtitles',
     'keywords': ['字幕长图', '字幕截图', '硬字幕', 'OCR', '拼接'],
     'hint': '把字幕带逐条截下并拼成长图。', 'selector': '#page-subtitles'},
    {'id': 'library', 'title': '素材库', 'group': '素材', 'page': 'library',
     'keywords': ['素材', '任务', '文件', '分类', '备份', '去重', '素材管理'],
     'hint': '查看所有任务产物、分类、备份与清理。', 'selector': '#page-library'},
    {'id': 'library-search', 'title': '台词与画面文字检索', 'group': '素材', 'page': 'library',
     'keywords': ['搜索台词', '找句子', '画面文字', '跨视频', '定位时间', '语义搜索'],
     'hint': '在 AI 包台词和 OCR 文字里找一句话，回到原片时间。', 'selector': '#libraryQuery'},
    {'id': 'quick-cut', 'title': '快速修改（视频粗剪）', 'group': '编辑', 'page': 'download',
     'keywords': ['粗剪', '快速剪', '裁切', '分割', '删除片段', '音量', '加文字', '当前帧'],
     'hint': '拖入视频，用快捷键剪掉不要的片段并导出。', 'selector': '#quickOpen'},
    {'id': 'quick-image', 'title': '图片快速粗修', 'group': '编辑', 'page': 'download',
     'keywords': ['图片修图', '旋转', '裁切', '亮度', '对比度', '饱和度', '锐化', 'Photopea'],
     'hint': '高频图片调整；需要图层时跳外部精修。', 'selector': '#quickOpen'},
    {'id': 'quality', 'title': '画质增强', 'group': '编辑', 'page': 'quality',
     'keywords': ['超分', '放大', '修复', '插帧', '清晰度', '画质'],
     'hint': '本地 12 套超分/插帧引擎。', 'href': '/quality'},
    {'id': 'audio', 'title': '音频库与批量配音', 'group': '素材', 'page': 'hub',
     'keywords': ['音频库', '批量配音', 'TTS', '文字转语音', '生成语音', '音色'],
     'hint': '把多行文字批量变成音频，统一试听、打标签和管理。', 'selector': '#hub-audio'},
    {'id': 'output', 'title': '保存位置', 'group': '系统', 'page': 'download',
     'keywords': ['输出目录', '保存路径', '素材文件夹', '存储位置'],
     'hint': '所有任务的默认输出位置。', 'selector': '#output'},
    {'id': 'settings', 'title': '账号与模型', 'group': '系统', 'page': 'settings',
     'keywords': ['登录', '账号', 'Cookie', '模型', '本地语音', '密钥', '设置'],
     'hint': '登录平台、安装本地模型、管理凭据。', 'selector': '#page-settings'},
    {'id': 'memory', 'title': '内存按需释放', 'group': '系统', 'page': 'download',
     'keywords': ['内存', '占用', '释放', '后台', '浏览器标签', '卡顿'],
     'hint': '关闭闲置浏览器标签，回收 Python 空闲对象；不降画质。', 'selector': '#memoryOpen'},
    {'id': 'pipeline', 'title': '流水线规则', 'group': '系统', 'page': 'hub',
     'keywords': ['流水线', '自动化', '规则', '开关', '批量流程', '自动分析'],
     'hint': '决定采集、分析、追更和配音是否自动串联。', 'selector': '#hub-rules'},
    {'id': 'tags', 'title': '功能标签', 'group': '系统', 'page': 'search',
     'keywords': ['标签', '功能搜索', '快捷跳转', '收藏功能', '自定义标签'],
     'hint': '给常用功能贴标签，以后搜标签直接跳过去。', 'selector': '#hub-tags'},
]

SYNONYMS = {
    '口播': ['讲解', '说话', '台词', '叙述', '口述', '介绍'],
    '卖点': ['优点', '产品', '商品', '功能', '卖点', '推荐'],
    '产品': ['商品', '卖点', '品牌', '型号', '东西'],
    '风景': ['画面', '户外', '景色', '山', '海', '旅行'],
    '教程': ['教学', '步骤', '方法', '怎么做', '操作'],
    '搞笑': ['好笑', '段子', '幽默', '笑点'],
    '字幕': ['台词', '文字', '说话', 'OCR', '屏幕字'],
    '配音': ['声音', '朗读', '语音', 'TTS', '旁白'],
    '剪辑': ['剪切', '分割', '裁剪', '粗剪', '编辑'],
    '封面': ['首图', '海报', '主图', '截图'],
}

RULES_DEFAULT = {
    'enabled': False,
    'after_collect_ai': True,
    'after_collect_frames': False,
    'followup_default_minutes': 60,
    'followup_keep_video': True,
    'audio_engine': 'sapi',
    'auto_index': True,
}

_PUNCT = re.compile(r'[\s，。！？、；：,.!?;:()（）\[\]【】"“”\'`]+')


def _text(value):
    return _PUNCT.sub('', str(value or '').casefold())


def _bigrams(value):
    value = _text(value)
    return {value[i:i + 2] for i in range(max(0, len(value) - 1))}


def _contains(text, query):
    return bool(query and query in _text(text))


def _score(query, *values):
    query = _text(query)
    if not query:
        return 0
    text = ' '.join(str(v or '') for v in values)
    if query in _text(text):
        return 100
    grams = _bigrams(query)
    if not grams:
        return 0
    hit = len(grams & _bigrams(text)) / len(grams)
    return int(hit * 70)


def _tags(a):
    value = a.SETTINGS.get('feature_tags')
    return value if isinstance(value, dict) else {}


def _save(a):
    a.atomic_json(Path(a.DATA) / 'settings.json', a.SETTINGS)


def feature_payload(a):
    tags = _tags(a)
    out = []
    for feature in FEATURES:
        item = dict(feature)
        item['tags'] = list(tags.get(feature['id']) or [])
        item.setdefault('href', '')
        out.append(item)
    return out


def find_features(a, query='', tag=''):
    query = str(query or '').strip()
    tag = str(tag or '').strip().lstrip('#')
    rows = feature_payload(a)
    if tag:
        rows = [row for row in rows if tag.casefold() in {str(t).casefold() for t in row['tags']}]
    if query:
        scored = []
        for row in rows:
            score = _score(query, row['title'], row['keywords'], row['hint'], row['group'], row['tags'])
            # 打了同名标签的功能要排在只是正文里出现该词的功能前面。
            if any(query.casefold() in str(t).casefold() for t in row['tags']):
                score += 30
            if score:
                row = dict(row)
                row['score'] = score
                scored.append(row)
        rows = sorted(scored, key=lambda item: (-item.get('score', 0), item['title']))
    return rows


def _expand(query):
    base = str(query or '').strip()
    terms = [base]
    for key, values in SYNONYMS.items():
        if key in base:
            terms.extend(value for value in values if value not in terms)
    return terms[:6]


def _segment_hits(a, query, limit):
    rows = []
    for term in _expand(query):
        try:
            result = library_index.search(a, term, limit=max(6, limit // 2))
        except Exception:
            continue
        for item in result.get('items') or []:
            item['match_term'] = term
            rows.append(item)
    merged = {}
    for item in rows:
        key = (item.get('job_id'), item.get('kind'), round(float(item.get('start') or 0), 1),
               (item.get('text') or '')[:40])
        if key not in merged:
            merged[key] = item
        else:
            merged[key]['score'] = merged[key].get('score', 0) + 45
    out = []
    for item in merged.values():
        item['score'] = max(70, 100 if item.get('match_term') == query else 60 + item.get('score', 0))
        if item.get('match_term') != query:
            item['score'] = 55
        item['type'] = 'segment'
        item['page'] = 'library'
        item['query'] = query
        out.append(item)
    return out


def _job_hits(a, query, limit):
    rows = []
    seen = set()
    for term in _expand(query):
        for job in list(a.JOBS.values()):
            if job.get('id') in seen:
                continue
            title = str(job.get('title') or '')
            source = str(job.get('source') or '')
            directory = str(job.get('directory') or '')
            score = _score(term, title, source, directory)
            if not score:
                continue
            seen.add(job.get('id'))
            rows.append({
                'type': 'job', 'job_id': job.get('id'), 'title': title or '未命名素材',
                'kind': job.get('kind') or '', 'status': job.get('status') or '',
                'snippet': (source or directory)[:180], 'directory': directory,
                'created': job.get('created'), 'score': 100 if term == query else 55, 'page': 'library',
            })
    return sorted(rows, key=lambda item: (-item['score'], -(item.get('created') or 0)))[:limit]


def search(a, query='', limit=20):
    raw = ' '.join(str(query or '').split())
    tag = ''
    # 输入以 # 开头时先当标签过滤；#常用 后面的词仍可作为正文搜索。
    if raw.startswith('#'):
        parts = raw[1:].split(None, 1)
        tag = parts[0].strip() if parts else ''
        raw = parts[1].strip() if len(parts) > 1 else ''
    limit = max(1, min(int(limit or 20), 60))
    features = find_features(a, raw, tag)
    if raw:
        features = features[:limit]
    if not raw and not tag:
        return {'ok': True, 'query': '', 'tag': '', 'features': features, 'materials': [],
                'tags': sorted({tag for row in feature_payload(a) for tag in row['tags']}),
                'engine': 'catalog'}
    if not raw:
        return {'ok': True, 'query': '', 'tag': tag, 'features': features, 'materials': [],
                'tags': sorted({tag for row in feature_payload(a) for tag in row['tags']}),
                'engine': 'tag'}
    rows = _segment_hits(a, raw, limit) + _job_hits(a, raw, limit)
    rows.sort(key=lambda item: (-item.get('score', 0), -(item.get('created') or 0)))
    materials = []
    seen_jobs = set()
    for item in rows:
        if item.get('type') == 'job':
            if item.get('job_id') in seen_jobs:
                continue
            seen_jobs.add(item.get('job_id'))
            materials.append(item)
            continue
        materials.append(item)
        if len(materials) >= limit:
            break
    return {'ok': True, 'query': raw, 'tag': tag, 'engine': 'fts5+同义词', 'features': features,
            'materials': materials[:limit],
            'tags': sorted({tag for row in feature_payload(a) for tag in row['tags']})}


def rules(a):
    saved = a.SETTINGS.get('pipeline_rules')
    value = dict(RULES_DEFAULT)
    if isinstance(saved, dict):
        for key in RULES_DEFAULT:
            if key in saved:
                value[key] = saved[key]
    # 旧版本/第三方写入的规则可能是字符串 "false" 或 "abc"；读取时先归一，
    # 避免一个坏字段拖垮追更调度。
    for key in ('enabled', 'after_collect_ai', 'after_collect_frames',
                'followup_keep_video', 'auto_index'):
        try:
            value[key] = _bool_value(key, value[key])
        except ValueError:
            value[key] = RULES_DEFAULT[key]
    try:
        value['followup_default_minutes'] = _int_value(
            'followup_default_minutes', value['followup_default_minutes'], 10, 10080)
    except ValueError:
        value['followup_default_minutes'] = RULES_DEFAULT['followup_default_minutes']
    if value['audio_engine'] not in ('sapi', 'sherpa', 'auto'):
        value['audio_engine'] = RULES_DEFAULT['audio_engine']
    return value


def _bool_value(key, value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().casefold()
        if text in ('true', '1', 'yes', 'on', '开', '开启'):
            return True
        if text in ('false', '0', 'no', 'off', '关', '关闭', ''):
            return False
    raise ValueError(f'{key} 必须是布尔值（true/false）')


def _int_value(key, value, low, high):
    if isinstance(value, bool):
        raise ValueError(f'{key} 必须是整数')
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f'{key} 必须是整数') from exc
    if not low <= number <= high:
        raise ValueError(f'{key} 必须在 {low} 到 {high} 之间')
    return number


def save_rules(a, body):
    # 先取已有规则再覆盖提交的字段；只改一个开关时，其他配置不会被重置。
    value = rules(a)
    for key in RULES_DEFAULT:
        if key not in body:
            continue
        if key in ('enabled', 'after_collect_ai', 'after_collect_frames',
                   'followup_keep_video', 'auto_index'):
            value[key] = _bool_value(key, body[key])
        elif key == 'followup_default_minutes':
            value[key] = _int_value(key, body[key], 10, 10080)
        elif key == 'audio_engine':
            value[key] = str(body[key] or '').strip()
        else:
            value[key] = body[key]
    if value['audio_engine'] not in ('sapi', 'sherpa', 'auto'):
        raise ValueError('配音引擎只能是 sapi、sherpa 或 auto')
    a.SETTINGS['pipeline_rules'] = value
    _save(a)
    return value


def install(app, a):
    from fastapi import HTTPException

    @app.get('/api/discovery/search')
    def discovery_search(q: str = '', limit: int = 20):
        return search(a, q, limit)

    @app.get('/api/discovery/features')
    def discovery_features(q: str = '', tag: str = ''):
        return {'features': find_features(a, q, tag), 'tags': sorted({tag for row in feature_payload(a) for tag in row['tags']})}

    @app.post('/api/discovery/tags')
    def discovery_tags(req: dict):
        feature_id = str(req.get('feature_id') or '').strip()
        if not any(row['id'] == feature_id for row in FEATURES):
            raise HTTPException(404, '功能区不存在')
        tags = []
        raw = req.get('tags')
        if isinstance(raw, str):
            raw = [raw]
        if raw is None:
            raw = []
        if not isinstance(raw, (list, tuple)):
            raise HTTPException(400, '标签必须是字符串数组')
        for value in raw:
            text = str(value or '').strip().lstrip('#').replace('，', ',').replace('、', ',')
            for part in text.split(','):
                part = part.strip()
                if not part:
                    continue
                if len(part) > 20:
                    raise HTTPException(400, '单个标签最多 20 个字')
                if part not in tags:
                    tags.append(part)
        if len(tags) > 8:
            raise HTTPException(400, '一次最多 8 个标签')
        record = _tags(a)
        if tags:
            record[feature_id] = tags
        else:
            record.pop(feature_id, None)
        a.SETTINGS['feature_tags'] = record
        _save(a)
        return {'feature_id': feature_id, 'tags': tags}

    @app.get('/api/pipeline/rules')
    def pipeline_rules():
        return rules(a)

    @app.post('/api/pipeline/rules')
    def pipeline_rules_save(req: dict):
        try:
            return save_rules(a, req)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.post('/api/discovery/rebuild')
    def discovery_rebuild():
        return library_index.rebuild(a)
    return {'search': search, 'features': feature_payload}
