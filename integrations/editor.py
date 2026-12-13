"""映格内置剪辑：纯数据模型、分割/裁切运算和 ffmpeg 导出。

设计目标：
- 不依赖第三方剪辑库，工程可以保存成 JSON；
- 视频轨负责主画面，贴纸/文字轨负责叠加，音频轨负责额外声音；
- 导出先逐段标准化，再 concat，最后叠加贴纸/文字并混音；
- 每段、最终合成都把 ffmpeg 的 -progress 转成 0..1，界面可以画进度条。
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import uuid

VIDEO_EXT = {'.mp4', '.mov', '.mkv', '.webm', '.avi', '.flv', '.m4v', '.ts', '.mts', '.3gp'}
IMAGE_EXT = {'.png', '.jpg', '.jpeg', '.webp', '.bmp', '.tif', '.tiff', '.gif'}
AUDIO_EXT = {'.mp3', '.wav', '.m4a', '.aac', '.flac', '.ogg', '.opus', '.wma'}


class EditorError(ValueError):
    pass


class RenderCancelled(Exception):
    pass


def media_kind(path: str | Path) -> str:
    ext = Path(path).suffix.lower()
    if ext in VIDEO_EXT:
        return 'video'
    if ext in IMAGE_EXT:
        return 'image'
    if ext in AUDIO_EXT:
        return 'audio'
    raise EditorError(f'不支持的媒体格式：{ext or "无扩展名"}')


def _num(value, default=0.0):
    try:
        value = float(value)
        return value if math.isfinite(value) else default
    except (TypeError, ValueError):
        return default


def probe_media(path: str | Path, ffprobe: str | Path) -> dict:
    """用 ffprobe 读取时长/分辨率/帧率/是否带音轨，失败返回可编辑的空壳。"""
    path = Path(path)
    result = {'duration': 0.0, 'width': 0, 'height': 0, 'fps': 30.0,
              'has_audio': False, 'has_video': False, 'rotation': 0}
    try:
        p = subprocess.run(
            [str(ffprobe), '-v', 'error', '-print_format', 'json',
             '-show_streams', '-show_format', str(path)],
            capture_output=True, text=True, timeout=30,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        data = json.loads(p.stdout or '{}')
    except Exception:
        data = {}
    streams = data.get('streams') or []
    fmt = data.get('format') or {}
    for item in streams:
        codec = item.get('codec_type')
        if codec == 'video':
            result['has_video'] = True
            result['width'] = int(item.get('width') or 0)
            result['height'] = int(item.get('height') or 0)
            rate = item.get('avg_frame_rate') or item.get('r_frame_rate') or '30/1'
            try:
                n, d = rate.split('/')
                result['fps'] = float(n) / float(d) if float(d) else 30.0
            except Exception:
                result['fps'] = 30.0
            rotation = item.get('tags', {}).get('rotate')
            if rotation:
                result['rotation'] = int(float(rotation))
            for side in item.get('side_data_list') or []:
                if side.get('rotation') is not None:
                    result['rotation'] = int(float(side.get('rotation')))
        elif codec == 'audio':
            result['has_audio'] = True
    result['duration'] = max(0.0, _num(fmt.get('duration')))
    if result['duration'] <= 0:
        for item in streams:
            result['duration'] = max(result['duration'], _num(item.get('duration')))
    return result


def grab_frame(ffmpeg: str | Path, source: str | Path, at: float, output: str | Path,
               width: int = 360) -> bool:
    """生成一张预览帧；失败不影响工程编辑。"""
    try:
        output = Path(output)
        output.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [str(ffmpeg), '-hide_banner', '-loglevel', 'error', '-y',
             '-ss', f'{max(0, float(at)):.3f}', '-i', str(source), '-frames:v', '1',
             '-vf', f'scale={max(80, int(width))}:-2', str(output)],
            capture_output=True, timeout=45,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        return output.is_file() and output.stat().st_size > 0
    except Exception:
        return False


def _default_crop():
    return {'x': 0.0, 'y': 0.0, 'w': 1.0, 'h': 1.0}


@dataclass
class Clip:
    kind: str = 'video'                  # video / image / audio / text
    source: str = ''
    track: str = 'video'                 # video / overlay / audio
    start: float = 0.0
    duration: float = 5.0
    in_point: float = 0.0
    source_duration: float = 0.0
    has_audio: bool = False
    width: int = 0
    height: int = 0
    crop: dict = field(default_factory=_default_crop)
    scale: float = 1.0
    x: int = 0
    y: int = 0
    rotation: int = 0
    opacity: float = 1.0
    speed: float = 1.0
    volume: float = 1.0
    brightness: float = 0.0
    contrast: float = 1.0
    saturation: float = 1.0
    fade_in: float = 0.0
    fade_out: float = 0.0
    text: str = ''
    font_size: int = 48
    color: str = '#ffffff'
    box: bool = False
    order: int = 0
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])

    @property
    def end(self):
        return self.start + max(0.0, self.duration)

    def to_dict(self):
        data = asdict(self)
        data['crop'] = dict(self.crop or _default_crop())
        return data

    @classmethod
    def from_dict(cls, data):
        allowed = {name for name in cls.__dataclass_fields__}
        payload = {k: v for k, v in (data or {}).items() if k in allowed}
        clip = cls(**payload)
        clip.crop = {**_default_crop(), **(data.get('crop') or {})}
        return clip


@dataclass
class Project:
    name: str = '未命名剪辑'
    canvas_width: int = 1920
    canvas_height: int = 1080
    fps: float = 30.0
    background: str = '#000000'
    clips: list[Clip] = field(default_factory=list)
    version: int = 1

    def clip_by_id(self, clip_id: str) -> Clip | None:
        return next((c for c in self.clips if c.id == clip_id), None)

    def video_clips(self) -> list[Clip]:
        return sorted([c for c in self.clips if c.track == 'video'], key=lambda c: c.order)

    def overlay_clips(self) -> list[Clip]:
        return [c for c in self.clips if c.track == 'overlay']

    def audio_clips(self) -> list[Clip]:
        return [c for c in self.clips if c.track == 'audio']

    def layout_video(self):
        start = 0.0
        for index, clip in enumerate(sorted([c for c in self.clips if c.track == 'video'],
                                            key=lambda c: c.order)):
            clip.order = index
            clip.start = round(start, 4)
            start += max(0.0, clip.duration)
        return start

    def video_end(self):
        return sum(max(0.0, c.duration) for c in self.video_clips())

    def duration(self):
        end = self.video_end()
        for c in self.overlay_clips() + self.audio_clips():
            end = max(end, c.end)
        return round(max(0.05, end), 3)

    def add_clip(self, clip: Clip):
        if clip.track not in ('video', 'overlay', 'audio'):
            raise EditorError('未知轨道')
        if clip.duration <= 0:
            raise EditorError('片段时长必须大于 0')
        if clip.track == 'video':
            clip.order = len(self.video_clips())
        self.clips.append(clip)
        if clip.track == 'video':
            self.layout_video()
        return clip

    def remove_clip(self, clip_id: str):
        clip = self.clip_by_id(clip_id)
        if not clip:
            return None
        self.clips.remove(clip)
        if clip.track == 'video':
            self.layout_video()
        return clip

    def split_clip(self, clip_id: str, timeline_at: float):
        clip = self.clip_by_id(clip_id)
        if not clip:
            raise EditorError('没有选中片段')
        local = timeline_at - clip.start
        if local <= 0.05 or local >= clip.duration - 0.05:
            raise EditorError('播放头必须落在片段内部，不能贴边分割')
        left = Clip.from_dict(clip.to_dict())
        right = Clip.from_dict(clip.to_dict())
        right.id = uuid.uuid4().hex[:10]
        if clip.kind in ('video', 'audio'):
            right.in_point = clip.in_point + local * max(0.01, clip.speed)
        left.duration = round(local, 4)
        right.duration = round(clip.duration - local, 4)
        left.fade_out = 0
        right.fade_in = 0
        if clip.track == 'video':
            right.order = clip.order + 0.5
        else:
            right.start = round(clip.start + local, 4)
            left.start = round(clip.start, 4)
        self.clips.remove(clip)
        self.clips.extend([left, right])
        if clip.track == 'video':
            self.layout_video()
        return left, right

    def trim_left(self, clip_id: str, timeline_at: float):
        clip = self.clip_by_id(clip_id)
        if not clip:
            raise EditorError('没有选中片段')
        amount = min(max(0.0, timeline_at - clip.start), clip.duration - 0.05)
        if amount <= 0.01:
            return clip
        if clip.kind in ('video', 'audio'):
            clip.in_point += amount * max(0.01, clip.speed)
        else:
            clip.start += amount
        clip.duration -= amount
        if clip.track == 'video':
            self.layout_video()
        return clip

    def trim_right(self, clip_id: str, timeline_at: float):
        clip = self.clip_by_id(clip_id)
        if not clip:
            raise EditorError('没有选中片段')
        new_duration = max(0.05, timeline_at - clip.start)
        clip.duration = min(new_duration, clip.duration)
        if clip.track == 'video':
            self.layout_video()
        return clip

    def set_speed(self, clip_id: str, speed: float):
        clip = self.clip_by_id(clip_id)
        if not clip:
            raise EditorError('没有选中片段')
        if clip.kind not in ('video', 'audio'):
            return clip
        speed = min(4.0, max(0.25, float(speed)))
        if speed == clip.speed:
            return clip
        source_len = clip.duration * clip.speed
        clip.speed = speed
        clip.duration = source_len / speed
        if clip.track == 'video':
            self.layout_video()
        return clip

    def to_dict(self):
        return {
            'version': self.version,
            'name': self.name,
            'canvas_width': int(self.canvas_width),
            'canvas_height': int(self.canvas_height),
            'fps': float(self.fps),
            'background': self.background,
            'clips': [c.to_dict() for c in self.clips],
        }

    @classmethod
    def from_dict(cls, data):
        project = cls(
            name=str(data.get('name') or '未命名剪辑'),
            canvas_width=max(240, int(data.get('canvas_width') or 1920)),
            canvas_height=max(240, int(data.get('canvas_height') or 1080)),
            fps=max(1, min(120, float(data.get('fps') or 30))),
            background=str(data.get('background') or '#000000'),
        )
        project.clips = [Clip.from_dict(item) for item in (data.get('clips') or [])]
        project.layout_video()
        return project

    def save(self, path: str | Path):
        Path(path).write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding='utf-8')

    @classmethod
    def load(cls, path: str | Path):
        return cls.from_dict(json.loads(Path(path).read_text(encoding='utf-8')))


# ---------------------------------------------------------------- ffmpeg 导出

def _ff_path(path):
    # ffmpeg filter 内路径用正斜杠，Windows 盘符冒号要转义。
    return str(path).replace('\\', '/').replace(':', r'\:')


def _atempo(speed):
    speed = min(4.0, max(0.25, float(speed)))
    parts = []
    while speed > 2.0:
        parts.append('atempo=2.0')
        speed /= 2.0
    while speed < 0.5:
        parts.append('atempo=0.5')
        speed /= 0.5
    parts.append(f'atempo={speed:.4f}')
    return ','.join(parts)


def _video_filters(clip: Clip, project: Project) -> str:
    width, height = int(project.canvas_width), int(project.canvas_height)
    crop = {**_default_crop(), **(clip.crop or {})}
    cw = max(0.01, min(1.0, _num(crop.get('w'), 1.0)))
    ch = max(0.01, min(1.0, _num(crop.get('h'), 1.0)))
    cx = max(0.0, min(1.0 - cw, _num(crop.get('x'), 0.0)))
    cy = max(0.0, min(1.0 - ch, _num(crop.get('y'), 0.0)))
    filters = []
    if (cx, cy, cw, ch) != (0.0, 0.0, 1.0, 1.0):
        filters.append(f'crop=iw*{cw:.6f}:ih*{ch:.6f}:iw*{cx:.6f}:ih*{cy:.6f}')
    # 主画面统一“铺满画布”，黑边由 pad 控制；也可用 contain 生成完整画面。
    filters.append(f'scale={width}:{height}:force_original_aspect_ratio=increase')
    filters.append(f'crop={width}:{height}')
    rotation = int(clip.rotation or 0) % 360
    if rotation == 90:
        filters.append('transpose=1')
    elif rotation == 180:
        filters.append('hflip,vflip')
    elif rotation == 270:
        filters.append('transpose=2')
    elif rotation:
        filters.append(f'rotate={rotation}*PI/180:ow={width}:oh={height}:fillcolor=black')
    if clip.kind != 'text':
        brightness = max(-1.0, min(1.0, _num(clip.brightness, 0.0)))
        contrast = max(0.0, min(3.0, _num(clip.contrast, 1.0)))
        saturation = max(0.0, min(3.0, _num(clip.saturation, 1.0)))
        if abs(brightness) > 0.001 or abs(contrast - 1) > 0.001 or abs(saturation - 1) > 0.001:
            filters.append(f'eq=brightness={brightness:.3f}:contrast={contrast:.3f}:saturation={saturation:.3f}')
    if clip.speed != 1.0 and clip.kind in ('video',):
        filters.append(f'setpts=PTS/{max(0.01, clip.speed):.5f}')
    if clip.fade_in > 0:
        filters.append(f'fade=t=in:st=0:d={min(clip.fade_in, clip.duration):.3f}')
    if clip.fade_out > 0:
        start = max(0.0, clip.duration - clip.fade_out)
        filters.append(f'fade=t=out:st={start:.3f}:d={min(clip.fade_out, clip.duration):.3f}')
    filters.append(f'fps={max(1, int(project.fps))}')
    return ','.join(filters)


def _segment_command(ffmpeg, project, clip, output, has_audio):
    width, height = int(project.canvas_width), int(project.canvas_height)
    duration = max(0.05, clip.duration)
    args = [str(ffmpeg), '-hide_banner', '-loglevel', 'error', '-y']
    if clip.kind == 'image':
        args += ['-loop', '1', '-t', f'{duration:.3f}', '-i', clip.source]
    else:
        source_len = max(0.05, min(duration * max(0.01, clip.speed),
                                   max(0.05, (clip.source_duration or duration + clip.in_point) - clip.in_point)))
        args += ['-ss', f'{max(0, clip.in_point):.3f}', '-t', f'{source_len:.3f}', '-i', clip.source]
    audio_index = None
    if has_audio:
        audio_index = 0
    else:
        args += ['-f', 'lavfi', '-t', f'{duration:.3f}', '-i', 'anullsrc=channel_layout=stereo:sample_rate=48000']
        audio_index = 1
    filters = [f'[0:v]{_video_filters(clip, project)}[v]']
    if has_audio:
        # 输入已经用 -ss 定位，音轨从 0 开始，不能再按 in_point 二次裁切。
        audio_filters = [f'atrim=duration={duration * max(0.01, clip.speed):.3f}',
                         'asetpts=PTS-STARTPTS']
        if clip.speed != 1.0:
            audio_filters.append(_atempo(clip.speed))
        if clip.volume != 1.0:
            audio_filters.append(f'volume={max(0.0, min(4.0, clip.volume)):.3f}')
        if clip.fade_in > 0:
            audio_filters.append(f'afade=t=in:st=0:d={min(clip.fade_in, duration):.3f}')
        if clip.fade_out > 0:
            audio_filters.append(f'afade=t=out:st={max(0, duration - clip.fade_out):.3f}:d={min(clip.fade_out, duration):.3f}')
        filters.append(f'[0:a]{",".join(audio_filters)}[a]')
    else:
        filters.append('[1:a]asetpts=PTS-STARTPTS[a]')
    args += ['-filter_complex', ';'.join(filters), '-map', '[v]', '-map', '[a]',
             '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20',
             '-pix_fmt', 'yuv420p', '-r', str(max(1, int(project.fps))),
             '-c:a', 'aac', '-b:a', '192k', '-ar', '48000', '-ac', '2',
             str(output)]
    return args


def _black_command(ffmpeg, project, duration, output):
    width, height = int(project.canvas_width), int(project.canvas_height)
    return [str(ffmpeg), '-hide_banner', '-loglevel', 'error', '-y',
            '-f', 'lavfi', '-t', f'{max(0.05, duration):.3f}',
            '-i', f'color=c={project.background}:s={width}x{height}:r={max(1, int(project.fps))}',
            '-f', 'lavfi', '-t', f'{max(0.05, duration):.3f}',
            '-i', 'anullsrc=channel_layout=stereo:sample_rate=48000',
            '-map', '0:v', '-map', '1:a', '-c:v', 'libx264', '-preset', 'veryfast',
            '-crf', '20', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '192k',
            '-ar', '48000', '-ac', '2', str(output)]


def _parse_progress(line, duration):
    if not line:
        return None
    if line.startswith('out_time_ms=') or line.startswith('out_time_us='):
        try:
            return max(0.0, min(1.0, (int(line.split('=', 1)[1]) / 1_000_000.0) / max(0.05, duration)))
        except Exception:
            return None
    if line.startswith('out_time='):
        try:
            parts = line.split('=', 1)[1].split(':')
            seconds = sum(float(x) * (60 ** i) for i, x in enumerate(reversed(parts)))
            return max(0.0, min(1.0, seconds / max(0.05, duration)))
        except Exception:
            return None
    return None


def _run_ffmpeg(args, duration, progress, cancel, log_path):
    # 把进度写到 stdout，stderr 单独进日志，避免管道塞满导致死锁。
    args = list(args)
    args[1:1] = ['-progress', 'pipe:1']
    with open(log_path, 'w', encoding='utf-8') as log:
        proc = subprocess.Popen(
            args, stdout=subprocess.PIPE, stderr=log, text=True, encoding='utf-8',
            errors='replace', creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        try:
            for line in proc.stdout:
                if cancel and cancel():
                    proc.kill()
                    proc.wait(timeout=10)
                    raise RenderCancelled('已取消导出')
                value = _parse_progress(line, duration)
                if value is not None and progress:
                    progress(value)
            code = proc.wait()
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=10)
    if code != 0:
        text = Path(log_path).read_text(encoding='utf-8', errors='replace')[-1200:]
        raise EditorError(f'ffmpeg 导出失败：{text or "未知错误"}')


def _text_filter(project, clip, text_path):
    path = _ff_path(text_path)
    font = Path(os.environ.get('WINDIR', r'C:\Windows')) / 'Fonts' / 'msyh.ttc'
    if not font.is_file():
        font = Path(r'C:\Windows\Fonts\arial.ttf')
    x = max(0, int(clip.x)); y = max(0, int(clip.y))
    color = re.sub(r'[^#0-9a-zA-Z]', '', clip.color or '#ffffff') or '#ffffff'
    size = max(12, min(200, int(clip.font_size or 48)))
    start = max(0.0, clip.start); end = max(start, clip.end)
    opts = [f"textfile='{path}'", f"fontfile='{_ff_path(font)}'",
            f'fontsize={size}', f'fontcolor={color}', f'x={x}', f'y={y}',
            f"enable='between(t,{start:.3f},{end:.3f})'"]
    if clip.box:
        opts += ['box=1', 'boxcolor=black@0.55', 'boxborderw=8']
    return 'drawtext=' + ':'.join(opts)


def render_project(project: Project, ffmpeg: str | Path, output: str | Path,
                   ffprobe: str | Path | None = None, progress=None, cancel=None,
                   font_path: str | Path | None = None) -> Path:
    """导出工程；progress(0..1)、cancel() 由界面提供。"""
    project.layout_video()
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    if not project.video_clips() and not project.overlay_clips() and not project.audio_clips():
        raise EditorError('时间线还是空的，先导入素材')
    temp = Path(tempfile.mkdtemp(prefix='vd-editor-', dir=str(output.parent)))
    logs = temp / 'logs'
    logs.mkdir()
    try:
        segments = []
        video = project.video_clips()
        if not video:
            # 只有贴纸/文字时生成一张黑底画布。
            dur = project.duration()
            black = temp / 'black.mp4'
            _run_ffmpeg(_black_command(ffmpeg, project, dur, black), dur,
                        lambda x: progress and progress(x * 0.25), cancel, logs / 'black.log')
            segments.append(black)
        else:
            cursor = 0.0
            for index, clip in enumerate(video):
                if clip.start > cursor + 0.02:
                    gap = temp / f'gap-{index:03d}.mp4'
                    _run_ffmpeg(_black_command(ffmpeg, project, clip.start - cursor, gap),
                                clip.start - cursor,
                                lambda x, i=index: progress and progress((i + x) / max(1, len(video)) * 0.55),
                                cancel, logs / f'gap-{index:03d}.log')
                    segments.append(gap)
                target = temp / f'seg-{index:03d}.mp4'
                has_audio = bool(clip.has_audio)
                # 源文件没音轨时用静音补齐；图片一律静音。
                has_audio = has_audio and clip.kind == 'video'
                _run_ffmpeg(_segment_command(ffmpeg, project, clip, target, has_audio),
                            clip.duration,
                            lambda x, i=index: progress and progress((i + x) / max(1, len(video)) * 0.55),
                            cancel, logs / f'seg-{index:03d}.log')
                segments.append(target)
                cursor = clip.end
        if not segments:
            raise EditorError('没有可导出的视频片段')

        concat_list = temp / 'concat.txt'
        concat_list.write_text('\n'.join("file '" + str(p).replace("'", "'\\''") + "'" for p in segments),
                               encoding='utf-8')
        base = temp / 'base.mp4'
        _run_ffmpeg([str(ffmpeg), '-hide_banner', '-loglevel', 'error', '-y',
                     '-f', 'concat', '-safe', '0', '-i', str(concat_list),
                     '-c', 'copy', str(base)], project.duration(),
                    lambda x: progress and progress(0.55 + x * 0.10), cancel, logs / 'concat.log')

        images = [c for c in project.overlay_clips() if c.kind == 'image']
        texts = [c for c in project.overlay_clips() if c.kind == 'text']
        audios = project.audio_clips()
        if not images and not texts and not audios:
            shutil.copy2(base, output)
            if progress: progress(1.0)
            return output

        args = [str(ffmpeg), '-hide_banner', '-loglevel', 'error', '-y', '-i', str(base)]
        image_indexes = []
        next_index = 1
        for clip in images:
            args += ['-loop', '1', '-t', f'{max(0.05, clip.duration):.3f}', '-i', clip.source]
            image_indexes.append(next_index)
            next_index += 1
        audio_indexes = []
        for clip in audios:
            args += ['-ss', f'{max(0, clip.start):.3f}', '-t', f'{max(0.05, clip.duration):.3f}', '-i', clip.source]
            audio_indexes.append(next_index)
            next_index += 1

        filters = []
        current = '0:v'
        image_labels = []
        for i, clip in enumerate(images):
            source_index = image_indexes[i]
            label = f'img{i}'
            scale = max(0.05, min(20.0, _num(clip.scale, 1.0)))
            w = max(1, int(project.canvas_width * scale))
            opacity = max(0.0, min(1.0, _num(clip.opacity, 1.0)))
            filters.append(f'[{source_index}:v]scale={w}:-2,format=rgba,colorchannelmixer=aa={opacity:.3f}[{label}]')
            out = f'vov{i}'
            filters.append(f'[{current}][{label}]overlay=x={int(clip.x)}:y={int(clip.y)}:enable=\'between(t,{clip.start:.3f},{clip.end:.3f})\'[{out}]')
            current = out
        for i, clip in enumerate(texts):
            path = temp / f'text-{i}.txt'
            path.write_text(clip.text or '', encoding='utf-8')
            out = f'txt{i}'
            filters.append(f'[{current}]{_text_filter(project, clip, path)}[{out}]')
            current = out
        audio_label = 'aout'
        if audios:
            audio_parts = ['[0:a]volume=1.0[a0]']
            for i, clip in enumerate(audios):
                label = f'au{i}'
                delay = max(0, int(clip.start * 1000))
                vol = max(0.0, min(4.0, _num(clip.volume, 1.0)))
                audio_parts.append(
                    f'[{audio_indexes[i]}:a]asetpts=PTS-STARTPTS,volume={vol:.3f},adelay={delay}|{delay}[{label}]')
            mix_inputs = '[a0]' + ''.join(f'[au{i}]' for i in range(len(audios)))
            filters.append(';'.join(audio_parts))
            filters.append(f'{mix_inputs}amix=inputs={len(audios) + 1}:duration=first:dropout_transition=0[aout]')
        else:
            filters.append('[0:a]anull[aout]')
        filters.append(f'[{current}]null[vout]')
        args += ['-filter_complex', ';'.join(filters), '-map', '[vout]', '-map', f'[{audio_label}]',
                 '-t', f'{project.duration():.3f}', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20',
                 '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '192k', '-ar', '48000', '-ac', '2',
                 str(output)]
        _run_ffmpeg(args, project.duration(), lambda x: progress and progress(0.65 + x * 0.35),
                    cancel, logs / 'overlay.log')
        if progress: progress(1.0)
        return output
    finally:
        shutil.rmtree(temp, ignore_errors=True)
