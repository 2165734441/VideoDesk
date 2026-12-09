"""Quick rough cut, quick image edit, storage routing and idle-memory release.

The long-form editor is a three-track Qt timeline; this module is the smaller
tool that opens from any page: drop a video, keep the good parts, crop, change
volume, add one line of text, grab a frame, export. It writes results into the
material folder so the library stays self-describing:

    <素材文件夹>/剪辑/            视频粗剪、抽帧
    <素材文件夹>/图片修整/        图片粗修
    <素材文件夹>/AI包/            AI 分析包（新生成的）

It never loads the whole video into memory: ffmpeg streams the cuts and the
browser only holds the visible preview. Idle browser tabs/model buffers are
released on demand instead of lowering quality or thread counts.
"""
from __future__ import annotations

import ctypes
import gc
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from . import editor, storage

EDIT_DIR = '剪辑'
IMAGE_DIR = '图片修整'
FRAME_DIR = '剪辑/提取帧'
BACKUP_DIR = '剪辑/原片备份'
PACKAGE_DIR = 'AI包'

VIDEO_EXT = editor.VIDEO_EXT
IMAGE_EXT = editor.IMAGE_EXT

DEFAULT_TEMPLATE = '{name}_{date}-{time}'
ALLOWED_TEMPLATE = ('{name}', '{date}', '{time}', '{datetime}', '{job}')

_SOURCES: dict[str, dict] = {}
_SOURCES_LOCK = threading.Lock()
_SOURCE_TTL = 30 * 60


def _clean_name(value: str) -> str:
    text = str(value or '').strip()
    text = re.sub(r'[\\/:*?"<>|\r\n\t]', '_', text)
    text = re.sub(r'_+', '_', text).strip(' ._')
    return text[:120]


def render_name(template: str, source: Path, job_title: str = '', ext: str = '') -> str:
    """Name a generated file; ``{time}`` is HHMMSS, so the stamp is second-exact."""
    now = time.localtime()
    stem = _clean_name(source.stem) or '未命名'
    ext = ext or source.suffix or '.mp4'
    values = {
        '{name}': stem,
        '{job}': _clean_name(job_title) or stem,
        '{date}': time.strftime('%Y%m%d', now),
        '{time}': time.strftime('%H%M%S', now),
        '{datetime}': time.strftime('%Y%m%d-%H%M%S', now),
    }
    template = str(template or '').strip() or DEFAULT_TEMPLATE
    if '{' not in template:
        template = template + '_{time}'
    for token, value in values.items():
        template = template.replace(token, value)
    text = _clean_name(template)
    if not text:
        text = f'{stem}_{time.strftime("%Y%m%d-%H%M%S", now)}'
    return text + ext


def _unique(path: Path) -> Path:
    if not path.exists():
        return path
    for n in range(2, 1000):
        candidate = path.with_name(f'{path.stem}_{n}{path.suffix}')
        if not candidate.exists():
            return candidate
    return path.with_name(f'{path.stem}_{uuid.uuid4().hex[:6]}{path.suffix}')


def _register(path: Path, kind: str) -> str:
    key = uuid.uuid4().hex[:16]
    with _SOURCES_LOCK:
        _SOURCES[key] = {'path': str(path), 'kind': kind, 'at': time.time()}
        for old in [k for k, v in _SOURCES.items() if time.time() - v['at'] > _SOURCE_TTL]:
            _SOURCES.pop(old, None)
    return key


def _source_for(key: str) -> dict:
    with _SOURCES_LOCK:
        item = _SOURCES.get(key)
    if not item:
        raise HTTPException(404, '这个文件已经过期，请重新打开')
    path = Path(item['path'])
    if not path.is_file():
        raise HTTPException(404, '文件已被移动或删除')
    return {**item, 'path': path}


