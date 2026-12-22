"""Local Video Desk with optional user-configured transcription services."""
from __future__ import annotations

import asyncio
import concurrent.futures
from datetime import datetime, timedelta, timezone
import hashlib
import http.cookiejar
import json
import math
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import traceback
from urllib.parse import urlparse, parse_qs
import uuid

# The isolated portable interpreter intentionally omits the script directory.
# Resolve imports relative to this copy, including when running source checkout.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from integrations.runtime_support import configure_platform
configure_platform()

from fastapi import FastAPI, HTTPException, Request, UploadFile, File, Form
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware
import imageio_ffmpeg
from integrations import image_dedup, video_sources, storyboard, local_sources, batch_pipeline, material_history, material_packages, runtime_support, live, translation, hardware, media_probe,mobile,collect,library_index,workbench_extra,playlist_collections, download_center, quality, quicktools, discovery, audio_library, followup, agent_chat, pace
from integrations.verify_window import raise_window
from mcp import bridge as mcp_bridge

ROOT = Path(os.environ.get('VIDEO_DESK_APP_ROOT') or Path(__file__).resolve().parent)
VERSION = json.loads((ROOT/'version.json').read_text('utf-8'))['version']
FROZEN = bool(getattr(sys, 'frozen', False))
# 打包后 ROOT 是 _internal（PyInstaller 的 _MEIPASS），用户可见的包根目录是
# EXTERNAL_ROOT。默认输出必须落在后者，替换 _internal 时才不会连素材一起丢。
EXTERNAL_ROOT = Path(os.environ.get('VIDEO_DESK_EXTERNAL_ROOT') or ROOT)
DEFAULT_OUTPUT = Path(os.environ.get('VIDEO_DESK_DEFAULT_OUTPUT') or (EXTERNAL_ROOT / 'output'))
DATA = Path(os.environ.get('VIDEO_DESK_DATA', str(ROOT / '.local')))
DATA.mkdir(parents=True, exist_ok=True)
# A signal left by the previous run must never shut down a fresh process.
try: (DATA / 'shutdown.request').unlink(missing_ok=True)
except Exception: pass
TOKEN = secrets.token_urlsafe(32)
FFMPEG = os.environ.get('VIDEO_DESK_FFMPEG') or shutil.which('ffmpeg') or imageio_ffmpeg.get_ffmpeg_exe()
LOCK = threading.RLock()
WORKERS = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix='media')
# Download-center tasks use a separate pool: three downloads can progress at
# once while the analysis/AI pool keeps its existing conservative behaviour.
DOWNLOAD_WORKERS = max(1, min(6, int(os.environ.get('VIDEO_DESK_DOWNLOAD_WORKERS') or 3)))
DOWNLOADERS = concurrent.futures.ThreadPoolExecutor(max_workers=DOWNLOAD_WORKERS, thread_name_prefix='download')
CRAWLERS = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix='crawler')
DEDUP = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix='dedup')
JOBS: dict[str, dict] = {}
EVENTS: dict[str, threading.Event] = {}
PROCESSES: dict[str, subprocess.Popen] = {}
SESSION_LOCKS: dict[str, threading.RLock] = {}
LOCAL_PREVIEWS: dict[str, Path] = {}
REPAIR_PENDING = False


from integrations.storage import atomic_text, atomic_json, flush_deferred
from integrations.job_recovery import load_jobs


def load_json(path, fallback):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return fallback


def _portable_path(value):
    """把旧版写进 _internal 的路径搬回用户可见的包根目录。

    便携包从 3.2.7 起默认输出到包根 output/；旧数据、或用户把包换到别的
    目录后，settings.json / jobs.json / quality-jobs.json 里仍可能是
    ...\\_internal\\output\\...。这里只处理仍在当前 _MEIPASS 下的路径，
    其他绝对路径原样保留。
    """
    if not FROZEN or not value:
        return str(value or '')
    raw = Path(value).expanduser()
    try:
        rel = raw.resolve().relative_to(ROOT.resolve())
    except (OSError, ValueError):
        parts = raw.parts
        if '_internal' not in parts:
            return str(value)
        rel = Path(*parts[parts.index('_internal') + 1:])
    return str(EXTERNAL_ROOT / rel)


_settings_raw = load_json(DATA / 'settings.json', {})
_settings_valid = isinstance(_settings_raw, dict)
SETTINGS = dict(_settings_raw) if _settings_valid else {}
# 文件存在但缺 output 时不能 KeyError：load_json 只在文件缺失/损坏时给默认值。
SETTINGS.setdefault('output', str(DEFAULT_OUTPUT))
if not str(SETTINGS.get('output') or '').strip():
    SETTINGS['output'] = str(DEFAULT_OUTPUT)
SETTINGS['output'] = _portable_path(SETTINGS['output'])
if _settings_valid and SETTINGS != _settings_raw:
    try:
        atomic_json(DATA / 'settings.json', SETTINGS)
    except Exception:
        pass

for item in load_jobs(DATA, SETTINGS['output']):
    item['directory'] = _portable_path(item.get('directory'))
    if item['status'] in ('queued', 'running', 'recording', 'processing', 'waiting', 'waiting_source'):
        item.update(status='interrupted', message='上次服务已关闭。已保存的文件仍保留，可在素材中查看。')
    JOBS[item['id']] = item
    EVENTS[item['id']] = threading.Event()
    SESSION_LOCKS[item['id']] = threading.RLock()


_PERSIST_EVENT = threading.Event()
_PERSIST_STOP = threading.Event()
_PERSIST_THREAD = None
_PERSIST_BACKUP_AT = 0.0
# Write failures must not be silent: the UI polls /api/state and warns while
# jobs.json lags behind memory (issue 27).
_PERSIST_ERROR = ''
_PERSIST_FAILED_AT = 0.0
_PERSIST_RETRY_LOCK = threading.Lock()
_PERSIST_RETRY_ARMED = False


def _set_persist_error(exc):
    global _PERSIST_ERROR, _PERSIST_FAILED_AT
    _PERSIST_ERROR = f'{type(exc).__name__}: {exc}'[:300]
    _PERSIST_FAILED_AT = time.time()
    try:
        print(f'[persist] jobs.json 写入失败：{_PERSIST_ERROR}', file=sys.stderr, flush=True)
    except Exception:
        pass


def _clear_persist_error():
    global _PERSIST_ERROR, _PERSIST_FAILED_AT
    if _PERSIST_ERROR:
        try:
            print('[persist] jobs.json 写入恢复', file=sys.stderr, flush=True)
        except Exception:
            pass
    _PERSIST_ERROR = ''
    _PERSIST_FAILED_AT = 0.0


def persist_status():
    return {'ok': not _PERSIST_ERROR, 'message': _PERSIST_ERROR,
            'failed_at': _PERSIST_FAILED_AT}


def _schedule_persist_retry(delay=5.0):
    """Re-flag the writer after a failure instead of waiting for a new change."""
    global _PERSIST_RETRY_ARMED

    def _arm():
        global _PERSIST_RETRY_ARMED
        with _PERSIST_RETRY_LOCK:
            _PERSIST_RETRY_ARMED = False
        _PERSIST_EVENT.set()

    with _PERSIST_RETRY_LOCK:
        if _PERSIST_RETRY_ARMED:
            return
        _PERSIST_RETRY_ARMED = True
    timer = threading.Timer(delay, _arm)
    timer.daemon = True
    timer.start()


def _jobs_text():
    with LOCK:
        # The job file is machine data: compact separators save roughly a
        # third (31% on a thin 1000-job payload, 37% on the fuller QA set), so
        # every full rewrite writes less. Layout changes, keys do not. (issue 43)
        return json.dumps(list(JOBS.values()), ensure_ascii=False, separators=(',', ':'))


def _persist_loop():
    """Write jobs.json on a background thread.

    The metadata file reaches hundreds of kilobytes and every state change used
    to rewrite it, with fsync, while LOCK was held. One stalled disk call then
    froze every API request behind it, which looks exactly like a deadlock.
    Callers only flag work now; the writer coalesces bursts and returns.
    """
    global _PERSIST_BACKUP_AT
    while not _PERSIST_STOP.is_set():
        if not _PERSIST_EVENT.wait(1.0): continue
        _PERSIST_EVENT.clear()
        time.sleep(.2)
        try:
            path = DATA / 'jobs.json'
            backup = None
            if time.time() - _PERSIST_BACKUP_AT > 300 and path.is_file():
                backup = DATA / 'jobs.json.bak'
                _PERSIST_BACKUP_AT = time.time()
            atomic_text(path, _jobs_text(), backup_from=backup)
            _clear_persist_error()
        except Exception as exc:
            _set_persist_error(exc)
            _schedule_persist_retry()


def start_persist_thread():
    global _PERSIST_THREAD
    if _PERSIST_THREAD and _PERSIST_THREAD.is_alive(): return
    _PERSIST_THREAD = threading.Thread(target=_persist_loop, name='jobs-persist', daemon=True)
    _PERSIST_THREAD.start()


def persist():
    start_persist_thread()
    _PERSIST_EVENT.set()


def flush_jobs():
    """Synchronous write, used on shutdown when the process is about to exit."""
    _PERSIST_EVENT.clear()
    try:
        atomic_text(DATA / 'jobs.json', _jobs_text())
        _clear_persist_error()
    except Exception as exc:
        _set_persist_error(exc)


def change(jid, **values):
    with LOCK:
        if REPAIR_PENDING and values.get('status') in ('queued','running','recording','processing','waiting','waiting_source'):
            raise HTTPException(409,'修复已开始，请等待新的工作台页面打开后再提交任务')
        if 'message' in values:
            values.setdefault('progress_detail', {})
            values.setdefault('progress_indeterminate', False)
        JOBS[jid].update(values, updated=time.time())
        persist()


_VERIFIED_OUTPUTS: set[str] = set()


