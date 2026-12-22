"""AI 画质工作台 ↔ VideoDesk 合并桥。

这个模块只做三件事：
1. 把「AI 画质工作台」的离线引擎（Real-ESRGAN / Real-CUGAN / waifu2x /
   SRMD / RealSR / Anime4K / RIFE / IFRNet / CAIN / DAIN）接入 VideoDesk 的
   HTTP API，让网页和手机也能排队处理；
2. 输出统一落到 VideoDesk 的素材输出目录下的「画质增强」子目录，素材库能
   直接看到结果；
3. 提供画面分析（清晰度 / 噪点 / 重复帧 / 场景切换）与推荐预设。

真正的处理仍然由 desktop/quality/studio_app.py 的 --headless 模式完成，
和桌面端原生画质页共用同一套代码，避免两份实现跑出不同结果。
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request

from integrations.storage import atomic_text as _atomic_text, file_lock as _file_lock, prune_cache as _prune_cache
import uuid
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".jfif",
             ".psd", ".avif", ".heic", ".heif"}
ANIM_EXT = {".gif", ".apng", ".webp"}
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".wmv", ".flv", ".m4v",
             ".mpg", ".mpeg", ".ts", ".3gp"}


def _drive_free(path: Path) -> int:
    """返回路径所在盘的可用字节；网络盘/不存在时回 0。"""
    try:
        probe = Path(path)
        while not probe.exists() and probe.parent != probe:
            probe = probe.parent
        return int(shutil.disk_usage(probe).free)
    except OSError:
        return 0


def _probe_video_size(ffmpeg: Path, path: Path) -> dict:
    """快速读取宽高/帧率/时长，只用于临时空间预估。"""
    probe = ffmpeg.with_name('ffprobe.exe' if os.name == 'nt' else 'ffprobe')
    if not probe.is_file():
        return {}
    try:
        run = subprocess.run(
            [str(probe), '-v', 'error', '-select_streams', 'v:0',
             '-show_entries', 'stream=width,height,avg_frame_rate,duration',
             '-show_entries', 'format=duration', '-of', 'json', str(path)],
            capture_output=True, timeout=20,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        data = json.loads(run.stdout.decode('utf-8', 'replace') or '{}')
        stream = (data.get('streams') or [{}])[0]
        fps = 0.0
        rate = str(stream.get('avg_frame_rate') or '')
        if '/' in rate:
            num, den = rate.split('/', 1)
            fps = float(num) / float(den) if float(den or 0) else 0.0
        return {'w': int(stream.get('width') or 0), 'h': int(stream.get('height') or 0),
                'fps': fps,
                'duration': float(stream.get('duration')
                                  or (data.get('format') or {}).get('duration') or 0)}
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}


def _estimate_temp_bytes(info: dict, cfg: dict) -> int:
    """按“一帧 PNG ≈ 1.5 字节/像素”估算拆帧+超分的峰值临时空间。"""
    w, h = int(info.get('w') or 0), int(info.get('h') or 0)
    duration, fps = float(info.get('duration') or 0), float(info.get('fps') or 0)
    if not (w and h and duration and fps):
        return 0
    reduce = _num(cfg.get('reduce_fps'), 0.0)
    fps = min(fps, reduce) if reduce > 0 else fps
    segment = _num(cfg.get('segment'), 0.0)
    span = min(duration, segment) if segment > 0 else duration
    frames = max(1, int(span * fps))
    frame_bytes = w * h * 1.5
    scale = max(1.0, min(16.0, _num(cfg.get('scale'), 1.0)))
    upscale = not cfg.get('no_upscale')
    total = frames * (frame_bytes + (frame_bytes * scale * scale if upscale else 0))
    return int(total * 1.15) + 512 * 1024 * 1024
MODES = ("image", "gif", "video", "interp")
MODE_LABEL = {"image": "图片超分", "gif": "动图增强", "video": "视频超分", "interp": "视频插帧"}

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class QualityJobRequest(BaseModel):
    mode: str = Field(default="image", max_length=20)
    paths: list[str] = Field(default_factory=list)
    outdir: str = Field(default="", max_length=1000)
    cfg: dict[str, Any] = Field(default_factory=dict)


class QualityAnalyzeRequest(BaseModel):
    path: str = Field(min_length=1, max_length=2000)
    samples: int = Field(default=5, ge=1, le=30)


class QualityOpenRequest(BaseModel):
    path: str = Field(default="", max_length=2000)
    jid: str = Field(default="", max_length=40)


class QualityPickRequest(BaseModel):
    kind: str = Field(default="files", max_length=20)
    mode: str = Field(default="image", max_length=20)


def _num(value, fallback=0.0) -> float:
    try:
        return float(value)
    except Exception:
        return fallback


def _decode_line(raw: bytes) -> str:
    """子进程事件行兼容 UTF-8 与中文 Windows 的 GBK/GB18030。

    新版 CLI 会主动把 stdout 改成 UTF-8；旧包仍是控制台代码页。父进程
    两种都要能读，否则中文文件名/状态会变成 �，预览路径随之 404。
    """
    for encoding in ("utf-8", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def _safe_json(path: Path, fallback):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return fallback


def _atomic_json(path: Path, data):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + f".{uuid.uuid4().hex[:8]}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except Exception:
        pass


class QualityBridge:
    def __init__(self, a):
        self.a = a
        self.root = Path(a.ROOT)
        self.studio = self.root / 'desktop' / 'quality' / 'studio_app.py'
        self.frozen = bool(getattr(sys, 'frozen', False))
        self.external_root = Path(os.environ.get('VIDEO_DESK_EXTERNAL_ROOT') or self.root)
        self.data = Path(a.DATA)
        self.state_file = self.data / 'quality-jobs.json'
        self.cfg_dir = self.data / 'quality-studio'
        self.engines = Path(os.environ.get('QUALITY_ENGINES') or (self.root / 'engines'))
        self.ffmpeg = Path(os.environ.get('QUALITY_FFMPEG') or (self.engines / 'ffmpeg' / 'ffmpeg.exe'))
        self.lock = threading.RLock()
        self.jobs: list[dict[str, Any]] = []
        self.current: dict[str, Any] | None = None
        self.proc: subprocess.Popen | None = None
        self.thread: threading.Thread | None = None
        self.stop_flag = threading.Event()
        self._load()
        self._ensure_cfg()
        self._migrate_cfg()

    # ------------------------------------------------------------ 状态
    def _portable_path(self, value):
        if not self.frozen or not value:
            return value
        raw = Path(value).expanduser()
        try:
            rel = raw.resolve().relative_to(self.root.resolve())
        except (OSError, ValueError):
            parts = raw.parts
            if '_internal' not in parts:
                return value
            rel = Path(*parts[parts.index('_internal') + 1:])
        return str(self.external_root / rel)

    def _load(self):
        data = _safe_json(self.state_file, [])
        if isinstance(data, list):
            for item in data:
                if not isinstance(item, dict):
                    continue
                if item.get('outdir'):
                    item['outdir'] = self._portable_path(item['outdir'])
                for f in item.get('files') or []:
                    if isinstance(f, dict) and f.get('out'):
                        f['out'] = self._portable_path(f['out'])
                if item.get('status') in ('queued', 'running', 'analyzing'):
                    item['status'] = 'interrupted'
                    item['message'] = '上次服务已关闭，任务中断；输出文件仍保留。'
                self.jobs.append(item)

    def _runner_ready(self) -> bool:
        """打包版没有 desktop/quality/studio_app.py 源码文件也能跑。

        真正的判断标准是“有没有可执行的 headless 入口”，不是源码还在不在。
        """
        if self.studio.is_file():
            return True
        if self.frozen:
            cli = Path(sys.executable).with_name('LumaDeskStudio-cli.exe')
            return cli.is_file() or Path(sys.executable).is_file()
        return False

    def _persist(self):
        _atomic_json(self.state_file, self.jobs[-200:])

    def _ensure_cfg(self):
        self.cfg_dir.mkdir(parents=True, exist_ok=True)
        cfg_file = self.cfg_dir / 'config.json'
        if cfg_file.exists():
            return
        legacy = Path(os.getenv('APPDATA', str(Path.home()))) / 'AIQualityStudio' / 'config.json'
        if legacy.exists():
            try:
                self.cfg_file_write(legacy.read_text(encoding='utf-8'))
                return
            except Exception:
                pass
        default_out = Path(self.a.SETTINGS.get('output') or (self.external_root / 'output')) / '画质增强'
        self.cfg_file_write(json.dumps({'outdir': str(default_out)}, ensure_ascii=False))

    def cfg_file_write(self, text: str):
        """Single write path for the web bridge's config.json (issue 28).

        Atomic replace plus the shared lock, so the native window's writer
        cannot leave a half file behind or silently drop the other side's
        change.
        """
        self.cfg_dir.mkdir(parents=True, exist_ok=True)
        path = self.cfg_dir / 'config.json'
        with _file_lock(path):
            _atomic_text(path, text)

    def _migrate_cfg(self):
        """旧配置里的 _internal 或旧版默认输出，迁到当前包根 output/画质增强。

        同时做一次 3.4.0 性能迁移：默认 tile=0（自动）在 8GB 卡上会吃掉
        近 5GB 显存还更慢，segment=0 会把整片拆成 PNG 帧。只迁移一次，
        之后用户在画质页改回“自动”不会被反复覆盖。
        """
        path = self.cfg_dir / 'config.json'
        self.cfg_dir.mkdir(parents=True, exist_ok=True)
        with _file_lock(path):
            cfg = _safe_json(path, {})
            if not isinstance(cfg, dict):
                return
            changed = False
            value = str(cfg.get('outdir') or '')
            if (not value) or Path(value).expanduser() == Path.home() / 'AI画质输出':
                value = str(Path(self.a.SETTINGS.get('output') or (self.external_root / 'output')) / '画质增强')
            value = self._portable_path(value)
            if value != str(cfg.get('outdir') or ''):
                cfg['outdir'] = value
                changed = True
            if not cfg.get('_perf_defaults_340'):
                if str(cfg.get('tile') or '0') == '0':
                    cfg['tile'] = '256'
                if float(cfg.get('segment') or 0) <= 0:
                    cfg['segment'] = 20
                cfg['_perf_defaults_340'] = True
                changed = True
            if changed:
                try:
                    _atomic_text(path, json.dumps(cfg, ensure_ascii=False))
                except Exception:
                    pass

    def default_outdir(self) -> str:
        cfg = _safe_json(self.cfg_dir / 'config.json', {})
        configured = str(cfg.get('outdir') or '').strip()
        base = Path(self.a.SETTINGS.get('output') or (self.external_root / 'output'))
        mirror = base / '画质增强'
        # 旧版默认在用户主目录 AI画质输出：合并后统一回素材目录，避免两套输出。
        legacy_default = Path.home() / 'AI画质输出'
        if (not configured) or Path(configured) == legacy_default:
            mirror.mkdir(parents=True, exist_ok=True)
            return str(mirror)
        Path(configured).mkdir(parents=True, exist_ok=True)
        return configured

    def public_status(self) -> dict:
        engines = []
        for name, folder in (
            ('Real-ESRGAN', 'realesrgan/realesrgan-ncnn-vulkan.exe'),
            ('Real-CUGAN', 'realcugan/realcugan-ncnn-vulkan.exe'),
            ('waifu2x', 'waifu2x/waifu2x-ncnn-vulkan.exe'),
            ('SRMD', 'srmd/srmd-ncnn-vulkan.exe'),
            ('RealSR', 'realsr/realsr-ncnn-vulkan.exe'),
            ('Anime4K', 'anime4k/ac_cli.exe'),
            ('waifu2x-converter', 'waifu2x-converter/waifu2x-converter-cpp.exe'),
            ('waifu2x-caffe', 'waifu2x-caffe/waifu2x-caffe.exe'),
            ('RIFE', 'rife/rife-ncnn-vulkan.exe'),
            ('IFRNet', 'ifrnet/ifrnet-ncnn-vulkan.exe'),
            ('CAIN', 'cain/cain-ncnn-vulkan.exe'),
            ('DAIN', 'dain/dain-ncnn-vulkan.exe'),
        ):
            engines.append({'name': name, 'ready': (self.engines / folder).exists(), 'path': folder})
        running = self.current['id'] if self.current else ''
        return {
            'ready': self._runner_ready() and self.ffmpeg.exists(),
            'engines': engines,
            'modes': [{'id': m, 'label': MODE_LABEL[m]} for m in MODES],
            'outdir': self.default_outdir(),
            'running': running,
            'queued': sum(1 for j in self.jobs if j.get('status') == 'queued'),
            'python': sys.executable,
            'studio': str(self.studio) if self.studio.exists() else '',
            'ffmpeg': str(self.ffmpeg) if self.ffmpeg.exists() else '',
        }

    # ------------------------------------------------------------ 任务
    def list_jobs(self) -> dict:
        with self.lock:
            return {'jobs': copy.deepcopy(list(reversed(self.jobs[-50:]))),
                    'running': self.current['id'] if self.current else ''}

    def get_job(self, jid: str) -> dict:
        for item in self.jobs:
            if item.get('id') == jid:
                return item
        raise HTTPException(404, '任务不存在')

    def submit(self, req: QualityJobRequest) -> dict:
        mode = str(req.mode or 'image')
        if mode not in MODES:
            raise HTTPException(400, '未知处理模式')
        files = []
        for raw in req.paths:
            p = Path(str(raw)).expanduser()
            if not p.is_file():
                raise HTTPException(400, f'文件不存在：{p}')
            ext = p.suffix.lower()
            if mode == 'image' and ext not in IMAGE_EXT:
                raise HTTPException(400, f'不是支持的图片：{p.name}')
            if mode == 'gif' and ext not in ANIM_EXT:
                raise HTTPException(400, f'不是支持的动图：{p.name}')
            if mode in ('video', 'interp') and ext not in (VIDEO_EXT | {'.gif', '.apng'}):
                raise HTTPException(400, f'不是支持的视频/动图：{p.name}')
            files.append({'path': str(p), 'name': p.name, 'rel': '', 'status': '等待', 'pct': 0, 'out': ''})
        if not files:
            raise HTTPException(400, '请先添加文件')
        outdir = str(req.outdir or (req.cfg or {}).get('outdir') or '').strip() or self.default_outdir()
        cfg = dict(req.cfg or {})
        cfg['outdir'] = outdir
        cfg.setdefault('engine', 'Real-ESRGAN')
        cfg.setdefault('model', 'realesrgan-x4plus')
        cfg.setdefault('scale', 2)
        cfg.setdefault('noise', 0)
        cfg.setdefault('gpu', '0')
        cfg.setdefault('tile', '256')
        cfg.setdefault('threads', '1:2:2')
        cfg.setdefault('segment', 20)
        cfg.setdefault('fmt', 'keep')
        cfg.setdefault('gif_format', 'gif')
        if mode in ('video', 'interp'):
            info = _probe_video_size(self.ffmpeg, Path(files[0]['path']))
            need = _estimate_temp_bytes(info, cfg)
            if need:
                free = max(_drive_free(Path(tempfile.gettempdir())), _drive_free(Path(outdir)))
                if free and free < need + 512 * 1024 * 1024:
                    raise HTTPException(
                        400,
                        f'临时空间不足：按当前设置预计需要约 {need / 1024 ** 3:.1f} GB，'
                        f'可用约 {free / 1024 ** 3:.1f} GB。请换到空间更大的输出盘，'
                        f'或把“分段秒数”调小后再试。')
        jid = uuid.uuid4().hex[:12]
        job = {
            'id': jid,
            'mode': mode,
            'label': MODE_LABEL[mode],
            'status': 'queued',
            'message': '排队中',
            'progress': 0,
            'created': time.time(),
            'updated': time.time(),
            'outdir': outdir,
            'files': files,
            'cfg': cfg,
            'log': [],
            'error': '',
        }
        with self.lock:
            self.jobs.append(job)
            self._persist()
        self._ensure_worker()
        return job

    def cancel(self, jid: str) -> dict:
        with self.lock:
            job = self.get_job(jid)
            if job.get('status') == 'queued':
                job['status'] = 'cancelled'
                job['message'] = '已取消'
                self._persist()
                return {'ok': True}
        if self.current and self.current.get('id') == jid:
            self.stop_flag.set()
            proc = self.proc
            if proc and proc.poll() is None:
                try:
                    subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'],
                                   capture_output=True, timeout=10, creationflags=CREATE_NO_WINDOW)
                except Exception:
                    try:
                        proc.terminate()
                    except Exception:
                        pass
            with self.lock:
                job['status'] = 'cancelled'
                job['message'] = '已取消'
                self._persist()
            return {'ok': True}
        raise HTTPException(409, '该任务不在运行中')

    def clear(self) -> dict:
        with self.lock:
            self.jobs = [j for j in self.jobs if j.get('status') in ('queued', 'running')]
            self._persist()
        return {'ok': True}

    def _ensure_worker(self):
        with self.lock:
            if self.thread and self.thread.is_alive():
                return
            self.thread = threading.Thread(target=self._worker_loop, name='quality-worker', daemon=True)
            self.thread.start()

    def _worker_loop(self):
        while True:
            with self.lock:
                nxt = next((j for j in self.jobs if j.get('status') == 'queued'), None)
                if nxt is None:
                    self.thread = None
                    return
                nxt['status'] = 'running'
                nxt['message'] = '开始处理'
                nxt['updated'] = time.time()
                self.current = nxt
                self._persist()
            self.stop_flag.clear()
            try:
                self._run_job(nxt)
            except Exception as e:
                with self.lock:
                    nxt['status'] = 'failed'
                    nxt['error'] = str(e)
                    nxt['message'] = f'任务失败：{e}'
                    nxt['updated'] = time.time()
                    self._persist()
            finally:
                with self.lock:
                    self.current = None
                    self.proc = None
                    self._persist()

    def _run_job(self, job: dict):
        payload = {
            'mode': job['mode'],
            'paths': [{'path': f['path']} for f in job['files']],
            'outdir': job['outdir'],
            'cfg': job['cfg'],
        }
        # 把子进程的 TEMP 指向“画质任务专用的临时目录”，并优先放在可用空间
        # 更大的盘（通常是素材输出盘）。这样取消/崩溃时最多残留一个已知目录，
        # 父进程的 finally 会整目录删除，不会把系统盘塞满。
        temp_root = Path(tempfile.gettempdir())
        output_root = Path(job['outdir'])
        base = temp_root
        if _drive_free(output_root) > _drive_free(temp_root) + 2 * 1024 ** 3:
            try:
                base = output_root / '.lumadesk-temp'
                base.mkdir(parents=True, exist_ok=True)
            except OSError:
                base = temp_root
        tmp = Path(tempfile.mkdtemp(prefix='vd_quality_', dir=str(base)))
        work = tmp / 'work'
        work.mkdir()
        payload_path = tmp / 'job.json'
        payload_path.write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
        env = os.environ.copy()
        env['QUALITY_CFG_DIR'] = str(self.cfg_dir)
        env['QUALITY_ENGINES'] = str(self.engines)
        env['PYTHONIOENCODING'] = 'utf-8'
        env['PYTHONUNBUFFERED'] = '1'
        env['TEMP'] = str(work)
        env['TMP'] = str(work)
        env['TMPDIR'] = str(work)
        env.setdefault('QT_QPA_PLATFORM', 'offscreen')
        if getattr(sys, 'frozen', False):
            # 打包后没有独立的 python.exe：优先用随包的 CLI 子系统 EXE，
            # 它的 stdout 一定是有效管道；旧包没有 CLI 时退回主 EXE。
            cli = Path(sys.executable).with_name('LumaDeskStudio-cli.exe')
            if cli.is_file():
                cmd = [str(cli), '--headless', str(payload_path)]
            else:
                cmd = [sys.executable, '--headless', str(payload_path)]
        else:
            cmd = [sys.executable, str(self.studio), '--headless', str(payload_path)]
        creation = CREATE_NO_WINDOW
        self._append_log(job, f'启动 {job["label"]}：{len(job["files"])} 个文件')
        proc = subprocess.Popen(
            cmd, cwd=str(self.root), env=env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=False, bufsize=1,
            creationflags=creation,
        )
        self.proc = proc
        tail: list[str] = []
        try:
            assert proc.stdout is not None
            for raw in proc.stdout:
                line = _decode_line(raw).rstrip('\r\n')
                if line.startswith('@@QJ '):
                    try:
                        evt = json.loads(line[5:])
                    except Exception:
                        continue
                    self._handle_event(job, evt)
                elif line.strip():
                    tail.append(line)
                    if len(tail) > 40:
                        tail.pop(0)
                    self._append_log(job, line[:300])
                if self.stop_flag.is_set():
                    break
            code = proc.wait(timeout=30)
        except Exception:
            try:
                code = proc.wait(timeout=10)
            except Exception:
                code = -1
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        with self.lock:
            if self.stop_flag.is_set() or job.get('status') == 'cancelled':
                job['status'] = 'cancelled'
                job['message'] = '已取消'
            elif code == 0 and job.get('status') != 'failed':
                job['status'] = 'done'
                job['message'] = '全部完成'
                job['progress'] = 100
            else:
                job['status'] = 'failed'
                job['error'] = job.get('error') or ('\n'.join(tail[-6:]) if tail else f'处理进程退出码 {code}')
                job['message'] = job.get('error', '')[:400]
            job['updated'] = time.time()
            self._persist()

    def _handle_event(self, job: dict, evt: dict):
        kind = evt.get('event')
        with self.lock:
            if kind == 'item':
                row = int(evt.get('row', 0) or 0)
                if 0 <= row < len(job['files']):
                    f = job['files'][row]
                    f['status'] = evt.get('status') or f['status']
                    f['pct'] = int(evt.get('pct', 0) or 0)
                    if evt.get('msg'):
                        f['message'] = str(evt['msg'])[:300]
                        if f['status'] == '完成':
                            f['out'] = str(evt['msg'])
                total = max(1, len(job['files']))
                done = sum(1 for f in job['files'] if f['status'] in ('完成', '失败', '已取消'))
                cur = job['files'][row]['pct'] if 0 <= row < len(job['files']) else 0
                job['progress'] = min(99, int((done * 100 + cur) / total))
                job['message'] = f'{done}/{total} 个文件'
                job['updated'] = time.time()
            elif kind == 'log':
                self._append_log(job, str(evt.get('text', ''))[:300])
            elif kind == 'eta':
                job['eta'] = str(evt.get('text', ''))[:120]
            elif kind == 'done':
                job['progress'] = 100 if evt.get('ok') else job.get('progress', 0)
            elif kind == 'error':
                job['status'] = 'failed'
                job['error'] = str(evt.get('text', ''))[:400]
            elif kind == 'result':
                for item in evt.get('files') or []:
                    row = int(item.get('row', 0) or 0)
                    if 0 <= row < len(job['files']):
                        job['files'][row]['out'] = item.get('out') or ''
                        job['files'][row]['ok'] = bool(item.get('ok'))
            self._persist()

    def _append_log(self, job: dict, text: str):
        logs = job.setdefault('log', [])
        logs.append(f'[{time.strftime("%H:%M:%S")}] {text}')
        if len(logs) > 120:
            del logs[:-120]

    # ------------------------------------------------------------ 文件
    def allowed_path(self, raw: str) -> Path:
        p = Path(raw).expanduser().resolve()
        roots = []
        for job in self.jobs:
            roots.append(Path(job.get('outdir', '')).resolve())
            for f in job.get('files', []):
                if f.get('path'):
                    roots.append(Path(f['path']).resolve().parent)
                if f.get('out'):
                    roots.append(Path(f['out']).resolve())
        roots.append(Path(self.default_outdir()).resolve())
        roots.append(Path(self.a.SETTINGS.get('output') or '').resolve())
        for root in roots:
            try:
                p.relative_to(root)
                return p
            except Exception:
                continue
        raise HTTPException(403, '只能访问画质输出目录里的文件')

    def preview(self, raw: str) -> FileResponse:
        p = self.allowed_path(raw)
        if not p.is_file():
            raise HTTPException(404, '文件不存在')
        return FileResponse(p)

    def save_settings(self, outdir: str) -> dict:
        outdir = str(outdir or '').strip()
        if not outdir:
            raise HTTPException(400, '输出目录不能为空')
        p = Path(outdir).expanduser()
        try:
            p.mkdir(parents=True, exist_ok=True)
        except Exception:
            raise HTTPException(400, '无法创建输出目录')
        cfg_path = self.cfg_dir / 'config.json'
        self.cfg_dir.mkdir(parents=True, exist_ok=True)
        with _file_lock(cfg_path):
            cfg = _safe_json(cfg_path, {})
            if not isinstance(cfg, dict):
                cfg = {}
            cfg['outdir'] = str(p)
            _atomic_text(cfg_path, json.dumps(cfg, ensure_ascii=False, indent=2))
        return {'ok': True, 'outdir': str(p)}

    # ------------------------------------------------------------ 内嵌浏览器视频预览
    def webm_proxy(self, src: str, base_url: str) -> FileResponse:
        """QtWebEngine 不带 H.264 解码器，这里把工作台里的视频按需转成 WebM 预览。

        只允许同源 /api/ 路径，缓存按 URL 哈希，原视频与工作台接口都不改动。
        """
        src = urllib.parse.unquote(src or '').strip()
        if not src.startswith('/api/') or src.startswith('/api/quality/webm'):
            raise HTTPException(400, '只允许预览工作台自己的媒体')
        cache_dir = self.data / 'webm-preview-cache'
        cache_dir.mkdir(parents=True, exist_ok=True)
        key = hashlib.sha1(src.encode('utf-8')).hexdigest()[:24]
        target = cache_dir / f'{key}.webm'
        if target.exists() and target.stat().st_size > 1024:
            return FileResponse(target, media_type='video/webm')
        url = base_url.rstrip('/') + src
        token = uuid.uuid4().hex[:10]
        tmp = cache_dir / f'{key}.{token}.src'
        raw_target = cache_dir / f'{key}.{token}.download.webm'
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'VideoDeskStudio/3.0'})
            with urllib.request.urlopen(req, timeout=120) as resp:
                ctype = resp.headers.get('Content-Type', '')
                if 'webm' in ctype:
                    with open(raw_target, 'wb') as fh:
                        shutil.copyfileobj(resp, fh)
                    os.replace(raw_target, target)
                    return FileResponse(target, media_type='video/webm')
                with open(tmp, 'wb') as fh:
                    shutil.copyfileobj(resp, fh)
        except Exception as e:
            for leftover in (tmp, raw_target):
                try:
                    leftover.unlink(missing_ok=True)
                except OSError:
                    pass
            raise HTTPException(502, f'读取原视频失败：{e}')
        part = cache_dir / f'{key}.{token}.part.webm'
        cmd = [str(self.ffmpeg), '-y', '-hide_banner', '-loglevel', 'error',
               '-i', str(tmp), '-vf', "scale='min(1280,iw)':-2",
               '-c:v', 'libvpx-vp9', '-deadline', 'realtime', '-cpu-used', '5',
               '-row-mt', '1', '-b:v', '2M',
               '-c:a', 'libopus', '-b:a', '96k', '-ac', '2',
               '-f', 'webm', str(part)]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=900,
                                  creationflags=CREATE_NO_WINDOW)
            if proc.returncode != 0 or not part.exists():
                raise HTTPException(502, f'预览转码失败：{(proc.stderr or "")[-300:]}')
            os.replace(part, target)
            # Bound the preview cache per session as well as at startup, so a
            # long-running window cannot fill the disk (issue 34).
            try:
                _prune_cache(cache_dir, max_bytes=2 * 1024 * 1024 * 1024)
            except Exception:
                pass
        finally:
            try:
                tmp.unlink(missing_ok=True)
            except Exception:
                pass
            try:
                part.unlink(missing_ok=True)
            except Exception:
                pass
        return FileResponse(target, media_type='video/webm')

    # ------------------------------------------------------------ 原生选择框
    def pick(self, kind: str, mode: str) -> dict:
        """用 Windows 原生对话框选文件/文件夹（网页里也能选本机绝对路径）。"""
        if kind == 'folder':
            script = (
                "Add-Type -AssemblyName System.Windows.Forms;"
                "$d=New-Object System.Windows.Forms.FolderBrowserDialog;"
                "$d.Description='选择画质输出目录';"
                "if($d.ShowDialog() -eq 'OK'){$d.SelectedPath}"
            )
        else:
            filters = {
                'image': '图片|*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.tif;*.tiff;*.avif;*.heic;*.heif;*.psd|所有文件|*.*',
                'gif': '动图|*.gif;*.apng;*.webp|所有文件|*.*',
                'video': '视频|*.mp4;*.mkv;*.mov;*.webm;*.avi;*.flv;*.m4v;*.ts;*.mpg;*.mpeg|所有文件|*.*',
                'interp': '视频/动图|*.mp4;*.mkv;*.mov;*.webm;*.avi;*.gif;*.apng|所有文件|*.*',
            }.get(mode, '所有文件|*.*')
            script = (
                "Add-Type -AssemblyName System.Windows.Forms;"
                "$d=New-Object System.Windows.Forms.OpenFileDialog;"
                "$d.Multiselect=$true;$d.Title='选择要处理的文件';"
                f"$d.Filter='{filters}';"
                "if($d.ShowDialog() -eq 'OK'){$d.FileNames|ConvertTo-Json -Compress}"
            )
        try:
            cmd = ['powershell', '-NoProfile', '-STA', '-WindowStyle', 'Hidden', '-Command', script]
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=180,
                                 creationflags=CREATE_NO_WINDOW)
            text = (out.stdout or '').strip()
            if not text:
                return {'ok': False, 'paths': []}
            if kind == 'folder':
                return {'ok': True, 'paths': [text]}
            data = json.loads(text)
            if isinstance(data, str):
                data = [data]
            return {'ok': True, 'paths': [str(p) for p in data if p]}
        except Exception as e:
            raise HTTPException(500, f'选择框打开失败：{e}')

    # ------------------------------------------------------------ 画面分析
    def analyze(self, raw: str, samples: int = 5) -> dict:
        p = Path(raw).expanduser()
        if not p.is_file():
            raise HTTPException(404, '文件不存在')
        from desktop.quality import analysis
        return analysis.analyze_file(p, samples, self.ffmpeg)

def install(app, a):
    bridge = QualityBridge(a)

    @app.get('/quality', include_in_schema=False)
    def quality_page():
        page = Path(a.ROOT) / 'static' / 'quality.html'
        if not page.exists():
            raise HTTPException(404, '画质增强页面缺失')
        return FileResponse(page, media_type='text/html; charset=utf-8')

    @app.get('/api/quality/settings')
    def quality_settings():
        return {'outdir': bridge.default_outdir(), 'cfg': _safe_json(bridge.cfg_dir / 'config.json', {})}

    @app.post('/api/quality/settings')
    def quality_save_settings(req: QualityJobRequest):
        outdir = str(req.outdir or (req.cfg or {}).get('outdir') or '')
        return bridge.save_settings(outdir)

    @app.post('/api/quality/pick')
    def quality_pick(req: QualityPickRequest):
        return bridge.pick(req.kind, req.mode)

    @app.get('/api/quality/status')
    def quality_status():
        return bridge.public_status()

    @app.get('/api/quality/jobs')
    def quality_jobs():
        return bridge.list_jobs()

    @app.post('/api/quality/jobs')
    def quality_submit(req: QualityJobRequest):
        return bridge.submit(req)

    @app.post('/api/quality/jobs/{jid}/cancel')
    def quality_cancel(jid: str):
        return bridge.cancel(jid)

    @app.post('/api/quality/clear')
    def quality_clear():
        return bridge.clear()

    @app.post('/api/quality/analyze')
    def quality_analyze(req: QualityAnalyzeRequest):
        return bridge.analyze(req.path, req.samples)

    @app.post('/api/quality/open')
    def quality_open(req: QualityOpenRequest):
        path = req.path
        if not path and req.jid:
            job = bridge.get_job(req.jid)
            path = job.get('outdir', '')
        if not path:
            raise HTTPException(400, '缺少路径')
        p = Path(path).expanduser()
        if not p.exists():
            raise HTTPException(404, '路径不存在')
        try:
            os.startfile(str(p))
        except Exception:
            raise HTTPException(500, '无法打开路径')
        return {'ok': True}

    @app.get('/api/quality/preview')
    def quality_preview(path: str):
        return bridge.preview(path)

    @app.get('/api/quality/webm')
    def quality_webm(src: str, request: Request):
        return bridge.webm_proxy(src, str(request.base_url))

    a.QUALITY = bridge
    return bridge