def resolve_source(a, job_id: str = '', file: str = '', path: str = '') -> tuple[Path, Path, str, dict | None]:
    """Return (file, base folder for generated output, job title, job)."""
    if job_id:
        job = a.job_by_id(job_id)
        root = Path(job['directory']).resolve()
        candidate = (root / file).resolve() if file else root
        if not candidate.is_relative_to(root) or not candidate.is_file():
            raise HTTPException(404, '素材文件不存在')
        suffix = candidate.suffix.lower()
        if suffix not in VIDEO_EXT and suffix not in IMAGE_EXT:
            raise HTTPException(400, '只支持视频或图片')
        return candidate, root, str(job.get('title') or ''), job
    if not path:
        raise HTTPException(400, '请先选择视频或图片')
    candidate = Path(str(path)).expanduser()
    if not candidate.is_absolute():
        raise HTTPException(400, '请使用完整的本机路径')
    if not candidate.is_file():
        raise HTTPException(404, '文件不存在')
    suffix = candidate.suffix.lower()
    if suffix not in VIDEO_EXT and suffix not in IMAGE_EXT:
        raise HTTPException(400, '只支持视频或图片')
    return candidate, candidate.resolve().parent, candidate.stem, None


def _out_dir(base: Path, kind: str) -> Path:
    folder = base / (IMAGE_DIR if kind == 'image' else EDIT_DIR)
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _ffprobe(a) -> str:
    for candidate in (Path(a.ROOT) / 'runtime-tools' / 'ffprobe.exe',
                      Path(str(a.FFMPEG)).with_name('ffprobe.exe'),
                      Path(a.ROOT) / 'engines' / 'ffmpeg' / 'ffprobe.exe'):
        if candidate.is_file():
            return str(candidate)
    return 'ffprobe'


def probe(a, source: Path) -> dict:
    info = editor.probe_media(source, _ffprobe(a))
    kind = 'image' if source.suffix.lower() in IMAGE_EXT else 'video'
    return {**info, 'name': source.name, 'kind': kind,
            'size': source.stat().st_size, 'key': _register(source, kind)}


class SourceRequest(BaseModel):
    job_id: str = ''
    file: str = ''
    path: str = ''


class TextClip(BaseModel):
    text: str = Field(default='', max_length=500)
    start: float = 0
    end: float = 0
    position: str = 'bottom'
    size: int = Field(default=42, ge=10, le=200)
    color: str = '#ffffff'
    box: bool = True


class Segment(BaseModel):
    start: float = 0
    end: float = 0


class Crop(BaseModel):
    x: float = 0
    y: float = 0
    w: float = 1
    h: float = 1


class ExportRequest(SourceRequest):
    template: str = ''
    name: str = ''
    segments: list[Segment] = Field(default_factory=list)
    crop: Crop | None = None
    volume: float = Field(default=1.0, ge=0, le=4)
    texts: list[TextClip] = Field(default_factory=list)
    replace: bool = False


class FrameRequest(SourceRequest):
    at: float = 0
    template: str = ''


class ReplaceRequest(SourceRequest):
    new_path: str = ''
    backup: bool = True


class ImageRequest(SourceRequest):
    template: str = ''
    name: str = ''
    rotate: int = 0
    crop: Crop | None = None
    brightness: float = Field(default=1.0, ge=.2, le=3)
    contrast: float = Field(default=1.0, ge=.2, le=3)
    saturation: float = Field(default=1.0, ge=0, le=3)
    sharpen: float = Field(default=0, ge=0, le=3)
    text: str = Field(default='', max_length=200)
    text_size: int = Field(default=36, ge=8, le=200)
    text_color: str = '#ffffff'
    max_side: int = Field(default=0, ge=0, le=20000)
    format: str = ''


def _filter_path(path: Path) -> str:
    value = str(path).replace('\\', '/')
    return value.replace(':', '\\:').replace("'", "\\'")


def _font_file() -> str:
    for name in ('msyh.ttc', 'msyhbd.ttc', 'arial.ttf'):
        path = Path('C:/Windows/Fonts') / name
        if path.is_file():
            return _filter_path(path)
    return ''


def _text_escape(value: str) -> str:
    return (str(value).replace('\\', '\\\\').replace("'", "\\'")
            .replace(':', '\\:').replace('%', '\\%'))


