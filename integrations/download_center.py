"""Download-center backend for LumaDesk Studio.

Resolution is metadata-only. Downloads are ordinary jobs run by the separate
download worker pool, never by the analysis worker.
"""
from __future__ import annotations

import csv
import gzip
import http.cookiejar
import json
import re
import secrets
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from . import fast_download, pace, video_sources


class CenterContent(BaseModel):
    video: bool = True
    audio: bool = False
    mute: bool = False
    danmaku: bool = False
    comments: bool = False
    cover: bool = False
    subtitles: str = 'off'
    audio_format: str = 'm4a'
    comments_limit: int = Field(default=100, ge=10, le=1000)


class CenterItem(BaseModel):
    url: str = Field(min_length=3, max_length=2048)
    title: str = ''
    platform: str = ''
    bvid: str = ''
    aid: int = 0
    cid: int = 0
    index: int = 0
    duration: float = 0
    size: int = 0
    thumbnail: str = ''


class CenterResolveRequest(BaseModel):
    urls: list[str] = Field(min_length=1, max_length=30)
    login: bool = True
    cookie_id: str = ''
    max_items: int = Field(default=500, ge=1, le=500)


class CenterStartRequest(BaseModel):
    items: list[CenterItem] = Field(min_length=1, max_length=200)
    output: str = ''
    login: bool = True
    cookie_id: str = ''
    max_height: int = Field(default=0, ge=0, le=4320)
    codec: str = Field(default='', max_length=16)
    connections: int = Field(default=8, ge=1, le=16)
    content: CenterContent = Field(default_factory=CenterContent)
    batch_title: str = ''


class CenterError(ValueError):
    pass


BVID_RE = re.compile(r'/video/(BV[0-9A-Za-z]+)', re.I)
AVID_RE = re.compile(r'/video/av(\d+)', re.I)


def _headers(url: str, cookie_file: str = '') -> dict[str, str]:
    host = urllib.parse.urlparse(url).hostname or 'www.bilibili.com'
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                      '(KHTML, like Gecko) Chrome/131.0 Safari/537.36',
        'Referer': f'https://{host}/',
        'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.7',
    }
    if cookie_file:
        try:
            jar = http.cookiejar.MozillaCookieJar(str(cookie_file))
            jar.load(ignore_discard=True, ignore_expires=True)
            cookies = [f'{c.name}={c.value}' for c in jar
                       if c.domain and 'bilibili.com' in c.domain]
            if cookies:
                headers['Cookie'] = '; '.join(cookies)
        except (OSError, http.cookiejar.LoadError, ValueError):
            pass
    return headers


def _json(url: str, headers: dict[str, str], timeout: int = 30) -> dict:
    request = urllib.request.Request(url, headers=dict(headers))
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = response.read()
        data = json.loads(payload.decode('utf-8', errors='replace'))
        return data if isinstance(data, dict) else {}
    except urllib.error.HTTPError as exc:
        raise CenterError(f'平台接口返回 HTTP {exc.code}') from exc
    except (OSError, urllib.error.URLError, ValueError) as exc:
        raise CenterError(f'读取平台接口失败：{exc}') from exc


def _api(path: str, params: dict[str, Any], headers: dict[str, str], timeout: int = 30) -> dict:
    query = urllib.parse.urlencode({k: v for k, v in params.items() if v not in (None, '')})
    return _json(f'https://api.bilibili.com{path}?{query}', headers, timeout)


def _expand_short(url: str) -> str:
    host = (urllib.parse.urlparse(url).hostname or '').lower()
    if host not in ('b23.tv', 'b23.tv.'):
        return url
    request = urllib.request.Request(url, headers={'User-Agent': _headers(url)['User-Agent']})
    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            return response.geturl()
    except (OSError, urllib.error.URLError):
        return url


def _bili_ids(url: str) -> dict[str, Any]:
    parsed = urllib.parse.urlparse(url)
    path = parsed.path or ''
    query = urllib.parse.parse_qs(parsed.query)
    result: dict[str, Any] = {'url': url, 'page': 1}
    bvid = BVID_RE.search(path)
    if bvid:
        result['bvid'] = bvid.group(1)
    avid = AVID_RE.search(path)
    if avid:
        result['aid'] = int(avid.group(1))
    page = query.get('p', [''])[0]
    if page.isdigit() and int(page) > 0:
        result['page'] = int(page)
    mid = re.search(r'space\.bilibili\.com/(\d+)', f'{parsed.netloc}{path}', re.I)
    if mid:
        result['mid'] = int(mid.group(1))
    sid = query.get('sid', [''])[0]
    if sid.isdigit():
        result['sid'] = int(sid)
    if not sid:
        sid = query.get('season_id', [''])[0]
        if sid.isdigit():
            result['sid'] = int(sid)
    return result


def _bili_view(ids: dict[str, Any], headers: dict[str, str]) -> dict | None:
    params = {'bvid': ids['bvid']} if ids.get('bvid') else ({'aid': ids['aid']} if ids.get('aid') else None)
    if not params:
        return None
    data = _api('/x/web-interface/view', params, headers)
    if data.get('code') != 0:
        raise CenterError(str(data.get('message') or '无法读取 B 站视频信息'))
    return data.get('data') or None


def _bili_nav(headers: dict[str, str]) -> dict:
    if 'Cookie' not in headers:
        return {'logged_in': False, 'vip': False, 'name': '', 'vip_label': ''}
    try:
        data = _api('/x/web-interface/nav', {}, headers)
    except CenterError:
        return {'logged_in': False, 'vip': False, 'name': '', 'vip_label': ''}
    body = data.get('data') or {}
    return {'logged_in': bool(body.get('isLogin')), 'vip': bool(body.get('vipStatus')),
            'name': body.get('uname') or '', 'vip_label': body.get('vip_label') or ''}


def _season_archives(mid: int, sid: int, headers: dict[str, str], max_items: int) -> tuple[list[dict], dict]:
    archives: list[dict] = []
    meta: dict = {}
    page = 1
    while len(archives) < max_items and page <= 10:
        data = _api('/x/polymer/web-space/seasons_archives_list',
                    {'mid': mid, 'season_id': sid, 'page_num': page, 'page_size': 100}, headers)
        if data.get('code') != 0:
            raise CenterError(str(data.get('message') or '无法读取 B 站合集'))
        body = data.get('data') or {}
        meta = body.get('meta') or meta
        rows = body.get('archives') or []
        if not rows:
            break
        archives.extend(row for row in rows if isinstance(row, dict))
        total = int((body.get('page') or {}).get('total') or 0)
        if total and len(archives) >= total:
            break
        page += 1
    return archives[:max_items], meta


def _format_size(fmt: dict) -> int:
    return int(fmt.get('filesize') or fmt.get('filesize_approx') or 0)


def _codec(fmt: dict) -> str:
    code = str(fmt.get('vcodec') or '')
    if code.startswith(('avc', 'h264')):
        return 'H.264'
    if code.startswith(('hev', 'hvc', 'h265')):
        return 'H.265'
    if code.startswith('av01'):
        return 'AV1'
    return ''