def output_dir(value='') -> Path:
    path = Path(value or SETTINGS['output']).expanduser()
    if not path.is_absolute():
        raise HTTPException(400, '请输入完整的本机目录路径，例如 D:\视频素材')
    try:
        path.mkdir(parents=True, exist_ok=True)
        resolved = path.resolve()
        # Probing costs a real write; on a stalled disk every job and every live
        # check paid for it. A directory verified once is reused as is.
        if str(resolved) not in _VERIFIED_OUTPUTS:
            probe = resolved / ('.video-desk-' + uuid.uuid4().hex)
            probe.write_bytes(b'')
            probe.unlink()
            _VERIFIED_OUTPUTS.add(str(resolved))
    except OSError as exc:
        raise HTTPException(400, '此目录无法写入，请更换保存位置。') from exc
    return resolved


def new_job(kind, title, output='', source='', options=None, directory=None):
    with LOCK:
        if REPAIR_PENDING:raise HTTPException(409,'修复已开始，请等待新的工作台页面打开后再提交任务')
    jid = uuid.uuid4().hex[:12]
    stamp = datetime.now(timezone(timedelta(hours=8))).strftime('%Y%m%d-%H%M%S')
    if directory:
        # A quick tool writes into the material folder's own subfolder instead
        # of creating a new dated job folder next to the source material.
        dest = Path(directory)
        dest.mkdir(parents=True, exist_ok=True)
    else:
        dest = output_dir(output) / (stamp + '_' + jid)
        dest.mkdir()
    job = dict(id=jid, kind=kind, title=title, status='queued', message='排队中', progress=0,
               created=time.time(), updated=time.time(), directory=str(dest), source=source,
               options=options or {}, frames=0, files=[])
    with LOCK:
        if REPAIR_PENDING:
            try:dest.rmdir()
            except OSError:pass
            raise HTTPException(409,'修复已开始，请等待新的工作台页面打开后再提交任务')
        JOBS[jid] = job
        EVENTS[jid] = threading.Event()
        SESSION_LOCKS[jid] = threading.RLock()
        try:
            persist()
        except Exception:
            JOBS.pop(jid, None)
            EVENTS.pop(jid, None)
            SESSION_LOCKS.pop(jid, None)
            try: dest.rmdir()
            except OSError: pass
            raise
    return job


def drop_job(jid, remove_directory=False):
    """Forget a job that produced nothing, optionally removing its empty folder.

    Automatic live checks run every minute; leaving a job card and an empty
    folder behind for each one buries the recordings that actually worked.
    """
    with LOCK:
        job = JOBS.pop(jid, None)
        EVENTS.pop(jid, None)
        SESSION_LOCKS.pop(jid, None)
        if job is None:
            return False
        try:
            persist()
        except Exception:
            pass
    if remove_directory:
        try:
            Path(job['directory']).rmdir()
        except OSError:
            pass
    return True


def job_by_id(jid):
    with LOCK:
        if jid not in JOBS:
            raise HTTPException(404, '任务不存在')
        return JOBS[jid]


def safe_file(job, relative):
    root = Path(job['directory']).resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise HTTPException(404, '文件不存在')
    return path


def refresh_files(jid):
    job = job_by_id(jid)
    base = Path(job['directory'])
    files = []
    for path in sorted(base.rglob('*')):
        if path.is_file() and not any(p.startswith('.') for p in path.relative_to(base).parts):
            files.append({'name': path.relative_to(base).as_posix(), 'size': path.stat().st_size})
    change(jid, files=files, frames=sum(f['name'].lower().endswith(('.jpg', '.png')) for f in files))


def write_bundle(jid, extra=None):
    job = job_by_id(jid)
    base = Path(job['directory'])
    manifest = {k: job[k] for k in ('id', 'kind', 'title', 'source', 'created', 'options', 'frames')}
    manifest.update(extra or {})
    if job['options'].get('video_saved') is False:
        manifest['video_saved'] = False
    atomic_json(base / 'manifest.json', manifest)
    (base / 'AI分析提示词.txt').write_text(
        ('本次未附视频文件，请根据截图、时间索引与随附的可选音轨分析原视频内容。\n'
         if job['options'].get('video_saved') is False else '请结合随附视频的声音、字幕与按时间排序的截图，分析这个视频讲了什么。\n') +
        '1. 概括核心主题和主要结论。\n2. 按时间顺序列出关键内容，引用截图时间。\n'
        '3. 提取方法、步骤、数据与待核实说法。\n4. 区分画面、字幕、声音直接提供的信息与推断。\n'
        '5. 若只提供图片，请明确无法从静态图片确认的语音内容，不要编造。\n\n'
        '时间索引见 timeline.json；实时采集时间是本工具的采集时间，不等于播放器进度。\n', encoding='utf-8')
    material_history.register_created(sys.modules[__name__],jid,[base/'manifest.json',base/'AI分析提示词.txt'])
    refresh_files(jid)


class Cancelled(Exception):
    pass


def check_cancel(jid):
    if EVENTS[jid].is_set():
        raise Cancelled()


def run_ffmpeg(jid, args, private=False):
    check_cancel(jid)
    threads=str(job_by_id(jid).get('resources',{}).get('decode_threads',2))
    log = Path(job_by_id(jid)['directory']) / '.ffmpeg.log'
    with log.open('wb') as stream:
        proc = subprocess.Popen([FFMPEG, '-hide_banner', '-loglevel', 'error', '-nostdin', '-y', '-threads',threads,'-filter_threads','1', *args[:-1], '-threads',threads,args[-1]],
                                stdout=subprocess.DEVNULL, stderr=stream,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)|getattr(subprocess,'BELOW_NORMAL_PRIORITY_CLASS',0))
        with LOCK:
            PROCESSES[jid] = proc
        try:
            while proc.poll() is None:
                if EVENTS[jid].wait(.15):
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
                    raise Cancelled()
            check_cancel(jid)
            if proc.returncode:
                summary=log.read_text(encoding='utf-8', errors='replace')[-1000:]
                category='unsupported_codec' if re.search(r'unknown decoder|decoder.*not found|unsupported codec',summary,re.I) else 'permission_denied' if 'Permission denied' in summary else 'media_processing_error'
                change(jid,source_diagnostic={'component':FFMPEG,'exit_code':proc.returncode,'summary':summary,'category':category})
                raise RuntimeError('FFmpeg 处理失败：' + summary)
            # FFmpeg can exit successfully after decoding only a damaged prefix.
            diagnostic=log.read_text(encoding='utf-8',errors='replace')
            if media_probe.damaged_log(diagnostic):
                change(jid,source_diagnostic={'component':FFMPEG,'exit_code':0,'category':'incomplete_media','summary':'解码日志报告损坏或提前结束'})
                raise RuntimeError('视频解码不完整：检测到损坏或截断，已生成的部分文件保留，请检查原视频或缩小到可读取的时间范围')
            if '%' not in str(args[-1]):material_history.register_created(sys.modules[__name__],jid,[Path(args[-1])])
        finally:
            with LOCK:
                PROCESSES.pop(jid, None)
            # Batch logs are archived into the private workspace by Pipeline.run.
            if job_by_id(jid).get('kind')!='batch-video':material_history.register_created(sys.modules[__name__],jid,[log])


class FrameOptions(BaseModel):
    mode: str = 'seconds'
    value: float = Field(default=3, gt=0, le=36000)
    crop: list[float] | None = None
    start: float = Field(default=0, ge=0)
    duration: float = Field(default=0, ge=0, le=86400)
    limit: int = Field(default=2000, ge=1, le=100000)
    audio: bool = True


def frame_options(opts):
    if opts.mode not in ('seconds', 'fps', 'frames', 'all'):
        raise HTTPException(400, '未知抽帧方式')
    if opts.mode == 'fps' and opts.value > 60:
        raise HTTPException(400, '每秒截图最多 60 张')
    if opts.mode == 'frames' and not opts.value.is_integer():
        raise HTTPException(400, '每隔 N 帧的 N 必须是整数')
    if opts.crop:
        if len(opts.crop) != 4 or not all(math.isfinite(v) for v in opts.crop):
            raise HTTPException(400, '裁剪区域格式错误')
        x, y, w, h = opts.crop
        if min(x, y) < 0 or min(w, h) <= 0 or x + w > 1.00001 or y + h > 1.00001:
            raise HTTPException(400, '裁剪范围必须在画面之内')
    return opts


def _frame_timeline(folder: Path, stamps: list[float]) -> list[dict]:
    rows = []
    for path in sorted(folder.glob('*.jpg')):
        match = re.fullmatch(r'(\d+)\.jpg', path.name)
        if not match:
            continue
        index = int(match.group(1)) - 1
        rows.append(dict(file='frames/' + path.name,
                         seconds=round(stamps[index], 6) if 0 <= index < len(stamps) else None,
                         clock='source_video'))
    return rows