def _segment_list(segments, duration: float) -> list[tuple[float, float]]:
    rows = []
    for item in segments or []:
        start = max(0.0, min(float(item.start), duration))
        end = max(0.0, min(float(item.end), duration))
        if end - start >= 0.05:
            rows.append((start, end))
    if not rows:
        rows = [(0.0, duration)]
    # Merge touching cuts so the graph stays small.
    merged = [list(rows[0])]
    for start, end in rows[1:]:
        if abs(start - merged[-1][1]) < 0.02:
            merged[-1][1] = end
        else:
            merged.append([start, end])
    return [(round(s, 3), round(e, 3)) for s, e in merged]


def export_video(a, ffmpeg: str, source: Path, out: Path, request: ExportRequest,
                 info: dict, cancel=None, progress=None) -> Path:
    duration = float(info.get('duration') or 0)
    if duration <= 0:
        raise ValueError('读不到视频时长，无法粗剪')
    segments = _segment_list(request.segments, duration)
    has_audio = bool(info.get('has_audio'))
    total = sum(end - start for start, end in segments) or duration
    temp_dir = Path(tempfile.mkdtemp(prefix='vd-quick-'))
    try:
        graph = []
        for i, (start, end) in enumerate(segments):
            graph.append(f'[0:v]trim=start={start:.3f}:end={end:.3f},setpts=PTS-STARTPTS[v{i}]')
            if has_audio:
                graph.append(f'[0:a]atrim=start={start:.3f}:end={end:.3f},asetpts=PTS-STARTPTS[a{i}]')
        if has_audio:
            inputs = ''.join(f'[v{i}][a{i}]' for i in range(len(segments)))
            graph.append(f'{inputs}concat=n={len(segments)}:v=1:a=1[vc][ac]')
        else:
            inputs = ''.join(f'[v{i}]' for i in range(len(segments)))
            graph.append(f'{inputs}concat=n={len(segments)}:v=1:a=0[vc]')
        label = 'vc'
        # libx264 + yuv420p need even dimensions; one-pixel rounding is
        # invisible and avoids an outright encode failure on odd-sized clips.
        graph.append(f'[{label}]scale=trunc(iw/2)*2:trunc(ih/2)*2[veven]')
        label = 'veven'
        crop = request.crop
        if crop and (crop.w < .999 or crop.h < .999 or crop.x > .001 or crop.y > .001):
            cx = max(0, min(crop.x, .99))
            cy = max(0, min(crop.y, .99))
            cw = max(.02, min(crop.w, 1 - cx))
            ch = max(.02, min(crop.h, 1 - cy))
            graph.append(
                f'[{label}]crop=w=floor(iw*{cw:.4f}/2)*2:h=floor(ih*{ch:.4f}/2)*2:'
                f'x=floor(iw*{cx:.4f}/2)*2:y=floor(ih*{cy:.4f}/2)*2[vcrop]')
            label = 'vcrop'
        if has_audio and abs(float(request.volume) - 1) > .01:
            graph.append(f'[ac]volume={float(request.volume):.3f}[avol]')
            audio_label = 'avol'
        else:
            audio_label = 'ac'
        font = _font_file()
        for i, item in enumerate(request.texts):
            text = str(item.text or '').strip()
            if not text:
                continue
            start = max(0.0, min(float(item.start), total))
            end = max(start + .2, min(float(item.end) or total, total))
            text_file = temp_dir / f'text-{i}.txt'
            text_file.write_text(text, encoding='utf-8')
            size = max(10, min(int(item.size), 200))
            color = item.color if re.fullmatch(r'#[0-9a-fA-F]{6}', item.color or '') else '#ffffff'
            if item.position == 'top':
                y = 'h*0.06'
            elif item.position == 'center':
                y = '(h-text_h)/2'
            else:
                y = 'h-text_h-h*0.06'
            box = ':box=1:boxcolor=black@0.55:boxborderw=12' if item.box else ''
            font_part = f"fontfile='{font}':" if font else ''
            graph.append(
                f"[{label}]drawtext={font_part}textfile='{_filter_path(text_file)}':"
                f"fontsize={size}:fontcolor={color}:borderw=2:bordercolor=black@0.85:"
                f"x=(w-text_w)/2:y={y}:enable='between(t\\,{start:.3f}\\,{end:.3f})'{box}[vt{i}]")
            label = f'vt{i}'
        partial = out.with_name('.' + out.stem + '.' + uuid.uuid4().hex[:6] + '.partial' + out.suffix)
        command = [str(ffmpeg), '-hide_banner', '-loglevel', 'error', '-y', '-i', str(source),
                   '-filter_complex', ';'.join(graph), '-map', f'[{label}]']
        if has_audio:
            command += ['-map', f'[{audio_label}]', '-c:a', 'aac', '-b:a', '160k']
        else:
            command += ['-an']
        command += ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20',
                    '-pix_fmt', 'yuv420p', '-movflags', '+faststart',
                    '-progress', 'pipe:1', '-nostats', str(partial)]
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding='utf-8', errors='replace', bufsize=1,
                                creationflags=flags)
        errors = []
        try:
            for line in proc.stdout or []:
                if cancel and cancel():
                    try: proc.kill()
                    except Exception: pass
                    raise editor.RenderCancelled()
                text = line.strip()
                if text.startswith('out_time_us='):
                    try:
                        done = max(0.0, float(text.split('=', 1)[1]) / 1_000_000)
                    except ValueError:
                        done = 0.0
                    if progress:
                        progress(min(.99, done / max(.1, total)))
                elif text and '=' not in text:
                    errors.append(text)
                    if len(errors) > 20:
                        errors.pop(0)
            code = proc.wait()
        finally:
            try: proc.stdout.close()
            except Exception: pass
        if code != 0 or not partial.is_file() or partial.stat().st_size == 0:
            partial.unlink(missing_ok=True)
            raise RuntimeError('编码失败：' + (' | '.join(errors[-4:]) or f'ffmpeg 退出码 {code}'))
        storage.relocate_file(partial, out)
        return out
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def export_frame(a, ffmpeg: str, source: Path, at: float, out: Path) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    partial = out.with_name('.' + out.stem + '.' + uuid.uuid4().hex[:6] + '.partial' + out.suffix)
    proc = subprocess.run(
        [str(ffmpeg), '-hide_banner', '-loglevel', 'error', '-y', '-ss', f'{max(0, at):.3f}',
         '-i', str(source), '-frames:v', '1', str(partial)],
        capture_output=True, timeout=120,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if proc.returncode != 0 or not partial.is_file() or partial.stat().st_size == 0:
        partial.unlink(missing_ok=True)
        raise RuntimeError('抽帧失败：' + (proc.stderr.decode('utf-8', 'replace')[-300:] if proc.stderr else ''))
    storage.relocate_file(partial, out)
    return out


def _pil():
    from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps
    return Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps


def edit_image(a, source: Path, out: Path, req: ImageRequest) -> Path:
    Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps = _pil()
    with Image.open(source) as opened:
        image = ImageOps.exif_transpose(opened)
        if req.rotate:
            image = image.rotate(-90 * int(req.rotate), expand=True)
        if req.crop:
            width, height = image.size
            cx, cy = max(0, min(req.crop.x, .99)), max(0, min(req.crop.y, .99))
            cw, ch = max(.02, min(req.crop.w, 1 - cx)), max(.02, min(req.crop.h, 1 - cy))
            box = (round(width * cx), round(height * cy),
                   round(width * (cx + cw)), round(height * (cy + ch)))
            if box[2] > box[0] and box[3] > box[1]:
                image = image.crop(box)
        if req.max_side and max(image.size) > req.max_side:
            image.thumbnail((req.max_side, req.max_side), Image.LANCZOS)
        image = ImageEnhance.Brightness(image).enhance(float(req.brightness))
        image = ImageEnhance.Contrast(image).enhance(float(req.contrast))
        image = ImageEnhance.Color(image).enhance(float(req.saturation))
        if req.sharpen > .01:
            image = image.filter(ImageFilter.UnsharpMask(radius=2, percent=int(min(300, req.sharpen * 100)), threshold=3))
        text = str(req.text or '').strip()
        if text:
            rgb = image.convert('RGB')
            draw = ImageDraw.Draw(rgb, 'RGBA')
            size = max(8, min(int(req.text_size), max(10, min(image.size) // 2)))
            try:
                font = ImageFont.truetype('C:/Windows/Fonts/msyh.ttc', size)
            except Exception:
                font = ImageFont.load_default()
            width, height = rgb.size
            box = draw.textbbox((0, 0), text, font=font)
            tw, th = box[2] - box[0], box[3] - box[1]
            x, y = (width - tw) / 2, height - th - max(16, height // 30)
            draw.rectangle([x - 12, y - 8, x + tw + 12, y + th + 8], fill=(0, 0, 0, 150))
            draw.text((x, y), text, font=font, fill=req.text_color if re.fullmatch(r'#[0-9a-fA-F]{6}', req.text_color or '') else '#ffffff')
            image = rgb
        suffix = (req.format or source.suffix).lower()
        if suffix not in ('.jpg', '.jpeg', '.png', '.webp'):
            suffix = '.jpg'
        if suffix in ('.jpg', '.jpeg'):
            image = image.convert('RGB')
        partial = out.with_name('.' + out.stem + '.' + uuid.uuid4().hex[:6] + '.partial' + suffix)
        options = {'quality': 92} if suffix in ('.jpg', '.jpeg', '.webp') else {'optimize': True}
        image.save(partial, **options)
        storage.relocate_file(partial, out)
        return out


def replace_original(a, source: Path, new_path: Path, job: dict | None, backup: bool = True,
                     copy: bool = False) -> dict:
    if not source.is_file() or not Path(new_path).is_file():
        raise HTTPException(404, '替换文件不存在')
    backup_path = None
    if backup:
        folder = source.parent / BACKUP_DIR
        folder.mkdir(parents=True, exist_ok=True)
        backup_path = _unique(folder / f'{source.stem}-{time.strftime("%Y%m%d-%H%M%S")}{source.suffix}')
        shutil.copy2(source, backup_path)
    if copy:
        # Keep the exported rough cut in 剪辑/ as well; only the source is
        # overwritten, so the user still has the version they just made.
        shutil.copy2(Path(new_path), source)
    else:
        storage.relocate_file(Path(new_path), source)
    if job:
        a.refresh_files(job['id'])
    return {'path': str(source), 'backup': str(backup_path) if backup_path else ''}


def _rss(pid: int) -> int:
    if os.name != 'nt':
        return 0

    class Counters(ctypes.Structure):
        _fields_ = [('cb', ctypes.c_ulong), ('PageFaultCount', ctypes.c_ulong),
                    ('PeakWorkingSetSize', ctypes.c_size_t), ('WorkingSetSize', ctypes.c_size_t),
                    ('QuotaPeakPagedPoolUsage', ctypes.c_size_t), ('QuotaPagedPoolUsage', ctypes.c_size_t),
                    ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t), ('QuotaNonPagedPoolUsage', ctypes.c_size_t),
                    ('PagefileUsage', ctypes.c_size_t), ('PeakPagefileUsage', ctypes.c_size_t),
                    ('PrivateUsage', ctypes.c_size_t)]

    kernel32, psapi = ctypes.windll.kernel32, ctypes.windll.psapi
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return 0
    try:
        counters = Counters()
        counters.cb = ctypes.sizeof(counters)
        if psapi.GetProcessMemoryInfo(ctypes.c_void_p(handle), ctypes.byref(counters), counters.cb):
            return int(counters.WorkingSetSize)
        return 0
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(handle))


def _process_tree() -> dict[int, tuple[int, str]]:
    if os.name != 'nt':
        return {}
    from ctypes import wintypes

    class Entry(ctypes.Structure):
        _fields_ = [('dwSize', ctypes.c_ulong), ('cntUsage', ctypes.c_ulong),
                    ('th32ProcessID', ctypes.c_ulong), ('th32DefaultHeapID', ctypes.c_size_t),
                    ('th32ModuleID', ctypes.c_ulong), ('cntThreads', ctypes.c_ulong),
                    ('th32ParentProcessID', ctypes.c_ulong), ('pcPriClassBase', ctypes.c_long),
                    ('dwFlags', ctypes.c_ulong), ('szExeFile', ctypes.c_wchar * 260)]

    kernel32 = ctypes.windll.kernel32
    kernel32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    kernel32.CreateToolhelp32Snapshot.argtypes = [ctypes.c_ulong, ctypes.c_ulong]
    kernel32.Process32FirstW.argtypes = [ctypes.c_void_p, ctypes.POINTER(Entry)]
    kernel32.Process32NextW.argtypes = [ctypes.c_void_p, ctypes.POINTER(Entry)]
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    snapshot = kernel32.CreateToolhelp32Snapshot(2, 0)
    rows = {}
    invalid = ctypes.c_void_p(-1).value
    if not snapshot or snapshot == invalid:
        return rows
    entry = Entry()
    entry.dwSize = ctypes.sizeof(entry)
    try:
        if kernel32.Process32FirstW(snapshot, ctypes.byref(entry)):
            while True:
                rows[int(entry.th32ProcessID)] = (int(entry.th32ParentProcessID), entry.szExeFile)
                if not kernel32.Process32NextW(snapshot, ctypes.byref(entry)):
                    break
    finally:
        kernel32.CloseHandle(snapshot)
    return rows


def _trim_working_set() -> bool:
    """Give Windows back pages that Python no longer touches.

    This is only called after an explicit release or a long idle window.  It
    changes no quality/thread setting: pages fault back in when used again.
    """
    if os.name != 'nt':
        return False
    try:
        kernel32 = ctypes.windll.kernel32
        psapi = ctypes.WinDLL('psapi.dll')
        handle = kernel32.GetCurrentProcess()
        return bool(psapi.EmptyWorkingSet(handle))
    except Exception:
        return False


def memory_status(a) -> dict:
    own = os.getpid()
    rows = _process_tree()
    children = {}
    queue = [own]
    while queue:
        parent = queue.pop()
        for pid, (ppid, name) in rows.items():
            if ppid == parent and pid not in children:
                children[pid] = {'pid': pid, 'name': name, 'mb': round(_rss(pid) / 1048576, 1)}
                queue.append(pid)
    browser = []
    has_browser = any('msedge' in item['name'].lower() or 'chrome' in item['name'].lower()
                      for item in children.values())
    if not has_browser:
        try:
            from .verify_window import _profile_pids
            for pid in _profile_pids(getattr(a.BROWSER, 'profile', '')):
                if pid not in children:
                    browser.append({'pid': pid, 'name': 'browser', 'mb': round(_rss(pid) / 1048576, 1)})
        except Exception:
            pass
    total = sum(item['mb'] for item in children.values()) + sum(item['mb'] for item in browser)
    return {'own_mb': round(_rss(own) / 1048576, 1), 'children': sorted(children.values(), key=lambda x: -x['mb'])[:12],
            'browser': browser[:12], 'total_mb': round(total + _rss(own) / 1048576, 1),
            'pages': len(getattr(a.BROWSER, 'scratch', ())),
            'idle_minutes': int((a.SETTINGS.get('quick') or {}).get('idle_minutes') or 10)}


def release_idle(a) -> dict:
    before = memory_status(a)
    released = 0

    def cleanup():
        try:
            return a.BROWSER.trim_idle(force=True)
        except Exception:
            return 0

    try:
        # Playwright's sync API is bound to the browser worker thread.
        released = a.BROWSER.submit(cleanup).result(timeout=25)
    except Exception:
        released = 0
    gc.collect(2)
    gc.collect(2)
    trimmed = _trim_working_set()
    return {'message': f'已释放 {released} 个闲置浏览器标签，并回收 Python 空闲内存' + ('，已让出闲置工作集' if trimmed else ''),
            'before_mb': before['total_mb'], 'after_mb': memory_status(a)['total_mb'], 'working_set_trimmed': trimmed}


def start_reaper(a) -> None:
    """Trim parked browser tabs after an idle period, never during work."""
    stop = threading.Event()
    last_deep = [0.0]

    def loop():
        while not stop.wait(45):
            try:
                if getattr(a.BROWSER, 'busy', False) or a.BROWSER.depth():
                    continue
                with a.LOCK:
                    busy = any(job.get('status') in ('running', 'queued') for job in a.JOBS.values())
                if busy:
                    continue
                idle = int((a.SETTINGS.get('quick') or {}).get('idle_minutes') or 10) * 60

                def trim():
                    try: return a.BROWSER.trim_idle(idle_seconds=idle, keep_warm=False)
                    except Exception: return 0

                a.BROWSER.submit(trim)
                # Deep collection is rare (once per five idle minutes).  It
                # only runs when no browser request and no task is active.
                if time.monotonic() - last_deep[0] > 300:
                    gc.collect(2)
                    _trim_working_set()
                    last_deep[0] = time.monotonic()
            except Exception:
                continue

    threading.Thread(target=loop, name='idle-reaper', daemon=True).start()


class QuickSettings(BaseModel):
    template: str = DEFAULT_TEMPLATE
    external_editor: str = ''
    idle_minutes: int = Field(default=10, ge=1, le=120)


def install(app, a):
    @app.post('/api/quicktools/source')
    def source_info(req: SourceRequest):
        path, base, title, job = resolve_source(a, req.job_id, req.file, req.path)
        info = probe(a, path)
        info.update({'base': str(base), 'title': title, 'job_id': job['id'] if job else ''})
        return info

    @app.get('/api/quicktools/media/{key}')
    def source_media(key: str, token: str = ''):
        if token != a.TOKEN:
            raise HTTPException(403, '链接已过期')
        item = _source_for(key)
        return FileResponse(item['path'], filename=Path(item['path']).name)

    @app.post('/api/quicktools/export')
    def quick_export(req: ExportRequest):
        source, base, title, job = resolve_source(a, req.job_id, req.file, req.path)
        if source.suffix.lower() not in VIDEO_EXT:
            raise HTTPException(400, '粗剪只支持视频')
        info = probe(a, source)
        out_dir = _out_dir(base, 'video')
        template = req.template or (a.SETTINGS.get('quick') or {}).get('template') or DEFAULT_TEMPLATE
        name = re.sub(r'\.[A-Za-z0-9]{1,6}$', '', _clean_name(req.name))
        default_name = render_name(template, source, title, '.mp4')
        out = _unique(out_dir / ((name or default_name) + ('' if (name or default_name).lower().endswith('.mp4') else '.mp4')))
        export_job = a.new_job('quickcut', f'快速粗剪 · {source.stem}', source=str(source),
                               options={'source': str(source), 'output': str(out),
                                        'segments': [s.model_dump() for s in req.segments],
                                        'crop': req.crop.model_dump() if req.crop else None,
                                        'volume': req.volume}, directory=str(out_dir))
        a.change(export_job['id'], status='running', message='正在按保留片段编码；原片不会被改动', progress=0)

        def work():
            jid = export_job['id']
            try:
                last = [0.0]

                def progress(value):
                    if value - last[0] >= .02:
                        last[0] = value
                        a.change(jid, progress=round(value * 100, 1),
                                 message=f'正在编码保留片段 {value*100:.0f}%')

                export_video(a, a.FFMPEG, source, out, req, info,
                             cancel=lambda: a.EVENTS[jid].is_set(), progress=progress)
                a.change(jid, status='done', progress=100, message=f'已保存到 {out.parent.name}/{out.name}',
                         output=str(out), files=[{'name': out.name, 'size': out.stat().st_size}])
                if req.replace:
                    result = replace_original(a, source, out, job, backup=True, copy=True)
                    a.change(jid, message=f'已导出并替换原素材；原片备份：{Path(result["backup"]).name}')
            except editor.RenderCancelled:
                out.unlink(missing_ok=True)
                a.change(jid, status='cancelled', message='已取消粗剪，没有生成文件')
            except Exception as exc:
                out.unlink(missing_ok=True)
                a.change(jid, status='error', message='粗剪失败：' + str(exc)[:300])

        threading.Thread(target=work, name='quickcut', daemon=True).start()
        return {'job_id': export_job['id'], 'output': str(out), 'folder': str(out_dir)}

    @app.post('/api/quicktools/frame')
    def quick_frame(req: FrameRequest):
        source, base, title, job = resolve_source(a, req.job_id, req.file, req.path)
        if source.suffix.lower() not in VIDEO_EXT:
            raise HTTPException(400, '只有视频可以取当前帧')
        folder = base / FRAME_DIR
        folder.mkdir(parents=True, exist_ok=True)
        template = req.template or (a.SETTINGS.get('quick') or {}).get('template') or DEFAULT_TEMPLATE
        out = _unique(folder / (render_name(template, source, title).rsplit('.', 1)[0] + '.png'))
        export_frame(a, a.FFMPEG, source, float(req.at), out)
        if job:
            a.refresh_files(job['id'])
        return {'path': str(out), 'folder': str(folder), 'name': out.name}

    @app.post('/api/quicktools/replace')
    def quick_replace(req: ReplaceRequest):
        source, base, title, job = resolve_source(a, req.job_id, req.file, req.path)
        new_path = Path(req.new_path)
        if not new_path.is_file():
            raise HTTPException(404, '要替换的新文件不存在')
        return replace_original(a, source, new_path, job, backup=req.backup)

    @app.post('/api/quicktools/image')
    def quick_image(req: ImageRequest):
        source, base, title, job = resolve_source(a, req.job_id, req.file, req.path)
        if source.suffix.lower() not in IMAGE_EXT:
            raise HTTPException(400, '这里只处理图片')
        folder = _out_dir(base, 'image')
        template = req.template or (a.SETTINGS.get('quick') or {}).get('template') or DEFAULT_TEMPLATE
        suffix = (req.format or source.suffix).lower()
        if suffix not in ('.jpg', '.jpeg', '.png', '.webp'):
            suffix = '.jpg'
        name = re.sub(r'\.[A-Za-z0-9]{1,6}$', '', _clean_name(req.name))
        default_name = render_name(template, source, title, suffix)
        out = _unique(folder / ((name or default_name) + ('' if (name or default_name).lower().endswith(suffix) else suffix)))
        edit_image(a, source, out, req)
        if job:
            a.refresh_files(job['id'])
        return {'path': str(out), 'folder': str(folder), 'name': out.name}

    @app.post('/api/quicktools/open-editor')
    def open_editor(req: SourceRequest):
        source, base, title, job = resolve_source(a, req.job_id, req.file, req.path)
        if source.suffix.lower() not in IMAGE_EXT:
            raise HTTPException(400, '这里只处理图片')
        setting = str((a.SETTINGS.get('quick') or {}).get('external_editor') or '')
        port = os.environ.get('VIDEO_DESK_PORT', '8765')
        import webbrowser
        if setting.lower() in ('photopea', 'web', ''):
            key = _register(source, 'image')
            url = f'https://www.photopea.com/#%7B%22files%22:%5B%22http://127.0.0.1:{port}/api/quicktools/media/{key}?token={a.TOKEN}%22%5D%7D'
            webbrowser.open(url)
            return {'message': '已在浏览器打开 Photopea（网页版 PS）。若图片没有自动载入，可在里面手动打开本机文件。', 'url': url}
        path = Path(setting).expanduser()
        if path.is_file():
            subprocess.Popen([str(path), str(source)], creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            return {'message': f'已用 {path.name} 打开图片'}
        if setting.startswith(('http://', 'https://')):
            key = _register(source, 'image')
            url = setting.replace('{file}', f'http://127.0.0.1:{port}/api/quicktools/media/{key}?token={a.TOKEN}')
            webbrowser.open(url)
            return {'message': '已打开外部图片工具', 'url': url}
        raise HTTPException(400, '外部图片工具路径不可用；请在设置里填写 exe 路径或网址。')

    @app.get('/api/quicktools/settings')
    def get_quick_settings():
        return {'quick': dict(a.SETTINGS.get('quick') or {}), 'dirs': {'edit': EDIT_DIR, 'image': IMAGE_DIR, 'package': PACKAGE_DIR, 'frame': FRAME_DIR},
                'tokens': list(ALLOWED_TEMPLATE)}

    @app.post('/api/quicktools/settings')
    def set_quick_settings(req: QuickSettings):
        with a.LOCK:
            a.SETTINGS['quick'] = {'template': req.template or DEFAULT_TEMPLATE,
                                   'external_editor': req.external_editor.strip(),
                                   'idle_minutes': req.idle_minutes}
            storage.atomic_json(a.DATA / 'settings.json', a.SETTINGS)
        return a.SETTINGS['quick']

    @app.get('/api/memory/status')
    def memory(): return memory_status(a)

    @app.post('/api/memory/release')
    def release(): return release_idle(a)