def _quality_label(height: int, fps: float = 0, note: str = '') -> str:
    label = {4320: '8K', 2160: '4K', 1440: '2K', 1080: '1080P', 720: '720P',
             480: '480P', 360: '360P', 240: '240P'}.get(int(height or 0), '')
    if not label:
        label = f'{int(height)}P' if height else 'Auto'
    if fps and fps >= 48:
        label += f' {int(round(fps))}fps'
    upper = f'{note} {label}'.lower()
    if 'hdr' in upper:
        label += ' HDR'
    if 'dolby' in upper or '杜比' in note:
        label += ' Dolby'
    return label


def _video_formats(info: dict) -> list[dict]:
    formats = [f for f in (info.get('formats') or []) if isinstance(f, dict)]
    if not formats:
        formats = [f for f in (info.get('requested_formats') or []) if isinstance(f, dict)]
    return formats


def _is_audio_format(fmt: dict) -> bool:
    """yt-dlp 用字符串 'none' 表示“没有这条流”，不能当成真值判断。"""
    return (fmt.get('acodec') not in (None, '', 'none')
            and fmt.get('vcodec') in (None, '', 'none'))


def quality_options(info: dict) -> tuple[list[dict], int]:
    formats = _video_formats(info)
    videos = [f for f in formats if f.get('vcodec') not in (None, '', 'none') and f.get('height')]
    audios = [f for f in formats if _is_audio_format(f)]
    best_audio = max(audios, key=lambda f: float(f.get('abr') or f.get('tbr') or 0), default=None)
    groups: dict[tuple[int, float, str, str], dict] = {}
    for fmt in videos:
        height = int(fmt.get('height') or 0)
        fps = float(fmt.get('fps') or 0)
        note = str(fmt.get('format_note') or '')
        key = (height, round(fps), note, _codec(fmt))
        current = groups.get(key)
        if current is None or float(fmt.get('tbr') or 0) > float(current.get('tbr') or 0):
            groups[key] = fmt
    options = []
    for fmt in sorted(groups.values(), key=lambda f: (int(f.get('height') or 0), float(f.get('tbr') or 0)), reverse=True):
        height = int(fmt.get('height') or 0)
        options.append({
            'height': height,
            'label': _quality_label(height, float(fmt.get('fps') or 0), str(fmt.get('format_note') or '')),
            'codec': _codec(fmt), 'fps': float(fmt.get('fps') or 0),
            'size': _format_size(fmt) + (_format_size(best_audio) if best_audio else 0),
            'audio_size': _format_size(best_audio) if best_audio else 0,
            'note': str(fmt.get('format_note') or ''),
        })
    return options, max((o['height'] for o in options), default=0)


def _account_note(account: dict, best_height: int, platform: str) -> str:
    if platform != 'bilibili':
        return ''
    if not account.get('logged_in'):
        return 'bili_login_for_4k'
    if best_height < 2160 and not account.get('vip'):
        return 'bili_vip_for_4k'
    return ''


def _yt_info(a, url: str, cookie_file: str = '', *, playlist: bool = False, max_items: int = 1,
             throttle: bool = True) -> dict:
    from yt_dlp import YoutubeDL
    if throttle and pace.is_douyin(url):
        pace.wait_douyin(url)
    opts = video_sources.ydl_options(a.DATA, cookie_file or None)
    opts.update(noplaylist=not playlist, playlistend=max_items if playlist else 1,
                extract_flat=False, skip_download=True, quiet=True, socket_timeout=45,
                retries=1, extractor_retries=1)
    try:
        with YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as exc:
        raise CenterError('解析失败：' + str(exc)[:400]) from exc
    return info if isinstance(info, dict) else {}


def _bili_episodes(view: dict, ids: dict[str, Any], headers: dict[str, str], max_items: int) -> tuple[list[dict], dict]:
    season = view.get('ugc_season') or None
    season_meta: dict = season or {}
    if season:
        mid = int(season.get('mid') or ids.get('mid') or 0)
        sid = int(season.get('id') or ids.get('sid') or 0)
        archives, meta = _season_archives(mid, sid, headers, max_items) if mid and sid else ([], {})
        season_meta = meta or season
        cids = {}
        for section in season.get('sections') or []:
            for episode in section.get('episodes') or []:
                if episode.get('bvid') and episode.get('cid'):
                    cids[str(episode['bvid'])] = int(episode['cid'])
        episodes = [{
            'index': i, 'url': f'https://www.bilibili.com/video/{row.get("bvid")}',
            'title': row.get('title') or f'第 {i} 集', 'bvid': row.get('bvid') or '',
            'aid': int(row.get('aid') or 0), 'cid': cids.get(str(row.get('bvid') or ''), 0),
            'duration': float(row.get('duration') or 0), 'thumbnail': row.get('pic') or '',
            'selected': True,
            # 用户可能只是粘贴合集里的某一集；标出当前集，前端默认只勾它，
            # 避免“解析一个单集 → 默认全选 77 集 → 一键误下整个合集”。
            'current': str(row.get('bvid') or '') == str(view.get('bvid') or ids.get('bvid') or ''),
        } for i, row in enumerate(archives, 1)]
        if episodes:
            return episodes, season_meta
    pages = view.get('pages') or []
    current_page = int(ids.get('page') or 1)
    episodes = []
    if len(pages) > 1:
        for i, page in enumerate(pages, 1):
            episodes.append({
                'index': i, 'url': f'https://www.bilibili.com/video/{view.get("bvid") or ids.get("bvid")}?p={page.get("page") or i}',
                'title': page.get('part') or f'P{i}', 'bvid': view.get('bvid') or ids.get('bvid') or '',
                'aid': int(view.get('aid') or 0), 'cid': int(page.get('cid') or 0),
                'duration': float(page.get('duration') or 0), 'thumbnail': view.get('pic') or '',
                'selected': True,
            })
        for episode in episodes:
            if episode['index'] == current_page:
                episode['current'] = True
    else:
        page = pages[0] if pages else {}
        episodes.append({
            'index': 1, 'url': f'https://www.bilibili.com/video/{view.get("bvid") or ids.get("bvid")}/',
            'title': view.get('title') or '视频', 'bvid': view.get('bvid') or ids.get('bvid') or '',
            'aid': int(view.get('aid') or 0), 'cid': int(page.get('cid') or view.get('cid') or 0),
            'duration': float(view.get('duration') or page.get('duration') or 0),
            'thumbnail': view.get('pic') or '', 'selected': True,
        })
    return episodes, season_meta