def extract_frames(jid, source, opts, input_args=None, audio_input=None, source_duration=None):
    opts = frame_options(FrameOptions(**opts))
    if input_args is None:
        media_probe.check_transport_tail(source)
    base = Path(job_by_id(jid)['directory'])
    folder = base / 'frames'
    folder.mkdir(exist_ok=True)
    filters = []
    if opts.crop:
        x, y, w, h = opts.crop
        filters.append(f'crop=iw*{w}:ih*{h}:iw*{x}:ih*{y}')
    if opts.mode == 'seconds':
        filters.append(f'select=isnan(prev_selected_t)+gte(t-prev_selected_t\\,{opts.value})')
    elif opts.mode == 'fps':
        filters.append(f'select=isnan(prev_selected_t)+gte(t-prev_selected_t\\,{1 / opts.value})')
    elif opts.mode == 'frames':
        filters.append(f'select=not(mod(n\\,{int(opts.value)}))')
    filters.append('showinfo')
    # showinfo provides source presentation timestamps, including variable-frame-rate files.
    remote = input_args is not None
    args = [FFMPEG, '-hide_banner', '-loglevel', 'info', '-nostdin', '-y', *(input_args or ['-i', str(source)])]
    # Trim in the filter to keep the original source timestamps in the index.
    prefix = f'trim=start={opts.start}' + (f':duration={opts.duration}' if opts.duration and not remote else '')
    args += ['-vf', ','.join([prefix, *filters]), '-fps_mode', 'vfr', '-frames:v', str(opts.limit),
             '-q:v', '3']
    if remote and opts.duration:
        args += ['-to', str(opts.start + opts.duration)]
    args += [str(folder / '%06d.jpg')]
    log = base / '.frames.log'
    decode_damage=threading.Event()
    with log.open('wb') as stream:
        proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE if remote else stream,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        def timestamps_only():
            # Retain source timestamps, never signed CDN URLs or request headers.
            last = 0
            for line in proc.stderr:
                if media_probe.damaged_log(line):decode_damage.set()
                match = re.search(rb'\bpts_time:([\d.eE+\-]+)', line)
                if match:
                    stream.write(b'pts_time:' + match[1] + b'\n')
                    now = time.monotonic()
                    if now - last > 1:
                        last = now
                        seconds = float(match[1])
                        duration = opts.duration or max(0, (source_duration or 0) - opts.start)
                        progress = min(95, max(10, 10 + (seconds - opts.start) / duration * 85)) if duration else 10
                        change(jid, progress=round(progress), message=f'正在直连抽帧 · 读取至 {seconds:.1f} 秒 · 不保存视频')
            proc.stderr.close()
        reader = threading.Thread(target=timestamps_only, daemon=True) if remote else None
        if reader:
            reader.start()
        with LOCK:
            PROCESSES[jid] = proc
        try:
            while proc.poll() is None:
                if EVENTS[jid].wait(.2):
                    proc.terminate()
                    proc.wait(timeout=10)
                    raise Cancelled()
            check_cancel(jid)
        finally:
            if proc.poll() is None:
                stop_owned_process(proc)
            if reader:
                reader.join(timeout=10)
            with LOCK:
                PROCESSES.pop(jid, None)
    material_history.register_created(sys.modules[__name__],jid,[log])
    logs = log.read_text(encoding='utf-8', errors='replace')
    if proc.returncode:
        if remote:
            raise RuntimeError('直连抽帧失败。请确认网络、登录状态和视频是否可播放；没有保存视频文件。')
        raise RuntimeError('视频抽帧失败：' + logs[-900:])
    if decode_damage.is_set() or media_probe.damaged_log(logs):
        change(jid,source_diagnostic={'component':FFMPEG,'exit_code':0,'category':'incomplete_media','summary':'解码日志报告损坏或提前结束'})
        raise RuntimeError('视频解码不完整：检测到损坏或截断，请检查原视频或缩小到可读取的时间范围')
    stamps = [float(t) for t in re.findall(r'\bpts_time:([\d.eE+\-]+)', logs)]
    timeline = _frame_timeline(folder, stamps)
    if not timeline:
        raise RuntimeError('所选时间范围没有视频帧，请检查起始时间和视频内容。')
    frames = [base / row['file'] for row in timeline]
    atomic_json(base / 'timeline.json', timeline)
    material_history.register_created(sys.modules[__name__],jid,[*frames,base/'timeline.json'])
    warnings = []
    if len(frames) >= opts.limit:
        warnings.append(f'已达到 {opts.limit} 张上限；需要更多图片可增大上限或分段抽取。')
    if opts.audio:
        try:
            audio_args = list(audio_input or input_args or ['-i', str(source)])
            if opts.start:
                audio_args += ['-ss', str(opts.start)]
            if opts.duration:
                audio_args += ['-t', str(opts.duration)]
            run_ffmpeg(jid, audio_args + ['-vn', '-ac', '1', '-ar', '16000', '-c:a', 'aac', str(base / 'audio.m4a')], private=remote)
        except Cancelled:
            raise
        except RuntimeError:
            warnings.append('音轨未导出：视频可能无音轨；图片仍可使用。')
    change(jid, frames=len(frames))
    write_bundle(jid, {'timeline_clock': 'source_video', 'warnings': warnings})
    return warnings


def refresh_partial_files(jid):
    # A full destination must not prevent the in-memory terminal state from
    # being set. Persisting that state is retried on the next normal update.
    try:refresh_files(jid)
    except OSError:pass


def _cancel_message(jid):
    try:
        if job_by_id(jid).get('kind') == 'download':
            return '已取消，未完成的临时文件已清理'
    except Exception:
        pass
    return '已取消，已保存的文件仍保留'