def _bili_resolve(a, url: str, headers: dict[str, str], cookie_file: str, max_items: int) -> dict:
    ids = _bili_ids(url)
    view = _bili_view(ids, headers)
    account = _bili_nav(headers)
    seasons = view.get('ugc_season') if view else None
    if not view and ids.get('sid') and ids.get('mid'):
        archives, meta = _season_archives(int(ids['mid']), int(ids['sid']), headers, max_items)
        if not archives:
            raise CenterError('没有读到这个合集的视频')
        title = meta.get('title') or 'B 站合集'
        episodes = [{
            'index': i, 'url': f'https://www.bilibili.com/video/{row.get("bvid")}',
            'title': row.get('title') or f'第 {i} 集', 'bvid': row.get('bvid') or '',
            'aid': int(row.get('aid') or 0), 'cid': 0, 'duration': float(row.get('duration') or 0),
            'thumbnail': row.get('pic') or '', 'selected': True,
        } for i, row in enumerate(archives, 1)]
        info = _yt_info(a, episodes[0]['url'], cookie_file)
        qualities, best = quality_options(info)
        return {'ok': True, 'platform': 'bilibili', 'site': 'bilibili.com', 'title': title,
                'uploader': meta.get('name') or '', 'thumbnail': meta.get('cover') or '',
                'duration': sum(float(e['duration'] or 0) for e in episodes), 'url': url,
                'kind': 'season', 'season': {'id': ids.get('sid'), 'title': title, 'total': len(episodes)},
                'episodes': episodes[:max_items], 'qualities': qualities, 'best_height': best,
                'account': account, 'login_note': _account_note(account, best, 'bilibili'),
                'capabilities': {'video': True, 'audio': True, 'danmaku': True, 'comments': True,
                                 'cover': True, 'subtitles': True, 'fast': True},
                'truncated': len(archives) > max_items}
    if not view:
        raise CenterError('无法识别这个 B 站链接；请使用视频、合集或多 P 页面链接')
    episodes, season_meta = _bili_episodes(view, ids, headers, max_items)
    if not episodes:
        raise CenterError('这个视频没有可下载的分集')
    info = _yt_info(a, episodes[0]['url'], cookie_file)
    qualities, best = quality_options(info)
    title = (season_meta or {}).get('title') or view.get('title') or 'B 站视频'
    return {'ok': True, 'platform': 'bilibili', 'site': 'bilibili.com', 'title': title,
            'uploader': (view.get('owner') or {}).get('name') or '', 'thumbnail': view.get('pic') or '',
            'duration': float(view.get('duration') or 0) or sum(float(e['duration'] or 0) for e in episodes),
            'url': url, 'kind': 'season' if len(episodes) > 1 else 'single', 'season': seasons,
            'episodes': episodes[:max_items], 'qualities': qualities, 'best_height': best,
            'account': account, 'login_note': _account_note(account, best, 'bilibili'),
            'capabilities': {'video': True, 'audio': True, 'danmaku': True, 'comments': True,
                             'cover': True, 'subtitles': True, 'fast': True},
            'truncated': len(episodes) > max_items}


DIRECT_MEDIA_EXT = ('.mp4', '.mkv', '.webm', '.mov', '.m4v', '.avi', '.flv', '.ts')


def _direct_media_url(url: str) -> str:
    suffix = Path(urllib.parse.unquote(urllib.parse.urlparse(url).path)).suffix.lower()
    return suffix if suffix in DIRECT_MEDIA_EXT else ''


def _direct_candidate(url: str, headers: dict[str, str]) -> dict | None:
    suffix = _direct_media_url(url)
    if not suffix:
        return None
    total, ranged = fast_download.probe(url, headers)
    if total <= 0:
        return None
    filename = Path(urllib.parse.unquote(urllib.parse.urlparse(url).path)).name or ('video' + suffix)
    title = _safe_title(Path(filename).stem)
    quality = {'height': 0, 'label': 'Original file', 'codec': 'direct', 'fps': 0,
               'size': total, 'audio_size': 0, 'note': 'HTTP file'}
    return {'ok': True, 'platform': 'direct', 'site': urllib.parse.urlparse(url).hostname or '',
            'title': title, 'uploader': '', 'thumbnail': '', 'duration': 0,
            'url': url, 'kind': 'single', 'season': None,
            'episodes': [{'index': 1, 'url': url, 'title': title, 'platform': 'direct',
                          'bvid': '', 'aid': 0, 'cid': 0, 'duration': 0,
                          'thumbnail': '', 'selected': True}],
            'qualities': [quality], 'best_height': 0,
            'account': {'logged_in': False, 'vip': False}, 'login_note': '',
            'capabilities': {'video': True, 'audio': True, 'danmaku': False, 'comments': False,
                             'cover': False, 'subtitles': False, 'fast': bool(ranged)},
            'truncated': False}


def _generic_resolve(a, url: str, cookie_file: str, max_items: int) -> dict:
    direct = _direct_candidate(url, _headers(url, cookie_file))
    if direct:
        return direct
    info = _yt_info(a, url, cookie_file, playlist=True, max_items=max_items)
    entries = [e for e in (info.get('entries') or []) if isinstance(e, dict)]
    if entries:
        episodes = []
        for i, entry in enumerate(entries[:max_items], 1):
            link = entry.get('webpage_url') or entry.get('url') or ''
            if not str(link).startswith(('http://', 'https://')):
                continue
            episodes.append({'index': i, 'url': link, 'title': entry.get('title') or f'第 {i} 个视频',
                             'platform': entry.get('extractor_key') or '', 'bvid': '', 'aid': 0, 'cid': 0,
                             'duration': float(entry.get('duration') or 0),
                             'thumbnail': entry.get('thumbnail') or '', 'selected': True})
        if not episodes:
            raise CenterError('这个链接没有返回可下载的视频')
        probe_info = _yt_info(a, episodes[0]['url'], cookie_file) if episodes[0]['url'] != url else info
        qualities, best = quality_options(probe_info)
        return {'ok': True, 'platform': (info.get('extractor_key') or 'generic').lower(),
                'site': urllib.parse.urlparse(url).hostname or '', 'title': info.get('title') or '播放列表',
                'uploader': info.get('uploader') or '', 'thumbnail': info.get('thumbnail') or '',
                'duration': sum(float(e['duration'] or 0) for e in episodes), 'url': url,
                'kind': 'playlist', 'season': None, 'episodes': episodes, 'qualities': qualities,
                'best_height': best, 'account': {'logged_in': False, 'vip': False}, 'login_note': '',
                'capabilities': {'video': True, 'audio': True, 'danmaku': False, 'comments': False,
                                 'cover': True, 'subtitles': bool(info.get('subtitles')), 'fast': False},
                'truncated': len(info.get('entries') or []) > max_items}
    single_url = info.get('webpage_url') or url
    qualities, best = quality_options(info)
    return {'ok': True, 'platform': (info.get('extractor_key') or 'generic').lower(),
            'site': urllib.parse.urlparse(single_url).hostname or '', 'title': info.get('title') or '视频',
            'uploader': info.get('uploader') or '', 'thumbnail': info.get('thumbnail') or '',
            'duration': float(info.get('duration') or 0), 'url': url, 'kind': 'single', 'season': None,
            'episodes': [{'index': 1, 'url': single_url, 'title': info.get('title') or '视频',
                          'platform': info.get('extractor_key') or '', 'bvid': '', 'aid': 0, 'cid': 0,
                          'duration': float(info.get('duration') or 0),
                          'thumbnail': info.get('thumbnail') or '', 'selected': True}],
            'qualities': qualities, 'best_height': best,
            'account': {'logged_in': False, 'vip': False}, 'login_note': '',
            'capabilities': {'video': True, 'audio': True, 'danmaku': False, 'comments': False,
                             'cover': True,
                             'subtitles': bool(info.get('subtitles') or info.get('automatic_captions')),
                             'fast': False}, 'truncated': False}


def resolve(a, urls: list[str], login: bool = True, cookie_id: str = '', max_items: int = 500) -> list[dict]:
    imported = a.ANALYSIS_ENGINE.cookie_path(cookie_id) if cookie_id else ''
    results = []
    for raw in urls:
        url = str(raw or '').strip()
        if not url:
            continue
        cookie_file = imported
        owned = False
        if not cookie_file and login:
            cookie_file = str(a.browser_cookie_file('center-' + secrets.token_hex(5), url, True))
            owned = True
        try:
            expanded = _expand_short(url)
            headers = _headers(expanded, cookie_file)
            host = (urllib.parse.urlparse(expanded).hostname or '').lower()
            item = _bili_resolve(a, expanded, headers, cookie_file, max_items) if ('bilibili.com' in host or host in ('b23.tv', 'b23.tv.')) else _generic_resolve(a, expanded, cookie_file, max_items)
            item['requested_url'] = url
            results.append(item)
        except Exception as exc:
            results.append({'ok': False, 'url': url, 'error': str(exc)[:500]})
        finally:
            if owned and cookie_file:
                try:
                    Path(cookie_file).unlink(missing_ok=True)
                except OSError:
                    pass
    return results


_WINDOWS_RESERVED = {'CON', 'PRN', 'AUX', 'NUL', *{f'COM{i}' for i in range(1, 10)},
                     *{f'LPT{i}' for i in range(1, 10)}}


def _safe_title(value: str) -> str:
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', ' ', str(value or '')).strip()
    text = re.sub(r'\s+', ' ', text).strip(' .')
    # Windows 的 260 字符 MAX_PATH 很常见：保留 80 字符给“目录 + 扩展名”留余量。
    text = text[:80].strip(' .')
    if text.split('.')[0].upper() in _WINDOWS_RESERVED:
        text = '_' + text
    return text or 'video'