def guarded(jid, action):
    try:
        check_cancel(jid)
        change(jid, status='running', message='处理中')
        message = action() or '处理完成'
        check_cancel(jid)
        refresh_files(jid)
        change(jid, status='done', progress=100, message=message)
    except Cancelled:
        refresh_partial_files(jid)
        change(jid, status='cancelled', message=_cancel_message(jid))
    except storyboard.TakeoverRequired:
        refresh_partial_files(jid)
        # Waiting is persisted; explicit resume schedules the same job again.
    except local_sources.SourceUnavailable:
        refresh_partial_files(jid)
        if EVENTS[jid].is_set():
            change(jid, status='cancelled', message='已取消，已完成片段保留')
        else:
            change(jid, status='waiting_source', message='等待重新选择同一文件；已完成片段保留，可继续处理其他视频')
    except Exception as exc:
        refresh_partial_files(jid)
        if EVENTS[jid].is_set():
            change(jid, status='cancelled', message=_cancel_message(jid))
            return
        message = str(exc)
        if job_by_id(jid)['kind'] == 'analysis':
            try:
                with (DATA / 'analysis-errors.log').open('a', encoding='utf-8') as log:
                    log.write(f"\n### {time.strftime('%Y-%m-%d %H:%M:%S')} {jid}\n")
                    log.write(''.join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
            except OSError:
                pass
        # Never display CDN signed URLs, cookie values, or raw downloader diagnostics.
        if job_by_id(jid)['kind'] == 'download':
            message = '下载未完成。若页面要求登录或验证，请打开登录浏览器手动完成后重试；也可使用网页录制。'
        elif job_by_id(jid)['kind'] == 'stream' and not isinstance(exc, ValueError):
            message = '链接直接抽帧未完成。请确认本机网络能访问该平台、视频可播放，并在需要时手动登录后重试。没有保存视频文件。'
        elif job_by_id(jid)['kind'] == 'analysis':
            message = re.sub(r'https?://\S+', '[媒体来源]', message)
        change(jid, status='error', message=message[:1400])
    finally:
        if 'MATERIAL_HISTORY' in globals() and job_by_id(jid)['kind']=='analysis':
            try:MATERIAL_HISTORY.record(jid)
            except OSError:pass


from integrations.login_browser import LoginBrowser

BROWSER = LoginBrowser(DATA)

CRAWLER_ROOT = ROOT / 'third_party' / 'MediaCrawler'
CRAWLER_PYTHON = Path(os.environ.get('VIDEO_DESK_CRAWLER_PYTHON', str(ROOT / '.local' / 'mediacrawler-venv' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python'))))


def crawler_available():
    if not runtime_support.available('crawler'):return False
    ready = os.environ.get('VIDEO_DESK_BUNDLED') == '1' or (DATA / 'mediacrawler-ready.json').is_file()
    return CRAWLER_PYTHON.is_file() and (CRAWLER_ROOT / 'media_platform').is_dir() and ready


def stop_owned_process(proc):
    if proc.poll() is not None:
        return
    if os.name == 'nt':
        subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'],
                       capture_output=True, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    else:
        proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def crawl_platform(jid, req):
    job = job_by_id(jid)
    base = Path(job['directory'])
    target_url = 'https://www.douyin.com/' if req['platform'] == 'dy' else 'https://www.bilibili.com/'
    cookies = BROWSER.cookies(target_url) if req.get('use_login') else []
    imported = ANALYSIS_ENGINE.cookie_path(req.get('cookie_id', ''))
    if imported:
        jar = http.cookiejar.MozillaCookieJar(str(imported)); jar.load(ignore_discard=True, ignore_expires=True)
        host = urlparse(target_url).hostname
        cookies = [{'name': c.name, 'value': c.value} for c in jar if host == c.domain.lstrip('.') or host.endswith('.'+c.domain.lstrip('.'))]
    payload = {**req, 'directory': str(base), 'ffmpeg': FFMPEG,
               'data_directory': str(DATA), 'browser_exe': os.environ.get('VIDEO_DESK_BROWSER_EXE', ''),
               'cookies': '; '.join(c['name'] + '=' + c['value'] for c in cookies),
               'targets': [t.strip() for t in re.split(r'[\n,，]+', req['query']) if t.strip()]}
    control_path = DATA / ('crawler-' + jid + '-control.json')
    payload['control_path'] = str(control_path)
    control_path.unlink(missing_ok=True)
    control_path.with_suffix('.resume').unlink(missing_ok=True)
    for path in ('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
                 'C:/Program Files/Microsoft/Edge/Application/msedge.exe'):
        if Path(path).is_file():
            payload['channel'] = 'msedge'
            break
    else:
        payload['channel'] = 'chrome'
    change(jid, message='平台采集中：请查看已打开的浏览器，手动完成登录 / 验证。')
    log_path = DATA / ('crawler-' + jid + '.log')
    with log_path.open('wb') as log:
        proc = subprocess.Popen([str(CRAWLER_PYTHON), '-u', str(ROOT / 'integrations' / 'mediacrawler_bridge.py')],
            cwd=CRAWLER_ROOT, stdin=subprocess.PIPE, stdout=log, stderr=log,
            env={**os.environ, 'PYTHONIOENCODING':'utf-8', 'PYTHONUTF8':'1'},
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        with LOCK:
            PROCESSES[jid] = proc
        try:
            proc.stdin.write((json.dumps(payload, ensure_ascii=False) + '\n').encode('utf-8'))
            proc.stdin.close()
            while proc.poll() is None:
                if EVENTS[jid].wait(.5):
                    stop_owned_process(proc)
                    raise Cancelled()
                waiting = control_path.is_file()
                if waiting and job['status'] != 'waiting':
                    detail = {}
                    try:
                        detail = json.loads(control_path.read_text('utf-8'))
                    except (OSError, ValueError):
                        detail = {}
                    # The engine cannot foreground its own browser window from
                    # a worker thread reliably; the workbench process can.
                    try:
                        raise_window(profile_hint=str(DATA / ('crawler-browser-' + req['platform'])))
                    except Exception:
                        pass
                    if not detail.get('challenge'):
                        message = ('平台接口要求安全验证，但网页端没有出现验证码。采集浏览器已切到前台：'
                                   '请在其中登录或打开目标页处理，然后点“我已完成验证，继续”。')
                    else:
                        message = ('平台要求人工验证：验证窗口已切到前台，完成滑块后会自动继续；'
                                   '也可以点“我已完成验证，继续”。')
                    change(jid, status='waiting', message=message)
                elif not waiting and job['status'] == 'waiting':
                    change(jid, status='running', message='人工验证后继续采集中')
            check_cancel(jid)
        finally:
            with LOCK:
                PROCESSES.pop(jid, None)
            control_path.unlink(missing_ok=True)
            control_path.with_suffix('.resume').unlink(missing_ok=True)
    if proc.returncode:
        raise RuntimeError('MediaCrawler 未完成。请检查登录 / 验证，或减少数量重试。诊断日志在 .local/crawler-' + jid + '.log（仅本机）。')
    videos = [p for p in base.rglob('*') if p.suffix.lower() in ('.mp4', '.webm', '.mkv', '.flv', '.mov') and p.stat().st_size]
    records = sum(len(p.read_text(encoding='utf-8', errors='replace').splitlines()) for p in base.rglob('*.jsonl'))
    if not videos and not records:
        raise RuntimeError('采集结束，但没有获得视频或数据。请确认目标存在、登录已完成，并检查平台浏览器中的提示。')
    extracted = []
    if req['extract']:
        for source in videos:
            check_cancel(jid)
            child = new_job('extract', '自动抽帧 · ' + source.parent.name, str(base.parent),
                            job['source'], req['frames'])
            child_id = child['id']
            WORKERS.submit(guarded, child_id, lambda j=child_id, p=source: ('抽帧完成。' + ' '.join(extract_frames(j, p, req['frames']))))
            extracted.append(child_id)
    write_bundle(jid, {'engine':'MediaCrawler', 'records':records, 'videos':len(videos), 'extraction_jobs':extracted})
    return f'平台采集完成：{records} 条数据，{len(videos)} 个视频。' + (f' 已创建 {len(extracted)} 个抽帧任务。' if extracted else '') + (' 部分视频可能受平台权限限制未能下载。' if not videos else '')


def normalized_url(value):
    match = re.search(r'https?://[^\s<>"，。]+', value)
    if not match:
        raise HTTPException(400, '请输入视频网址或含网址的分享文本')
    url = match.group(0).rstrip(')）,;；')
    parsed = urlparse(url)
    if parsed.scheme not in ('http', 'https') or parsed.username or parsed.password or not parsed.hostname:
        raise HTTPException(400, '网址格式错误')
    if parsed.hostname.lower() in ('www.douyin.com', 'douyin.com'):
        modal=parse_qs(parsed.query).get('modal_id',[''])[0]
        if re.fullmatch(r'\d{10,30}',modal):return 'https://www.douyin.com/video/'+modal
    return url


def browser_cookie_file(jid, url, enabled):
    cookies_path = DATA / ('.cookies-' + jid + '.txt')
    if enabled:
        cookies = {}
        for origin in video_sources.cookie_origins(url):
            for c in BROWSER.cookies(origin):
                cookies[(c['domain'], c['path'], c['name'])] = c
        jar = http.cookiejar.MozillaCookieJar(str(cookies_path))
        for c in cookies.values():
            jar.set_cookie(http.cookiejar.Cookie(0, c['name'], c['value'], None, False, c['domain'],
                c['domain'].startswith('.'), c['domain'].startswith('.'), c['path'], True,
                c.get('secure', False), int(c['expires']) if c.get('expires', -1) > 0 else None,
                c.get('expires', -1) <= 0, None, None, {}, False))
        jar.save(ignore_discard=True, ignore_expires=True)
    return cookies_path


def stream_frames(jid, req):
    from yt_dlp import YoutubeDL
    job = job_by_id(jid)
    base = Path(job['directory'])
    imported = ANALYSIS_ENGINE.cookie_path(req.get('cookie_id', ''))
    cookies_path = imported or browser_cookie_file(jid, job['source'], req['login'])
    opts = video_sources.ydl_options(DATA, cookies_path)
    opts['format'] = video_sources.format_selector(req.get('max_height', 0), streaming=True)
    try:
        check_cancel(jid)
        change(jid, message='正在解析视频链接；只输出图片，不保存视频文件',progress=2,progress_indeterminate=True)
        with YoutubeDL(opts) as ydl:
            info = video_sources.resolve_info(ydl, job['source'], BROWSER if req.get('login') and not imported else None)
            if info and info.get('entries'):
                info = next((e for e in info['entries'] if e), None)
            check_cancel(jid)
            if not info:
                raise ValueError('未取得可抽帧的视频')
            video_input, audio_input = video_sources.resolved_streams(info, ydl.cookiejar)
            metadata = {k: info.get(k) for k in ('id', 'title', 'description', 'duration', 'uploader', 'webpage_url', 'extractor_key')}
            metadata['video_saved'] = False
            atomic_json(base / 'video-info.json', metadata)
            change(jid, title='直接抽帧 · ' + (info.get('title') or '网络视频'), progress=10,
                   message='正在读取视频流并抽帧；不会保存视频文件')
            warnings = extract_frames(jid, None, req['frames'], video_input, audio_input, info.get('duration'))
        return '直接抽帧完成，未保存视频文件。' + ' '.join(warnings)
    finally:
        if not imported: cookies_path.unlink(missing_ok=True)


def download_video(jid, req):
    runtime_support.require('download')
    from yt_dlp import YoutubeDL
    job = job_by_id(jid)
    base = Path(job['directory'])
    if pace.is_douyin(job.get('source') or ''):
        # 抖音连续请求过快会跳验证码：每条视频下载前按随机间隔排队。
        change(jid, message='抖音任务排队中：稍等几秒再请求，降低触发验证的概率…')
        pace.wait_douyin(job.get('source') or '', cancel=lambda: check_cancel(jid))
    imported = ANALYSIS_ENGINE.cookie_path(req.get('cookie_id', ''))
    cookies_path = imported or browser_cookie_file(jid, job['source'], req['login'])

    last_update = [0.0]
    def progress(info):
        check_cancel(jid)
        now = time.monotonic()
        if now - last_update[0] < .6:
            return
        last_update[0] = now
        total = info.get('total_bytes') or info.get('total_bytes_estimate') or 0
        percent = min(95, info.get('downloaded_bytes', 0) / total * 95) if total else 0
        change(jid, progress=round(percent), message='下载音视频中…', progress_indeterminate=not bool(total),
               progress_detail={'stage':'采集视频','downloaded_bytes':info.get('downloaded_bytes',0),'total_bytes':total,
                                'speed':info.get('speed'),'eta':info.get('eta')})

    moved = []
    opts = video_sources.ydl_options(DATA, cookies_path)
    opts.update(outtmpl=str(base / 'video.%(ext)s'), format=video_sources.format_selector(req.get('max_height', 0)),
                merge_output_format='mp4', ffmpeg_location=FFMPEG, quiet=True,
                progress_hooks=[progress], socket_timeout=25,
                retries=2, fragment_retries=2, concurrent_fragment_downloads=1,
                postprocessor_hooks=[lambda d: check_cancel(jid)],
                post_hooks=[lambda filename: moved.append(filename)],
                writesubtitles=True, writeautomaticsub=True, subtitleslangs=['zh.*', 'en.*'],
                windowsfilenames=True)
    if cookies_path.exists():
        opts['cookiefile'] = str(cookies_path)
    try:
        with YoutubeDL(opts) as ydl:
            info = video_sources.resolve_info(ydl, job['source'], BROWSER if req.get('login') and not imported else None)
            if info and info.get('entries'):
                info = next((e for e in info['entries'] if e), None)
            if not info:
                raise RuntimeError('未取得视频')
            ydl.process_info(info)
            change(jid, title=info.get('title') or job['title'], message='整理素材中')
            source = next((Path(p) for p in reversed(moved) if Path(p).is_file()), None)
            if source is None:
                source = next((p for p in base.glob('video.*') if p.suffix in ('.mp4', '.webm', '.mkv', '.flv', '.mov')), None)
            if not source:
                raise RuntimeError('未找到下载的视频文件')
            metadata = {k: info.get(k) for k in ('id', 'title', 'description', 'duration', 'uploader', 'webpage_url')}
            atomic_json(base / 'video-info.json', metadata)
        if req.get('extract'):
            warnings = extract_frames(jid, source, req['frames'])
            return '下载、抽帧完成。' + ' '.join(warnings)
        if req.get('bundle', True):
            write_bundle(jid)
        return '视频下载完成，已有字幕会一并保存'
    finally:
        if not imported: cookies_path.unlink(missing_ok=True)


app = FastAPI(title='Video Desk', docs_url=None, redoc_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=['127.0.0.1', 'localhost', '[::1]', 'testserver'])
try:
    # /api/state 会随历史任务增长到几十 KB 到 MB；本机轮询也值得压缩。
    from starlette.middleware.gzip import GZipMiddleware
    app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=5)
except Exception:
    pass


@app.on_event('shutdown')
def close_login_browser():
    if getattr(app.state, 'followup', None):
        app.state.followup.close()
    else:
        try: FOLLOWUP.close()
        except Exception: pass
    LIVE.close()
    TRANSLATION.close()
    BROWSER.close()
    try:
        mcp_bridge.stop()
    except Exception:
        pass
    _PERSIST_STOP.set()
    flush_jobs()
    flush_deferred()


@app.middleware('http')
async def local_guard(request: Request, call_next):
    path = request.url.path
    if request.method not in ('GET', 'HEAD', 'OPTIONS'):
        if request.headers.get('x-app-token') != TOKEN:
            return JSONResponse({'detail': '本机会话失效，请刷新网页'}, status_code=401)
        origin = request.headers.get('origin')
        if origin and origin != str(request.base_url).rstrip('/'):
            return JSONResponse({'detail': '拒绝跨站请求'}, status_code=403)
        if REPAIR_PENDING and path not in ('/api/runtime-repair','/api/shutdown'):
            return JSONResponse({'detail':'修复已开始，请等待新的工作台页面打开后再操作'},status_code=409)
    elif path == '/api/download-center/state' or (path.startswith('/api/jobs/') and path.endswith('/status')):
        # 下载队列/任务状态包含本机目录与文件信息，不能因为“只读”就裸奔；
        # 其余 GET（图片预览、缩略图、视频文件）仍由页面直接链接访问。
        if request.headers.get('x-app-token') != TOKEN:
            return JSONResponse({'detail': '本机会话失效，请刷新网页'}, status_code=401)
    response = await call_next(request)
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['Referrer-Policy'] = 'no-referrer'
    if request.url.path.startswith('/api'):
        response.headers['Cache-Control'] = 'no-store'
    return response


def listed_jobs():
    """Jobs worth showing in the workbench.

    Automatic live checks run once a minute per anchor; surfacing the ones that
    are still only checking makes the list flicker with entries that vanish. They
    appear the moment a segment really starts (or when the user starts them).
    A recording that runs on the phone has no local segment to wait for, so it is
    kept by its own flag instead of disappearing while it is actually recording.
    """
    visible = []
    for job in JOBS.values():
        options = job.get('options') or {}
        if (job.get('kind') == 'live-recording' and options.get('automatic')
                and not job.get('replay') and not job.get('live_pending') and not job.get('phone_recording')
                and job.get('status') in ('queued', 'running', 'waiting')):
            continue
        visible.append(job)
    return visible


def job_snapshot(job):
    """Return a copy of a job dict that is safe to hand to the JSON encoder.

    The list endpoint used to return the live dicts themselves; the lock was
    released before FastAPI serialised them, so a background thread adding a
    field at that moment raised `dictionary changed size during iteration` and
    the request turned into a 500 (issue 26). Copying the dict and its mutable
    containers inside LOCK makes the response a snapshot.
    """
    snapshot = dict(job)
    for key in ('files', 'frames'):
        value = snapshot.get(key)
        if isinstance(value, list):
            snapshot[key] = list(value)
    options = snapshot.get('options')
    if isinstance(options, dict):
        snapshot['options'] = dict(options)
    return snapshot


@app.get('/api/state')
def state():
    with LOCK:
        return {'token': TOKEN, 'settings': dict(SETTINGS),
                'jobs': [job_snapshot(job) for job in reversed(listed_jobs())],
                'ffmpeg': bool(FFMPEG), 'version': VERSION,
                'application': 'video-desk', 'installation_id': os.environ.get('VIDEO_DESK_INSTALLATION_ID', ''),
                'engines': {'yt_dlp': runtime_support.available('download'), 'mediacrawler': crawler_available()},
                'youtube': video_sources.youtube_support(),
                'runtime': {**runtime_support.status(), 'persistence': persist_status()}}


@app.get('/api/agent/config')
def agent_config():
    return agent_chat.public_config()


@app.post('/api/agent/config')
def agent_save_config(req: agent_chat.ConfigRequest):
    try:
        return agent_chat.save_config(req.model_dump(exclude_unset=True))
    except agent_chat.AgentConfigError as exc:
        raise HTTPException(400, str(exc)) from exc
    except agent_chat.AgentError as exc:
        raise HTTPException(500, str(exc)) from exc


@app.get('/api/agent/tools')
def agent_tools():
    try:
        return agent_chat.tools_snapshot()
    except agent_chat.AgentMcpError as exc:
        raise HTTPException(503, str(exc)) from exc


@app.post('/api/agent/test')
def agent_test():
    try:
        return agent_chat.test_model()
    except agent_chat.AgentConfigError as exc:
        raise HTTPException(400, str(exc)) from exc
    except agent_chat.AgentModelError as exc:
        raise HTTPException(502, str(exc)) from exc


@app.post('/api/agent/chat')
def agent_chat_reply(req: agent_chat.ChatRequest):
    try:
        return agent_chat.chat(req)
    except agent_chat.AgentConfigError as exc:
        raise HTTPException(400, str(exc)) from exc
    except agent_chat.AgentMcpError as exc:
        raise HTTPException(503, str(exc)) from exc
    except agent_chat.AgentModelError as exc:
        raise HTTPException(502, str(exc)) from exc
    except agent_chat.AgentError as exc:
        raise HTTPException(500, str(exc)) from exc


@app.get('/api/runtime-status')
def runtime_status():
    return runtime_support.status()


@app.post('/api/runtime-repair')
def runtime_repair():
    global REPAIR_PENDING
    if os.environ.get('VIDEO_DESK_LAUNCHER')!='1':
        mode = '当前便携版没有附带启动器' if FROZEN else '当前由源码启动'
        raise HTTPException(409,
            f'{mode}，无法自动检测并修复组件。请使用新版 EXE 启动器，或重新解压完整便携包；账号、设置和素材不会被删除。')
    # The launcher repeats this check immediately before stopping its server.
    with LOCK:
        if any(j['status'] in ('queued','running','recording','processing','waiting','waiting_source') for j in JOBS.values()):
            raise HTTPException(409,'还有任务正在进行，请等待完成或取消任务后再修复')
        if not REPAIR_PENDING:
            (DATA/'repair.request').write_text('repair',encoding='ascii')
            REPAIR_PENDING=True
    return {'ok':True,'message':'修复将重启工作台并自动打开新页面，请保留系统托盘中的LumaDesk。账号、设置与素材会保留。'}


@app.get('/api/third-party/mediacrawler-license')
def crawler_license():
    for candidate in (CRAWLER_ROOT / 'LICENSE', ROOT / 'third_party' / 'MediaCrawler-LICENSE.txt'):
        if candidate.is_file():
            return FileResponse(candidate, media_type='text/plain; charset=utf-8')
    raise HTTPException(404, '当前安装未附带 MediaCrawler 许可证文件')


class DedupRequest(BaseModel):
    source: str = ''
    source_job: str = ''
    output: str = ''
    mode: str = 'exact'
    threshold: int = Field(default=4, ge=0, le=16)
    recursive: bool = True
    limit: int = Field(default=20000, ge=1, le=100000)


@app.post('/api/dedup')
def start_dedup(req: DedupRequest):
    if req.mode not in ('exact', 'similar'):
        raise HTTPException(400, '请选择完全重复或相似图片模式')
    source = req.source
    if req.source_job:
        previous = job_by_id(req.source_job)
        if previous['status'] in ('running', 'queued', 'recording', 'processing', 'waiting'):
            raise HTTPException(409, '请等待素材任务完成后再扫描')
        source = previous['directory']
    try:
        root = image_dedup.source_root(source)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    job = new_job('dedup', '照片去重 · ' + root.name, req.output, str(root), req.model_dump())
    jid = job['id']
    def action():
        report = image_dedup.scan(root, job['directory'], req.mode, req.threshold,
                                 req.recursive, req.limit, lambda: check_cancel(jid),
                                 lambda p, m: change(jid, progress=p, message=m))
        change(jid, dedup_summary=report['summary'], dedup_ready=True)
        suffix = '；已达到扫描上限，请分批扫描' if report['truncated'] else ''
        return f"扫描 {report['summary']['images']} 张，找到 {report['summary']['duplicates']} 张重复候选，原图未变更" + suffix
    DEDUP.submit(guarded, jid, action)
    return {'id': jid}


def dedup_job(jid):
    job = job_by_id(jid)
    if job['kind'] != 'dedup' or not (Path(job['directory']) / 'dedup-report.json').is_file():
        raise HTTPException(404, '去重报告尚未生成')
    return job


@app.get('/api/dedup/{jid}')
def dedup_report(jid: str):
    job = dedup_job(jid)
    with SESSION_LOCKS[jid]:
        return image_dedup.read_report(job['directory'])


@app.get('/api/dedup/{jid}/thumbnail/{iid}')
def dedup_thumbnail(jid: str, iid: str):
    job = dedup_job(jid)
    if not re.fullmatch(r'\d{8}', iid):
        raise HTTPException(404, '预览不存在')
    path = Path(job['directory']) / '.dedup-thumbs' / (iid + '.jpg')
    if not path.is_file():
        raise HTTPException(404, '预览不存在')
    return FileResponse(path, media_type='image/jpeg')


@app.get('/api/dedup/{jid}/image/{iid}')
def dedup_original(jid: str, iid: str):
    job = dedup_job(jid)
    report = image_dedup.read_report(job['directory'])
    item = next((i for i in report['items'] if i['id'] == iid), None)
    if not item:
        raise HTTPException(404, '图片不存在')
    try:
        root = image_dedup.source_root(report['source'])
        path = image_dedup.inside(root, item['relative'])
        if not path.is_file():
            for op in reversed(report['operations']):
                if op['action'] != 'quarantine' or op['state'] == 'restored':
                    continue
                for entry in op['entries']:
                    if entry['id'] == iid:
                        target = image_dedup.inside(root, Path(op['directory']).relative_to(root))
                        path = image_dedup.inside(target, entry['destination'])
                        break
        if not path.is_file() or image_dedup.digest(path) != item['sha256']:
            raise ValueError('原图已变化或不存在，请重新扫描')
    except (ValueError, OSError) as exc:
        raise HTTPException(404, str(exc)) from exc
    return FileResponse(path)


class DedupAction(BaseModel):
    action: str
    choices: dict[str, str] = Field(default_factory=dict)


@app.post('/api/dedup/{jid}/action')
def dedup_action(jid: str, req: DedupAction):
    job = dedup_job(jid)
    if req.action not in ('export', 'quarantine', 'restore'):
        raise HTTPException(400, '未知图片处理方式')
    with LOCK:
        if job['status'] in ('queued', 'running', 'processing'):
            raise HTTPException(409, '请等待当前去重操作完成')
        EVENTS[jid].clear()
        change(jid, status='queued', message='等待处理图片', progress=0)
    def action():
        with SESSION_LOCKS[jid]:
            result = image_dedup.operate(job['directory'], req.action, req.choices, jid,
                                       lambda: check_cancel(jid),
                                       lambda p, m: change(jid, progress=p, message=m))
        if req.action == 'restore':
            return f"已恢复 {result['count']} 张图片到原位置"
        return ('已导出去重副本，原图未变更：' if req.action == 'export' else '重复项已移入可恢复隔离区：') + result['directory']
    DEDUP.submit(guarded, jid, action)
    return {'id': jid}


class CrawlerRequest(BaseModel):
    platform: str = 'dy'
    mode: str = 'detail'
    query: str = Field(min_length=1, max_length=12000)
    max_items: int = Field(default=5, ge=1, le=50)
    comments: bool = False
    extract: bool = True
    use_login: bool = True
    cookie_id: str = ''
    output: str = ''
    frames: FrameOptions = Field(default_factory=FrameOptions)


@app.post('/api/crawler')
def crawler(req: CrawlerRequest):
    if not crawler_available():
        raise HTTPException(400, 'MediaCrawler 平台采集暂不可用，请从系统托盘打开“检测并修复”。源码运行可使用 setup.ps1。')
    if req.platform not in ('dy', 'bili') or req.mode not in ('detail', 'search', 'creator'):
        raise HTTPException(400, '请选择抖音 / B 站与支持的采集方式')
    if not req.query.strip():
        raise HTTPException(400, '请输入关键词、视频链接或作者主页')
    frame_options(req.frames)
    platform_name = '抖音' if req.platform == 'dy' else 'B 站'
    job = new_job('crawler', f'{platform_name}平台采集 · {req.mode}', req.output,
                  req.query, {'platform':req.platform, 'mode':req.mode, 'max_items':req.max_items})
    CRAWLERS.submit(guarded, job['id'], lambda: crawl_platform(job['id'], req.model_dump()))
    return {'id':job['id']}


class SettingsRequest(BaseModel):
    output: str


@app.post('/api/settings')
def settings(req: SettingsRequest):
    dest = output_dir(req.output)
    with LOCK:
        SETTINGS['output'] = str(dest)
        atomic_json(DATA / 'settings.json', SETTINGS)
    return SETTINGS


async def legacy_picker(kind):
    task=LOCAL_SOURCES.start_picker(kind)
    try:
        while True:
            record=LOCAL_SOURCES.dialogs[task['id']]
            if record['status']!='pending':break
            await asyncio.sleep(.2)
        if record['status']=='error':raise HTTPException(400,record.get('error','选择器不可用，请重试'))
        paths=record.get('paths',[])
        return {'path':paths[0] if paths else '', 'paths':paths}
    except asyncio.CancelledError:
        record=LOCAL_SOURCES.dialogs[task['id']];record['status']='cancelled'
        proc=record.get('process')
        if proc and proc.poll() is None:proc.kill()
        raise


@app.post('/api/pick-directory')
async def pick_directory():
    return await legacy_picker('folder')


@app.post('/api/pick-font')
async def pick_font():
    return await legacy_picker('fonts')


class BrowserRequest(BaseModel):
    url: str


class ShutdownRequest(BaseModel):
    force: bool = False


@app.post('/api/browser/open')
async def browser_open(req: BrowserRequest):
    url = normalized_url(req.url)
    try:
        return await asyncio.wrap_future(BROWSER.open(url))
    except Exception as exc:
        raise HTTPException(400, str(exc)[:500]) from exc


class DownloadRequest(BaseModel):
    urls: list[str] = Field(min_length=1, max_length=100)
    output: str = ''
    login: bool = True
    cookie_id: str = ''
    extract: bool = False
    frames_only: bool = False
    max_height: int = Field(default=0, ge=0, le=4320)
    frames: FrameOptions = Field(default_factory=FrameOptions)


class CollectionRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2000)
    login: bool = True
    cookie_id: str = ''
    max_items: int = Field(default=200, ge=1, le=500)


@app.post('/api/collections/resolve')
def resolve_collection(req: CollectionRequest):
    """Expand a multi-P video / playlist into a list before saving anything."""
    cookie_id = str(req.cookie_id or '').strip()
    cookie_file = ANALYSIS_ENGINE.cookie_path(cookie_id) if cookie_id else ''
    try:
        return playlist_collections.resolve(req.url, DATA, cookie_file=cookie_file, max_items=req.max_items)
    except playlist_collections.CollectionError as exc:
        raise HTTPException(400, str(exc)[:500]) from exc


@app.post('/api/download')
def download(req: DownloadRequest):
    frame_options(req.frames)
    urls = list(dict.fromkeys(normalized_url(u) for u in req.urls if u.strip()))
    if not urls:
        raise HTTPException(400, '请至少输入一个链接')
    created = []
    for url in urls:
        job = new_job('stream' if req.frames_only else 'download',
                      ('直接抽帧 · ' if req.frames_only else '链接下载 · ') + (urlparse(url).hostname or ''), req.output, url,
                      {'frames': req.frames.model_dump() if req.extract or req.frames_only else None,
                       'video_saved': not req.frames_only, 'max_height': req.max_height})
        action = stream_frames if req.frames_only else download_video
        WORKERS.submit(guarded, job['id'], lambda j=job['id'], fn=action: fn(j, req.model_dump()))
        created.append(job['id'])
    return {'ids': created}


@app.post('/api/download-center/resolve')
def center_resolve(req: download_center.CenterResolveRequest):
    """Resolve links without saving anything, so the user can choose quality
    and content before the download starts."""
    try:
        results = download_center.resolve(sys.modules[__name__], req.urls, req.login, req.cookie_id, req.max_items)
    except Exception as exc:
        raise HTTPException(400, '解析链接失败：' + str(exc)[:500]) from exc
    # 单条链接全部失败时用 400 明确表达“这条链接不可解析”；批量解析仍按
    # 200 + 逐条 ok/error 返回，避免一个坏链让整批结果丢失。
    if len(req.urls) == 1 and len(results) == 1 and not results[0].get('ok'):
        raise HTTPException(400, str(results[0].get('error') or '解析失败')[:500])
    free = 0
    try:
        target = output_dir('')
        free = shutil.disk_usage(target).free
    except Exception:
        pass
    return {'results': results, 'disk_free': free, 'default_max_height': 0,
            'download_workers': DOWNLOAD_WORKERS}


@app.get('/api/download-center/state')
def center_state():
    """Small state payload for the download queue only.

    The shared /api/state response includes every analysis, subtitle and
    library job; polling that full payload while a download batch runs makes
    the queue feel sluggish on long histories.
    """
    with LOCK:
        jobs = [job for job in listed_jobs()
                if job.get('kind') == 'download' and (job.get('options') or {}).get('center')]
        return {'jobs': [job_snapshot(job) for job in reversed(jobs)], 'download_workers': DOWNLOAD_WORKERS}


@app.post('/api/download-center/start')
def center_start(req: download_center.CenterStartRequest):
    """Create one job per selected episode, all sharing a batch id.

    Jobs are queued on the small download pool rather than the single media
    worker, so a multi-episode selection actually overlaps network transfers.
    """
    output_dir(req.output)
    if not req.items:
        raise HTTPException(400, '请至少选择一个视频')
    if not req.content.video and not req.content.audio:
        raise HTTPException(400, '至少选择视频或音频中的一项')
    batch_id = uuid.uuid4().hex[:10]
    created = []
    for item in req.items:
        title = (item.title or urlparse(item.url).hostname or '视频').strip()
        center = {
            'url': item.url, 'title': title, 'platform': item.platform or '',
            'bvid': item.bvid or '', 'aid': item.aid or 0, 'cid': item.cid or 0,
            'index': item.index or 0, 'thumbnail': item.thumbnail or '',
            'batch_id': batch_id, 'batch_title': req.batch_title or title,
            'size': item.size or 0,
            'login': req.login, 'cookie_id': req.cookie_id,
            'max_height': req.max_height, 'codec': req.codec,
            'connections': req.connections,
            'content': req.content.model_dump(), 'item': item.model_dump(),
        }
        job = new_job('download', '下载中心 · ' + title, req.output, item.url,
                      {'max_height': req.max_height, 'codec': req.codec,
                       'video_saved': bool(req.content.video),
                       'batch_id': batch_id, 'center': center})
        DOWNLOADERS.submit(guarded, job['id'],
                           lambda j=job['id'], c=center: download_center.download_job(sys.modules[__name__], j, c))
        created.append(job['id'])
    return {'batch_id': batch_id, 'ids': created, 'count': len(created)}


class LocalVideoRequest(BaseModel):
    path: str
    output: str = ''
    frames: FrameOptions = Field(default_factory=FrameOptions)


def checked_local_video(value):
    try:
        return video_sources.local_video(value)
    except (ValueError, OSError) as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post('/api/local-video/preview')
def register_local_preview(req: LocalVideoRequest):
    path = checked_local_video(req.path)
    key = secrets.token_urlsafe(24)
    with LOCK:
        if len(LOCAL_PREVIEWS) >= 100:
            LOCAL_PREVIEWS.pop(next(iter(LOCAL_PREVIEWS)))
        LOCAL_PREVIEWS[key] = path
    return {'url': '/api/local-video/preview/' + key, 'name': path.name}


@app.get('/api/local-video/preview/{key}')
def local_preview(key: str):
    with LOCK:
        path = LOCAL_PREVIEWS.get(key)
    if not path or not path.is_file():
        raise HTTPException(404, '预览不存在，请重新选择视频')
    return FileResponse(path)


@app.post('/api/extract-local')
def extract_local(req: LocalVideoRequest):
    source = checked_local_video(req.path)
    frame_options(req.frames)
    job = new_job('extract', '直接抽帧 · ' + source.name, req.output, str(source),
                  {**req.frames.model_dump(), 'video_saved': False, 'source_mode': 'local-path'})
    WORKERS.submit(guarded, job['id'], lambda: '抽帧完成，原视频未复制、未修改。' + ' '.join(
        extract_frames(job['id'], source, req.frames.model_dump())))
    return {'id': job['id']}


@app.post('/api/pick-video')
async def pick_video():
    return await legacy_picker('files')


@app.post('/api/pick-attachments')
async def pick_attachments():
    """给 AI 分析包附加文档、图片、表格或音视频。"""
    return await legacy_picker('attachments')


@app.post('/api/upload-video')
async def upload_video(file: UploadFile = File(...), output: str = Form('')):
    ext=Path(file.filename or '').suffix.lower()
    if ext not in video_sources.VIDEO_EXTENSIONS:raise HTTPException(400,'请选择视频文件')
    job=new_job('import','导入副本 · '+Path(file.filename).name,output,options={'imported_video':True})
    target=Path(job['directory'])/('source'+ext)
    try:
        with target.open('wb') as stream:
            while block := await file.read(4 * 1024 * 1024):
                await run_in_threadpool(stream.write, block)
        change(job['id'],source=str(target),status='done',message='视频副本已导入，可送往抽帧或 AI 分析')
        refresh_files(job['id'])
        return {'id':job['id']}
    except Exception:
        change(job['id'],status='error',message='副本导入中断，请重新选择')
        raise


@app.post('/api/extract')
async def extract(file: UploadFile = File(...), options: str = Form('{}'), output: str = Form('')):
    try:
        opts = frame_options(FrameOptions(**json.loads(options)))
    except (ValueError, TypeError) as exc:
        raise HTTPException(400, '抽帧参数不正确') from exc
    ext = Path(file.filename or '').suffix.lower()
    if ext not in ('.mp4', '.webm', '.mkv', '.mov', '.avi', '.flv', '.m4v', '.ts'):
        raise HTTPException(400, '请选择 mp4 / webm / mkv / mov 等视频文件')
    job = new_job('extract', '抽帧 · ' + Path(file.filename).name, output, options=opts.model_dump())
    target = Path(job['directory']) / ('source' + ext)
    try:
        with target.open('wb') as stream:
            while block := await file.read(4 * 1024 * 1024):
                await run_in_threadpool(stream.write, block)
    except Exception:
        change(job['id'], status='error', message='导入视频中断，请重试')
        raise
    def action():
        warnings = extract_frames(job['id'], target, opts.model_dump())
        return '抽帧完成。' + ' '.join(warnings)
    WORKERS.submit(guarded, job['id'], action)
    return {'id': job['id']}


class ExtractSavedRequest(BaseModel):
    file: str
    output: str = ''
    frames: FrameOptions = Field(default_factory=FrameOptions)


@app.post('/api/jobs/{jid}/extract')
def extract_saved(jid: str, req: ExtractSavedRequest):
    source = safe_file(job_by_id(jid), req.file)
    if source.suffix.lower() not in ('.mp4', '.webm', '.mkv', '.mov', '.avi', '.flv', '.m4v', '.ts'):
        raise HTTPException(400, '请选择视频文件')
    frame_options(req.frames)
    job = new_job('extract', '抽帧 · ' + source.name, req.output, options=req.frames.model_dump())
    WORKERS.submit(guarded, job['id'], lambda: ('抽帧完成。' + ' '.join(extract_frames(job['id'], source, req.frames.model_dump()))))
    return {'id': job['id']}


class CaptureRequest(BaseModel):
    title: str = Field(default='网页采集', max_length=200)
    output: str = ''
    source: str = Field(default='', max_length=3000)
    options: dict = Field(default_factory=dict)


@app.post('/api/capture')
def capture(req: CaptureRequest):
    job = new_job('capture', req.title, req.output, req.source, req.options)
    change(job['id'], status='recording', message='网页实时采集中')
    return {'id': job['id']}


@app.post('/api/capture/{jid}/chunk')
async def chunk(jid: str, request: Request, index: int):
    job = job_by_id(jid)
    if not 0 <= index < 1000000:
        raise HTTPException(400, '分段编号错误')
    folder = Path(job['directory']) / '.chunks'
    folder.mkdir(exist_ok=True)
    temp = folder / f'{index:08d}.{uuid.uuid4().hex}.tmp'
    try:
        with temp.open('wb') as stream:
            async for block in request.stream():
                await run_in_threadpool(stream.write, block)
        # Finalization cannot race the commit of an in-flight upload.
        with SESSION_LOCKS[jid]:
            if job['kind'] != 'capture' or job['status'] != 'recording':
                raise HTTPException(409, '采集已结束')
            temp.replace(folder / f'{index:08d}.part')
    finally:
        temp.unlink(missing_ok=True)
    return {'saved': index}


@app.post('/api/capture/{jid}/shot')
async def shot(jid: str, request: Request, index: int, seconds: float):
    job = job_by_id(jid)
    if not 0 <= index < 1000000 or not math.isfinite(seconds) or seconds < 0:
        raise HTTPException(400, '截图参数错误')
    blob = await request.body()
    if len(blob) > 30 * 1024 * 1024:
        raise HTTPException(413, '单张截图过大')
    if not blob.startswith(b'\xff\xd8\xff'):
        raise HTTPException(400, '截图必须是 JPEG')
    with SESSION_LOCKS[jid]:
        if job['kind'] != 'capture' or job['status'] != 'recording':
            raise HTTPException(409, '采集已结束')
        folder = Path(job['directory']) / 'frames'
        folder.mkdir(exist_ok=True)
        name = f'{index:06d}_{seconds:012.3f}s.jpg'
        (folder / name).write_bytes(blob)
        timeline_path = Path(job['directory']) / 'timeline.json'
        timeline = load_json(timeline_path, [])
        entry = {'file': 'frames/' + name, 'seconds': round(seconds, 3), 'clock': 'capture_elapsed'}
        timeline = [e for e in timeline if e['file'] != entry['file']]
        timeline.append(entry)
        atomic_json(timeline_path, sorted(timeline, key=lambda e: e['seconds']))
        change(jid, frames=len(timeline), message=f'已保存 {len(timeline)} 张截图')
    return {'saved': name}


class FinishRequest(BaseModel):
    chunks: int = Field(default=0, ge=0, le=1000000)
    mp4: bool = True
    audio: bool = True


@app.post('/api/capture/{jid}/finish')
def finish_capture(jid: str, req: FinishRequest):
    job = job_by_id(jid)
    with SESSION_LOCKS[jid]:
        if job['kind'] != 'capture' or job['status'] != 'recording':
            raise HTTPException(409, '当前采集已经结束或正在保存')
        folder = Path(job['directory']) / '.chunks'
        if req.chunks and any(not (folder / f'{i:08d}.part').is_file() for i in range(req.chunks)):
            raise HTTPException(409, '部分视频分段尚未上传成功，请保持网页打开并重试保存。')
        change(jid, status='processing', message='正在整理视频与图片')

    def action():
        base = Path(job['directory'])
        warnings = []
        if req.chunks:
            raw = base / 'recording.webm'
            with raw.open('wb') as out:
                for i in range(req.chunks):
                    check_cancel(jid)
                    with (folder / f'{i:08d}.part').open('rb') as src:
                        shutil.copyfileobj(src, out)
            if req.mp4:
                try:
                    hardware.encode(sys.modules[__name__], jid, ['-i', str(raw), '-vf', 'pad=ceil(iw/2)*2:ceil(ih/2)*2', '-pix_fmt', 'yuv420p'],
                        ['-c:a', 'aac', '-movflags', '+faststart', str(base / 'recording.mp4')])
                except RuntimeError:
                    (base / 'recording.mp4').unlink(missing_ok=True)
                    warnings.append('MP4 转换失败，原始 WebM 已保留。')
            if req.audio:
                try:
                    run_ffmpeg(jid, ['-i', str(raw), '-vn', '-ac', '1', '-ar', '16000',
                                     '-c:a', 'aac', str(base / 'audio.m4a')])
                except RuntimeError:
                    (base / 'audio.m4a').unlink(missing_ok=True)
                    warnings.append('录制没有可用音轨。请在共享标签页时勾选共享音频。')
            for part in folder.glob('*.part'):
                part.unlink()
        write_bundle(jid, {'timeline_clock': 'capture_elapsed', 'warnings': warnings})
        return '采集完成。' + ' '.join(warnings)
    WORKERS.submit(guarded, jid, action)
    return {'id': jid}


@app.post('/api/jobs/{jid}/cancel')
def cancel(jid: str):
    job = job_by_id(jid)
    if job['kind'] in ('batch', 'batch-video'):
        return BATCH_PIPELINE.cancel(jid)
    if job['kind']=='live-recording':
        key=job.get('options',{}).get('anchor_id')
        if key and (LIVE.active.get(key)==jid or LIVE.pending.get(key)==jid):
            return LIVE.stop(key)
    if job['kind'] == 'capture' and job['status'] == 'recording':
        raise HTTPException(409, '请在采集页面使用停止并保存，避免丢失录制分段')
    EVENTS[jid].set()
    if job['kind']=='translation' and job['status']=='waiting':
        change(jid,status='cancelled',message='已取消，双语字幕与已完成文件仍保留')
    if job['kind']=='analysis' and job['status']=='waiting':
        change(jid,status='cancelled',message='已取消等待人工接管，已保存文件仍保留')
    return {'message': '已请求取消'}


@app.post('/api/jobs/{jid}/resume')
def resume(jid: str):
    job = job_by_id(jid)
    if job['kind'] == 'translation':
        if job['status'] not in ('waiting','error','interrupted','cancelled'):
            raise HTTPException(409,'此翻译任务正在处理或已经完成')
        TRANSLATION.schedule(jid)
        return {'id':jid,'message':'已重新排队翻译，已完成阶段保留'}
    if job['kind'] in ('batch', 'batch-video'):
        return BATCH_PIPELINE.retry(jid)
    if job['kind'] == 'analysis':
        return ANALYSIS_ENGINE.resume(jid)
    if job['kind'] == 'collect' and job['status'] == 'waiting':
        (DATA / 'collect-resume').write_text('resume', encoding='utf-8')
        return {'message': '已通知采集引擎继续；验证完成后会自动读取'}
    if job['kind'] != 'crawler' or job['status'] != 'waiting':
        raise HTTPException(409, '当前任务没有等待人工验证')
    control_path = DATA / ('crawler-' + jid + '-control.json')
    control_path.with_suffix('.resume').write_text('resume', encoding='utf-8')
    return {'message': '已通知采集引擎继续'}


@app.post('/api/jobs/{jid}/verify')
def verify_window(jid: str):
    """Raise the browser window that is waiting for a manual platform check."""
    job = job_by_id(jid)
    if job['kind'] == 'crawler':
        platform = (job.get('options') or {}).get('platform', 'dy')
        found = raise_window(profile_hint=str(DATA / ('crawler-browser-' + platform)))
        if not found:
            found = raise_window(title_hint='抖音' if platform == 'dy' else '哔哩哔哩')
        if not found:
            raise HTTPException(404, '没有找到采集浏览器窗口；若窗口已关闭，请取消任务后重新创建')
        return {'message': '已把采集浏览器切到前台；完成验证后点“我已完成验证，继续”。'}
    try:
        return BROWSER.focus()
    except Exception as exc:
        raise HTTPException(503, '打开验证窗口失败：' + str(exc)[:160])


@app.post('/api/jobs/{jid}/open-folder')
def open_folder(jid: str):
    path = Path(job_by_id(jid)['directory'])
    if not path.is_dir():
        raise HTTPException(404, '保存目录已移动或删除')
    if sys.platform == 'win32':
        os.startfile(str(path))
    else:
        subprocess.Popen(['open' if sys.platform == 'darwin' else 'xdg-open', str(path)])
    return {'ok': True}


_IMAGE_SUFFIXES = {'.png', '.jpg', '.jpeg', '.webp', '.bmp', '.tif', '.tiff'}


def _thumbnail_for(path: Path, width: int):
    """Cached downscaled copy of a screenshot, for the material dialog.

    The dialog used to load full-resolution images (issue 33). Thumbnails live
    in DATA/thumb-cache keyed by path+mtime+size+width, so an edited file gets
    a new cache entry instead of a stale image.
    """
    if path.suffix.lower() not in _IMAGE_SUFFIXES:
        return None
    try:
        import hashlib
        from PIL import Image, ImageOps
    except Exception:
        return None
    try:
        stat = path.stat()
        key = hashlib.sha1(
            f'{path}|{stat.st_mtime_ns}|{stat.st_size}|{width}'.encode('utf-8')).hexdigest()[:24]
        cache = DATA / 'thumb-cache'
        cache.mkdir(parents=True, exist_ok=True)
        target = cache / f'{key}.jpg'
        if target.is_file() and target.stat().st_size > 0:
            return target
        temp = cache / f'.{key}.{os.getpid()}.tmp'
        with Image.open(path) as image:
            image = ImageOps.exif_transpose(image)
            if image.mode not in ('RGB', 'L'):
                image = image.convert('RGB')
            image.thumbnail((width, width * 4), Image.LANCZOS)
            image.save(temp, 'JPEG', quality=82, optimize=True)
        os.replace(temp, target)
        return target
    except Exception:
        return None


@app.get('/api/jobs/{jid}/files/{relative:path}')
def get_file(jid: str, relative: str, w: int = 0):
    path = safe_file(job_by_id(jid), relative)
    if any(part.startswith('.') for part in Path(relative).parts):
        raise HTTPException(404)
    if 16 <= w <= 1024:
        thumb = _thumbnail_for(path, w)
        if thumb is not None:
            return FileResponse(thumb, media_type='image/jpeg')
    return FileResponse(path)


@app.get('/api/jobs/{jid}/status')
def job_status(jid: str):
    """轻量轮询接口：只返回状态字段，不把整份素材库塞进原生页面。"""
    job = job_by_id(jid)
    keys = ('id', 'kind', 'title', 'status', 'message', 'progress', 'progress_detail',
            'translated_video', 'directory', 'error', 'review_issues', 'updated')
    return {key: job.get(key) for key in keys if key in job}


@app.get('/')
def index():
    return FileResponse(ROOT / 'static' / 'index.html')


@app.post('/api/shutdown')
def shutdown(req: ShutdownRequest | None = None):
    force = bool(req and req.force)
    with LOCK:
        active = [job for job in listed_jobs()
              if job['status'] in ('queued', 'running', 'recording', 'processing', 'transferring', 'waiting', 'waiting_source')]
    hard_active = [job for job in active
                   if job['status'] in ('queued', 'running', 'recording', 'processing', 'transferring')]
    if hard_active and not force:
        raise HTTPException(409, '请先停止并保存录制，等待任务完成或取消任务后退出；也可以使用“强制退出（保存进度）”')
    if force:
        # Stop the visible work, not the hidden one-minute live checks.  The
        # live threads write their current segment's footer before exiting, so
        # force-exit must give them a moment instead of killing the process.
        for job in active:
            jid = job['id']
            kind = job.get('kind')
            if kind == 'live-recording':
                key = (job.get('options') or {}).get('anchor_id')
                if key:
                    try: LIVE.stop(key)
                    except Exception: pass
            elif kind in ('batch', 'batch-video'):
                try: BATCH_PIPELINE.cancel(jid)
                except Exception: pass
            elif kind == 'capture' and job['status'] == 'recording':
                # The page owns the recorder; the already uploaded chunks are
                # kept and this job is finished as an interrupted capture.
                change(jid, status='interrupted', message='强制退出：已保存的截图保留，未上传的网页录制片段随页面关闭丢弃')
            else:
                try: EVENTS[jid].set()
                except Exception: pass
        deadline = time.monotonic() + 12
        visible_live = {(job.get('options') or {}).get('anchor_id') for job in active
                        if job.get('kind') == 'live-recording'}
        visible_live.discard(None)
        while time.monotonic() < deadline:
            try:
                with LIVE.lock:
                    live_active = any(key in LIVE.active for key in visible_live)
            except Exception:
                live_active = False
            if not live_active: break
            time.sleep(.25)
        with LOCK:
            for job in active:
                if job['status'] in ('queued', 'running', 'recording', 'processing', 'waiting', 'waiting_source'):
                    try:
                        change(job['id'], status='interrupted',
                               message='强制退出：已保存已完成文件和录制片段；未完成部分可重新开始',
                               progress_indeterminate=False)
                    except Exception:
                        pass
    # The tray owner watches this signal and disposes only its own process tree.
    (DATA / 'shutdown.request').write_text('shutdown', encoding='ascii')
    if os.environ.get('VIDEO_DESK_LAUNCHER') != '1':
        import signal
        threading.Timer(1, lambda: os.kill(os.getpid(), signal.SIGTERM)).start()
    return {'ok': True, 'forced': force, 'active_before': len(active)}


ANALYSIS_ENGINE = storyboard.install(app, sys.modules[__name__])
LOCAL_SOURCES = local_sources.install(app, sys.modules[__name__])
MATERIAL_HISTORY = material_history.install(app, sys.modules[__name__])
BATCH_PIPELINE = batch_pipeline.install(app, sys.modules[__name__], LOCAL_SOURCES)
COLLECT = collect.install(app, sys.modules[__name__], BATCH_PIPELINE)
LIBRARY = library_index.install(app, sys.modules[__name__])
MATERIAL_PACKAGES = material_packages.install(app, sys.modules[__name__])
LIVE = live.install(app, sys.modules[__name__])
MOBILE = mobile.install(app, sys.modules[__name__])
WORKBENCH = workbench_extra.install(app, sys.modules[__name__])
QUALITY = quality.install(app, sys.modules[__name__])
TRANSLATION = translation.install(app, sys.modules[__name__])
DISCOVERY = discovery.install(app, sys.modules[__name__])
AUDIO_LIBRARY = audio_library.install(app, sys.modules[__name__])
FOLLOWUP = followup.install(app, sys.modules[__name__], BATCH_PIPELINE)
QUICKTOOLS = quicktools.install(app, sys.modules[__name__])

_I18N_JS: str | None = None
_I18N_ETAG = ''


@app.get('/static/i18n-dict.js', include_in_schema=False)
def i18n_dict_js(request: Request):
    """Serve the web dictionary from the desktop JSON, the single source of truth."""
    global _I18N_JS, _I18N_ETAG
    if _I18N_JS is None:
        text = (ROOT / 'desktop' / 'i18n_data.json').read_text('utf-8')
        _I18N_JS = 'window.__VD_I18N_DICT__ = ' + text + ';'
        _I18N_ETAG = '"' + hashlib.sha256(_I18N_JS.encode('utf-8')).hexdigest()[:16] + '"'
    headers = {'Cache-Control': 'no-cache', 'ETag': _I18N_ETAG}
    if request.headers.get('if-none-match') == _I18N_ETAG:
        return Response(status_code=304, headers=headers)
    return Response(_I18N_JS, media_type='application/javascript; charset=utf-8', headers=headers)


app.mount('/static', StaticFiles(directory=ROOT / 'static'), name='static')


@app.on_event('startup')
def start_idle_reaper():
    quicktools.start_reaper(sys.modules[__name__])
    try:
        mcp_bridge.start(TOKEN, int(os.environ.get('VIDEO_DESK_PORT', '8765')))
    except Exception:
        # MCP 只是适配层，启动失败不能拖垮主程序。
        pass


if __name__ == '__main__':
    import uvicorn
    uvicorn.run(app, host='127.0.0.1', port=int(os.environ.get('VIDEO_DESK_PORT', '8765')), ws_max_size=1024*1024+32, ws_max_queue=2, ws_per_message_deflate=False)