def _srt_time(seconds: float) -> str:
    seconds = max(0.0, float(seconds or 0))
    millis = int(round(seconds * 1000))
    h, rem = divmod(millis, 3600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f'{h:02d}:{m:02d}:{s:02d},{ms:03d}'


def _parse_srt(text: str) -> list[dict]:
    rows = []
    blocks = re.split(r'\r?\n\r?\n+', str(text or '').replace('\ufeff', '').strip())
    for block in blocks:
        lines = [line.strip('\ufeff') for line in block.splitlines() if line.strip()]
        if len(lines) < 2:
            continue
        timing = next((line for line in lines if '-->' in line), '')
        if not timing:
            continue
        match = re.search(r'(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})', timing)
        if not match:
            continue
        start = int(match.group(1)) * 3600 + int(match.group(2)) * 60 + int(match.group(3)) + int(match.group(4)) / 1000
        end = int(match.group(5)) * 3600 + int(match.group(6)) * 60 + int(match.group(7)) + int(match.group(8)) / 1000
        content = '\n'.join(lines[lines.index(timing) + 1:])
        if content.strip():
            rows.append({'start': start, 'end': end, 'text': content.strip()})
    return rows


def _merge_srt(primary: str, secondary: str) -> str:
    left = _parse_srt(primary)
    right = _parse_srt(secondary)
    merged = []
    for index, row in enumerate(left, 1):
        lines = [row['text']]
        for item in right:
            if item['start'] < row['end'] and item['end'] > row['start'] and item['text'] not in row['text'] and item['text'] not in lines:
                lines.append(item['text'])
        merged.append(f"{index}\n{_srt_time(row['start'])} --> {_srt_time(row['end'])}\n" + '\n'.join(lines))
    return '\n\n'.join(merged) + ('\n' if merged else '')


def _write_srt(path: Path, cues: list[dict]) -> None:
    rows = []
    for index, cue in enumerate(cues, 1):
        rows.append(f"{index}\n{_srt_time(cue.get('from', 0))} --> {_srt_time(cue.get('to', 0))}\n{str(cue.get('content') or '').strip()}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('\n\n'.join(rows) + ('\n' if rows else ''), encoding='utf-8')


def _download_url(url: str, target: Path, headers: dict[str, str], timeout: int = 40) -> int:
    if not url:
        return 0
    if url.startswith('//'):
        url = 'https:' + url
    target.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(url, headers=dict(headers))
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response, target.open('wb') as stream:
            length = 0
            while True:
                block = response.read(1024 * 1024)
                if not block:
                    break
                stream.write(block)
                length += len(block)
        return length
    except (OSError, urllib.error.URLError) as exc:
        raise CenterError(f'下载附加文件失败：{exc}') from exc


def _bili_subtitles(bvid: str, cid: int, headers: dict[str, str]) -> list[dict]:
    if not bvid or not cid:
        return []
    try:
        data = _api('/x/player/v2', {'bvid': bvid, 'cid': cid}, headers)
    except CenterError:
        return []
    if data.get('code') != 0:
        return []
    rows = ((data.get('data') or {}).get('subtitle') or {}).get('subtitles') or []
    return [row for row in rows if isinstance(row, dict) and row.get('subtitle_url')]


def _fetch_subtitles(base: Path, bvid: str, cid: int, headers: dict[str, str], mode: str) -> tuple[list[str], str]:
    warnings = []
    subtitles = base / 'subtitles'
    subtitles.mkdir(parents=True, exist_ok=True)
    tracks = _bili_subtitles(bvid, cid, headers)
    if not tracks:
        warnings.append('未找到 CC 字幕；视频仍已保存')
        return warnings, ''
    written = []
    for track in tracks:
        lang = str(track.get('lan') or 'und').replace('/', '-')
        url = str(track.get('subtitle_url') or '')
        if url.startswith('//'):
            url = 'https:' + url
        try:
            data = _json(url, headers)
            cues = data.get('body') or data.get('subtitles') or []
            if cues:
                target = subtitles / f'{lang}.srt'
                _write_srt(target, cues)
                written.append(lang)
        except Exception as exc:
            warnings.append(f'{track.get("lan_doc") or lang} 字幕读取失败：{str(exc)[:120]}')
    bilingual = ''
    if mode == 'bilingual' and written:
        zh = next((lang for lang in written if lang.lower().startswith(('zh', 'ai-zh'))), '')
        en = next((lang for lang in written if lang.lower().startswith('en')), '')
        if zh and en:
            path = subtitles / 'bilingual.srt'
            path.write_text(_merge_srt((subtitles / f'{zh}.srt').read_text(encoding='utf-8'),
                                       (subtitles / f'{en}.srt').read_text(encoding='utf-8')), encoding='utf-8')
            bilingual = str(path)
        elif zh:
            (subtitles / 'bilingual.srt').write_text((subtitles / f'{zh}.srt').read_text(encoding='utf-8'), encoding='utf-8')
            warnings.append('只有中文字幕，未找到英文轨道；双语文件使用中文原文')
        else:
            warnings.append('没有中文字幕，无法生成中英双语字幕')
    return warnings, bilingual


def _generic_subtitles(base: Path, info: dict, headers: dict[str, str], mode: str) -> tuple[list[str], str]:
    warnings = []
    subtitles = base / 'subtitles'
    subtitles.mkdir(parents=True, exist_ok=True)
    tracks = info.get('subtitles') or {}
    automatic = info.get('automatic_captions') or {}
    wanted = ('zh-Hans', 'zh-CN', 'zh', 'en', 'en-US')
    written = []
    for lang in wanted:
        entries = tracks.get(lang) or automatic.get(lang) or []
        for entry in entries:
            url = entry.get('url') if isinstance(entry, dict) else ''
            if not url:
                continue
            ext = str(entry.get('ext') or 'vtt').lstrip('.')
            target = subtitles / f'{lang}.{ext}'
            try:
                _download_url(url, target, headers)
                written.append(lang)
                break
            except Exception as exc:
                warnings.append(f'{lang} 字幕读取失败：{str(exc)[:120]}')
    bilingual = ''
    if mode == 'bilingual' and written:
        warnings.append('普通网站的双语字幕暂按原语言轨道保存；B 站可自动生成中英双语文件')
    return warnings, bilingual


def _bili_comments(aid: int, limit: int, headers: dict[str, str]) -> tuple[int, list[dict]]:
    if not aid:
        return 0, []
    rows: list[dict] = []
    page = 1
    while len(rows) < limit and page <= 50:
        try:
            data = _api('/x/v2/reply', {'type': 1, 'oid': aid, 'pn': page, 'ps': 20, 'sort': 2}, headers)
        except CenterError:
            break
        if data.get('code') != 0:
            break
        replies = ((data.get('data') or {}).get('replies')) or []
        if not replies:
            break
        rows.extend(replies)
        page += 1
    rows = rows[:limit]
    return len(rows), rows


def _bili_danmaku(cid: int, headers: dict[str, str]) -> str:
    if not cid:
        return ''
    url = f'https://comment.bilibili.com/{cid}.xml'
    try:
        req_headers = dict(headers)
        # 评论/弹幕服务器默认会按 Accept-Encoding 返回 br 或 gzip 压缩体，
        # urllib 不会自动解压。上一版把压缩字节直接写成 danmaku.xml，播放器
        # 和 XML 解析器都读不了。这里显式要求原文，并对压缩体兜底解压。
        req_headers['Accept-Encoding'] = 'identity'
        request = urllib.request.Request(url, headers=req_headers)
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read()
            encoding = (response.headers.get('Content-Encoding') or '').lower().strip()
        if encoding == 'gzip' or raw[:2] == b'\x1f\x8b':
            raw = gzip.decompress(raw)
        elif encoding == 'deflate' or (not encoding and raw[:1] not in (b'<', b'\xef')):
            try:
                raw = zlib.decompress(raw)
            except zlib.error:
                raw = zlib.decompress(raw, -zlib.MAX_WBITS)
        elif encoding == 'br':
            try:
                import brotli
                raw = brotli.decompress(raw)
            except Exception as exc:
                raise CenterError('弹幕压缩格式无法解压') from exc
        text = raw.decode('utf-8', errors='replace')
        if '<' not in text[:200]:
            raise CenterError('弹幕接口返回了无法识别的数据')
        return text
    except CenterError:
        raise
    except (OSError, urllib.error.URLError, ValueError, zlib.error):
        return ''


def _cover(url: str, base: Path, headers: dict[str, str]) -> str:
    if not url:
        return ''
    if url.startswith('//'):
        url = 'https:' + url
    target = base / 'cover.jpg'
    try:
        _download_url(url, target, headers)
        return str(target)
    except CenterError:
        return ''


def _choose_formats(info: dict, max_height: int, need_video: bool, need_audio: bool,
                    mute: bool, codec: str = '') -> tuple[dict | None, dict | None]:
    formats = _video_formats(info)
    videos = [f for f in formats if f.get('vcodec') not in (None, '', 'none') and f.get('height')]
    audios = [f for f in formats if _is_audio_format(f)]
    video = None
    if need_video and videos:
        usable = [f for f in videos if not max_height or int(f.get('height') or 0) <= max_height]
        if not usable:
            usable = videos
        if codec:
            wanted = [f for f in usable if _codec(f) == codec]
            if wanted:
                usable = wanted
        video = max(usable, key=lambda f: (int(f.get('height') or 0), float(f.get('tbr') or 0)))
    audio = None
    if audios and (need_audio or not mute or not need_video):
        audio = max(audios, key=lambda f: float(f.get('abr') or f.get('tbr') or 0))
    if video and not mute and video.get('acodec') not in (None, '', 'none'):
        audio = None
    return video, audio


def _direct_capable(fmt: dict | None) -> bool:
    if not fmt or not fmt.get('url'):
        return False
    return str(fmt.get('protocol') or '').lower() in ('http', 'https') and not fmt.get('fragments')


def _stream_headers(info: dict, fmt: dict) -> dict[str, str]:
    headers = {'User-Agent': str((info.get('http_headers') or {}).get('User-Agent') or _headers('https://www.bilibili.com/')['User-Agent'])}
    headers.update({str(k): str(v) for k, v in (info.get('http_headers') or {}).items()})
    headers.update({str(k): str(v) for k, v in (fmt.get('http_headers') or {}).items()})
    for key in list(headers):
        if key.lower() in ('host', 'content-length', 'range', 'connection'):
            headers.pop(key, None)
    return headers


def _ffmpeg_merge(a, jid: str, video: Path, audio: Path | None, target: Path, mute: bool) -> None:
    args = ['-i', str(video)]
    if audio and not mute:
        args += ['-i', str(audio)]
    args += ['-c', 'copy']
    # 只有用户明确要“无音轨”时才 -an。audio=None 也可能是选中的视频流本身自带音轨，
    # 这时加 -an 会把原声一起剥掉（上一版“完整视频没声音”的第二个入口）。
    if mute:
        args += ['-an']
    args += ['-movflags', '+faststart', str(target)]
    a.run_ffmpeg(jid, args, private=True)


def _ffmpeg_audio(a, jid: str, source: Path, target: Path, codec: str) -> None:
    if codec == 'mp3':
        args = ['-i', str(source), '-vn', '-c:a', 'libmp3lame', '-b:a', '192k', str(target)]
    else:
        args = ['-i', str(source), '-vn', '-c:a', 'copy', str(target)]
    a.run_ffmpeg(jid, args, private=True)


def _direct_download(a, jid: str, info: dict, video: dict | None, audio: dict | None,
                     base: Path, title: str, content: dict, connections: int,
                     need_video: bool, need_audio: bool, mute: bool) -> Path:
    video_raw = base / 'video.m4s'
    audio_raw = base / 'audio.m4s'
    total = _format_size(video or {}) + _format_size(audio or {})
    done = [0]
    last = [0.0]

    def progress(value: int, size: int, speed: float, eta: float):
        now = time.monotonic()
        if now - last[0] < .35:
            return
        last[0] = now
        percent = min(88, 4 + (value / total * 84)) if total else 4
        a.change(jid, progress=round(percent), message='下载音视频流',
                 progress_indeterminate=not bool(total),
                 progress_detail={'stage': 'video' if need_video and value <= _format_size(video or {}) else 'audio',
                                  'current_file': title, 'downloaded_bytes': value,
                                  'total_bytes': total, 'speed': speed, 'eta': eta})

    if video and need_video:
        fast_download.download(video['url'], video_raw, _stream_headers(info, video),
                               connections=connections,
                               progress=lambda v, s, sp, eta: progress(v, s, sp, eta),
                               check=lambda: a.check_cancel(jid),
                               stop_event=a.EVENTS.get(jid))
        expected = _format_size(video or {})
        actual = video_raw.stat().st_size if video_raw.is_file() else 0
        if expected and actual < expected - max(1024, int(expected * 0.005)):
            video_raw.unlink(missing_ok=True)
            raise fast_download.DownloadError(f'视频流大小不正确（{actual}/{expected}）')
        done[0] += expected
    if audio and (need_audio or not mute):
        fast_download.download(audio['url'], audio_raw, _stream_headers(info, audio),
                               connections=max(2, connections // 2),
                               progress=lambda v, s, sp, eta: progress(done[0] + v, s, sp, eta),
                               check=lambda: a.check_cancel(jid),
                               stop_event=a.EVENTS.get(jid))
        expected = _format_size(audio or {})
        actual = audio_raw.stat().st_size if audio_raw.is_file() else 0
        if expected and actual < expected - max(1024, int(expected * 0.005)):
            audio_raw.unlink(missing_ok=True)
            raise fast_download.DownloadError(f'音频流大小不正确（{actual}/{expected}）')

    target_video = base / (title + '.mp4')
    if need_video:
        _ffmpeg_merge(a, jid, video_raw, audio_raw if audio and not mute else None, target_video, mute)
    audio_target = None
    if need_audio:
        codec = str(content.get('audio_format') or 'm4a').lower()
        audio_target = base / (title + ('.mp3' if codec == 'mp3' else '.m4a'))
        if audio_raw.is_file():
            _ffmpeg_audio(a, jid, audio_raw, audio_target, codec)
        elif need_video and target_video.is_file() and not mute:
            _ffmpeg_audio(a, jid, target_video, audio_target, codec)
    if audio_raw.is_file():
        audio_raw.unlink(missing_ok=True)
    if video_raw.is_file() and need_video:
        video_raw.unlink(missing_ok=True)
    return target_video if need_video else (audio_target or base / (title + '.m4a'))


def _ytdlp_download(a, jid: str, url: str, cookie_file: str, max_height: int,
                    need_video: bool, need_audio: bool, mute: bool,
                    content: dict, base: Path, title: str, codec: str = '') -> Path:
    from yt_dlp import YoutubeDL

    def progress(info):
        if info.get('status') not in ('downloading', 'finished'):
            return
        total = info.get('total_bytes') or info.get('total_bytes_estimate') or 0
        downloaded = info.get('downloaded_bytes') or 0
        percent = (downloaded / total * 88 + 4) if total else 4
        a.change(jid, progress=round(min(92, percent)), message='下载音视频',
                 progress_indeterminate=not bool(total),
                 progress_detail={'stage': 'video' if need_video else 'audio',
                                  'current_file': title, 'downloaded_bytes': downloaded,
                                  'total_bytes': total, 'speed': info.get('speed'),
                                  'eta': info.get('eta')})

    def selector():
        if not need_video:
            return 'bestaudio/best'
        want = {'H.264': '[vcodec^=avc]', 'H.265': '[vcodec^=hev]', 'AV1': '[vcodec^=av01]'}.get(codec, '')
        if mute:
            return f'bv*{want}[height<=?{max_height}]/b[height<=?{max_height}]' if max_height else f'bv*{want}/b'
        return (f'bv*{want}[height<=?{max_height}]+ba/b[height<=?{max_height}]' if max_height
                else f'bv*{want}+ba/b')

    opts = video_sources.ydl_options(a.DATA, cookie_file or None)
    opts.update(outtmpl=str(base / 'download.%(ext)s'), format=selector(),
                merge_output_format='mp4', ffmpeg_location=a.FFMPEG, quiet=True,
                progress_hooks=[progress], socket_timeout=35, retries=2,
                fragment_retries=2, concurrent_fragment_downloads=max(1, min(8, int(content.get('_connections') or 1))),
                postprocessor_hooks=[lambda d: a.check_cancel(jid)], windowsfilenames=True)
    if not need_video:
        opts['postprocessors'] = [{'key': 'FFmpegExtractAudio',
                                   'preferredcodec': str(content.get('audio_format') or 'm4a').lower(),
                                   'preferredquality': '192'}]
    try:
        with YoutubeDL(opts) as ydl:
            ydl.extract_info(url, download=True)
    except Exception as exc:
        raise CenterError('下载引擎失败：' + str(exc)[:400]) from exc
    candidates = sorted((p for p in base.glob('download.*') if p.is_file()),
                        key=lambda p: p.stat().st_mtime, reverse=True)
    source = next((p for p in candidates if p.suffix.lower() in ('.mp4', '.mkv', '.webm', '.m4a', '.mp3', '.opus', '.ogg', '.flac')), None)
    if not source:
        raise CenterError('下载完成但没有找到输出文件')
    if need_video:
        target = base / (title + '.mp4')
        if source.suffix.lower() == '.mp4':
            if source != target:
                source.replace(target)
        else:
            a.run_ffmpeg(jid, ['-i', str(source), '-c', 'copy', str(target)], private=True)
            source.unlink(missing_ok=True)
        if need_audio:
            audio_codec = str(content.get('audio_format') or 'm4a').lower()
            audio_target = base / (title + ('.mp3' if audio_codec == 'mp3' else '.m4a'))
            _ffmpeg_audio(a, jid, target, audio_target, audio_codec)
        return target
    audio_codec = str(content.get('audio_format') or 'm4a').lower()
    target = base / (title + ('.mp3' if audio_codec == 'mp3' else '.m4a'))
    if source.suffix.lower() == target.suffix.lower():
        source.replace(target)
    else:
        _ffmpeg_audio(a, jid, source, target, audio_codec)
        source.unlink(missing_ok=True)
    return target


def _relative_files(base: Path, paths: list[str]) -> list[str]:
    result = []
    for value in paths:
        try:
            path = Path(value)
            result.append(path.relative_to(base).as_posix() if path.is_absolute() else str(value))
        except (OSError, ValueError):
            result.append(str(value))
    return sorted(set(result))


def _metadata_for(info: dict | None, url: str, title: str, quality: dict | None,
                  content: dict, files: list[str], warnings: list[str]) -> dict:
    payload = {
        'source': url, 'title': title, 'resolved_title': (info or {}).get('title') or title,
        'uploader': (info or {}).get('uploader') or '', 'duration': (info or {}).get('duration') or 0,
        'quality': quality or {}, 'content': content, 'files': files, 'warnings': warnings,
        'downloaded_at': time.strftime('%Y-%m-%d %H:%M:%S'), 'software': 'LumaDesk Studio',
    }
    for key in ('bvid', 'aid', 'cid', 'webpage_url'):
        if (info or {}).get(key):
            payload[key] = info[key]
    return payload


def _cleanup_partials(base: Path) -> None:
    """Remove only unfinished temp files; never touch a completed output."""
    for pattern in ('video.m4s', 'audio.m4s', 'download.*', '*.part', '.*.part', '*.ytdl'):
        for raw in base.glob(pattern):
            try:
                raw.unlink(missing_ok=True)
            except OSError:
                pass
    for raw in base.glob('.*.fastdl'):
        if raw.is_dir():
            shutil.rmtree(raw, ignore_errors=True)


def download_job(a, jid: str, request: dict) -> str:
    job = a.job_by_id(jid)
    base = Path(job['directory'])
    base.mkdir(parents=True, exist_ok=True)
    center = dict(request or {})
    content = dict(center.get('content') or {})
    item = dict(center.get('item') or {})
    url = str(center.get('url') or job.get('source') or '')
    title = _safe_title(str(center.get('title') or job.get('title') or '视频').replace('下载中心 · ', '', 1))
    max_height = int(center.get('max_height') or 0)
    codec = str(center.get('codec') or '')
    connections = int(center.get('connections') or 8)
    login = bool(center.get('login', True))
    imported = a.ANALYSIS_ENGINE.cookie_path(center.get('cookie_id', '')) if center.get('cookie_id') else ''
    cookie_file = ''
    warnings: list[str] = []
    saved: list[str] = []
    info: dict | None = None
    quality: dict | None = None
    try:
        a.change(jid, status='running', message='准备下载', progress=1, progress_detail={},
                 progress_indeterminate=True, started=time.time())
        if pace.is_douyin(url):
            # 下载中心默认 3 路并发；抖音单独排队，避免连续请求触发验证。
            a.change(jid, message='抖音任务排队中：稍等几秒再请求，降低触发验证的概率…', progress=1)
            pace.wait_douyin(url, cancel=lambda: a.check_cancel(jid))
        # Cookie 读取可能拉起登录浏览器，必须放在任务级 try 内：超时只会让当前任务失败，
        # 不会把异常冒到 HTTP 层，也不影响同批次其他条目。
        cookie_file = str(imported or a.browser_cookie_file(jid, url, login))
        headers = _headers(url, cookie_file)
        platform = str(center.get('platform') or '').lower()
        bili = 'bilibili' in platform or 'bilibili.com' in url
        need_video = bool(content.get('video', True))
        need_audio_file = bool(content.get('audio', False))
        mute = bool(content.get('mute', False))
        if not need_video and not need_audio_file:
            raise CenterError('请至少选择视频或音频中的一项')

        inferred: dict[str, Any] = {}
        if bili:
            try:
                # 抖音的等待已在任务开始时完成，这里不再重复等待。
                info = _yt_info(a, url, cookie_file, throttle=False)
                inferred['bvid'] = info.get('bvid') or info.get('id') or ''
                inferred['aid'] = info.get('aid') or 0
                inferred['cid'] = info.get('cid') or 0
                inferred['thumbnail'] = info.get('thumbnail') or ''
            except CenterError as exc:
                warnings.append(str(exc))
            quality_list, _ = quality_options(info or {})
            quality = None
            if max_height:
                wanted = [q for q in quality_list
                          if q['height'] == max_height and (not codec or q.get('codec') == codec)]
                if not wanted:
                    wanted = [q for q in quality_list if q['height'] <= max_height]
                quality = wanted[0] if wanted else None
            else:
                quality = quality_list[0] if quality_list else None
            if need_video:
                video_fmt, audio_fmt = _choose_formats(info or {}, max_height, True, need_audio_file, mute, codec)
                if _direct_capable(video_fmt):
                    try:
                        saved_path = _direct_download(a, jid, info or {}, video_fmt, audio_fmt, base, title,
                                                      content, connections, True, need_audio_file, mute)
                        saved.append(str(saved_path))
                        a.change(jid, message='音视频流已下载，正在整理附加内容', progress=88,
                                 progress_detail={'stage': 'finalize', 'current_file': title,
                                                  'downloaded_bytes': 0, 'total_bytes': 0})
                    except a.Cancelled:
                        raise
                    except Exception as exc:
                        warnings.append('多连接直链下载失败，改用内置下载引擎：' + str(exc)[:160])
                        for raw in base.glob('*.m4s'):
                            raw.unlink(missing_ok=True)
                        saved_path = _ytdlp_download(a, jid, url, cookie_file, max_height, True,
                                                     need_audio_file, mute, {**content, '_connections': connections},
                                                     base, title, codec)
                        saved.append(str(saved_path))
                else:
                    saved_path = _ytdlp_download(a, jid, url, cookie_file, max_height, True,
                                                 need_audio_file, mute, {**content, '_connections': connections},
                                                 base, title, codec)
                    saved.append(str(saved_path))
            else:
                audio_fmt = _choose_formats(info or {}, 0, False, True, mute)[1]
                if _direct_capable(audio_fmt):
                    try:
                        saved_path = _direct_download(a, jid, info or {}, None, audio_fmt, base, title,
                                                      content, connections, False, True, mute)
                        saved.append(str(saved_path))
                    except a.Cancelled:
                        raise
                    except Exception as exc:
                        warnings.append('多连接音频下载失败，改用内置下载引擎：' + str(exc)[:160])
                        for raw in base.glob('*.m4s'):
                            raw.unlink(missing_ok=True)
                        saved_path = _ytdlp_download(a, jid, url, cookie_file, 0, False, True, mute,
                                                     {**content, '_connections': connections}, base, title)
                        saved.append(str(saved_path))
                else:
                    saved_path = _ytdlp_download(a, jid, url, cookie_file, 0, False, True, mute,
                                                 {**content, '_connections': connections}, base, title)
                    saved.append(str(saved_path))
        else:
            direct_suffix = _direct_media_url(url)
            if direct_suffix:
                target = base / (title + direct_suffix)
                total, _ = fast_download.probe(url, headers)
                last = [0.0]

                def direct_progress(value, size, speed, eta):
                    now = time.monotonic()
                    if now - last[0] < .35:
                        return
                    last[0] = now
                    a.change(jid, progress=round(min(88, 4 + (value / (total or size or 1) * 84))),
                             message='多连接下载直链', progress_indeterminate=not bool(total or size),
                             progress_detail={'stage': 'download', 'current_file': title,
                                              'downloaded_bytes': value,
                                              'total_bytes': total or size,
                                              'speed': speed, 'eta': eta})

                fast_download.download(url, target, headers, connections=connections,
                                       progress=direct_progress,
                                       check=lambda: a.check_cancel(jid),
                                       stop_event=a.EVENTS.get(jid))
                actual = target.stat().st_size if target.is_file() else 0
                if (total and actual != total) or actual <= 0:
                    target.unlink(missing_ok=True)
                    raise CenterError(f'直链文件大小不正确（{actual}/{total}）')
                saved_path = target
                if need_video:
                    saved.append(str(saved_path))
                if need_audio_file:
                    codec = str(content.get('audio_format') or 'm4a').lower()
                    audio_target = base / (title + ('.mp3' if codec == 'mp3' else '.m4a'))
                    _ffmpeg_audio(a, jid, target, audio_target, codec)
                    saved.append(str(audio_target))
                    if not need_video:
                        target.unlink(missing_ok=True)
            else:
                saved_path = _ytdlp_download(a, jid, url, cookie_file, max_height, need_video,
                                             need_audio_file, mute, {**content, '_connections': connections},
                                             base, title)
                saved.append(str(saved_path))

        a.change(jid, message='保存视频信息', progress=89, progress_detail={'stage': 'finalize'})
        for value in saved:
            path = Path(value)
            if not path.is_file() or path.stat().st_size <= 0:
                raise CenterError('下载完成但输出文件为空：' + path.name)
        bvid = str(item.get('bvid') or center.get('bvid') or inferred.get('bvid') or '')
        cid = int(item.get('cid') or center.get('cid') or inferred.get('cid') or 0)
        aid = int(item.get('aid') or center.get('aid') or inferred.get('aid') or 0)
        # 弹幕/字幕只需要 cid，评论需要 aid。上一版只在 cid 缺失时才回查 view，
        # 于是“cid 已知、aid 缺失”的条目会静默跳过评论。
        if bili and (content.get('danmaku') or content.get('subtitles') or content.get('comments')) and (not cid or (content.get('comments') and not aid)):
            try:
                ids = _bili_ids(url)
                view = _bili_view(ids, headers)
                if view:
                    bvid = bvid or str(view.get('bvid') or '')
                    aid = aid or int(view.get('aid') or 0)
                    pages = view.get('pages') or []
                    page_no = int(ids.get('page') or 1)
                    cid = int((pages[min(page_no, len(pages)) - 1].get('cid') if pages else 0) or view.get('cid') or 0)
                    inferred['thumbnail'] = inferred.get('thumbnail') or view.get('pic') or ''
            except Exception as exc:
                warnings.append('读取 B 站视频编号失败：' + str(exc)[:120])

        if content.get('danmaku'):
            if cid:
                a.change(jid, message='保存弹幕', progress=90)
                xml = _bili_danmaku(cid, headers)
                if xml:
                    (base / 'danmaku.xml').write_text(xml, encoding='utf-8')
                    saved.append('danmaku.xml')
                else:
                    warnings.append('弹幕接口没有返回内容')
            else:
                warnings.append('这个条目没有 cid，跳过弹幕')

        if content.get('comments'):
            if aid:
                a.change(jid, message='读取评论', progress=91)
                count, rows = _bili_comments(aid, int(content.get('comments_limit') or 100), headers)
                if rows:
                    (base / 'comments.json').write_text(json.dumps({'count': count, 'items': rows}, ensure_ascii=False, indent=2), encoding='utf-8')
                    with (base / 'comments.csv').open('w', newline='', encoding='utf-8-sig') as stream:
                        writer = csv.writer(stream)
                        writer.writerow(['floor', 'like', 'ctime', 'member', 'content'])
                        for row in rows:
                            writer.writerow([row.get('floor'), row.get('like'), row.get('ctime'),
                                             (row.get('member') or {}).get('uname') or '',
                                             ((row.get('content') or {}).get('message') or '').replace('\n', ' ')])
                    saved.extend(['comments.json', 'comments.csv'])
                else:
                    warnings.append('评论接口没有返回内容，可能被风控或视频关闭了评论')
            else:
                warnings.append('这个条目没有 aid，跳过评论')

        cover_url = str((info or {}).get('thumbnail') or inferred.get('thumbnail') or item.get('thumbnail') or center.get('thumbnail') or '')
        if content.get('cover') and cover_url:
            if _cover(cover_url, base, headers):
                saved.append('cover.jpg')
            else:
                warnings.append('封面下载失败')
        elif content.get('cover'):
            warnings.append('没有可保存的封面')

        subtitle_mode = str(content.get('subtitles') or 'off')
        if subtitle_mode in ('original', 'bilingual'):
            if bili:
                a.change(jid, message='读取字幕', progress=92)
                sub_warnings, bilingual_path = _fetch_subtitles(base, bvid, cid, headers, subtitle_mode)
                warnings.extend(sub_warnings)
                saved.extend(str(p.relative_to(base)) for p in (base / 'subtitles').glob('*') if p.is_file())
                if bilingual_path:
                    saved.append(str(Path(bilingual_path).relative_to(base)))
            else:
                sub_warnings, _ = _generic_subtitles(base, info or {}, headers, subtitle_mode)
                warnings.extend(sub_warnings)
                saved.extend(str(p.relative_to(base)) for p in (base / 'subtitles').glob('*') if p.is_file())

        files = _relative_files(base, saved)
        metadata = _metadata_for(info, url, title, quality, content, files, warnings)
        (base / 'metadata.json').write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding='utf-8')
        saved.append('metadata.json')
        a.change(jid, message='整理文件', progress=96)
        a.write_bundle(jid, extra={'download_center': {'batch_id': center.get('batch_id', ''),
                                                       'warnings': warnings,
                                                       'saved': _relative_files(base, saved)}})
        for old in base.glob('download.*'):
            old.unlink(missing_ok=True)
        files = _relative_files(base, saved)
        a.change(jid, status='done', message='下载完成' + (f'；{warnings[0]}' if warnings else ''), progress=100,
                 progress_indeterminate=False,
                 progress_detail={'stage': 'done', 'current_file': title, 'downloaded_bytes': 0,
                                  'total_bytes': 0, 'files': files},
                 finished=time.time())
        return '下载完成' + (f'；{warnings[0]}' if warnings else '')
    except a.Cancelled:
        # 取消后不要留半截 .m4s / download.part：它们既不能播放，又会在磁盘上堆积。
        _cleanup_partials(base)
        a.change(jid, status='cancelled', message='已取消，未完成的临时文件已清理', finished=time.time())
        raise
    except Exception as exc:
        if a.EVENTS.get(jid) is not None and a.EVENTS[jid].is_set():
            _cleanup_partials(base)
            a.change(jid, status='cancelled', message='已取消，未完成的临时文件已清理', finished=time.time())
            raise a.Cancelled() from exc
        _cleanup_partials(base)
        a.change(jid, status='error', message='下载失败：' + str(exc)[:300], error=str(exc)[:1000],
                 finished=time.time())
        raise
    finally:
        if not imported and cookie_file:
            try:
                Path(cookie_file).unlink(missing_ok=True)
            except OSError:
                pass

