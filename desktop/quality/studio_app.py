#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AI 画质工作台 v3 — 图片 / 动图 / 视频超分 · 插帧 · 全引擎离线版"""

import os
import re
import sys
import json
import copy
import time
import shutil
import tempfile
import threading
import subprocess
import ctypes
import contextlib
from dataclasses import dataclass
from pathlib import Path

try:
    from desktop.i18n import t as _translate_text
except Exception:
    def _translate_text(text):
        return text

try:
    import winsound
except Exception:
    winsound = None


def _atomic_write_text(path: Path, text: str):
    """Replace a file atomically so a crash cannot leave half a JSON document."""
    import uuid
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name('.' + path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        with tmp.open('w', encoding='utf-8') as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        for attempt in range(8):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if attempt == 7:
                    raise
                time.sleep(min(.01 * 2 ** attempt, .2))
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass


@contextlib.contextmanager
def _config_lock(path: Path, timeout: float = 5.0):
    """Same lock file the web bridge uses, so both writers serialise (issue 28)."""
    lock_path = Path(str(path) + '.lock')
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    stream = open(lock_path, 'a+b')
    acquired = False
    deadline = time.time() + max(0.0, timeout)
    try:
        while True:
            try:
                if os.name == 'nt':
                    import msvcrt
                    stream.seek(0)
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
                break
            except OSError:
                if time.time() >= deadline:
                    break
                time.sleep(.02)
        yield acquired
    finally:
        if acquired:
            try:
                if os.name == 'nt':
                    import msvcrt
                    stream.seek(0)
                    msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        try:
            stream.close()
        except OSError:
            pass

try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
except Exception:
    pass

from PIL import Image, ImageOps, ImageSequence, ImageChops, ImageFilter, ImageCms
import io

from PySide6.QtCore import Qt, QThread, Signal, QTimer, QRect, QPoint, QCoreApplication, QUrl
from PySide6.QtGui import (
    QPixmap, QIcon, QColor, QPainter, QPen, QDesktopServices, QFont
)
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QTabWidget, QVBoxLayout, QHBoxLayout,
    QFormLayout, QPushButton, QLabel, QComboBox, QLineEdit, QTableWidget,
    QTableWidgetItem, QFileDialog, QProgressBar, QGroupBox, QCheckBox,
    QMessageBox, QHeaderView, QAbstractItemView, QSpinBox, QDialog,
    QPlainTextEdit, QDoubleSpinBox, QSystemTrayIcon, QMenu,
    QTextBrowser, QToolTip,
    QScrollArea, QToolButton, QFontComboBox, QSizePolicy, QFrame
)

APP_NAME = "LumaDesk Enhance"
APP_VERSION = "3.4.0"

# 桌面壳可以注入一个通用的图片/视频/音频预览器；独立运行时退回系统播放器。
PREVIEW_FN = None

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".jfif",
             ".psd", ".avif", ".heic", ".heif"}
ANIM_EXT = {".gif", ".apng", ".webp"}
VIDEO_EXT = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".wmv", ".flv", ".m4v", ".mpg", ".mpeg", ".ts", ".3gp"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".wma"}
GIF_EXT = {".gif", ".apng"}

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
ROLE_REL = Qt.UserRole + 1


class InfoTipButton(QToolButton):
    """小感叹号说明按钮。

    Qt 自带 tooltip 在部分高 DPI、紧凑布局或禁用控件上会不弹；这里主动在
    enterEvent 里显示 QToolTip，并保留单击打开完整说明，保证鼠标悬停和点击
    都能看到解释。"""
    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        self._help_text = str(text)
        self.setText("!")
        self.setToolTip(self._help_text)
        self.setAccessibleName("功能说明")
        self.setAccessibleDescription(self._help_text)
        self.setFixedSize(20, 20)
        self.setAutoRaise(True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setCursor(Qt.WhatsThisCursor)
        self._tip_popup = None
        self._tip_timer = QTimer(self)
        self._tip_timer.setSingleShot(True)
        self._tip_timer.timeout.connect(self._show_tip)
        self.setStyleSheet(
            "QToolButton{border:1px solid #d9a441;border-radius:10px;color:#e7b657;"
            "background:transparent;font-weight:700;font-size:11px;padding:0;}"
            "QToolButton:hover{background:#3d301c;color:#ffd58a;border-color:#ffd58a;}"
        )
        self.clicked.connect(self._show_full_text)

    def _show_full_text(self):
        self._hide_tip()
        QMessageBox.information(self, "功能说明", self._help_text)

    def _show_tip(self):
        """用独立的深色小窗显示说明。

        比 QToolTip 更可靠：高 DPI、窗口未激活、紧凑表单里也不会被系统丢掉。
        """
        if not self.isVisible():
            return
        if self._tip_popup is None:
            self._tip_popup = QLabel(self._help_text)
            self._tip_popup.setWindowFlags(Qt.ToolTip | Qt.FramelessWindowHint)
            self._tip_popup.setTextFormat(Qt.PlainText)
            self._tip_popup.setWordWrap(True)
            self._tip_popup.setMaximumWidth(360)
            self._tip_popup.setAttribute(Qt.WA_ShowWithoutActivating)
            self._tip_popup.setAttribute(Qt.WA_TransparentForMouseEvents)
            self._tip_popup.setStyleSheet(
                "background:#1b2633;color:#e6edf5;border:1px solid #3a566a;"
                "border-radius:8px;padding:10px 12px;font-size:12px;line-height:150%;"
            )
        self._tip_popup.adjustSize()
        pos = self.mapToGlobal(QPoint(self.width() + 8, -8))
        screen = self.screen().availableGeometry()
        if pos.x() + self._tip_popup.width() > screen.right():
            pos.setX(screen.right() - self._tip_popup.width() - 6)
        if pos.y() + self._tip_popup.height() > screen.bottom():
            pos.setY(screen.bottom() - self._tip_popup.height() - 6)
        self._tip_popup.move(pos)
        self._tip_popup.show()
        self._tip_popup.raise_()

    def _hide_tip(self):
        self._tip_timer.stop()
        if self._tip_popup is not None:
            self._tip_popup.hide()

    def enterEvent(self, event):
        super().enterEvent(event)
        self._hide_tip()
        self._tip_timer.start(180)

    def leaveEvent(self, event):
        self._hide_tip()
        QToolTip.hideText()
        super().leaveEvent(event)


def info_tip(text: str) -> QToolButton:
    """圆圈感叹号，鼠标悬停或单击都能看到功能说明。"""
    return InfoTipButton(text)


def label_tip(text: str, tip: str) -> QWidget:
    """带圆圈感叹号的表单标签。"""
    w = QWidget()
    h = QHBoxLayout(w)
    h.setContentsMargins(0, 0, 0, 0)
    h.setSpacing(4)
    h.addWidget(QLabel(text))
    if tip:
        h.addWidget(info_tip(tip))
    h.addStretch()
    return w

# 视频编码器：平台 + 编码格式 -> FFmpeg 编码器
ENC_PLATFORM_ITEMS = [
    ("自动（按当前显卡）", "auto"),
    ("NVIDIA（NVENC）", "nvidia"),
    ("AMD（AMF）", "amd"),
    ("Intel（QSV）", "intel"),
    ("软件编码（CPU）", "software"),
]
ENC_CODEC_ITEMS = [
    ("H.264 / AVC", "h264"),
    ("H.265 / HEVC", "hevc"),
    ("AV1", "av1"),
    ("ProRes", "prores"),
]
ENC_MAP = {
    "nvidia": {"h264": "h264_nvenc", "hevc": "hevc_nvenc", "av1": "av1_nvenc"},
    "amd": {"h264": "h264_amf", "hevc": "hevc_amf", "av1": "av1_amf"},
    "intel": {"h264": "h264_qsv", "hevc": "hevc_qsv", "av1": "av1_qsv"},
    "software": {"h264": "libx264", "hevc": "libx265", "av1": "libsvtav1"},
}
ENC_FALLBACK = {"h264": "libx264", "hevc": "libx265", "av1": "libsvtav1", "prores": "prores_ks"}
ENC_CODEC_LABELS = {v: k for k, v in ENC_CODEC_ITEMS}
HW_ENCODERS = {
    "h264_nvenc", "hevc_nvenc", "av1_nvenc",
    "h264_amf", "hevc_amf", "av1_amf",
    "h264_qsv", "hevc_qsv", "av1_qsv",
}
_ENCODER_LIST_CACHE = None
_GPU_VENDOR_CACHE = None


def _available_encoders() -> set:
    """读取 FFmpeg 编译进来的编码器；不探测显卡是否真的可用。"""
    global _ENCODER_LIST_CACHE
    if _ENCODER_LIST_CACHE is None:
        try:
            p = subprocess.run(
                [str(FFMPEG), "-hide_banner", "-encoders"],
                capture_output=True, text=True, timeout=12,
                creationflags=CREATE_NO_WINDOW,
            )
            names = set()
            for line in (p.stdout or "").splitlines():
                parts = line.split()
                if len(parts) >= 2:
                    names.add(parts[1])
            _ENCODER_LIST_CACHE = names
        except Exception:
            _ENCODER_LIST_CACHE = set()
    return _ENCODER_LIST_CACHE


def _detect_gpu_vendor() -> str:
    """自动平台优先 NVIDIA，其次 AMD，再 Intel；探测失败则软件编码。"""
    global _GPU_VENDOR_CACHE
    if _GPU_VENDOR_CACHE is not None:
        return _GPU_VENDOR_CACHE
    try:
        p = subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True,
                           timeout=6, creationflags=CREATE_NO_WINDOW)
        if p.returncode == 0 and "GPU" in (p.stdout or ""):
            _GPU_VENDOR_CACHE = "nvidia"
            return _GPU_VENDOR_CACHE
    except Exception:
        pass
    try:
        p = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-CimInstance Win32_VideoController).Name"],
            capture_output=True, text=True, timeout=12,
            creationflags=CREATE_NO_WINDOW,
        )
        text = ((p.stdout or "") + " " + (p.stderr or "")).lower()
        if "nvidia" in text:
            _GPU_VENDOR_CACHE = "nvidia"
        elif "amd" in text or "radeon" in text:
            _GPU_VENDOR_CACHE = "amd"
        elif "intel" in text:
            _GPU_VENDOR_CACHE = "intel"
        else:
            _GPU_VENDOR_CACHE = "software"
    except Exception:
        _GPU_VENDOR_CACHE = "software"
    return _GPU_VENDOR_CACHE


def resolve_video_encoder(platform: str, codec: str) -> str:
    platform = str(platform or "auto")
    codec = str(codec or "h264").lower()
    if codec in ("h265", "x265", "hevc"):
        codec = "hevc"
    elif codec in ("h264", "avc"):
        codec = "h264"
    elif codec in ("av1",):
        codec = "av1"
    if codec == "prores":
        return "prores_ks"
    if platform == "auto":
        platform = _detect_gpu_vendor()
    enc = ENC_MAP.get(platform, {}).get(codec, ENC_FALLBACK.get(codec, "libx264"))
    if enc not in _available_encoders():
        return ENC_FALLBACK.get(codec, "libx264")
    return enc



def app_dir() -> Path:
    """VideoDesk 根目录：源码在 desktop/quality/ 下，打包后在 app/ 下。"""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "app.py").exists() and (parent / "static").is_dir():
            return parent
    return here.parent


ENGINES = Path(os.getenv("QUALITY_ENGINES") or (app_dir() / "engines"))
FFMPEG = Path(os.getenv("QUALITY_FFMPEG") or (ENGINES / "ffmpeg" / "ffmpeg.exe"))
CFG_DIR = Path(os.getenv("QUALITY_CFG_DIR") or (app_dir() / ".local" / "quality-studio"))
CFG_FILE = CFG_DIR / "config.json"
ACTIVE_JOB_FILE = CFG_DIR / "active_jobs.json"


def _migrate_legacy_cfg():
    """把旧版独立 AI 画质工作台的配置搬过来，首次运行不丢用户设置。"""
    if CFG_FILE.exists():
        return
    legacy = Path(os.getenv("APPDATA", str(Path.home()))) / "AIQualityStudio" / "config.json"
    try:
        if legacy.exists():
            CFG_DIR.mkdir(parents=True, exist_ok=True)
            CFG_FILE.write_text(legacy.read_text(encoding="utf-8"), encoding="utf-8")
    except Exception:
        pass


_migrate_legacy_cfg()

DEFAULT_CFG = {
    "gpu": "0",
    # 0=自动。实测 8GB 卡上自动分块会吃到 ~5GB 显存且更慢，默认固定 256。
    "tile": "256",
    "engine": "Real-ESRGAN",
    "model": "auto",
    "scale": 2,
    "noise": 0,
    "style": "自动（按引擎）",
    "tta": False,
    "threads": "1:2:2",
    "outdir": str(Path.home() / "AI画质输出"),
    "crf": 18,
    "vbitrate": "6000k",
    "quality_mode": "crf",
    "open_after": False,
    "shutdown_after": False,
    "finish_sound": False,
    "summary_popup": True,
    "retry": 2,
    "skip_failed": True,
    "overwrite": False,
    "delete_source": False,
    "replace_original": False,
    "anime_proc": "cuda",
    "preserve": True,
    "rename_prefix": "",
    "rename_suffix": "",
    "rename_index": False,
    "index_start": 1,
    "fmt": "keep",
    "quality": 95,
    "keep_icc": True,
    "convert_srgb": False,
    "alpha_clarity": False,
    "skip_small_px": 0,
    "exif_rotate": True,
    "keep_alpha": True,
    "pre_downscale": True,
    "pre_downscale_px": 8192,
    "custom_res": False,
    "cust_w": 1920,
    "cust_h": 1080,
    "keep_aspect": True,
    "no_upscale": False,
    "container": "mp4",
    "vfmt": "settings",
    "encoder": "auto",
    "venc_platform": "auto",
    "venc_codec": "h264",
    "bit_depth": 8,
    "tune": "none",
    "preset": "medium",
    "audio_codec": "aac",
    "audio_bitrate": "192k",
    "keep_subs": False,
    "keep_chapters": True,
    "gop": 0,
    "bframes": 0,
    "speed_boost": False,
    "hwdec": "auto",
    "deinterlace": False,
    "pix_fmt": "yuv420p",
    "color_range": "tv",
    "colorspace": "bt709",
    "color_transfer": "bt709",
    "color_primaries": "bt709",
    "color_auto": True,
    "extra_args": "",
    "turbo": False,
    # 视频按 20 秒分段处理：峰值临时空间只按一段算，避免整片拆帧撑爆磁盘。
    "segment": 20,
    "reduce_fps": 0,
    "gif_format": "gif",
    "gif_loop": 0,
    "gif_colors": 256,
    "gif_dither": "sierra2_4a",
    "gif_quality": 90,
    "gif_optimize": 1,
    "gif_alpha": True,
    "gif_loop_optimize": True,
    "smart_dedupe": False,
    "scene_protect": False,
    "scene_threshold": 35,
    "theme": "dark",
    "font_size": 13,
    "log_file": False,
    "remember_size": True,
    "win_w": 1400,
    "win_h": 900,
    "tray": False,
    "auto_restore_queue": True,
    "auto_resume_active": True,
    "param_memory": "remember",
    "batch_threads": 8,
    "auto_clear": False,
    "auto_skip": False,
    "av1_preset": 6,
    "font_family": "Microsoft YaHei UI",
    "audio_denoise": False,
    "syncgap": 3,
    "upscale": True,
    "interp": False,
    "interp_engine": "RIFE",
    "interp_model": "rife-v4.6",
    "interp_scale": 2,
    "target_fps": 0,
    "trim_start": 0,
    "trim_end": 0,
    "reprocess": False,
    "watch_dir_image": "",
    "watch_enabled_image": False,
    "watch_dir_gif": "",
    "watch_enabled_gif": False,
    "watch_dir_video": "",
    "watch_enabled_video": False,
    "watch_dir_interp": "",
    "watch_enabled_interp": False,
    # 第三方 DLSS 5 实验入口：只记录用户本机 exe 路径，不随LumaDesk打包。
    "dlss_veyra_exe": "",
    "dlss_neuralscreen_exe": "",
}

# “每次恢复作者默认”只重置画质处理参数；输出目录、主题、托盘、窗口大小等
# 个人偏好不在重置范围，否则每次启动都要重新设置。
QUALITY_DEFAULT_KEYS = [
    "gpu", "tile", "tta", "threads", "crf", "vbitrate", "quality_mode",
    "engine", "model", "scale", "noise", "style",
    "anime_proc", "preserve", "rename_prefix", "rename_suffix", "rename_index",
    "index_start", "fmt", "quality", "keep_icc", "convert_srgb", "alpha_clarity",
    "skip_small_px", "exif_rotate", "keep_alpha", "pre_downscale", "pre_downscale_px",
    "custom_res", "cust_w", "cust_h", "keep_aspect", "no_upscale", "container",
    "vfmt", "encoder", "venc_platform", "venc_codec", "bit_depth", "tune", "preset",
    "audio_codec", "audio_bitrate", "keep_subs", "keep_chapters", "gop", "bframes",
    "speed_boost", "hwdec", "deinterlace", "pix_fmt", "color_range", "colorspace",
    "color_transfer", "color_primaries", "color_auto", "extra_args", "turbo",
    "segment", "reduce_fps", "gif_format", "gif_loop", "gif_colors", "gif_dither",
    "gif_quality", "gif_optimize", "gif_alpha", "gif_loop_optimize", "smart_dedupe",
    "scene_protect", "scene_threshold", "audio_denoise", "syncgap", "upscale",
    "interp", "interp_engine", "interp_model", "interp_scale", "target_fps",
    "trim_start", "trim_end", "reprocess",
]


# ---------------------------------------------------------------- 引擎定义
ENGINE_SPEC = {
    "Real-ESRGAN": {
        "exe": "realesrgan/realesrgan-ncnn-vulkan.exe",
        "models": [
            ("realesrgan-x4plus", "★ 通用照片（最稳，x4）"),
            ("realesrgan-x4plus-anime", "动漫插画（x4）"),
            ("realesr-animevideov3", "★ 动漫视频（x4，最快）"),
        ],
        "model_flag": "-n",
        "scales": [2, 3, 4],
        "noise": None,
        "tta": True,
    },
    "Real-CUGAN": {
        "exe": "realcugan/realcugan-ncnn-vulkan.exe",
        "models": [
            ("models-se", "★ 动漫标准 SE（推荐）"),
            ("models-pro", "动漫专业 Pro（慢、锐）"),
            ("models-nose", "无降噪（干净线稿）"),
        ],
        "model_flag": "-m",
        "scales": [2, 3, 4],
        "noise": (-1, 3),
        "tta": True,
    },
    "waifu2x": {
        "exe": "waifu2x/waifu2x-ncnn-vulkan.exe",
        "models": [
            ("models-cunet", "★ 通用 CUnet（文字/截图推荐）"),
            ("models-upconv_7_photo", "照片/文字"),
            ("models-upconv_7_anime_style_art_rgb", "动漫/插画"),
        ],
        "model_flag": "-m",
        "scales": [2, 4, 8, 16],
        "noise": (0, 3),
        "tta": True,
    },
    "SRMD": {
        "exe": "srmd/srmd-ncnn-vulkan.exe",
        "models": [("models-srmd", "★ 老照片通用")],
        "model_flag": "-m",
        "scales": [2, 3, 4],
        "noise": (-1, 10),
        "tta": True,
    },
    "RealSR": {
        "exe": "realsr/realsr-ncnn-vulkan.exe",
        "models": [
            ("models-DF2K", "★ 风景/建筑 DF2K"),
            ("models-DF2K_JPEG", "JPEG 压缩图修复"),
        ],
        "model_flag": "-m",
        "scales": [4],
        "noise": None,
        "tta": True,
    },
    "Anime4K": {
        "exe": "anime4k/ac_cli.exe",
        "models": [
            ("acnet-legacy-gan", "★ 动漫细节 GAN"),
            ("acnet-legacy-hdn0", "动漫轻降噪 HDN0"),
            ("acnet-legacy-hdn1", "动漫强降噪 HDN1"),
        ],
        "model_flag": "-m",
        "scales": [2, 3, 4],
        "noise": None,
        "tta": False,
        "batch": 40,
    },
    "waifu2x-converter": {
        "exe": "waifu2x-converter/waifu2x-converter-cpp.exe",
        "models": [("models_rgb", "兼容备用 RGB")],
        "model_flag": "--model-dir",
        "scales": [2],
        "noise": (0, 3),
        "tta": False,
        "legacy": True,
    },
    "waifu2x-caffe": {
        "exe": "waifu2x-caffe/waifu2x-caffe.exe",
        "models": [
            ("upconv_7_photo", "★ 照片 upconv7（旧 N 卡）"),
            ("upconv_7_anime_style_art_rgb", "动漫 upconv7"),
            ("photo", "照片经典"),
            ("anime_style_art_rgb", "动漫经典"),
            ("cunet", "CUnet 通用"),
            ("upresnet10", "upresnet10 高质慢"),
        ],
        "model_flag": "--model_dir",
        "scales": [2],
        "noise": (0, 3),
        "tta": True,
        "legacy": True,
    },
}

INTERP_SPEC = {
    "RIFE": {
        "exe": "rife/rife-ncnn-vulkan.exe",
        "models": [("rife-v4.6", "RIFE v4.6｜真人/剧集首选"), ("rife-anime", "RIFE Anime｜动漫/线条更干净")],
    },
    "IFRNet": {
        "exe": "ifrnet/ifrnet-ncnn-vulkan.exe",
        "models": [("IFRNet_Vimeo90K", "IFRNet Vimeo｜实拍通用备选"), ("IFRNet_GoPro", "IFRNet GoPro｜运动/体育镜头")],
    },
    "CAIN": {
        "exe": "cain/cain-ncnn-vulkan.exe",
        "models": [("cain", "CAIN｜低配/速度最快")],
    },
    "DAIN": {
        "exe": "dain/dain-ncnn-vulkan.exe",
        "models": [("best", "DAIN｜高质但很慢")],
    },
}

# “自动”不是猜一个随机模型，而是每个引擎先给一个最稳的默认；如果画风选了
# 动漫/文字/老照片，再换成对应专场。用户仍可随时改回手动模型。
AUTO_MODEL = {
    "Real-ESRGAN": "realesrgan-x4plus",
    "Real-CUGAN": "models-se",
    "waifu2x": "models-cunet",
    "SRMD": "models-srmd",
    "RealSR": "models-DF2K",
    "Anime4K": "acnet-legacy-gan",
    "waifu2x-converter": "models_rgb",
    "waifu2x-caffe": "upconv_7_photo",
}

AUTO_INTERP_MODEL = {
    "RIFE": "rife-v4.6",
    "IFRNet": "IFRNet_Vimeo90K",
    "CAIN": "cain",
    "DAIN": "best",
}


def style_is_anime(style: str) -> bool:
    text = str(style or "").lower()
    return any(word in text for word in ("动漫", "二次元", "线稿", "插画", "anime", "番剧"))


def resolve_auto_model(engine: str, style: str = "", mode: str = "image", source: str = "") -> str:
    """把“自动”落成一个真实模型名；不根据单个文件乱变，保证同一批参数一致。"""
    eng = str(engine or "Real-ESRGAN")
    if eng == "Real-ESRGAN":
        if style_is_anime(style):
            return "realesr-animevideov3" if mode in ("gif", "video") else "realesrgan-x4plus-anime"
        if "文字" in str(style) or "截图" in str(style):
            return "realesrgan-x4plus"
    if eng == "Real-CUGAN":
        if style_is_anime(style):
            return "models-se"
        return "models-se"
    if eng == "waifu2x" and style_is_anime(style):
        return "models-upconv_7_anime_style_art_rgb"
    if eng == "RealSR" and ("jpeg" in str(source).lower() or "微信" in str(style)):
        return "models-DF2K_JPEG"
    return AUTO_MODEL.get(eng, (ENGINE_SPEC.get(eng, {}).get("models") or [("", "")])[0][0])


def resolve_auto_interp_model(engine: str, style: str = "") -> str:
    eng = str(engine or "RIFE")
    if eng == "RIFE" and style_is_anime(style):
        return "rife-anime"
    return AUTO_INTERP_MODEL.get(eng, (INTERP_SPEC.get(eng, {}).get("models") or [("", "")])[0][0])


# 人话版引擎/模型说明。只描述这台机器上已经能离线跑的模型，不虚构新算法。
ENGINE_GUIDE = {
    "Real-ESRGAN": ("通用首选", "真人、照片、剧集、游戏画面最稳；纯线稿动漫不如 Real-CUGAN。速度中等。"),
    "Real-CUGAN": ("动漫首选", "二次元线条干净、色块不脏；真人照片容易磨皮。速度中等偏慢。"),
    "waifu2x": ("文字/截图首选", "文字、截图、老动画边缘最稳；写实照片细节偏软。速度中等。"),
    "SRMD": ("老照片/噪点图", "先降噪再放大，噪点多的脸不容易糊；干净图会偏软。速度中等。"),
    "RealSR": ("风景/建筑", "4 倍纹理和远景细节强；慢、吃显存，不适合动漫。"),
    "Anime4K": ("动漫视频最快", "只适合动漫视频，线条加粗、上色干净；照片不要用。速度最快。"),
    "waifu2x-converter": ("兼容备用", "老引擎；只在别的引擎跑不起来时用，慢且效果一般。"),
    "waifu2x-caffe": ("旧 N 卡兼容", "给老 CUDA 机器兜底；新机器不推荐，速度一般。"),
}

INTERP_ENGINE_GUIDE = {
    "RIFE": ("通用首选", "真人、剧集、运动镜头都稳，速度较快；动漫改用 RIFE Anime。"),
    "IFRNet": ("稳但偏慢", "实拍通用备选，复杂运动比 RIFE 稳一点，但更慢。"),
    "CAIN": ("最快/低配", "低配显卡赶时间用；复杂运动容易糊。"),
    "DAIN": ("高质但很慢", "老片、慢动作精修用；非常吃显存，普通视频没必要。"),
}

# (引擎, 模型值) -> 星级 / 一句话 / 适合 / 不适合 / 速度
MODEL_GUIDE = {
    ("Real-ESRGAN", "realesrgan-x4plus"): (
        "★★★★★", "通用照片首选",
        "真人、剧集、皮肤、风景、游戏画面；细节稳，不容易过锐。",
        "纯线稿动漫（线条会偏软）。", "中等；4x 比 2x 慢约 2–3 倍。"),
    ("Real-ESRGAN", "realesrgan-x4plus-anime"): (
        "★★★★☆", "动漫插画专用",
        "二次元插画、线稿、色块、封面图；线条比通用模型干净。",
        "真人照片（会磨皮、塑料感）。", "中等。"),
    ("Real-ESRGAN", "realesr-animevideov3"): (
        "★★★★★", "动漫/低清视频首选",
        "动漫视频、网剧、低清视频批量处理；速度快，线条稳。",
        "高要求单张照片（细节不如 x4plus）。", "较快，适合批量。"),

    ("Real-CUGAN", "models-se"): (
        "★★★★★", "动漫标准版（推荐）",
        "动漫截图、番剧、插画；线条干净、色块稳，兼容性最好。",
        "真人照片（会磨皮）。", "中等。"),
    ("Real-CUGAN", "models-pro"): (
        "★★★★☆", "动漫专业版",
        "噪点多的动漫、需要更锐的线稿；细节更多。",
        "干净图/真人（容易过度锐化、显脏）。", "慢，吃显存。"),
    ("Real-CUGAN", "models-nose"): (
        "★★★☆☆", "动漫无降噪",
        "本身很干净的线稿、截图；不想被降噪抹细节。",
        "噪点多的老番/网图（会把噪点一起放大）。", "略快。"),

    ("waifu2x", "models-cunet"): (
        "★★★★★", "文字/截图/老动画首选",
        "文字截图、文档、老动画、线条图；边缘干净，字不容易糊。",
        "写实照片（皮肤和纹理偏软）。", "中等。"),
    ("waifu2x", "models-upconv_7_photo"): (
        "★★★★☆", "照片/文字",
        "照片、文字截图；比 CUnet 稍锐一点。",
        "噪点很多的图（容易把噪点放大）。", "中等。"),
    ("waifu2x", "models-upconv_7_anime_style_art_rgb"): (
        "★★★★☆", "动漫/插画",
        "动漫截图、插画、线稿。",
        "真人照片。", "中等。"),

    ("SRMD", "models-srmd"): (
        "★★★☆☆", "老照片/强噪点",
        "老照片、胶片、压缩严重的图；降噪强，脸稳。",
        "本身很干净的图（会偏软）。", "中等。"),

    ("RealSR", "models-DF2K"): (
        "★★★★☆", "风景/建筑细节",
        "风景、建筑、纹理、远景；4 倍细节强。",
        "动漫、人脸特写（容易过锐）。", "慢，吃显存。"),
    ("RealSR", "models-DF2K_JPEG"): (
        "★★★☆☆", "JPEG 压缩图修复",
        "微信/网页转存的低质量 JPG，先修压缩块。",
        "高质量原图（会偏软）。", "慢。"),

    ("Anime4K", "acnet-legacy-gan"): (
        "★★★★☆", "动漫视频细节",
        "动漫视频、番剧；细节多、速度最快。",
        "真人、照片。", "最快。"),
    ("Anime4K", "acnet-legacy-hdn0"): (
        "★★★☆☆", "动漫轻降噪",
        "本身比较干净的动漫视频。",
        "噪点多/老番（降噪不够）。", "最快。"),
    ("Anime4K", "acnet-legacy-hdn1"): (
        "★★★☆☆", "动漫强降噪",
        "老番、噪点多的动漫视频。",
        "干净图（会抹掉细节）。", "最快。"),

    ("waifu2x-converter", "models_rgb"): (
        "★★☆☆☆", "兼容备用",
        "其他引擎在旧机器上跑不起来时兜底。",
        "正常机器（慢且效果一般）。", "慢。"),

    ("waifu2x-caffe", "upconv_7_photo"): (
        "★★★☆☆", "旧 N 卡照片",
        "老 NVIDIA/CUDA 机器上的照片。",
        "新显卡（有更快更新的引擎）。", "一般。"),
    ("waifu2x-caffe", "upconv_7_anime_style_art_rgb"): (
        "★★★☆☆", "旧 N 卡动漫",
        "老 N 卡上的动漫图。",
        "照片、新显卡。", "一般。"),
    ("waifu2x-caffe", "photo"): (
        "★★☆☆☆", "照片经典",
        "旧机器兼容。",
        "追求画质/速度。", "较慢。"),
    ("waifu2x-caffe", "anime_style_art_rgb"): (
        "★★☆☆☆", "动漫经典",
        "旧机器兼容。",
        "追求画质/速度。", "较慢。"),
    ("waifu2x-caffe", "cunet"): (
        "★★★☆☆", "CUnet 通用",
        "旧机器上的通用图。",
        "新显卡。", "一般。"),
    ("waifu2x-caffe", "upresnet10"): (
        "★★★★☆", "高质慢速",
        "旧机器上的高质量精修。",
        "赶时间/批量。", "很慢。"),

    ("RIFE", "rife-v4.6"): (
        "★★★★★", "通用视频首选",
        "真人、剧集、运动镜头；补帧稳，速度快。",
        "动漫（改用 RIFE Anime 更干净）。", "较快。"),
    ("RIFE", "rife-anime"): (
        "★★★★☆", "动漫补帧",
        "动漫、番剧、线条动画；线条不抖。",
        "真人实拍（可能有果冻感）。", "较快。"),
    ("IFRNet", "IFRNet_Vimeo90K"): (
        "★★★★☆", "通用备选",
        "实拍视频；复杂运动比 RIFE 稳一点。",
        "赶时间/低配（比 RIFE 慢）。", "偏慢。"),
    ("IFRNet", "IFRNet_GoPro"): (
        "★★★★☆", "运动镜头",
        "快速运动、体育、手持镜头。",
        "普通慢镜头（没必要，慢）。", "偏慢。"),
    ("CAIN", "cain"): (
        "★★★☆☆", "最快/低配",
        "低配显卡、短视频快速补帧。",
        "复杂运动/大特写（容易糊）。", "最快。"),
    ("DAIN", "best"): (
        "★★★☆☆", "高质慢速",
        "老片、慢动作、少量镜头精修。",
        "批量/普通视频（非常慢、吃显存）。", "很慢。"),
}

_GENERIC_MODEL_GUIDE = (
    "★★★☆☆", "通用兼容模型",
    "没有特殊要求的普通图片/视频。",
    "对画质或速度有明确要求时。", "中等。"
)


def fill_engine_combo(combo: QComboBox, spec: dict, guide: dict):
    """下拉框直接显示“引擎名｜用途”，悬停再给完整白话说明。"""
    for name in spec:
        short, detail = guide.get(name, ("", "适合当前素材"))
        combo.addItem(f"{name}｜{short}" if short else name, name)
        combo.setItemData(
            combo.count() - 1,
            f"{short}：{detail}" if short else detail,
            Qt.ToolTipRole,
        )


def model_item_tip(engine: str, model: str) -> str:
    if str(model) == "auto":
        return ("自动选择：按当前引擎、画风和素材类型挑一个稳妥模型；"
                "不用记模型名，想自己指定时再展开下拉。")
    stars, title, fit, avoid, speed = MODEL_GUIDE.get(
        (engine, model), _GENERIC_MODEL_GUIDE)
    return f"{stars} {title}\n适合：{fit}\n不建议：{avoid}\n速度：{speed}"


def load_cfg() -> dict:
    cfg = copy.deepcopy(DEFAULT_CFG)
    raw = {}
    try:
        if CFG_FILE.exists():
            raw = json.loads(CFG_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                cfg.update(raw)
    except Exception:
        # Keep the evidence instead of silently pretending there was no file.
        try:
            CFG_FILE.replace(CFG_FILE.with_name(
                CFG_FILE.name + '.corrupt-' + time.strftime('%Y%m%d-%H%M%S')))
        except OSError:
            pass
    # 老配置里编码平台被写死成 software；首次升级时迁回自动。
    if not raw.get("param_memory") and str(cfg.get("venc_platform", "")).lower() == "software":
        cfg["venc_platform"] = "auto"
    # “每次作者默认”：只重置画质参数，不动输出目录/主题/窗口/托盘等偏好。
    if cfg.get("param_memory") == "default":
        for key in QUALITY_DEFAULT_KEYS:
            if key in DEFAULT_CFG:
                cfg[key] = copy.deepcopy(DEFAULT_CFG[key])
    return cfg


def save_cfg(cfg: dict):
    try:
        CFG_DIR.mkdir(parents=True, exist_ok=True)
        with _config_lock(CFG_FILE):
            _atomic_write_text(CFG_FILE, json.dumps(cfg, ensure_ascii=False, indent=2))
    except Exception:
        pass


def read_active_jobs() -> dict:
    try:
        data = json.loads(ACTIVE_JOB_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def write_active_jobs(data: dict):
    """原子写，避免关机/崩溃时留下半个 JSON。"""
    try:
        CFG_DIR.mkdir(parents=True, exist_ok=True)
        tmp = ACTIVE_JOB_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, ACTIVE_JOB_FILE)
    except Exception:
        pass


def unique_path(p: Path) -> Path:
    if not p.exists():
        return p
    i = 1
    while True:
        q = p.with_name(f"{p.stem}_{i}{p.suffix}")
        if not q.exists():
            return q
        i += 1


def count_files(d: Path) -> int:
    try:
        return sum(1 for _ in d.glob("*"))
    except Exception:
        return 0


def norm_out_fmt(ext: str):
    ext = ext.lower()
    if ext in (".jpg", ".jpeg", ".jfif"):
        return "jpg", ".jpg"
    if ext == ".webp":
        return "webp", ".webp"
    if ext == ".bmp":
        return "bmp", ".bmp"
    if ext in (".tif", ".tiff"):
        return "tiff", ".tiff"
    if ext == ".avif":
        return "avif", ".avif"
    return "png", ".png"


def probe_video(path: Path) -> dict:
    p = subprocess.run(
        [str(FFMPEG), "-hide_banner", "-i", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="ignore",
        creationflags=CREATE_NO_WINDOW,
    )
    txt = p.stderr or ""
    fps, dur, w, h = 0.0, 0.0, 0, 0
    m = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", txt)
    if m:
        dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    m = re.search(r"(\d+(?:\.\d+)?)\s*fps", txt)
    if m:
        fps = float(m.group(1))
    m = re.search(r",\s(\d{2,5})x(\d{2,5})", txt)
    if m:
        w, h = int(m.group(1)), int(m.group(2))
    return {"fps": fps or 24.0, "duration": dur, "audio": "Audio:" in txt, "w": w, "h": h}


def open_path(path: str):
    try:
        os.startfile(path)
    except Exception:
        QDesktopServices.openUrl(path)


class Cancelled(Exception):
    pass


@dataclass
class Job:
    row: int
    path: Path
    rel: Path | None = None
    out: Path | None = None


def build_image_cmd(cfg: dict, src: Path, out: Path, fmt: str):
    name = cfg["engine"]
    spec = ENGINE_SPEC[name]
    exe = ENGINES / spec["exe"]
    cwd = exe.parent
    gpu = str(cfg.get("gpu", "0"))
    tile = str(cfg.get("tile", "0"))
    tta = bool(cfg.get("tta"))
    threads = str(cfg.get("threads", "1:2:2") or "1:2:2")

    if name == "Anime4K":
        proc = cfg.get("anime_proc", "auto")
        cmd = [str(exe), "-i", str(src), "-o", str(out),
               "-f", str(cfg["scale"]), "-p", proc, "-d", "0",
               "-m", cfg["model"]]
        try:
            cmd += ["-t", str(int(threads.split(":")[1]))]
        except Exception:
            pass
        return cmd, cwd

    if name == "waifu2x-converter":
        model_dir = exe.parent / "models_rgb"
        noise = max(0, min(3, int(cfg.get("noise", 0))))
        try:
            jobs = max(1, int(str(threads).split(":")[1]))
        except Exception:
            jobs = 2
        cmd = [str(exe), "-i", str(src), "-o", str(out),
               "--model-dir", str(model_dir), "--scale-ratio", str(cfg["scale"]),
               "--noise-level", str(noise), "--block-size", "128",
               "-j", str(jobs), "-f", fmt]
        if str(gpu).lower() in ("-1", "cpu", "none"):
            cmd.append("--disable-gpu")
        return cmd, exe.parent

    if name == "waifu2x-caffe":
        model_dir = exe.parent / "models" / str(cfg.get("model", "upconv_7_photo"))
        proc = "cpu" if str(gpu).lower() in ("-1", "cpu", "none") else "cudnn"
        cmd = [str(exe), "-i", str(src), "-o", str(out),
               "-n", str(max(0, min(3, int(cfg.get("noise", 0))))),
               "-m", "noise_scale", "-s", str(cfg["scale"]),
               "-p", proc, "--gpu", "0" if proc == "cpu" else str(gpu),
               "-b", "1", "-t", "1" if tta else "0",
               "--model_dir", str(model_dir)]
        return cmd, exe.parent

    cmd = [str(exe), "-i", str(src), "-o", str(out), "-s", str(cfg["scale"]),
           "-t", tile, "-g", gpu, "-j", threads]
    if spec["noise"] is not None and name != "RealSR":
        cmd += ["-n", str(cfg.get("noise", 0))]
    if name in ("Real-CUGAN", "waifu2x", "SRMD", "RealSR"):
        cmd += ["-m", cfg["model"]]
    elif name == "Real-ESRGAN":
        cmd += ["-n", cfg["model"]]
    if name == "Real-CUGAN":
        cmd += ["-c", str(cfg.get("syncgap", 3))]
    if tta and spec["tta"]:
        cmd.append("-x")
    cmd += ["-f", fmt]
    return cmd, cwd



class Worker(QThread):
    sig_item = Signal(int, str, int, str)
    sig_log = Signal(str)
    sig_done = Signal(bool)
    sig_eta = Signal(str)

    def __init__(self, jobs, mode, cfg, outdir: Path):
        super().__init__()
        self.jobs = jobs
        self.mode = mode
        # 任务参数在点击“开始”时冻结，后面改设置/控件不会污染正在跑的任务。
        self.cfg = copy.deepcopy(cfg)
        # 恢复旧任务或外部调用可能带着“自动”占位，进 Worker 前必须落成真实模型。
        if str(self.cfg.get("model") or "") == "auto":
            self.cfg["model"] = resolve_auto_model(
                str(self.cfg.get("engine") or "Real-ESRGAN"),
                str(self.cfg.get("style") or ""), mode, str(jobs[0].path if jobs else ""))
        if str(self.cfg.get("interp_model") or "") == "auto":
            self.cfg["interp_model"] = resolve_auto_interp_model(
                str(self.cfg.get("interp_engine") or "RIFE"), str(self.cfg.get("style") or ""))
        self.outdir = Path(outdir)
        self._cancel = False
        self._proc = None
        self._pause = threading.Event()
        self._pause.set()
        self._started = time.time()
        self._done = 0
        self._proc_suspended = False

    # ---------- 控制 ----------
    def cancel(self):
        self._cancel = True
        self._pause.set()
        p = self._proc
        if p is not None and p.poll() is None:
            try:
                p.kill()
            except Exception:
                pass

    def pause(self):
        self._pause.clear()
        self._suspend_current()

    def resume(self):
        self._pause.set()
        self._resume_current()

    def _suspend_current(self):
        """Windows 下真正挂起当前子进程；只清 Event 的话 ffmpeg 还会继续吃 CPU。"""
        p = self._proc
        if p is None or p.poll() is not None or self._proc_suspended:
            return
        try:
            if os.name == "nt":
                k32 = ctypes.WinDLL("kernel32", use_last_error=True)
                ntdll = ctypes.WinDLL("ntdll")
                k32.OpenProcess.restype = ctypes.c_void_p
                handle = k32.OpenProcess(0x0800, False, int(p.pid))  # PROCESS_SUSPEND_RESUME
                if handle:
                    ntdll.NtSuspendProcess(ctypes.c_void_p(handle))
                    k32.CloseHandle(ctypes.c_void_p(handle))
                    self._proc_suspended = True
            else:
                p.send_signal(19)  # SIGSTOP
                self._proc_suspended = True
        except Exception:
            pass

    def _resume_current(self):
        p = self._proc
        if p is None or p.poll() is not None or not self._proc_suspended:
            return
        try:
            if os.name == "nt":
                k32 = ctypes.WinDLL("kernel32", use_last_error=True)
                ntdll = ctypes.WinDLL("ntdll")
                k32.OpenProcess.restype = ctypes.c_void_p
                handle = k32.OpenProcess(0x0800, False, int(p.pid))
                if handle:
                    ntdll.NtResumeProcess(ctypes.c_void_p(handle))
                    k32.CloseHandle(ctypes.c_void_p(handle))
            else:
                p.send_signal(18)  # SIGCONT
            self._proc_suspended = False
        except Exception:
            pass

    def _checkpoint(self):
        if self._cancel:
            raise Cancelled()
        while not self._pause.is_set():
            if self._cancel:
                raise Cancelled()
            time.sleep(0.15)
        if self._cancel:
            raise Cancelled()

    def _emit(self, job: Job, pct: int, msg: str = ""):
        self.sig_item.emit(job.row, "处理中", max(0, min(100, int(pct))), msg)

    def _eta_text(self, job: Job) -> str:
        elapsed = max(0.1, time.time() - self._started)
        done = max(1, int(self._done))
        total = max(1, len(self.jobs))
        avg = elapsed / done
        remain = avg * max(0, total - done)
        return f"已用 {int(elapsed // 60)}:{int(elapsed % 60):02d} · 剩余约 {int(remain // 60)}:{int(remain % 60):02d}"

    # ---------- 进程 ----------
    def _run(self, cmd, cwd: Path | None = None, tick=None):
        fd, logname = tempfile.mkstemp(suffix=".log")
        os.close(fd)
        logpath = Path(logname)
        try:
            with open(logpath, "wb") as f:
                p = subprocess.Popen(
                    cmd, cwd=str(cwd) if cwd else None,
                    stdout=f, stderr=subprocess.STDOUT,
                    creationflags=CREATE_NO_WINDOW,
                )
                self._proc = p
                self._proc_suspended = False
                if not self._pause.is_set():
                    self._suspend_current()
                while p.poll() is None:
                    self._checkpoint()
                    if tick:
                        tick()
                    time.sleep(0.2)
                code = p.returncode
            tail = ""
            try:
                tail = logpath.read_text(encoding="utf-8", errors="ignore")[-5000:]
            except Exception:
                pass
            return code, tail
        finally:
            self._proc = None
            self._proc_suspended = False
            try:
                logpath.unlink()
            except Exception:
                pass

    def _fail_msg(self, tail: str, code: int) -> str:
        lines = [l.strip() for l in (tail or "").splitlines() if l.strip()]
        for l in reversed(lines):
            if re.search(r"error|failed|invalid|not found|unsupported|cannot", l, re.I):
                return l[:220]
        return (lines[-1][:220] if lines else f"引擎返回错误码 {code}")

    def _temp_out(self, out: Path) -> Path:
        """在输出文件同目录创建临时文件，成功后原子替换，避免跨盘和半成品。"""
        out.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix=".aiq_tmp_", suffix=out.suffix, dir=str(out.parent))
        os.close(fd)
        p = Path(name)
        try:
            p.unlink()
        except Exception:
            pass
        return p

    # ---------- 主循环 ----------
    def run(self):
        ok = True
        try:
            self.outdir.mkdir(parents=True, exist_ok=True)
            for job in self.jobs:
                self._checkpoint()
                self._emit(job, 0, "开始")
                attempts = 1 + max(0, int(self.cfg.get("retry", 0)))
                last = None
                for attempt in range(attempts):
                    try:
                        if attempt:
                            self._emit(job, 0, f"重试 {attempt}/{attempts - 1}")
                        if self.mode == "image":
                            out = self._image(job)
                        elif self.mode == "gif":
                            out = self._gif(job)
                        elif self.mode == "video":
                            out = self._video(job, bool(self.cfg.get("interp")), True)
                        else:
                            out = self._video(job, True, False)
                        job.out = out
                        self._done += 1
                        self.sig_item.emit(job.row, "完成", 100, str(out))
                        self.sig_eta.emit(self._eta_text(job))
                        last = None
                        break
                    except Cancelled:
                        self.sig_item.emit(job.row, "已取消", 0, "")
                        raise
                    except Exception as e:
                        last = e
                        if attempt + 1 < attempts:
                            self.sig_log.emit(f"[重试] {job.path.name}：{e}")
                            time.sleep(1.5)
                            continue
                        self.sig_item.emit(job.row, "失败", 0, str(e)[:220])
                        self.sig_log.emit(f"[失败] {job.path.name}：{e}")
                        ok = False
                        if not self.cfg.get("skip_failed", True):
                            raise
        except Cancelled:
            ok = False
            self.sig_log.emit("任务已取消")
        except Exception as e:
            ok = False
            self.sig_log.emit(f"[异常] {e}")
        finally:
            self.sig_done.emit(ok)

    # ---------- 输出 ----------
    def _out_dir_for(self, job: Job) -> Path:
        if job.rel is not None and self.cfg.get("preserve", True):
            d = self.outdir / job.rel.parent
            d.mkdir(parents=True, exist_ok=True)
            return d
        return self.outdir

    def _out_path(self, job: Job, ext: str, default_suffix: str) -> Path:
        src = job.path
        suffix = self.cfg.get("rename_suffix", "")
        if not suffix:
            suffix = default_suffix
        prefix = self.cfg.get("rename_prefix", "")
        idx = ""
        if self.cfg.get("rename_index"):
            idx = f"_{job.row + int(self.cfg.get('index_start', 1)):04d}"
        name = f"{prefix}{src.stem}{suffix}{idx}{ext}"
        if self.cfg.get("replace_original"):
            return src.with_suffix(ext)
        p = self._out_dir_for(job) / name
        if p.exists() and not self.cfg.get("overwrite"):
            return unique_path(p)
        return p

    def _after_success(self, job: Job):
        if job.out is None:
            return
        src = job.path
        if self.cfg.get("replace_original"):
            if src.resolve() != job.out.resolve():
                try:
                    os.remove(src)
                except Exception as e:
                    self.sig_log.emit(f"[警告] 删除被替换的源文件失败：{e}")
            return
        if self.cfg.get("delete_source"):
            try:
                if src.resolve() != job.out.resolve():
                    os.remove(src)
            except Exception as e:
                self.sig_log.emit(f"[警告] 删除源文件失败：{e}")

    # ---------- 图片 ----------
    def _open_source(self, src: Path):
        im = Image.open(src)
        im.load()
        if im.mode == "CMYK":
            im = im.convert("RGB")
        elif im.mode == "P" and ("transparency" in im.info):
            im = im.convert("RGBA")
        elif im.mode not in ("RGB", "RGBA", "L", "LA"):
            im = im.convert("RGB")
        rotated = False
        if self.cfg.get("exif_rotate", True):
            try:
                im2 = ImageOps.exif_transpose(im)
                if im2 is not im:
                    rotated = True
                    im = im2
            except Exception:
                pass
        return im, rotated

    def _apply_alpha(self, img: Image.Image, alpha, fmt: str) -> Image.Image:
        if alpha is None or fmt.lower() in ("jpg", "bmp"):
            return img
        if img.mode != "RGBA":
            img = img.convert("RGBA")
        if alpha.size != img.size:
            alpha = alpha.resize(img.size, Image.LANCZOS)
        if self.cfg.get("alpha_clarity"):
            try:
                alpha = alpha.filter(ImageFilter.UnsharpMask(radius=1.2, percent=55, threshold=2))
            except Exception:
                pass
        img.putalpha(alpha)
        return img

    def _to_srgb(self, img: Image.Image, src_im: Image.Image) -> Image.Image:
        try:
            icc = src_im.info.get("icc_profile")
            if not icc or img.mode not in ("RGB", "RGBA"):
                return img
            src_profile = ImageCms.ImageCmsProfile(io.BytesIO(icc))
            target = ImageCms.createProfile("sRGB")
            if img.mode == "RGBA":
                rgb = img.convert("RGB")
                out = ImageCms.profileToProfile(rgb, src_profile, target, outputMode="RGB")
                out.putalpha(img.getchannel("A"))
                return out
            return ImageCms.profileToProfile(img, src_profile, target, outputMode="RGB")
        except Exception:
            return img

    def _save_image(self, img: Image.Image, out: Path, fmt: str, src_im: Image.Image | None = None):
        fmt = fmt.lower()
        if not self.cfg.get("keep_alpha", True) and img.mode in ("RGBA", "LA", "P"):
            img = img.convert("RGBA")
            bg = Image.new("RGB", img.size, (255, 255, 255))
            bg.paste(img, mask=img.split()[-1])
            img = bg
        icc = None
        exif = None
        if src_im is not None:
            if self.cfg.get("keep_icc", True):
                icc = src_im.info.get("icc_profile")
            exif = src_im.info.get("exif")
            if self.cfg.get("convert_srgb") and not self.cfg.get("keep_icc", True):
                img = self._to_srgb(img, src_im)
                icc = None
        if fmt == "jpg":
            if img.mode in ("RGBA", "LA", "P"):
                img = img.convert("RGBA")
                bg = Image.new("RGB", img.size, (255, 255, 255))
                bg.paste(img, mask=img.split()[-1])
                img = bg
            else:
                img = img.convert("RGB")
            kwargs = {"quality": int(self.cfg.get("quality", 95)), "optimize": True, "progressive": True}
            if icc:
                kwargs["icc_profile"] = icc
            if exif:
                try:
                    e = Image.Exif()
                    e.load(exif)
                    e[274] = 1
                    exif = e.tobytes()
                except Exception:
                    pass
                kwargs["exif"] = exif
            img.save(out, "JPEG", **kwargs)
        elif fmt == "webp":
            kwargs = {"quality": int(self.cfg.get("quality", 95)), "method": 6}
            if icc:
                kwargs["icc_profile"] = icc
            img.save(out, "WEBP", **kwargs)
        elif fmt == "bmp":
            if img.mode in ("RGBA", "LA", "P"):
                img = img.convert("RGBA")
                bg = Image.new("RGB", img.size, (255, 255, 255))
                bg.paste(img, mask=img.split()[-1])
                img = bg
            elif img.mode != "RGB":
                img = img.convert("RGB")
            img.save(out, "BMP")
        elif fmt in ("tif", "tiff"):
            if img.mode == "P":
                img = img.convert("RGBA")
            kwargs = {"compression": "tiff_lzw"}
            if icc:
                kwargs["icc_profile"] = icc
            img.save(out, "TIFF", **kwargs)
        elif fmt == "avif":
            img.save(out, "AVIF", quality=int(self.cfg.get("quality", 95)))
        else:
            kwargs = {"optimize": True}
            if icc:
                kwargs["icc_profile"] = icc
            img.save(out, "PNG", **kwargs)

    def _choose_scale(self, need: float, engine: str) -> int:
        scales = sorted(ENGINE_SPEC[engine]["scales"])
        for s in scales:
            if s >= need - 1e-6:
                return s
        return scales[-1]

    _X4PLUS_MODELS = ("realesrgan-x4plus", "realesrgan-x4plus-anime")

    def _native4_workaround(self, scale=None) -> bool:
        """Real-ESRGAN x4 模型在部分机器上直接 -s 2/3 会把结果拼成网格；
        改为原生 4x 输出后再整图缩小，避开引擎的分块缩放缺陷。"""
        try:
            s = int(self.cfg.get("scale", 1) if scale is None else scale)
        except Exception:
            return False
        return (self.cfg.get("engine") == "Real-ESRGAN"
                and self.cfg.get("model") in self._X4PLUS_MODELS
                and s in (2, 3))

    def _engine_to_png(self, work: Path, out: Path, scale: int, fmt: str = "png"):
        if self._native4_workaround(scale):
            tmp4 = out.with_name(out.stem + "__native4.png")
            cfg = dict(self.cfg)
            cfg["scale"] = 4
            cmd, cwd = build_image_cmd(cfg, work, tmp4, "png")
            code, tail = self._run(cmd, cwd)
            if code != 0 or not tmp4.exists():
                raise RuntimeError(self._fail_msg(tail, code))
            try:
                with Image.open(tmp4) as im:
                    im.load()
                    tw = max(1, int(round(im.width * int(scale) / 4)))
                    th = max(1, int(round(im.height * int(scale) / 4)))
                    im.resize((tw, th), Image.LANCZOS).save(out, "PNG")
            finally:
                try:
                    tmp4.unlink()
                except Exception:
                    pass
            return
        cfg = dict(self.cfg)
        cfg["scale"] = scale
        cmd, cwd = build_image_cmd(cfg, work, out, fmt)
        code, tail = self._run(cmd, cwd)
        if code != 0 and cfg.get("engine") == "Anime4K" and cfg.get("anime_proc") != "auto":
            self.sig_log.emit("[提示] Anime4K CUDA 不可用，自动改用 auto 处理器")
            cfg["anime_proc"] = "auto"
            cmd, cwd = build_image_cmd(cfg, work, out, fmt)
            code, tail = self._run(cmd, cwd)
        if code != 0 and cfg.get("engine") in ("waifu2x-caffe", "waifu2x-converter") and str(cfg.get("gpu", "0")).lower() not in ("-1", "cpu", "none"):
            self.sig_log.emit("[提示] 旧版引擎 GPU 初始化失败，自动回退 CPU")
            cfg["gpu"] = "-1"
            cmd, cwd = build_image_cmd(cfg, work, out, fmt)
            code, tail = self._run(cmd, cwd)
        if code != 0 or not out.exists():
            raise RuntimeError(self._fail_msg(tail, code))

    def _image(self, job: Job):
        src = job.path
        im, rotated = self._open_source(src)
        if not self.cfg.get("keep_alpha", True) and im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGB", im.size, (255, 255, 255))
            bg.paste(im, mask=im.split()[-1])
            im = bg
            rotated = True
        sw, sh = im.size
        orig_w, orig_h = sw, sh
        skip_px = int(self.cfg.get("skip_small_px", 0) or 0)
        if skip_px > 0 and max(sw, sh) < skip_px:
            self._emit(job, 100, f"小于 {skip_px}px，跳过")
            job.out = src
            return src
        tmp = Path(tempfile.mkdtemp(prefix="aiq_img_"))
        try:
            work = src
            need_temp = rotated or src.suffix.lower() not in {".png", ".jpg", ".jpeg", ".jfif", ".bmp"}
            if self.cfg.get("pre_downscale", True) and not self.cfg.get("no_upscale"):
                limit = int(self.cfg.get("pre_downscale_px", 8192))
                if max(sw, sh) > limit:
                    r = limit / max(sw, sh)
                    im = im.resize((max(1, int(sw * r)), max(1, int(sh * r))), Image.LANCZOS)
                    sw, sh = im.size
                    need_temp = True
            if need_temp:
                work = tmp / "src.png"
                im.save(work, "PNG")

            alpha = None
            if self.cfg.get("keep_alpha", True) and im.mode in ("RGBA", "LA"):
                try:
                    alpha = im.getchannel("A")
                except Exception:
                    alpha = None

            # 目标分辨率
            no_up = bool(self.cfg.get("no_upscale"))
            custom = bool(self.cfg.get("custom_res")) and not no_up
            cw = int(self.cfg.get("cust_w", sw))
            ch = int(self.cfg.get("cust_h", sh))
            if custom:
                if self.cfg.get("keep_aspect", True):
                    r = min(cw / sw, ch / sh)
                    tw, th = max(1, int(round(sw * r))), max(1, int(round(sh * r)))
                else:
                    tw, th = cw, ch
                if tw <= sw and th <= sh and self.cfg.get("auto_skip"):
                    self._emit(job, 100, "已满足目标分辨率，跳过")
                    job.out = src
                    return src
                need = max(tw / sw, th / sh)
            else:
                if no_up:
                    tw, th = orig_w, orig_h
                    need = 1.0
                else:
                    tw, th = orig_w * int(self.cfg["scale"]), orig_h * int(self.cfg["scale"])
                    need = max(tw / sw, th / sh)

            # 输出格式
            fmt_cfg = self.cfg.get("fmt", "keep")
            if fmt_cfg == "keep":
                ofmt, oext = norm_out_fmt(src.suffix)
            else:
                ofmt, oext = fmt_cfg, "." + fmt_cfg

            default_suffix = (f"_{int(self.cfg['scale'])}x" if not custom else f"_{tw}x{th}")
            if no_up and not custom:
                default_suffix = "_original"
            out = self._out_path(job, oext, default_suffix)
            out.parent.mkdir(parents=True, exist_ok=True)
            final = out
            if self.cfg.get("replace_original") and out.resolve() == src.resolve():
                final = tmp / ("final" + oext)

            if self.cfg.get("no_upscale"):
                img = im
                if (img.size[0], img.size[1]) != (tw, th):
                    img = img.resize((tw, th), Image.LANCZOS)
                img = self._apply_alpha(img, alpha, ofmt)
                self._save_image(img, final, ofmt, im)
            elif need <= 1.0:
                img = im.resize((tw, th), Image.LANCZOS)
                img = self._apply_alpha(img, alpha, ofmt)
                self._save_image(img, final, ofmt, im)
            else:
                engine = self.cfg["engine"]
                max_native = max(ENGINE_SPEC[engine]["scales"])
                if need <= max_native:
                    scale = self._choose_scale(need, engine)
                    self._emit(job, 5, f"{engine} {scale}x")
                    self._engine_to_png(work, tmp / "pass0.png", scale)
                    cur = tmp / "pass0.png"
                else:
                    self._emit(job, 5, f"{engine} 多轮放大到 {need:g}x")
                    cur = work
                    remaining = float(need)
                    i = 0
                    while remaining > 1.0001:
                        s = max_native
                        if s > remaining:
                            s = max([x for x in ENGINE_SPEC[engine]["scales"] if x <= remaining] or [1])
                        if s <= 1:
                            break
                        nxt = tmp / f"pass{i}.png"
                        self._engine_to_png(cur, nxt, s)
                        cur = nxt
                        remaining = remaining / s
                        i += 1
                img = Image.open(cur)
                img.load()
                if (img.size[0], img.size[1]) != (tw, th):
                    img = img.resize((tw, th), Image.LANCZOS)
                img = self._apply_alpha(img, alpha, ofmt)
                self._save_image(img, final, ofmt, im)

            if final != out:
                shutil.move(str(final), str(out))
            job.out = out
            self._after_success(job)
            self._emit(job, 100, out.name)
            return out
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    # ---------- 动图 ----------
    def _gif(self, job: Job):
        src = job.path
        tmp = Path(tempfile.mkdtemp(prefix="aiq_gif_"))
        try:
            im = Image.open(src)
            frames, durations = [], []
            for fr in ImageSequence.Iterator(im):
                frames.append(fr.convert("RGBA"))
                durations.append(max(20, int(fr.info.get("duration", 100))))
            if not frames:
                raise RuntimeError("无法读取动图帧")
            fin = tmp / "in"
            fin.mkdir()
            for i, fr in enumerate(frames):
                fr.save(fin / f"{i + 1:08d}.png", "PNG")

            upscale = bool(self.cfg.get("upscale", True))
            interp = bool(self.cfg.get("interp"))
            frames_dir = fin
            if upscale:
                fup = tmp / "up"
                fup.mkdir()
                self._upscale_frames(job, fin, fup, len(frames), 5, 55)
                frames_dir = fup
            mult = 1
            if interp:
                mult = int(self.cfg.get("interp_scale", 2))
                passes = 2 if mult == 4 else 1
                for i in range(passes):
                    dst = tmp / f"int{i}"
                    dst.mkdir()
                    self._interp_pass(job, frames_dir, dst, 55 + i * 15, 55 + (i + 1) * 15, "插帧")
                    frames_dir = dst

            fmt = self.cfg.get("gif_format", "gif")
            ext = {"gif": ".gif", "apng": ".png", "webp": ".webp",
                   "mp4": ".mp4", "webm": ".webm"}.get(fmt, ".gif")
            out = self._out_path(job, ext, f"_{int(self.cfg.get('scale', 1))}x")
            dst = self._temp_out(out)
            self._emit(job, 72, "合成动图")
            self._assemble_anim(frames_dir, durations, mult, dst, fmt)
            os.replace(dst, out)
            job.out = out
            self._after_success(job)
            self._emit(job, 100, out.name)
            return out
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def _assemble_anim(self, frames_dir: Path, durations: list, mult: int, out: Path, fmt: str):
        files = sorted(frames_dir.glob("*.png"))
        imgs = []
        for p in files:
            im = Image.open(p)
            im.load()
            imgs.append(im.convert("RGBA"))
        if not imgs:
            raise RuntimeError("没有可合成的帧")
        # 仅 GIF 需要：Pillow 会合并完全相同的相邻帧，给重复帧做边角不可见差异
        if fmt.lower() == "gif":
            for i in range(1, len(imgs)):
                if ImageChops.difference(imgs[i - 1].convert("RGB"), imgs[i].convert("RGB")).getbbox() is None:
                    for dx in range(4):
                        for dy in range(4):
                            imgs[i].putpixel((max(0, imgs[i].width - 1 - dx),
                                              max(0, imgs[i].height - 1 - dy)), (255, 0, 255, 255))
        dur = []
        for d in durations:
            dur += [max(20, d // max(1, mult))] * max(1, mult)
        if len(dur) < len(imgs):
            dur += [dur[-1] if dur else 100] * (len(imgs) - len(dur))
        loop = int(self.cfg.get("gif_loop", 0))
        fmt = fmt.lower()
        if fmt in ("gif", "apng", "webp"):
            self._save_pillow_anim(imgs, dur, out, fmt, loop)
        else:
            self._save_anim_video(imgs, dur, out, fmt)

    def _flatten_rgba(self, im: Image.Image, color=(255, 255, 255)) -> Image.Image:
        bg = Image.new("RGBA", im.size, color + (255,))
        bg.alpha_composite(im.convert("RGBA"))
        return bg.convert("RGB")

    def _gif_frame(self, im: Image.Image, colors: int, dither, keep_alpha: bool,
                   palette: Image.Image | None = None) -> Image.Image:
        """把 RGBA 帧量化成 P 帧；keep_alpha 时保留一个透明调色板索引。"""
        im = im.convert("RGBA")
        alpha = im.getchannel("A")
        transparent = keep_alpha and alpha.getextrema()[0] < 255
        if not transparent:
            rgb = im.convert("RGB")
            ncolors = max(2, min(256, colors))
        else:
            ncolors = max(2, min(255, colors - 1))
            rgb = im.convert("RGB")
        if palette is not None:
            p = rgb.quantize(palette=palette, dither=dither)
        else:
            p = rgb.quantize(colors=ncolors, method=Image.MEDIANCUT, dither=dither)
        if transparent:
            pal = list(p.getpalette() or [])
            pal = pal[:3 * ncolors]
            pal += [0, 0, 0]
            p.putpalette(pal)
            p.info["transparency"] = ncolors
            mask = alpha.point(lambda a: 255 if a < 128 else 0)
            p.paste(ncolors, mask=mask)
        return p

    def _save_pillow_anim(self, imgs: list, dur: list, out: Path, fmt: str, loop: int):
        keep_alpha = bool(self.cfg.get("gif_alpha", True))
        level = max(0, min(3, int(self.cfg.get("gif_optimize", 1))))
        quality = max(1, min(100, int(self.cfg.get("gif_quality", 90))))
        opt = level >= 1
        frames = imgs
        if not keep_alpha:
            frames = [self._flatten_rgba(im) for im in imgs]
        if fmt == "apng":
            frames[0].save(out, "PNG", save_all=True, append_images=frames[1:],
                           duration=dur, loop=loop, optimize=opt, disposal=1)
            return
        if fmt == "webp":
            frames[0].save(out, "WEBP", save_all=True, append_images=frames[1:],
                           duration=dur, loop=loop, quality=quality, method=6,
                           minimize_size=opt, allow_mixed=True)
            return

        colors = max(16, min(256, int(self.cfg.get("gif_colors", 256))))
        if level >= 3:
            colors = max(16, int(colors * 0.75))
        dither_name = self.cfg.get("gif_dither", "sierra2_4a")
        if level >= 3 or dither_name == "none":
            dither = Image.Dither.NONE
        elif dither_name == "bayer":
            dither = Image.Dither.FLOYDSTEINBERG
        else:
            dither = Image.Dither.FLOYDSTEINBERG
        loop_opt = bool(self.cfg.get("gif_loop_optimize", True)) and len(imgs) > 1
        base = None
        if loop_opt:
            base = self._gif_frame(frames[0], colors, dither, keep_alpha)
        pal = []
        for im in frames:
            pal.append(self._gif_frame(im, colors, dither, keep_alpha, base))
        pal[0].save(out, "GIF", save_all=True, append_images=pal[1:],
                    duration=dur, loop=loop, optimize=opt, disposal=2)

    def _save_anim_video(self, imgs: list, dur: list, out: Path, fmt: str):
        tmp = Path(tempfile.mkdtemp(prefix="aiq_animvid_"))
        try:
            avg = max(20, sum(dur) // max(1, len(dur)))
            fps = max(1.0, min(60.0, 1000.0 / avg))
            q = max(1, min(100, int(self.cfg.get("gif_quality", 90))))
            crf = max(10, min(40, int(45 - q * 0.35)))
            for i, im in enumerate(imgs, 1):
                if fmt == "mp4":
                    im = self._flatten_rgba(im)
                else:
                    im = im.convert("RGBA")
                im.save(tmp / f"{i:08d}.png", "PNG")
            cmd = [str(FFMPEG), "-hide_banner", "-loglevel", "error", "-y",
                   "-framerate", f"{fps:.6f}", "-i", str(tmp / "%08d.png"),
                   "-an"]
            if fmt == "webm":
                cmd += ["-c:v", "libvpx-vp9", "-crf", str(crf), "-b:v", "0",
                        "-pix_fmt", "yuva420p", "-row-mt", "1"]
            else:
                cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", str(crf),
                        "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
            cmd += [str(out)]
            code, tail = self._run(cmd)
            if code != 0 or not out.exists():
                raise RuntimeError(self._fail_msg(tail, code))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    # ---------- 视频 ----------
    def _trim_args(self):
        start = float(self.cfg.get("trim_start") or 0)
        end = float(self.cfg.get("trim_end") or 0)
        args = []
        if start > 0:
            args += ["-ss", f"{start:.3f}"]
        if end > 0 and end > start:
            args += ["-t", f"{end - start:.3f}"]
        return args

    def _container_for(self, src: Path) -> str:
        fmt = str(self.cfg.get("vfmt", "") or "").lower()
        if fmt == "keep":
            ext = src.suffix.lower().lstrip(".")
            if ext in ("mp4", "mkv", "mov", "webm"):
                return ext
            return "mp4"
        if fmt in ("mp4", "mkv", "mov", "webm"):
            return fmt
        container = str(self.cfg.get("container", "mp4") or "mp4").lower()
        return container if container in ("mp4", "mkv", "mov", "webm") else "mp4"

    def _video(self, job: Job, interpolate: bool, upscale: bool = True) -> Path:
        src = job.path
        info = probe_video(src)
        fps = info["fps"] or 24.0
        dur = info["duration"] or 0
        if self.cfg.get("encoder") == "copy" and self.cfg.get("vfmt", "mp4") not in ("gif", "apng", "webp") and not interpolate:
            return self._remux(job)
        seg = float(self.cfg.get("segment") or 0)
        if str(self.cfg.get("vfmt", "")).lower() in ("gif", "apng", "webp"):
            seg = 0
        if seg > 0 and dur > seg * 1.05:
            return self._video_segments(job, interpolate, upscale, info, seg)
        return self._video_core(job, interpolate, upscale, info)

    def _remux(self, job: Job) -> Path:
        """不重编码：直接换封装，音轨/字幕流原样复制。"""
        src = job.path
        container = self._container_for(src)
        ext = {"mp4": ".mp4", "mkv": ".mkv", "mov": ".mov", "webm": ".webm"}.get(container, ".mp4")
        out = self._out_path(job, ext, "_remux")
        out.parent.mkdir(parents=True, exist_ok=True)
        self._emit(job, 2, "不重编码：直接换封装")
        dst = self._temp_out(out)
        cmd = [str(FFMPEG), "-hide_banner", "-loglevel", "error", "-y"]
        cmd += self._trim_args() + ["-i", str(src), "-map", "0", "-c", "copy"]
        audio = self.cfg.get("audio_codec", "aac")
        if audio == "none":
            cmd += ["-an"]
        if container == "mp4":
            cmd += ["-movflags", "+faststart"]
        cmd += [str(dst)]
        code, tail = self._run(cmd)
        if code != 0 or not dst.exists():
            try:
                if dst.exists():
                    dst.unlink()
            except Exception:
                pass
            raise RuntimeError(self._fail_msg(tail, code))
        os.replace(dst, out)
        job.out = out
        self._after_success(job)
        self._emit(job, 100, out.name)
        return out

    def _video_core(self, job: Job, interpolate: bool, upscale: bool, info: dict) -> Path:
        src = job.path
        fps = info["fps"] or 24.0
        self.sig_log.emit(f"[视频] {src.name}：{info['w']}x{info['h']} {fps:.2f}fps 约 {info['duration']:.1f}s")
        tmp = Path(tempfile.mkdtemp(prefix="aiq_vid_"))
        try:
            fin = tmp / "in"
            fin.mkdir()
            self._emit(job, 2, "拆帧")
            vf = []
            if self.cfg.get("deinterlace"):
                vf.append("yadif")
            reduce = float(self.cfg.get("reduce_fps") or 0)
            base_fps = reduce if reduce > 0 else fps
            if reduce > 0:
                vf.append(f"fps={reduce:g}")
            cmd = [str(FFMPEG), "-hide_banner", "-loglevel", "error", "-y"]
            hw = self.cfg.get("hwdec", "auto")
            if hw and hw != "none":
                cmd += ["-hwaccel", hw]
            cmd += self._trim_args() + ["-i", str(src)]
            if vf:
                cmd += ["-vf", ",".join(vf)]
            cmd += ["-fps_mode", "passthrough", str(fin / "%08d.png")]
            code, tail = self._run(cmd)
            if code != 0:
                raise RuntimeError(self._fail_msg(tail, code))
            total = count_files(fin)
            if total == 0:
                raise RuntimeError("无法从该文件读取视频帧")
            self._emit(job, 8, f"{total} 帧")

            frames_dir = fin
            if upscale and not self.cfg.get("no_upscale"):
                fup = tmp / "up"
                fup.mkdir()
                up_end = 58 if interpolate else 88
                self._upscale_frames(job, fin, fup, total, 8, up_end)
                frames_dir = fup

            mult = 1
            if interpolate:
                mult = int(self.cfg.get("interp_scale", 2))
                passes = 2 if mult == 4 else 1
                int_start = 58 if upscale else 30
                span = (88 - int_start) / passes
                for i in range(passes):
                    dst = tmp / f"interp{i}"
                    dst.mkdir()
                    self._interp_pass(job, frames_dir, dst, int(int_start + i * span),
                                      int(int_start + (i + 1) * span), f"插帧 {i + 1}/{passes}")
                    frames_dir = dst
                if self.cfg.get("scene_protect"):
                    self._scene_protect(fin, frames_dir, mult, int(self.cfg.get("scene_threshold", 35)))

            self._emit(job, 89, "合成视频")
            out_fps = base_fps * mult
            target = float(self.cfg.get("target_fps") or 0)
            final_fps = target if target > 0 and interpolate else out_fps
            fmt = str(self.cfg.get("vfmt", "mp4") or "mp4").lower()
            is_anim = fmt in ("gif", "apng", "webp")
            if is_anim:
                ext = {"gif": ".gif", "apng": ".png", "webp": ".webp"}[fmt]
                out = self._out_path(job, ext, f"_{int(self.cfg.get('scale', 1))}x")
                dst = self._temp_out(out)
                cmd = self._video_anim_cmd(frames_dir, out_fps, final_fps, dst, fmt)
                code, tail = self._run(cmd)
            else:
                ext = ".mp4"
                container = self._container_for(src)
                ext = {"mp4": ".mp4", "mkv": ".mkv", "mov": ".mov", "webm": ".webm"}.get(container, ".mp4")
                out = self._out_path(job, ext, f"_{int(self.cfg.get('scale', 1))}x")
                dst = self._temp_out(out)
                enc = self._encoder_for(container)
                cmd = self._encode_cmd(frames_dir, src, out_fps, final_fps, dst, container, enc)
                code, tail = self._run(cmd)
                if code != 0 and enc in HW_ENCODERS:
                    fb = ENC_FALLBACK.get(self._codec_for_encoder(enc), "libx264")
                    self.sig_log.emit(f"[提示] {enc} 编码失败，自动回退软件编码 {fb}")
                    cmd = self._encode_cmd(frames_dir, src, out_fps, final_fps, dst, container, fb)
                    code, tail = self._run(cmd)
            if code != 0 or not dst.exists():
                try:
                    if dst.exists():
                        dst.unlink()
                except Exception:
                    pass
                raise RuntimeError(self._fail_msg(tail, code))
            os.replace(dst, out)
            job.out = out
            self._after_success(job)
            self._emit(job, 100, out.name)
            return out
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def _codec_for_encoder(self, enc: str) -> str:
        for mapping in ENC_MAP.values():
            for codec, name in mapping.items():
                if name == enc:
                    return codec
        if enc in ("prores_ks", "prores_aw", "prores"):
            return "prores"
        if enc == "libvpx-vp9":
            return "av1"
        return "h264"

    def _encoder_for(self, container: str) -> str:
        enc = str(self.cfg.get("encoder", "libx264") or "libx264")
        if enc == "auto":
            enc = resolve_video_encoder(
                str(self.cfg.get("venc_platform", "auto")),
                str(self.cfg.get("venc_codec", "h264")),
            )
        if container == "webm" and enc not in ("libsvtav1", "av1_nvenc", "av1_qsv", "av1_amf",
                                                "libvpx-vp9", "libvpx"):
            codec = self._codec_for_encoder(enc)
            if codec in ("h264", "hevc"):
                codec = "av1"
            enc = resolve_video_encoder(str(self.cfg.get("venc_platform", "auto")), codec)
            if enc not in ("libsvtav1", "av1_nvenc", "av1_qsv", "av1_amf", "libvpx-vp9", "libvpx"):
                enc = "libsvtav1"
            self.sig_log.emit(f"[提示] WEBM 容器不支持该编码器，已自动改用 AV1（{enc}）")
        return enc

    def _video_anim_cmd(self, frames_dir: Path, out_fps: float, final_fps: float,
                        out: Path, fmt: str) -> list:
        alpha = bool(self.cfg.get("gif_alpha", True))
        level = max(0, min(3, int(self.cfg.get("gif_optimize", 1))))
        q = max(1, min(100, int(self.cfg.get("gif_quality", 90))))
        loop = int(self.cfg.get("gif_loop", 0))
        cmd = [str(FFMPEG), "-hide_banner", "-loglevel", "error", "-y",
               "-framerate", f"{out_fps:.3f}", "-i", str(frames_dir / "%08d.png"),
               "-r", f"{final_fps:.3f}"]
        if fmt == "gif":
            colors = max(16, min(256, int(self.cfg.get("gif_colors", 256))))
            if level >= 3:
                colors = max(16, int(colors * 0.75))
            stats = "full" if level == 0 else "diff"
            dither = {"none": "none", "bayer": "bayer:bayer_scale=5"}.get(
                self.cfg.get("gif_dither"), "sierra2_4a")
            if level >= 3:
                dither = "none"
            pg = f"palettegen=max_colors={colors}:stats_mode={stats}"
            pu = f"paletteuse=dither={dither}"
            if alpha:
                pg += ":reserve_transparent=1"
                pu += ":alpha_threshold=128"
            cmd += ["-filter_complex", f"[0:v]split[a][b];[a]{pg}[p];[b][p]{pu}",
                    "-loop", str(loop), "-an", str(out)]
        elif fmt == "apng":
            cmd += ["-c:v", "apng", "-pix_fmt", "rgba" if alpha else "rgb24",
                    "-plays", str(loop), "-f", "apng", "-an", str(out)]
        else:
            cmd += ["-c:v", "libwebp_anim", "-lossless", "0", "-q:v", str(q),
                    "-loop", str(loop), "-pix_fmt", "rgba", "-an", str(out)]
        return cmd

    def _encode_cmd(self, frames_dir: Path, src: Path, out_fps: float, final_fps: float, out: Path, container: str, enc: str | None = None) -> list:
        enc = enc or self.cfg.get("encoder", "libx264")
        if enc == "auto":
            enc = resolve_video_encoder(str(self.cfg.get("venc_platform", "auto")),
                                        str(self.cfg.get("venc_codec", "h264")))
        crf = int(self.cfg.get("crf", 18))
        preset = self.cfg.get("preset", "medium")
        pix = self.cfg.get("pix_fmt", "yuv420p")
        bit_depth = int(self.cfg.get("bit_depth", 8) or 8)
        tune = str(self.cfg.get("tune", "none") or "none")
        speed = bool(self.cfg.get("speed_boost"))
        cmd = [str(FFMPEG), "-hide_banner", "-loglevel", "error", "-y",
               "-framerate", f"{out_fps:.3f}", "-i", str(frames_dir / "%08d.png")]
        cmd += self._trim_args() + ["-i", str(src)]
        cmd += ["-r", f"{final_fps:.3f}"]
        cmd += ["-map", "0:v:0", "-map", "1:a:0?"]
        if self.cfg.get("keep_subs") and container in ("mkv", "mp4", "mov"):
            cmd += ["-map", "1:s:0?"]
            cmd += ["-c:s", "copy" if container == "mkv" else "mov_text"]
        if self.cfg.get("keep_chapters", True) and container in ("mkv", "mp4", "mov"):
            cmd += ["-map_chapters", "1"]
        elif container in ("mkv", "mp4", "mov"):
            cmd += ["-map_chapters", "-1"]
        try:
            first = next(iter(sorted(frames_dir.glob("*.png"))), None)
            if first is not None:
                with Image.open(first) as fr:
                    w, h = fr.size
                if w % 2 or h % 2:
                    cmd += ["-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2"]
        except Exception:
            pass
        if bit_depth == 10:
            if enc in ("libx264", "h264_nvenc", "h264_amf", "h264_qsv"):
                self.sig_log.emit("[提示] H.264 不支持 10-bit，已按 8-bit 输出")
                bit_depth = 8
            elif enc in ("libx265", "libsvtav1", "libvpx-vp9"):
                pix = "yuv420p10le"
            elif enc in ("hevc_nvenc", "av1_nvenc", "hevc_amf", "av1_amf", "hevc_qsv", "av1_qsv"):
                pix = "p010le"
            elif enc.startswith("prores"):
                pix = "yuv422p10le"
        vargs = ["-c:v", enc]
        qmode = self.cfg.get("quality_mode", "crf")
        vbr = str(self.cfg.get("vbitrate", "6000k"))
        if enc in ("libx264", "libx265"):
            vargs += ["-preset", "veryfast" if speed else preset]
            if tune != "none":
                vargs += ["-tune", tune]
            if qmode == "bitrate":
                vargs += ["-b:v", vbr]
            else:
                vargs += ["-crf", str(crf)]
            if enc == "libx265" and container == "mp4":
                vargs += ["-tag:v", "hvc1"]
        elif enc in ("h264_nvenc", "hevc_nvenc", "av1_nvenc"):
            nv = "p2" if speed else "p5"
            vargs += ["-preset", nv, "-rc", "vbr"]
            if qmode == "bitrate":
                vargs += ["-b:v", vbr]
            else:
                vargs += ["-cq", str(crf), "-b:v", "0"]
            if enc in ("hevc_nvenc", "av1_nvenc") and container == "mp4":
                vargs += ["-tag:v", "hvc1" if enc == "hevc_nvenc" else "av01"]
        elif enc in ("h264_amf", "hevc_amf", "av1_amf"):
            vargs += ["-quality", "speed" if speed else "quality"]
            if qmode == "bitrate":
                vargs += ["-rc", "cbr", "-b:v", vbr]
            else:
                vargs += ["-rc", "cqp", "-qp_i", str(crf), "-qp_p", str(crf)]
        elif enc in ("h264_qsv", "hevc_qsv", "av1_qsv"):
            vargs += ["-preset", "veryfast" if speed else "medium"]
            if qmode == "bitrate":
                vargs += ["-b:v", vbr]
            else:
                vargs += ["-global_quality", str(crf)]
            if enc in ("hevc_qsv", "av1_qsv") and container == "mp4":
                vargs += ["-tag:v", "hvc1" if enc == "hevc_qsv" else "av01"]
        elif enc == "libsvtav1":
            av1p = "10" if speed else str(min(13, max(0, int(self.cfg.get("av1_preset", 6)))))
            vargs += ["-preset", av1p, "-crf", str(crf)]
            if qmode == "bitrate":
                vargs += ["-b:v", vbr]
        elif enc == "libvpx-vp9":
            vargs += ["-row-mt", "1", "-crf", str(crf), "-b:v", "0" if qmode != "bitrate" else vbr]
        elif enc == "prores_ks":
            vargs += ["-profile:v", "3"]
            if pix not in ("yuv422p10le",):
                pix = "yuv422p10le" if bit_depth == 10 else "yuv422p"
        elif enc == "copy":
            vargs = ["-c:v", "copy"]
        gop = int(self.cfg.get("gop", 0) or 0)
        bframes = int(self.cfg.get("bframes", 0) or 0)
        if gop > 0 and enc not in ("copy", "prores_ks"):
            vargs += ["-g", str(gop)]
        if bframes > 0 and enc in ("libx264", "libx265", "h264_nvenc", "hevc_nvenc", "av1_nvenc",
                                   "h264_amf", "hevc_amf", "av1_amf", "h264_qsv", "hevc_qsv", "av1_qsv"):
            vargs += ["-bf", str(bframes)]
        if enc != "copy":
            vargs += ["-pix_fmt", pix]
        if not self.cfg.get("color_auto", True):
            vargs += ["-color_range", self.cfg.get("color_range", "tv"),
                      "-colorspace", self.cfg.get("colorspace", "bt709"),
                      "-color_trc", self.cfg.get("color_transfer", "bt709"),
                      "-color_primaries", self.cfg.get("color_primaries", "bt709")]
        cmd += vargs
        audio = self.cfg.get("audio_codec", "aac")
        if container == "webm" and audio in ("aac", "opus"):
            audio = "libopus"
        elif audio == "opus":
            audio = "libopus"
        if audio == "none":
            cmd += ["-an"]
        elif audio == "copy":
            cmd += ["-c:a", "copy"]
        else:
            cmd += ["-c:a", audio, "-b:a", str(self.cfg.get("audio_bitrate", "192k"))]
            if self.cfg.get("audio_denoise"):
                cmd += ["-af", "afftdn"]
        if not self.cfg.get("keep_subs"):
            cmd += ["-shortest"]
        extra = (self.cfg.get("extra_args") or "").strip()
        if extra:
            import shlex
            cmd += shlex.split(extra, posix=False)
        if container == "mp4":
            cmd += ["-movflags", "+faststart"]
        cmd += [str(out)]
        return cmd

    def _video_segments(self, job: Job, interpolate: bool, upscale: bool, info: dict, seg: float) -> Path:
        src = job.path
        start = float(self.cfg.get("trim_start") or 0)
        end = float(self.cfg.get("trim_end") or 0) or info["duration"]
        total = max(0.1, end - start)
        parts = []
        tmp = Path(tempfile.mkdtemp(prefix="aiq_seg_"))
        old_out = self.outdir
        self.outdir = tmp
        try:
            n = int(total // seg) + (1 if total % seg > 0.05 else 0)
            for i in range(n):
                s = start + i * seg
                e = min(end, s + seg)
                cfg2 = dict(self.cfg)
                cfg2["trim_start"] = s
                cfg2["trim_end"] = e
                cfg2["rename_suffix"] = f"_part{i + 1}"
                cfg2["rename_index"] = False
                cfg2["replace_original"] = False
                cfg2["delete_source"] = False
                sub = Job(-1, src)
                old = self.cfg
                self.cfg = cfg2
                try:
                    part = self._video_core(sub, interpolate, upscale, info)
                finally:
                    self.cfg = old
                parts.append(part)
            self.outdir = old_out
            ext = parts[0].suffix
            out = self._out_path(job, ext, f"_{int(self.cfg.get('scale', 1))}x")
            target = self._temp_out(out)
            lst = tmp / "list.txt"
            lst.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts), encoding="utf-8")
            cmd = [str(FFMPEG), "-hide_banner", "-loglevel", "error", "-y",
                   "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(target)]
            code, tail = self._run(cmd)
            if code != 0 or not target.exists():
                try:
                    if target.exists():
                        target.unlink()
                except Exception:
                    pass
                raise RuntimeError(self._fail_msg(tail, code))
            os.replace(target, out)
            for p in parts:
                try:
                    os.remove(p)
                except Exception:
                    pass
            job.out = out
            self._after_success(job)
            self._emit(job, 100, out.name)
            return out
        finally:
            self.outdir = old_out
            shutil.rmtree(tmp, ignore_errors=True)

    def _scene_protect(self, src_dir: Path, dst_dir: Path, mult: int, threshold: int):
        files = sorted(src_dir.glob("*.png"))
        outs = sorted(dst_dir.glob("*.png"))
        prev = None
        for i, p in enumerate(files):
            im = Image.open(p).convert("L").resize((32, 32))
            cur = list(im.getdata())
            if prev is not None:
                diff = sum(abs(a - b) for a, b in zip(cur, prev)) / len(cur)
                if diff > threshold:
                    idx = (i * mult) - (mult - 1)
                    for k in range(mult - 1):
                        j = idx + k
                        if 0 <= j < len(outs):
                            src_im = Image.open(p)
                            with Image.open(outs[j]) as dst_im:
                                size, mode = dst_im.size, dst_im.mode
                            if src_im.size != size:
                                src_im = src_im.resize(size, Image.LANCZOS)
                            src_im.convert(mode).save(outs[j])
            prev = cur

    def _upscale_frames(self, job, in_dir: Path, out_dir: Path, total: int, p0: int, p1: int):
        if self.cfg["engine"] == "Anime4K":
            self._anime4k_batch(job, in_dir, out_dir, total, p0, p1)
            return
        if self._native4_workaround():
            self._upscale_frames_native4(job, in_dir, out_dir, total, p0, p1)
            return
        cmd, cwd = build_image_cmd(self.cfg, in_dir, out_dir, "png")
        tick = self._ticker(job, out_dir, total, p0, p1, "超分")
        code, tail = self._run(cmd, cwd, tick)
        if code != 0 or count_files(out_dir) < total:
            raise RuntimeError(self._fail_msg(tail, code))

    def _upscale_frames_native4(self, job, in_dir: Path, out_dir: Path, total: int, p0: int, p1: int):
        """逐批原生 4x 超分后缩到目标倍数，避免 Real-ESRGAN 的 2x/3x 拼图 bug。"""
        files = sorted(in_dir.glob("*.png"))
        if not files:
            raise RuntimeError("没有可超分的视频帧")
        total = len(files)
        scale = int(self.cfg.get("scale", 2))
        batch_size = 8
        tmp = Path(tempfile.mkdtemp(prefix="aiq_up4_"))
        try:
            for pos in range(0, len(files), batch_size):
                self._checkpoint()
                part = files[pos:pos + batch_size]
                bin_dir = tmp / "in"
                up_dir = tmp / "up"
                shutil.rmtree(bin_dir, ignore_errors=True)
                shutil.rmtree(up_dir, ignore_errors=True)
                bin_dir.mkdir()
                up_dir.mkdir()
                for p in part:
                    dst = bin_dir / p.name
                    try:
                        os.link(p, dst)
                    except Exception:
                        shutil.copyfile(p, dst)
                cfg4 = dict(self.cfg)
                cfg4["scale"] = 4
                cmd, cwd = build_image_cmd(cfg4, bin_dir, up_dir, "png")
                code, tail = self._run(cmd, cwd)
                if code != 0 or count_files(up_dir) < len(part):
                    raise RuntimeError(self._fail_msg(tail, code))
                for p in part:
                    src4 = up_dir / p.name
                    if not src4.exists():
                        raise RuntimeError(f"超分帧缺失：{p.name}")
                    with Image.open(src4) as im:
                        im.load()
                        tw = max(1, int(round(im.width * scale / 4)))
                        th = max(1, int(round(im.height * scale / 4)))
                        im.resize((tw, th), Image.LANCZOS).save(out_dir / p.name, "PNG")
                done = min(total, pos + len(part))
                pct = p0 + (p1 - p0) * done / total
                self._emit(job, int(pct), f"超分 {done}/{total}")
                self.sig_eta.emit(self._eta_text(job))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def _anime4k_batch(self, job, in_dir: Path, out_dir: Path, total: int, p0: int, p1: int):
        files = sorted(in_dir.glob("*.png"))
        chunk_size = int(ENGINE_SPEC["Anime4K"].get("batch", 40))
        spec = ENGINE_SPEC["Anime4K"]
        exe = ENGINES / spec["exe"]
        proc = self.cfg.get("anime_proc", "auto")
        done = 0
        for i in range(0, len(files), chunk_size):
            part = files[i:i + chunk_size]
            ins, outs = [], []
            for p in part:
                ins += ["-i", str(p)]
                outs += ["-o", str(out_dir / p.name)]
            cmd = ([str(exe)] + ins + outs +
                   ["-f", str(self.cfg["scale"]), "-p", proc, "-d", "0", "-m", self.cfg["model"]])
            code, tail = self._run(cmd, exe.parent)
            if code != 0 and proc != "auto":
                self.sig_log.emit("[提示] Anime4K CUDA 不可用，自动改用 auto 处理器")
                cmd = ([str(exe)] + ins + outs +
                       ["-f", str(self.cfg["scale"]), "-p", "auto", "-d", "0", "-m", self.cfg["model"]])
                code, tail = self._run(cmd, exe.parent)
            if code != 0:
                raise RuntimeError(self._fail_msg(tail, code))
            done += len(part)
            pct = p0 + (p1 - p0) * min(1.0, done / max(1, total))
            self._emit(job, int(pct), f"超分 {done}/{total}")

    def _interp_pass(self, job, src_dir: Path, dst_dir: Path, p0: int, p1: int, label: str):
        spec = INTERP_SPEC[self.cfg.get("interp_engine", "RIFE")]
        exe = ENGINES / spec["exe"]
        cmd = [str(exe), "-i", str(src_dir), "-o", str(dst_dir),
               "-m", self.cfg.get("interp_model", "rife-v4.6"),
               "-g", str(self.cfg.get("gpu", "0")), "-f", "%08d.png"]
        expected = count_files(src_dir) * 2
        tick = self._ticker(job, dst_dir, expected, p0, p1, label)
        code, tail = self._run(cmd, exe.parent, tick)
        if code != 0 or count_files(dst_dir) == 0:
            raise RuntimeError(self._fail_msg(tail, code))
        files = sorted(dst_dir.glob("*.png"))
        if len(files) < expected:
            last = files[-1]
            for k in range(len(files) + 1, expected + 1):
                dst = dst_dir / f"{k:08d}.png"
                shutil.copyfile(last, dst)
                if self.mode == "gif":
                    # GIF 编码会把完全相同的相邻帧合并，这里给末帧一个边角 4x4 的色块差异
                    im = Image.open(dst).convert("RGBA")
                    for dx in range(4):
                        for dy in range(4):
                            x = max(0, im.width - 1 - dx)
                            y = max(0, im.height - 1 - dy)
                            im.putpixel((x, y), (255, 0, 255, 255))
                    im.save(dst, "PNG")

    def _ticker(self, job, outdir: Path, expected: int, p0: int, p1: int, label: str):
        def tick():
            n = count_files(outdir)
            pct = p0 + (p1 - p0) * min(1.0, n / max(1, expected))
            self._emit(job, int(pct), f"{label} {n}/{expected}")
            if n % 12 == 0:
                self.sig_eta.emit(self._eta_text(job))
        return tick


# ---------------------------------------------------------------- 对比窗口
class CompareView(QWidget):
    """可拖动分割线的前后对比视图，滚轮缩放。"""

    def __init__(self, a: Path, b: Path):
        super().__init__()
        self.pm_a = QPixmap(str(a))
        self.pm_b = QPixmap(str(b))
        self.split = 0.5
        self.zoom = 1.0
        self.dragging = False
        self.setMinimumSize(700, 460)
        self.setMouseTracking(True)

    def _target_rect(self):
        if self.pm_a.isNull():
            return QRect(0, 0, self.width(), self.height())
        w = self.pm_a.width() * self.zoom
        h = self.pm_a.height() * self.zoom
        x = (self.width() - w) / 2
        y = (self.height() - h) / 2
        return QRect(int(x), int(y), int(w), int(h))

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#12141a"))
        r = self._target_rect()
        p.drawPixmap(r, self.pm_a)
        cut = int(r.left() + r.width() * self.split)
        p.save()
        p.setClipRect(cut, 0, self.width() - cut, self.height())
        p.drawPixmap(r, self.pm_b)
        p.restore()
        pen = QPen(QColor("#3b82f6"), 2)
        p.setPen(pen)
        p.drawLine(cut, r.top(), cut, r.bottom())
        p.setPen(QColor("#ffffff"))
        p.drawLine(cut - 1, r.top(), cut - 1, r.bottom())

    def mousePressEvent(self, e):
        cut = self._target_rect().left() + self._target_rect().width() * self.split
        self.dragging = abs(e.position().x() - cut) < 24
        if self.dragging:
            self.update()

    def mouseMoveEvent(self, e):
        if self.dragging:
            r = self._target_rect()
            self.split = max(0.0, min(1.0, (e.position().x() - r.left()) / max(1, r.width())))
            self.update()

    def mouseReleaseEvent(self, e):
        self.dragging = False

    def wheelEvent(self, e):
        delta = 1.1 if e.angleDelta().y() > 0 else 0.9
        self.zoom = max(0.2, min(6.0, self.zoom * delta))
        self.update()


class CompareDialog(QDialog):
    def __init__(self, a: Path, b: Path, parent=None):
        super().__init__(parent)
        self.setWindowTitle("效果对比（拖动中间分割线）")
        self.resize(1120, 700)
        lay = QVBoxLayout(self)
        head = QHBoxLayout()
        t1 = QLabel("原图")
        t2 = QLabel("处理结果")
        for t in (t1, t2):
            t.setStyleSheet("font-weight:600; color:#9fb3c8;")
        head.addWidget(t1)
        head.addStretch()
        head.addWidget(t2)
        lay.addLayout(head)
        lay.addWidget(CompareView(a, b), 1)
        tip = QLabel("滚轮缩放 · 拖动蓝色分割线对比 · 关闭窗口返回")
        tip.setStyleSheet("color:#7f8b9c;")
        lay.addWidget(tip)


class AnalyzeWorker(QThread):
    done = Signal(dict)
    failed = Signal(str)

    def __init__(self, path: Path, samples: int = 5):
        super().__init__()
        self.path = path
        self.samples = samples

    def run(self):
        try:
            try:
                from . import analysis
            except ImportError:
                import analysis
            self.done.emit(analysis.analyze_file(self.path, self.samples, FFMPEG))
        except Exception as e:
            self.failed.emit(str(e))


class AnalyzeDialog(QDialog):
    """画面分析：给清晰度/噪点/重复帧打分，并推荐一套可直接套用的参数。"""

    def __init__(self, path: Path | None, apply_cb, parent=None):
        super().__init__(parent)
        self.setWindowTitle("画面分析 / 推荐参数")
        self.resize(760, 640)
        self.apply_cb = apply_cb
        self.worker = None
        self.result = None
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.path_edit = QLineEdit(str(path or ""))
        self.path_edit.setPlaceholderText("选择一个图片 / 动图 / 视频")
        btn = QPushButton("选择文件")
        btn.clicked.connect(self._browse)
        top.addWidget(self.path_edit, 1)
        top.addWidget(btn)
        lay.addLayout(top)
        row = QHBoxLayout()
        row.addWidget(QLabel("抽样帧数"))
        self.samples = QSpinBox()
        self.samples.setRange(1, 30)
        self.samples.setValue(5)
        row.addWidget(self.samples)
        self.btn_run = QPushButton("开始分析")
        self.btn_run.setObjectName("primary")
        self.btn_run.clicked.connect(self.run)
        row.addWidget(self.btn_run)
        row.addStretch()
        lay.addLayout(row)
        self.report = QTextBrowser()
        self.report.setOpenExternalLinks(False)
        self.report.setStyleSheet("QTextBrowser{background:#12151c;border:1px solid #262c36;border-radius:8px;padding:10px;}")
        lay.addWidget(self.report, 1)
        btns = QHBoxLayout()
        btns.addStretch()
        self.btn_apply = QPushButton("应用推荐参数")
        self.btn_apply.setEnabled(False)
        self.btn_apply.clicked.connect(self._apply)
        close = QPushButton("关闭")
        close.clicked.connect(self.reject)
        btns.addWidget(self.btn_apply)
        btns.addWidget(close)
        lay.addLayout(btns)

    def _browse(self):
        title = "选择要分析的素材"
        media_filter = ("媒体文件 (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff *.avif *.gif *.apng "
                        "*.mp4 *.mkv *.mov *.webm *.avi *.flv *.ts);;所有文件 (*.*)")
        try:
            from desktop import i18n
            title = i18n.t(title)
            media_filter = i18n.t(media_filter)
        except Exception:
            pass
        p, _ = QFileDialog.getOpenFileName(self, title, "", media_filter)
        if p:
            self.path_edit.setText(p)

    def run(self):
        p = Path(self.path_edit.text().strip())
        if not p.is_file():
            QMessageBox.warning(self, "画面分析", "文件不存在，请重新选择。")
            return
        self.btn_run.setEnabled(False)
        self.btn_apply.setEnabled(False)
        self.report.setHtml("<p style='color:#9fb3c8'>正在抽样分析，视频需要几秒钟…</p>")
        self.worker = AnalyzeWorker(p, self.samples.value())
        self.worker.done.connect(self._show)
        self.worker.failed.connect(self._fail)
        self.worker.start()

    def _fail(self, msg):
        self.btn_run.setEnabled(True)
        self.report.setHtml(f"<p style='color:#f87171'>分析失败：{msg}</p>")

    def _show(self, r: dict):
        self.result = r
        self.btn_run.setEnabled(True)
        self.btn_apply.setEnabled(True)
        rec = r.get("recommend") or {}
        kind = {"image": "图片", "gif": "动图", "video": "视频"}.get(r.get("kind"), "")
        rows = [
            ("尺寸", f"{r.get('width', 0)} × {r.get('height', 0)}"),
            ("平均亮度", r.get("brightness", "-")),
            ("对比度", r.get("contrast", "-")),
            ("清晰度", f"{r.get('sharpness', '-')}（{rec.get('sharpness_level', '-')}）"),
            ("噪点估计", r.get("noise", "-")),
        ]
        if r.get("kind") == "gif":
            rows += [("帧数", r.get("frames", 0)), ("重复帧", r.get("duplicate_frames", 0))]
        if r.get("kind") == "video":
            rows += [("时长", f"{r.get('duration', 0)} 秒"), ("帧率", f"{r.get('fps', 0)} fps"),
                     ("场景切换", r.get("scene_changes", 0))]
        if r.get("alpha_coverage") is not None:
            rows.append(("透明覆盖", f"{r.get('alpha_coverage')}%"))
        body = "".join(f"<tr><td style='color:#8b98a8;padding:6px 0'>{k}</td><td style='color:#e6e9ee'>{v}</td></tr>" for k, v in rows)
        self.report.setHtml(
            f"<h3 style='color:#fff'>{r.get('name','')}</h3>"
            f"<p style='color:#7f8b9c'>{kind} · 抽样 {r.get('samples', self.samples.value())} 帧</p>"
            f"<table width='100%'>{body}</table>"
            f"<div style='margin-top:14px;padding:14px;background:#16241f;border:1px solid #2b4a3f;border-radius:8px'>"
            f"<b style='color:#7dd3b0'>推荐：{rec.get('preset','')}</b><br>"
            f"<span style='color:#9fb3c8'>{rec.get('reason','')}</span></div>"
        )

    def _apply(self):
        if self.result and self.apply_cb:
            self.apply_cb(self.result.get("recommend") or {})
            self.accept()


class SettingsDialog(QDialog):
    def __init__(self, cfg: dict, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.setWindowTitle("设置")
        self.resize(720, 640)
        tabs = QTabWidget(self)
        root = QVBoxLayout(self)
        root.addWidget(tabs, 1)
        btns = QHBoxLayout()
        btns.addStretch()
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("保存")
        ok.setObjectName("primary")
        ok.clicked.connect(self._save)
        btns.addWidget(cancel)
        btns.addWidget(ok)
        root.addLayout(btns)

        tabs.addTab(self._tab_general(), "通用")
        tabs.addTab(self._tab_image(), "图片")
        tabs.addTab(self._tab_video(), "视频")
        tabs.addTab(self._tab_gif(), "动图")
        tabs.addTab(self._tab_engine(), "引擎")
        tabs.addTab(self._tab_tools(), "工具")

        for c in self.findChildren(QComboBox):
            c.setMaximumWidth(330)
        for s in self.findChildren(QSpinBox):
            s.setMaximumWidth(170)
        for d in self.findChildren(QDoubleSpinBox):
            d.setMaximumWidth(150)
        for e in self.findChildren(QLineEdit):
            e.setMaximumWidth(470)

    # ---------- 控件助手 ----------
    def _combo(self, items, key, default=None):
        c = QComboBox()
        for label, val in items:
            c.addItem(label, val)
        idx = c.findData(self.cfg.get(key, default))
        c.setCurrentIndex(max(0, idx))
        return c

    def _check(self, text, key):
        c = QCheckBox(text)
        c.setChecked(bool(self.cfg.get(key, False)))
        return c

    def _spin(self, lo, hi, key, suffix=""):
        s = QSpinBox()
        s.setRange(lo, hi)
        s.setValue(int(self.cfg.get(key, lo)))
        if suffix:
            s.setSuffix(suffix)
        return s

    def _path_row(self, key, title):
        e = QLineEdit(str(self.cfg.get(key, "")))
        e.setMinimumWidth(320)
        b = QPushButton("选择")
        b.setFixedWidth(56)
        def pick():
            d = QFileDialog.getExistingDirectory(self, title, e.text())
            if d:
                e.setText(d)
        b.clicked.connect(pick)
        row = QHBoxLayout()
        row.addWidget(e, 1)
        row.addWidget(b)
        return e, row

    def _form_tab(self):
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(12, 10, 12, 10)
        form = QFormLayout()
        form.setSpacing(9)
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        lay.addLayout(form)
        lay.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(inner)
        return scroll, form

    # ---------- 通用 ----------
    def _tab_general(self):
        w, form = self._form_tab()
        self.outdir, row = self._path_row("outdir", "默认输出目录")
        form.addRow("默认输出目录", row)
        self.open_after = self._check("全部完成后打开输出目录", "open_after")
        self.shutdown_after = self._check("全部完成后关机（60 秒倒计时）", "shutdown_after")
        self.finish_sound = self._check("完成时提示音", "finish_sound")
        self.summary_popup = self._check("完成时弹出总结", "summary_popup")
        self.retry = self._spin(0, 10, "retry", " 次")
        self.skip_failed = self._check("失败后继续处理其它文件", "skip_failed")
        self.overwrite = self._check("覆盖已存在的输出文件", "overwrite")
        self.delete_source = self._check("成功后删除源文件（会二次确认）", "delete_source")
        self.replace_original = self._check("用结果替换原文件（会二次确认）", "replace_original")
        self.theme = self._combo([("深色", "dark"), ("浅色", "light")], "theme", "dark")
        self.font_size = self._spin(10, 18, "font_size")
        self.log_file = self._check("把日志写入文件", "log_file")
        self.remember_size = self._check("记住窗口大小", "remember_size")
        self.tray = self._check("关闭时最小化到托盘", "tray")
        self.restore_queue = self._check("启动时恢复上次文件列表（含完成状态）", "auto_restore_queue")
        self.auto_resume = self._check("关闭后保留未完成任务，下次启动自动继续", "auto_resume_active")
        self.reprocess = self._check("重新处理已完成的项目", "reprocess")
        self.auto_clear = self._check("全部成功后自动清空列表", "auto_clear")
        self.param_memory = self._combo(
            [("沿用上次选择（推荐）", "remember"), ("每次恢复作者默认（画质参数）", "default")],
            "param_memory", "remember")
        self.param_memory.setToolTip(
            "沿用上次选择：编码平台、输出格式、插帧等画质参数保持上次的选法。\n"
            "每次恢复作者默认：启动时把画质参数重置为作者默认（编码平台=自动），"
            "但不会改输出目录、主题、托盘和窗口大小。"
        )
        self.font_family = QFontComboBox()
        self.font_family.setCurrentFont(QFont(str(self.cfg.get("font_family", "Microsoft YaHei UI"))))
        for x in (self.open_after, self.shutdown_after, self.finish_sound, self.summary_popup,
                  self.skip_failed, self.overwrite, self.delete_source, self.replace_original,
                  self.log_file, self.remember_size, self.tray, self.restore_queue,
                  self.auto_resume, self.reprocess, self.auto_clear):
            form.addRow("", x)
        form.addRow("失败重试", self.retry)
        form.addRow("参数记忆", self.param_memory)
        form.addRow("主题", self.theme)
        form.addRow("全局字号", self.font_size)
        form.addRow("界面字体", self.font_family)
        return w

    # ---------- 图片 ----------
    def _tab_image(self):
        w, form = self._form_tab()
        self.fmt = self._combo([("保持原格式", "keep"), ("PNG 无损", "png"), ("JPG", "jpg"), ("WEBP", "webp"),
                                ("BMP", "bmp"), ("TIFF", "tiff"), ("AVIF", "avif")], "fmt", "keep")
        self.quality = self._spin(1, 100, "quality")
        self.keep_icc = self._check("保留源图片 ICC 色彩配置", "keep_icc")
        self.convert_srgb = self._check("无 ICC 时统一转换到 sRGB", "convert_srgb")
        self.alpha_clarity = self._check("透明通道锐化（Alpha clarity）", "alpha_clarity")
        self.skip_small = self._spin(0, 16384, "skip_small_px", " px")
        self.exif_rotate = self._check("按 EXIF 方向自动旋转", "exif_rotate")
        self.keep_alpha = self._check("保留透明通道", "keep_alpha")
        self.pre_downscale = self._check("超大图先降采样再放大", "pre_downscale")
        self.pre_px = self._spin(2048, 16384, "pre_downscale_px", " px")
        form.addRow("默认输出格式", self.fmt)
        form.addRow("图片质量（JPG/WEBP）", self.quality)
        for x in (self.keep_icc, self.convert_srgb, self.alpha_clarity, self.exif_rotate, self.keep_alpha, self.pre_downscale):
            form.addRow("", x)
        form.addRow("小于该尺寸则跳过（0 关闭）", self.skip_small)
        form.addRow("预降采样阈值", self.pre_px)
        tip = QLabel("8 倍 / 16 倍：waifu2x 原生支持；其它引擎自动多轮放大后精确缩放。\n自定义分辨率在图片页勾选后按目标像素输出。")
        tip.setStyleSheet("color:#8b98a8;")
        form.addRow("", tip)
        return w

    # ---------- 视频 ----------
    def _tab_video(self):
        w, form = self._form_tab()
        self.container = self._combo([("MP4", "mp4"), ("MKV", "mkv"), ("MOV", "mov"), ("WEBM", "webm")], "container", "mp4")
        self.venc_platform = self._combo(ENC_PLATFORM_ITEMS, "venc_platform", "auto")
        self.venc_codec = self._combo(ENC_CODEC_ITEMS, "venc_codec", "h264")
        self.encoder = self._combo([
            ("自动（按平台选择）", "auto"),
            ("H.264 软件 (libx264)", "libx264"),
            ("H.265 软件 (libx265)", "libx265"),
            ("AV1 软件 (SVT-AV1)", "libsvtav1"),
            ("VP9 软件 (libvpx-vp9)", "libvpx-vp9"),
            ("H.264 NVIDIA (NVENC)", "h264_nvenc"),
            ("H.265 NVIDIA (NVENC)", "hevc_nvenc"),
            ("AV1 NVIDIA (NVENC)", "av1_nvenc"),
            ("H.264 AMD (AMF)", "h264_amf"),
            ("H.265 AMD (AMF)", "hevc_amf"),
            ("AV1 AMD (AMF)", "av1_amf"),
            ("H.264 Intel (QSV)", "h264_qsv"),
            ("H.265 Intel (QSV)", "hevc_qsv"),
            ("AV1 Intel (QSV)", "av1_qsv"),
            ("ProRes (prores_ks)", "prores_ks"),
            ("不重编码 (copy)", "copy"),
        ], "encoder", "libx264")
        self.bit_depth = self._combo([("8-bit", 8), ("10-bit", 10)], "bit_depth", 8)
        self.preset = self._combo([("ultrafast", "ultrafast"), ("veryfast", "veryfast"), ("fast", "fast"),
                                   ("medium", "medium"), ("slow", "slow"), ("slower", "slower"),
                                   ("veryslow", "veryslow")], "preset", "medium")
        self.tune = self._combo([("无", "none"), ("电影 film", "film"), ("动画 animation", "animation"),
                                 ("颗粒 grain", "grain")], "tune", "none")
        self.quality_mode = self._combo([("CRF 质量", "crf"), ("固定码率", "bitrate")], "quality_mode", "crf")
        self.crf_s = self._spin(10, 40, "crf")
        self.vbitrate = QLineEdit(str(self.cfg.get("vbitrate", "6000k")))
        self.audio_codec = self._combo([("AAC", "aac"), ("Opus（WEBM 推荐）", "opus"),
                                        ("直接复制", "copy"), ("移除音轨", "none")], "audio_codec", "aac")
        self.audio_bitrate = QLineEdit(str(self.cfg.get("audio_bitrate", "192k")))
        self.audio_denoise = self._check("音频降噪（afftdn，需重编码音频）", "audio_denoise")
        self.keep_subs = self._check("保留字幕（MKV / MP4 / MOV）", "keep_subs")
        self.keep_chapters = self._check("保留章节（MKV / MP4）", "keep_chapters")
        self.gop = self._spin(0, 600, "gop", " 帧（0=自动）")
        self.bframes = self._spin(0, 8, "bframes", " 帧（0=自动）")
        self.speed_boost = self._check("Speed Boost 快速编码（优先速度，画质略降）", "speed_boost")
        self.hwdec = self._combo([("自动", "auto"), ("DXVA2", "dxva2"), ("D3D11VA", "d3d11va"), ("关闭", "none")], "hwdec", "auto")
        self.deinterlace = self._check("去隔行 (yadif)", "deinterlace")
        self.pix_fmt = self._combo([("yuv420p", "yuv420p"), ("yuv422p", "yuv422p"), ("yuv444p", "yuv444p"),
                                    ("p010le (10bit)", "p010le"), ("rgb24", "rgb24")], "pix_fmt", "yuv420p")
        self.color_auto = self._check("自动沿用源色彩信息", "color_auto")
        self.color_range = self._combo([("tv (limited)", "tv"), ("pc (full)", "pc")], "color_range", "tv")
        self.colorspace = self._combo([("bt709", "bt709"), ("bt601", "bt601"), ("bt2020", "bt2020")], "colorspace", "bt709")
        self.color_trc = self._combo([("bt709", "bt709"), ("smpte2084", "smpte2084"), ("iec61966-2-1", "iec61966-2-1")], "color_transfer", "bt709")
        self.color_prim = self._combo([("bt709", "bt709"), ("bt2020", "bt2020"), ("bt601", "bt601")], "color_primaries", "bt709")
        self.extra_args = QLineEdit(str(self.cfg.get("extra_args", "")))
        self.extra_args.setPlaceholderText("额外 ffmpeg 参数，例如 -tune film")
        self.segment = self._spin(0, 600, "segment", " 秒（0=不分段）")
        self.reduce_fps = self._spin(0, 240, "reduce_fps", " fps（0=不改）")
        self.turbo = self._check("Turbo 快速模式（animevideov3 + RIFE，不保证最高画质）", "turbo")
        form.addRow("封装格式", self.container)
        form.addRow("编码平台", self.venc_platform)
        form.addRow("编码格式", self.venc_codec)
        form.addRow("实际编码器", self.encoder)
        form.addRow("位深", self.bit_depth)
        form.addRow("软件编码预设", self.preset)
        form.addRow("调优 tune", self.tune)
        form.addRow("质量模式", self.quality_mode)
        form.addRow("CRF", self.crf_s)
        form.addRow("目标码率", self.vbitrate)
        form.addRow("音频编码", self.audio_codec)
        form.addRow("音频码率", self.audio_bitrate)
        form.addRow("", self.audio_denoise)
        form.addRow("", self.keep_subs)
        form.addRow("", self.keep_chapters)
        form.addRow("GOP 关键帧间隔", self.gop)
        form.addRow("B 帧数", self.bframes)
        form.addRow("", self.speed_boost)
        form.addRow("硬件解码", self.hwdec)
        form.addRow("", self.deinterlace)
        form.addRow("像素格式", self.pix_fmt)
        form.addRow("", self.color_auto)
        form.addRow("色彩范围", self.color_range)
        form.addRow("色彩空间", self.colorspace)
        form.addRow("色彩转换", self.color_trc)
        form.addRow("色彩原色", self.color_prim)
        form.addRow("额外参数", self.extra_args)
        form.addRow("分段处理", self.segment)
        form.addRow("削减帧率", self.reduce_fps)
        form.addRow("", self.turbo)
        self.venc_platform.currentIndexChanged.connect(self._sync_video_encoder)
        self.venc_codec.currentIndexChanged.connect(self._sync_video_encoder)
        self._sync_video_encoder()
        def sync_color(on):
            for w in (self.color_range, self.colorspace, self.color_trc, self.color_prim):
                w.setEnabled(not on)
        self.color_auto.toggled.connect(sync_color)
        sync_color(self.color_auto.isChecked())
        tip = QLabel("平台 + 编码格式会自动选实际编码器；也可手动改实际编码器。\n"
                     "NVIDIA 用 NVENC，AMD 用 AMF，Intel 用 QSV；硬件不可用时自动回退软件编码。\n"
                     "位深 10-bit 仅 H.265 / AV1 / ProRes 有效，H.264 会保持 8-bit。")
        tip.setStyleSheet("color:#8b98a8;")
        form.addRow("", tip)
        return w

    def _sync_video_encoder(self):
        """平台/编码格式变化时，自动把实际编码器切到对应实现。"""
        try:
            platform = self.venc_platform.currentData()
            codec = self.venc_codec.currentData()
            if codec == "prores":
                enc = "prores_ks"
            elif platform == "auto":
                enc = "auto"
            else:
                enc = ENC_MAP.get(platform, {}).get(codec, ENC_FALLBACK.get(codec, "libx264"))
            idx = self.encoder.findData(enc)
            if idx >= 0:
                self.encoder.setCurrentIndex(idx)
        except Exception:
            pass

    # ---------- 动图 ----------
    def _tab_gif(self):
        w, form = self._form_tab()
        self.gif_format = self._combo([
            ("GIF", "gif"), ("APNG", "apng"), ("动态 WEBP", "webp"),
            ("MP4 视频", "mp4"), ("WEBM 视频", "webm"),
        ], "gif_format", "gif")
        self.gif_loop = self._spin(0, 100, "gif_loop", " 次（0=无限循环）")
        self.gif_colors = self._spin(16, 256, "gif_colors", " 色")
        self.gif_dither = self._combo([("sierra2_4a", "sierra2_4a"), ("bayer", "bayer"), ("不抖动", "none")], "gif_dither", "sierra2_4a")
        self.gif_optimize = self._combo([("关闭", 0), ("标准", 1), ("强", 2), ("最大", 3)], "gif_optimize", 1)
        self.gif_alpha = self._check("保留透明通道（GIF / APNG / WEBP）", "gif_alpha")
        self.gif_loop_opt = self._check("优化循环 GIF（统一调色板，减少循环跳色）", "gif_loop_optimize")
        self.gif_quality = self._spin(1, 100, "gif_quality")
        form.addRow("输出格式", self.gif_format)
        form.addRow("循环次数", self.gif_loop)
        form.addRow("调色板颜色数", self.gif_colors)
        form.addRow("抖动方式", self.gif_dither)
        form.addRow("优化等级", self.gif_optimize)
        form.addRow("", self.gif_alpha)
        form.addRow("", self.gif_loop_opt)
        form.addRow("动图质量（WEBP/MP4/WEBM）", self.gif_quality)
        tip = QLabel("GIF 会用调色板压缩，建议 128–256 色；APNG/WEBP 保留完整 alpha。\n"
                     "MP4/WEBM 会按平均帧时长转成视频，WEBM 优先 VP9 保留透明。")
        tip.setStyleSheet("color:#8b98a8;")
        form.addRow("", tip)
        return w

    # ---------- 引擎 ----------
    def _tab_engine(self):
        w, form = self._form_tab()
        self.gpu = QLineEdit(str(self.cfg.get("gpu", "0")))
        self.tile = self._combo([("自动", "0"), ("64（小显存）", "64"), ("128", "128"), ("256", "256"), ("512", "512")], "tile", "0")
        self.tta = self._check("启用 TTA（更慢，细节略好）", "tta")
        self.threads = QLineEdit(str(self.cfg.get("threads", "1:2:2")))
        self.anime_proc = self._combo([("自动", "auto"), ("CUDA（N 卡）", "cuda"), ("OpenCL", "opencl"), ("CPU", "cpu")], "anime_proc", "auto")
        self.syncgap = self._combo([("0 关闭", 0), ("1", 1), ("2", 2), ("3 默认", 3)], "syncgap", 3)
        form.addRow("显卡 ID", self.gpu)
        form.addRow("分块大小", self.tile)
        form.addRow("", self.tta)
        form.addRow("线程 load:proc:save", self.threads)
        form.addRow("Anime4K 处理器", self.anime_proc)
        form.addRow("Real-CUGAN syncgap", self.syncgap)
        row = QHBoxLayout()
        b1 = QPushButton("引擎自检")
        b1.clicked.connect(self._benchmark)
        b2 = QPushButton("兼容性检查")
        b2.clicked.connect(self._compat)
        row.addWidget(b1)
        row.addWidget(b2)
        form.addRow("", row)
        tip = QLabel("多显卡可填 0,1；分块 6G 显存建议 128，8G 可自动。")
        tip.setStyleSheet("color:#8b98a8;")
        form.addRow("", tip)
        return w

    # ---------- 工具 ----------
    def _tab_tools(self):
        w, form = self._form_tab()
        b1 = QPushButton("打开输出目录")
        b1.clicked.connect(lambda: open_path(self.cfg.get("outdir", "")))
        b2 = QPushButton("导出预设")
        b2.clicked.connect(self._export_preset)
        b3 = QPushButton("导入预设")
        b3.clicked.connect(self._import_preset)
        b4 = QPushButton("恢复默认设置")
        b4.clicked.connect(self._reset)
        b5 = QPushButton("压缩 / 模糊 图片·视频·音频")
        b5.clicked.connect(self._open_media_tools)
        b5.setToolTip("批量压缩体积，或对图片/视频做整张高斯模糊；输出到单独目录，不改原文件。")
        row1 = QHBoxLayout(); row1.addWidget(b1); row1.addWidget(b2)
        row2 = QHBoxLayout(); row2.addWidget(b3); row2.addWidget(b4)
        form.addRow("", row1)
        form.addRow("", row2)
        form.addRow("", b5)
        about = QLabel(
            f"<b>{APP_NAME} v{APP_VERSION}</b><br>"
            "完全本地运行，没有任何会员限制。<br>"
            "超分：Real-ESRGAN / Real-CUGAN / waifu2x / SRMD / RealSR / Anime4K<br>"
            "插帧：RIFE / IFRNet / CAIN / DAIN<br>"
            "视频：FFmpeg<br><br>"
            "以上引擎均为开源项目，请遵守各自许可。"
        )
        about.setWordWrap(True)
        form.addRow("", about)
        return w

    # ---------- 按钮 ----------
    def _open_media_tools(self):
        dlg = MediaToolsDialog(self, self.cfg)
        dlg.exec()

    def _benchmark(self):
        dlg = BenchmarkDialog(self)
        dlg.exec()

    def _compat(self):
        lines = []
        for name, spec in ENGINE_SPEC.items():
            exe = ENGINES / spec["exe"]
            lines.append(f"{'✔' if exe.exists() else '✘'} {name}")
        for name, spec in INTERP_SPEC.items():
            exe = ENGINES / spec["exe"]
            lines.append(f"{'✔' if exe.exists() else '✘'} 插帧 {name}")
        lines.append(f"{'✔' if FFMPEG.exists() else '✘'} FFmpeg")
        QMessageBox.information(self, "兼容性检查", "\n".join(lines))

    def _export_preset(self):
        p, _ = QFileDialog.getSaveFileName(self, "导出预设", str(Path.home() / "画质预设.json"), "JSON (*.json)")
        if p:
            Path(p).write_text(json.dumps(self.cfg, ensure_ascii=False, indent=2), encoding="utf-8")
            QMessageBox.information(self, "完成", "预设已导出")

    def _import_preset(self):
        p, _ = QFileDialog.getOpenFileName(self, "导入预设", "", "JSON (*.json)")
        if not p:
            return
        try:
            data = json.loads(Path(p).read_text(encoding="utf-8"))
        except Exception as e:
            QMessageBox.warning(self, "失败", str(e))
            return
        self.cfg.update(data)
        save_cfg(self.cfg)
        QMessageBox.information(self, "完成", "预设已导入，重启窗口后全部生效")

    def _reset(self):
        if QMessageBox.question(self, "确认", "恢复默认设置？") == QMessageBox.Yes:
            self.cfg.clear()
            self.cfg.update(DEFAULT_CFG)
            save_cfg(self.cfg)
            QMessageBox.information(self, "完成", "已恢复默认，请重新打开设置查看")

    def _save(self):
        self.cfg["outdir"] = self.outdir.text().strip() or DEFAULT_CFG["outdir"]
        for key, w in [
            ("open_after", self.open_after), ("shutdown_after", self.shutdown_after),
            ("finish_sound", self.finish_sound), ("summary_popup", self.summary_popup),
            ("skip_failed", self.skip_failed), ("overwrite", self.overwrite),
            ("delete_source", self.delete_source), ("replace_original", self.replace_original),
            ("log_file", self.log_file), ("remember_size", self.remember_size),
            ("tray", self.tray), ("auto_restore_queue", self.restore_queue),
            ("auto_resume_active", self.auto_resume),
            ("keep_icc", self.keep_icc), ("convert_srgb", self.convert_srgb),
            ("alpha_clarity", self.alpha_clarity),
            ("exif_rotate", self.exif_rotate),
            ("keep_alpha", self.keep_alpha), ("pre_downscale", self.pre_downscale),
            ("keep_subs", self.keep_subs), ("keep_chapters", self.keep_chapters),
            ("speed_boost", self.speed_boost),
            ("deinterlace", self.deinterlace),
            ("color_auto", self.color_auto), ("turbo", self.turbo),
            ("audio_denoise", self.audio_denoise),
            ("reprocess", self.reprocess),
            ("auto_clear", self.auto_clear),
        ]:
            self.cfg[key] = w.isChecked()
        self.cfg["retry"] = self.retry.value()
        self.cfg["param_memory"] = self.param_memory.currentData() or "remember"
        self.cfg["theme"] = self.theme.currentData()
        self.cfg["font_size"] = self.font_size.value()
        self.cfg["font_family"] = self.font_family.currentFont().family()
        self.cfg["fmt"] = self.fmt.currentData()
        self.cfg["quality"] = self.quality.value()
        self.cfg["pre_downscale_px"] = self.pre_px.value()
        self.cfg["skip_small_px"] = self.skip_small.value()
        self.cfg["container"] = self.container.currentData()
        self.cfg["venc_platform"] = self.venc_platform.currentData()
        self.cfg["venc_codec"] = self.venc_codec.currentData()
        self.cfg["encoder"] = self.encoder.currentData()
        self.cfg["bit_depth"] = int(self.bit_depth.currentData() or 8)
        self.cfg["preset"] = self.preset.currentData()
        self.cfg["tune"] = self.tune.currentData()
        self.cfg["quality_mode"] = self.quality_mode.currentData()
        self.cfg["crf"] = self.crf_s.value()
        self.cfg["vbitrate"] = self.vbitrate.text().strip()
        self.cfg["audio_codec"] = self.audio_codec.currentData()
        self.cfg["audio_bitrate"] = self.audio_bitrate.text().strip()
        self.cfg["hwdec"] = self.hwdec.currentData()
        self.cfg["pix_fmt"] = self.pix_fmt.currentData()
        self.cfg["color_range"] = self.color_range.currentData()
        self.cfg["colorspace"] = self.colorspace.currentData()
        self.cfg["color_transfer"] = self.color_trc.currentData()
        self.cfg["color_primaries"] = self.color_prim.currentData()
        self.cfg["extra_args"] = self.extra_args.text()
        self.cfg["segment"] = self.segment.value()
        self.cfg["reduce_fps"] = self.reduce_fps.value()
        self.cfg["gop"] = self.gop.value()
        self.cfg["bframes"] = self.bframes.value()
        self.cfg["gif_format"] = self.gif_format.currentData()
        self.cfg["gif_loop"] = self.gif_loop.value()
        self.cfg["gif_colors"] = self.gif_colors.value()
        self.cfg["gif_dither"] = self.gif_dither.currentData()
        self.cfg["gif_optimize"] = int(self.gif_optimize.currentData())
        self.cfg["gif_alpha"] = self.gif_alpha.isChecked()
        self.cfg["gif_loop_optimize"] = self.gif_loop_opt.isChecked()
        self.cfg["gif_quality"] = self.gif_quality.value()
        self.cfg["gpu"] = self.gpu.text().strip() or "0"
        self.cfg["tile"] = self.tile.currentData()
        self.cfg["tta"] = self.tta.isChecked()
        self.cfg["threads"] = self.threads.text().strip() or "1:2:2"
        self.cfg["anime_proc"] = self.anime_proc.currentData()
        self.cfg["syncgap"] = self.syncgap.currentData()
        save_cfg(self.cfg)
        self.accept()


class BenchmarkDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("引擎自检 / 性能测试")
        self.resize(560, 420)
        lay = QVBoxLayout(self)
        self.box = QPlainTextEdit()
        self.box.setReadOnly(True)
        lay.addWidget(self.box)
        btn = QPushButton("开始测试")
        btn.setObjectName("primary")
        lay.addWidget(btn)

        def run():
            self.box.clear()
            from PySide6.QtGui import QImage, QColor
            tmp = Path(tempfile.mkdtemp(prefix="aiq_bench_"))
            src = tmp / "b.png"
            img = QImage(128, 96, QImage.Format_RGB32)
            img.fill(QColor("#2b6cb0"))
            img.save(str(src))
            for name in ENGINE_SPEC:
                self.box.appendPlainText(f"测试 {name} …")
                QApplication.processEvents()
                spec = ENGINE_SPEC[name]
                cfg = dict(DEFAULT_CFG)
                cfg.update(engine=name, model=spec["models"][0][0], scale=spec["scales"][0],
                           noise=0, tta=False, gpu="0", tile="0", anime_proc="cuda",
                           threads="1:2:2", fmt="png")
                w = Worker([Job(0, src)], "image", cfg, tmp / "out")
                t0 = time.time()
                w.run()
                self.box.appendPlainText(f"  {'OK' if w.jobs[0].out else 'FAIL'}  {time.time()-t0:.2f}s")
            self.box.appendPlainText("完成")
            shutil.rmtree(tmp, ignore_errors=True)
        btn.clicked.connect(run)


# ---------------------------------------------------------------- 压缩 / 模糊
MEDIA_FILTER = (
    "支持的文件|*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.tif;*.tiff;*.avif;*.heic;*.heif;"
    "*.mp4;*.mov;*.mkv;*.avi;*.webm;*.flv;*.m4v;*.mp3;*.wav;*.m4a;*.aac;*.flac;*.ogg;*.opus|"
    "图片|*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.tif;*.tiff;*.avif;*.heic;*.heif|"
    "视频|*.mp4;*.mov;*.mkv;*.avi;*.webm;*.flv;*.m4v|"
    "音频|*.mp3;*.wav;*.m4a;*.aac;*.flac;*.ogg;*.opus|所有文件|*.*"
)


def media_kind(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in IMAGE_EXT:
        return "image"
    if ext in VIDEO_EXT:
        return "video"
    if ext in AUDIO_EXT:
        return "audio"
    return ""


def media_output_path(src: Path, outdir: Path, suffix: str, ext: str | None = None) -> Path:
    outdir.mkdir(parents=True, exist_ok=True)
    target = outdir / f"{src.stem}{suffix}{ext or src.suffix}"
    if not target.exists():
        return target
    for n in range(2, 1000):
        candidate = outdir / f"{src.stem}{suffix}_{n}{ext or src.suffix}"
        if not candidate.exists():
            return candidate
    return outdir / f"{src.stem}{suffix}_{int(time.time())}{ext or src.suffix}"


def _ffmpeg_media(args: list[str], cancel=lambda: False):
    if not FFMPEG.exists():
        raise RuntimeError(f"找不到 FFmpeg：{FFMPEG}")
    proc = subprocess.Popen(
        [str(FFMPEG), "-hide_banner", "-y", "-loglevel", "error", *args],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        creationflags=CREATE_NO_WINDOW,
    )
    try:
        while proc.poll() is None:
            if cancel():
                proc.kill()
                raise Cancelled()
            time.sleep(0.12)
        _, err = proc.communicate(timeout=2)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
        raise
    if proc.returncode:
        raise RuntimeError((err or "FFmpeg 处理失败").strip()[-900:])


def compress_blur_image(src: Path, target: Path, options: dict) -> None:
    with Image.open(src) as im:
        im = ImageOps.exif_transpose(im)
        if options.get("compress"):
            max_edge = int(options.get("max_edge") or 0)
            if max_edge and max(im.size) > max_edge:
                im.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
        if options.get("blur"):
            im = im.filter(ImageFilter.GaussianBlur(float(options.get("blur_radius") or 8)))
        fmt = str(options.get("image_format") or "auto")
        if fmt == "auto":
            fmt = "webp" if (im.mode in ("RGBA", "LA") or "transparency" in im.info) else "jpg"
        if fmt == "jpg" and im.mode not in ("RGB", "L"):
            rgba = im.convert("RGBA")
            bg = Image.new("RGB", rgba.size, "white")
            bg.paste(rgba, mask=rgba.getchannel("A"))
            im = bg
        if fmt == "jpg":
            im.convert("RGB").save(target, "JPEG", quality=int(options.get("image_quality", 82)), optimize=True)
        elif fmt == "webp":
            im.save(target, "WEBP", quality=int(options.get("image_quality", 82)), method=6)
        else:
            im.save(target, "PNG", optimize=True)


def compress_blur_video(src: Path, target: Path, options: dict, cancel=lambda: False) -> None:
    filters = []
    height = int(options.get("video_height") or 0)
    if height:
        filters.append(f"scale=-2:{height}")
    if options.get("blur"):
        filters.append(f"gblur=sigma={float(options.get('blur_radius') or 8):g}")
    args = ["-i", str(src)]
    if filters:
        args += ["-vf", ",".join(filters)]
    args += ["-c:v", "libx264", "-preset", "medium", "-crf", str(int(options.get("video_crf", 26))),
             "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", str(options.get("audio_bitrate", "128k")),
             "-movflags", "+faststart", str(target)]
    _ffmpeg_media(args, cancel)


def compress_audio(src: Path, target: Path, options: dict, cancel=lambda: False) -> None:
    if src.suffix.lower() == ".mp3":
        args = ["-i", str(src), "-vn", "-c:a", "libmp3lame", "-b:a", str(options.get("audio_bitrate", "128k")), str(target)]
    else:
        args = ["-i", str(src), "-vn", "-c:a", "aac", "-b:a", str(options.get("audio_bitrate", "128k")), str(target)]
    _ffmpeg_media(args, cancel)


class MediaToolsWorker(QThread):
    sig_item = Signal(int, str, str)
    sig_log = Signal(str)
    sig_done = Signal(bool, int, int)

    def __init__(self, files, options, outdir, parent=None):
        super().__init__(parent)
        self.files = list(files)
        self.options = dict(options)
        self.outdir = Path(outdir)
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        ok = failed = 0
        for row, src in enumerate(self.files):
            if self._cancel:
                break
            src = Path(src)
            kind = media_kind(src)
            self.sig_item.emit(row, "处理中", "")
            try:
                if kind == "image":
                    if self.options.get("compress"):
                        ext = ".webp" if str(self.options.get("image_format")) == "webp" else ".jpg" if str(self.options.get("image_format")) in ("jpg", "auto") else ".png"
                    elif self.options.get("blur"):
                        ext = ".png"
                    else:
                        ext = src.suffix
                    suffix = "_压缩模糊" if self.options.get("compress") and self.options.get("blur") else "_模糊" if self.options.get("blur") else "_压缩"
                    target = media_output_path(src, self.outdir, suffix, ext)
                    compress_blur_image(src, target, self.options)
                elif kind == "video":
                    if not self.options.get("compress") and not self.options.get("blur"):
                        raise ValueError("视频没有选择压缩或模糊")
                    suffix = "_压缩模糊" if self.options.get("compress") and self.options.get("blur") else "_模糊" if self.options.get("blur") else "_压缩"
                    target = media_output_path(src, self.outdir, suffix, ".mp4")
                    compress_blur_video(src, target, self.options, lambda: self._cancel)
                elif kind == "audio":
                    if not self.options.get("compress"):
                        raise ValueError("音频只能压缩，不能模糊")
                    target = media_output_path(src, self.outdir, "_压缩", ".mp3" if src.suffix.lower() == ".mp3" else ".m4a")
                    compress_audio(src, target, self.options, lambda: self._cancel)
                else:
                    raise ValueError("不支持的文件类型")
                ok += 1
                self.sig_item.emit(row, "完成", str(target))
                self.sig_log.emit(f"完成：{src.name} → {target.name}")
            except Cancelled:
                self.sig_item.emit(row, "已取消", "")
                break
            except Exception as exc:
                failed += 1
                self.sig_item.emit(row, "失败", str(exc)[:260])
                self.sig_log.emit(f"失败：{src.name} · {str(exc)[:300]}")
        self.sig_done.emit(not self._cancel, ok, failed)


class MediaToolsDialog(QDialog):
    """图片、视频、音频的体积压缩与画面模糊，批量处理，独立于超分任务。"""

    def __init__(self, parent=None, cfg=None):
        super().__init__(parent)
        self.setWindowTitle("压缩与模糊 · 图片 / 视频 / 音频")
        self.resize(960, 720)
        self.files = []
        self.worker = None
        self.cfg = dict(cfg or DEFAULT_CFG)
        lay = QVBoxLayout(self)
        intro = QLabel("压缩用于减小文件体积；模糊用于柔化整张图片或整段画面（音频只能压缩）。"
                       "输出写到单独目录，不改原文件。")
        intro.setWordWrap(True)
        intro.setStyleSheet("color:#8fa2b6;")
        lay.addWidget(intro)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["文件", "类型", "状态", "输出 / 说明"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        lay.addWidget(self.table, 1)
        file_row = QHBoxLayout()
        for text, fn in (("添加文件", self._add_files), ("移除选中", self._remove_selected), ("清空", self._clear_files)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            file_row.addWidget(b)
        file_row.addStretch(1)
        lay.addLayout(file_row)

        box = QGroupBox("处理方式")
        form = QFormLayout(box)
        self.chk_compress = QCheckBox("压缩体积（图片 / 视频 / 音频）")
        self.chk_compress.setChecked(True)
        self.chk_blur = QCheckBox("画面模糊（仅图片 / 视频）")
        self.chk_blur.setToolTip("整张图片或整段画面使用高斯模糊；不是局部打码。模糊程度在下方调节。")
        form.addRow("", self.chk_compress)
        form.addRow("", self.chk_blur)
        self.img_fmt = QComboBox()
        for label, val in (("自动（推荐）", "auto"), ("JPG（体积小）", "jpg"), ("WEBP（更小，支持透明）", "webp"), ("PNG（无损）", "png")):
            self.img_fmt.addItem(label, val)
        self.img_quality = QSpinBox(); self.img_quality.setRange(1, 100); self.img_quality.setValue(82)
        self.img_quality.setToolTip("JPG/WEBP 的质量；越高越清晰、文件越大。")
        self.max_edge = QSpinBox(); self.max_edge.setRange(0, 16384); self.max_edge.setValue(0); self.max_edge.setSuffix(" px")
        self.max_edge.setToolTip("长边超过这个值时先缩小；0 表示不改变图片尺寸。")
        form.addRow("图片格式", self.img_fmt)
        form.addRow("图片质量", self.img_quality)
        form.addRow("图片长边上限", self.max_edge)
        self.video_crf = QSpinBox(); self.video_crf.setRange(14, 40); self.video_crf.setValue(26)
        self.video_crf.setToolTip("视频 CRF：数值越小越清晰、文件越大；26 适合压缩分享，18 接近原画。")
        self.video_height = QSpinBox(); self.video_height.setRange(0, 4320); self.video_height.setValue(0); self.video_height.setSuffix(" px")
        self.video_height.setToolTip("输出高度；0 保持原分辨率，1080 适合大多数平台。")
        form.addRow("视频 CRF", self.video_crf)
        form.addRow("视频高度", self.video_height)
        self.audio_bitrate = QComboBox()
        for label, val in (("96 kbps（更小）", "96k"), ("128 kbps（标准）", "128k"), ("192 kbps（更好）", "192k"), ("256 kbps（高质）", "256k")):
            self.audio_bitrate.addItem(label, val)
        self.audio_bitrate.setCurrentIndex(1)
        form.addRow("音频码率", self.audio_bitrate)
        self.blur_radius = QDoubleSpinBox(); self.blur_radius.setRange(0.5, 50.0); self.blur_radius.setValue(8.0); self.blur_radius.setDecimals(1); self.blur_radius.setSuffix(" px")
        self.blur_radius.setToolTip("模糊半径；8–15 适合柔化背景，20 以上会明显看不清细节。")
        form.addRow("模糊程度", self.blur_radius)
        lay.addWidget(box)

        out_row = QHBoxLayout()
        out_row.addWidget(QLabel("输出目录"))
        self.outdir = QLineEdit(str(Path(self.cfg.get("outdir") or DEFAULT_CFG["outdir"]) / "压缩与模糊"))
        out_row.addWidget(self.outdir, 1)
        b = QPushButton("选择")
        b.clicked.connect(self._pick_outdir)
        out_row.addWidget(b)
        lay.addLayout(out_row)

        self.status = QLabel("尚未开始。")
        self.status.setStyleSheet("color:#8fa2b6;")
        lay.addWidget(self.status)
        self.progress = QProgressBar(); self.progress.setRange(0, 100); self.progress.setValue(0)
        lay.addWidget(self.progress)
        self.log = QPlainTextEdit(); self.log.setReadOnly(True); self.log.setMaximumHeight(105)
        lay.addWidget(self.log)
        buttons = QHBoxLayout()
        self.btn_start = QPushButton("开始处理")
        self.btn_start.setObjectName("primary")
        self.btn_start.clicked.connect(self._start)
        self.btn_cancel = QPushButton("取消")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self._cancel)
        bclose = QPushButton("关闭")
        bclose.clicked.connect(self.close)
        buttons.addStretch(1); buttons.addWidget(self.btn_start); buttons.addWidget(self.btn_cancel); buttons.addWidget(bclose)
        lay.addLayout(buttons)

    def _add_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "选择要压缩或模糊的文件", "", MEDIA_FILTER)
        added = 0
        for value in paths:
            p = Path(value)
            if not media_kind(p):
                self.log.appendPlainText(f"跳过不支持的文件：{p.name}")
                continue
            if str(p) in self.files:
                continue
            self.files.append(str(p)); row = self.table.rowCount(); self.table.insertRow(row)
            self.table.setItem(row, 0, QTableWidgetItem(p.name))
            self.table.item(row, 0).setToolTip(str(p))
            self.table.setItem(row, 1, QTableWidgetItem({"image": "图片", "video": "视频", "audio": "音频"}[media_kind(p)]))
            self.table.setItem(row, 2, QTableWidgetItem("等待"))
            self.table.setItem(row, 3, QTableWidgetItem("—"))
            added += 1
        if added:
            self.status.setText(f"已添加 {len(self.files)} 个文件，选择处理方式后开始。")

    def _remove_selected(self):
        if self.worker is not None:
            return
        rows = sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True)
        for row in rows:
            self.table.removeRow(row); self.files.pop(row)

    def _clear_files(self):
        if self.worker is not None:
            return
        self.table.setRowCount(0); self.files.clear(); self.progress.setValue(0); self.status.setText("尚未开始。")

    def _pick_outdir(self):
        path = QFileDialog.getExistingDirectory(self, "选择输出目录", self.outdir.text())
        if path:
            self.outdir.setText(path)

    def _start(self):
        if self.worker is not None:
            return
        if not self.files:
            QMessageBox.information(self, "还没有文件", "先添加图片、视频或音频。")
            return
        if not self.chk_compress.isChecked() and not self.chk_blur.isChecked():
            QMessageBox.information(self, "选择处理方式", "至少勾选“压缩体积”或“画面模糊”。")
            return
        options = {
            "compress": self.chk_compress.isChecked(), "blur": self.chk_blur.isChecked(),
            "image_format": self.img_fmt.currentData(), "image_quality": self.img_quality.value(),
            "max_edge": self.max_edge.value(), "video_crf": self.video_crf.value(),
            "video_height": self.video_height.value(), "audio_bitrate": self.audio_bitrate.currentData(),
            "blur_radius": self.blur_radius.value(),
        }
        outdir = Path(self.outdir.text().strip() or DEFAULT_CFG["outdir"])
        outdir.mkdir(parents=True, exist_ok=True)
        self.log.clear(); self.progress.setValue(0)
        self.btn_start.setEnabled(False); self.btn_cancel.setEnabled(True)
        self.status.setText("正在处理 0 / %d…" % len(self.files))
        self.worker = MediaToolsWorker(self.files, options, outdir, self)
        self.worker.sig_item.connect(self._on_item)
        self.worker.sig_log.connect(self.log.appendPlainText)
        self.worker.sig_done.connect(self._on_done)
        self.worker.start()

    def _cancel(self):
        if self.worker is not None:
            self.worker.cancel(); self.btn_cancel.setEnabled(False); self.status.setText("正在取消当前文件…")

    def _on_item(self, row: int, status: str, detail: str):
        if row < self.table.rowCount():
            self.table.setItem(row, 2, QTableWidgetItem(status))
            if status == "完成":
                self.table.item(row, 2).setForeground(QColor("#7dd3b0"))
                self.table.setItem(row, 3, QTableWidgetItem(Path(detail).name if detail else "—"))
            elif status == "失败":
                self.table.item(row, 2).setForeground(QColor("#f0a6a6"))
                self.table.setItem(row, 3, QTableWidgetItem(detail))
        done = sum(1 for r in range(self.table.rowCount()) if self.table.item(r, 2) and self.table.item(r, 2).text() in ("完成", "失败"))
        self.progress.setValue(int(100 * done / max(1, len(self.files))))
        self.status.setText(f"正在处理 {done} / {len(self.files)}…")

    def _on_done(self, completed: bool, ok: int, failed: int):
        self.worker = None
        self.btn_start.setEnabled(True); self.btn_cancel.setEnabled(False)
        self.progress.setValue(100 if completed else self.progress.value())
        self.status.setText(("处理完成" if completed else "已取消") + f"：成功 {ok}，失败 {failed}。输出在 {self.outdir.text()}")
        if completed:
            self.log.appendPlainText(f"全部结束：成功 {ok}，失败 {failed}。")

    def closeEvent(self, event):
        if self.worker is not None:
            self.worker.cancel()
            if not self.worker.wait(1500):
                QMessageBox.information(self, "正在处理", "已请求取消，当前文件结束后再关闭。")
                event.ignore()
                return
        super().closeEvent(event)


class TaskPanel(QWidget):
    log = Signal(str)

    PRESETS = [
        ("自定义", {}),
        ("2D 动漫图片 · CUGAN 2x", dict(engine="Real-CUGAN", model="models-se", scale=2, noise=0, tta=False)),
        ("3D 写实图片 · Real-ESRGAN 2x", dict(engine="Real-ESRGAN", model="realesrgan-x4plus", scale=2, noise=0, tta=False)),
        ("老照片修复 · SRMD 2x 降噪6", dict(engine="SRMD", model="models-srmd", scale=2, noise=6, tta=False)),
        ("动漫视频 · Real-ESRGAN 2x + RIFE", dict(engine="Real-ESRGAN", model="realesr-animevideov3", scale=2, noise=0,
                                                   interp=True, interp_engine="RIFE", interp_model="rife-v4.6", interp_scale=2)),
        ("视频 4x · Real-ESRGAN x4plus", dict(engine="Real-ESRGAN", model="realesrgan-x4plus", scale=4, noise=0, interp=False)),
        ("仅插帧 60fps · RIFE", dict(interp=True, interp_engine="RIFE", interp_model="rife-v4.6", interp_scale=2, target_fps=60)),
        ("仅转格式 / 不放大", dict(no_upscale=True)),
    ]

    # “画风”只映射到已经离线可用的模型，不虚构不存在的算法。
    STYLE_PRESETS = [
        ("自动（按引擎）", None),
        ("真人 / 写实照片", dict(engine="Real-ESRGAN", model="realesrgan-x4plus", scale=2, noise=0, tta=False)),
        ("2D 动漫 / 插画", dict(engine="Real-CUGAN", model="models-se", scale=2, noise=0, tta=False)),
        ("动漫视频 / 快速", dict(engine="Real-ESRGAN", model="realesr-animevideov3", scale=2, noise=0, tta=False)),
        ("3D 渲染 / 游戏 CG", dict(engine="Real-ESRGAN", model="realesrgan-x4plus", scale=2, noise=0, tta=True)),
        ("老照片 / 胶片修复", dict(engine="SRMD", model="models-srmd", scale=2, noise=6, tta=False)),
        ("风景 / 建筑细节", dict(engine="RealSR", model="models-DF2K", scale=4, noise=0, tta=False)),
        ("文字截图 / 文档", dict(engine="waifu2x", model="models-upconv_7_photo", scale=2, noise=0, tta=False)),
        ("低清视频 / 优先速度", dict(engine="Real-ESRGAN", model="realesr-animevideov3", scale=2, noise=0, tta=False)),
        ("高质量 / 慢速精修", dict(engine="Real-ESRGAN", model="realesrgan-x4plus", scale=4, noise=0, tta=True)),
    ]

    def __init__(self, mode: str, cfg: dict, parent=None):
        super().__init__(parent)
        self.mode = mode
        self.cfg = cfg
        self.worker: Worker | None = None
        self._paused = False
        self._bg_auto_paused = False
        self._active_cfg = None
        self._active_outdir = None
        self._active_rows = None
        self._shutting_down = False
        self._user_cancelled = False
        self._last_state_save = 0.0
        self._watch_seen = set()
        self.watch_dir = str(self.cfg.get(f"watch_dir_{mode}", "") or "").strip()
        self.setAcceptDrops(True)
        self._build()
        self._refresh_engine()
        self._init_watch()

    def _build(self):
        root = QHBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(12)

        left = QVBoxLayout()
        left.setSpacing(8)
        bar = QHBoxLayout()
        self.btn_add = QPushButton("添加文件")
        self.btn_dir = QPushButton("选择工作文件夹")
        self.btn_del = QPushButton("移除选中")
        self.btn_clear = QPushButton("清空列表")
        self.btn_openout = QPushButton("打开输出目录")
        for b in (self.btn_add, self.btn_dir, self.btn_del, self.btn_clear):
            bar.addWidget(b)
        bar.addStretch()
        bar.addWidget(self.btn_openout)
        left.addLayout(bar)

        watch_bar = QHBoxLayout()
        self.chk_watch = QCheckBox("持续读取")
        self.chk_watch.setToolTip(
            "选中一个工作文件夹后，程序会定时扫描该文件夹里的新增素材并自动加入列表；\n"
            "已处理或手动移除的文件不会重复加入。关闭后不再扫描，但文件夹会记住。"
        )
        self.watch_lbl = QLabel("工作文件夹：未选择")
        self.watch_lbl.setStyleSheet("color:#9fb3c8; font-size:12px;")
        self.watch_lbl.setMaximumWidth(300)
        self.watch_lbl.setToolTip("点左侧“选择工作文件夹”设置长期素材目录")
        watch_bar.addWidget(self.chk_watch)
        watch_bar.addWidget(info_tip(
            "持续读取：适合把相机、扫描仪或下载目录固定在软件里。选择文件夹后自动扫描新增图片/动图/视频并加入队列，\n"
            "不自动开始处理；点“开始处理”才执行。换文件夹时会重新导入一次。"
        ))
        watch_bar.addWidget(self.watch_lbl, 1)
        left.addLayout(watch_bar)

        preset_bar = QHBoxLayout()
        preset_bar.addWidget(QLabel("快捷预设"))
        self.preset = QComboBox()
        for name, _ in self.PRESETS:
            self.preset.addItem(name)
        self.preset.setMinimumWidth(220)
        preset_bar.addWidget(self.preset)
        preset_bar.addStretch()
        left.addLayout(preset_bar)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["文件", "类型", "状态", "进度", "输出"])
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        for i in (1, 2, 3):
            hh.setSectionResizeMode(i, QHeaderView.Fixed)
        hh.setSectionResizeMode(4, QHeaderView.Stretch)
        self.table.setColumnWidth(1, 64)
        self.table.setColumnWidth(2, 86)
        self.table.setColumnWidth(3, 66)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setAcceptDrops(False)
        self.table.viewport().setAcceptDrops(False)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        left.addWidget(self.table, 1)

        bottom = QHBoxLayout()
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setTextVisible(False)
        self.eta = QLabel("就绪")
        self.eta.setMinimumWidth(230)
        self.btn_start = QPushButton("开始处理")
        self.btn_start.setObjectName("primary")
        self.btn_start.setMinimumWidth(110)
        self.btn_start.setToolTip("点击后会把当前参数复制一份冻结给本次任务；运行中改设置只影响下一次。")
        self.btn_pause = QPushButton("暂停")
        self.btn_pause.setEnabled(False)
        self.btn_pause.setToolTip("暂停会真正挂起当前引擎进程，几乎不占 CPU/显卡；可最小化到后台，继续时原地恢复。")
        self.btn_stop = QPushButton("取消")
        self.btn_stop.setEnabled(False)
        self.btn_analyze = QPushButton("画面分析")
        self.btn_analyze.setToolTip("抽样分析清晰度、噪点与重复帧，并给出一套推荐参数")
        self.btn_preview = QPushButton("预览")
        self.btn_preview.setToolTip("预览选中的源文件；已经处理过的文件会显示原图/原视频对比")
        bottom.addWidget(self.progress, 1)
        bottom.addWidget(self.eta)
        bottom.addWidget(self.btn_preview)
        bottom.addWidget(self.btn_analyze)
        bottom.addWidget(self.btn_start)
        bottom.addWidget(self.btn_pause)
        bottom.addWidget(self.btn_stop)
        left.addLayout(bottom)
        root.addLayout(left, 1)

        right = QVBoxLayout()
        right.setSpacing(8)
        tips = QLabel("不懂超分、插帧、TTA、CRF？\n点右上角「名词」，或点参数旁的黄色 ! 看白话说明。")
        tips.setWordWrap(True)
        tips.setStyleSheet("color:#8fa6bd;font-size:11px;line-height:150%;padding:2px 2px 6px 2px;")
        right.addWidget(tips)
        gb = QGroupBox("处理设置")
        form = QFormLayout(gb)
        form.setLabelAlignment(Qt.AlignLeft)
        form.setSpacing(7)
        self._build_settings(form)
        right.addWidget(gb)
        right.addStretch()
        rw = QWidget()
        rw.setLayout(right)
        rw.setMinimumWidth(0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFixedWidth(390)
        scroll.setWidget(rw)
        scroll.setStyleSheet("QScrollArea{background:transparent;border:none;} QScrollArea > QWidget > QWidget{background:transparent;}")
        root.addWidget(scroll)

        self.btn_add.clicked.connect(self._pick_files)
        self.btn_dir.clicked.connect(self._pick_dir)
        self.btn_del.clicked.connect(self._remove_selected)
        self.btn_clear.clicked.connect(self._clear)
        self.btn_start.clicked.connect(self.start)
        self.btn_pause.clicked.connect(self._pause)
        self.btn_stop.clicked.connect(self.stop)
        self.btn_analyze.clicked.connect(self.analyze)
        self.btn_preview.clicked.connect(self._preview_selected)
        if self.mode == "interp":
            self.btn_analyze.setVisible(False)
        self.btn_openout.clicked.connect(self._open_outdir)
        self.preset.currentIndexChanged.connect(self._apply_preset)
        self.table.itemDoubleClicked.connect(self._preview)

    def _build_settings(self, form: QFormLayout):
        self.outdir = QLineEdit(self.cfg.get("outdir", DEFAULT_CFG["outdir"]))
        self.outdir.setMinimumWidth(170)
        self.outdir.setMaximumWidth(230)
        self.outdir.setCursorPosition(0)
        self.outdir.setToolTip("处理结果保存到哪个文件夹；不动源文件。")
        outbtn = QPushButton("选择")
        outbtn.setFixedWidth(48)
        outbtn.clicked.connect(self._pick_outdir)
        row = QHBoxLayout()
        row.addWidget(self.outdir, 1)
        row.addWidget(outbtn)
        form.addRow(label_tip("输出目录", "处理结果保存到哪个文件夹；不会改源文件。"), row)

        if self.mode == "interp":
            self.ieng = QComboBox()
            fill_engine_combo(self.ieng, INTERP_SPEC, INTERP_ENGINE_GUIDE)
            self.ieng.setToolTip("插帧引擎：真人/运动优先 RIFE；低配赶时间用 CAIN；老片精修才用 DAIN。")
            self.imodel = QComboBox()
            self.imodel.setToolTip("插帧模型：不确定选通用；动漫选 Anime；运动镜头选 GoPro。")
            self.mult = QComboBox()
            for s in (2, 4):
                self.mult.addItem(f"{s} 倍帧率", s)
            self.target_fps = QSpinBox()
            self.target_fps.setRange(0, 240)
            self.target_fps.setSpecialValueText("保持倍数")
            self.target_fps.setSuffix(" fps")
            self.chk_scene = QCheckBox("转场保护（切镜处不混帧）")
            self.lbl_summary = QLabel("只补帧，不改变分辨率")
            self.lbl_summary.setWordWrap(True)
            self.lbl_summary.setStyleSheet("color:#8b98a8; font-size:12px;")
            form.addRow(label_tip("插帧引擎", "插帧：在两帧之间补出过渡帧，让画面更顺；不同引擎适合不同显卡。"), self.ieng)
            form.addRow(label_tip("模型", "插帧模型：动画/实拍选对应版本；选错会出现重影。"), self.imodel)
            form.addRow(label_tip("补帧倍数", "2 倍=帧率翻倍；4 倍更顺但文件更大、编码更慢。"), self.mult)
            form.addRow(label_tip("指定帧率", "想要固定输出帧率时填；0 或留空表示只按倍数补。"), self.target_fps)
            form.addRow("", self.chk_scene)
            form.addRow("", self.lbl_summary)
            self.ieng.currentIndexChanged.connect(self._refresh_interp)
            self.imodel.currentIndexChanged.connect(self._update_guides)
            self._refresh_interp()
            for c in self.findChildren(QComboBox):
                c.setMaximumWidth(215)
                c.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
                c.setMinimumContentsLength(7)
            for s in self.findChildren(QSpinBox):
                s.setMaximumWidth(112)
            self._update_guides()
            return

        self.style = QComboBox()
        for name, _ in self.STYLE_PRESETS:
            self.style.addItem(name, name)
        self.style.setToolTip("按题材选画风：会自动切换离线引擎、模型、降噪和放大倍数；选完后仍可手动微调。")
        form.addRow(label_tip("画风", "按题材一键套用现有离线模型。\n真人/照片偏细节，动漫偏线条，老照片带降噪，文字截图用照片模型；不是在线滤镜，不会上传。"), self.style)

        self.engine = QComboBox()
        fill_engine_combo(self.engine, ENGINE_SPEC, ENGINE_GUIDE)
        self.engine.setToolTip("超分引擎：名字后面的短句就是它最擅长的素材；不确定就先用 Real-ESRGAN。")
        self.model = QComboBox()
        self.model.setToolTip("模型：按题材选通用/照片/动漫/文字；选错会发糊或过度锐化。")
        self.scale = QComboBox()
        self.scale.setToolTip("放大倍数：2 倍最稳、最通用；4 倍更清晰但更慢，也更吃显存。")
        self.noise = QComboBox()
        self.noise.setToolTip("降噪等级：放大前先抹掉噪点；噪点多选中/高，干净图选无降噪。")
        self.chk_tta = QCheckBox("TTA 模式")
        self.chk_tta.setToolTip("TTA 模式：从多个方向反复推断再合成，细节更稳，但速度会慢数倍。")
        form.addRow(label_tip("超分引擎", "负责把画面放大并补细节的离线算法。不同引擎适合不同显卡；不确定就保持自动。"), self.engine)
        form.addRow(label_tip("模型", "按题材选：通用/照片/动漫/文字。选错题材会发糊或过度锐化。"), self.model)
        form.addRow(label_tip("放大倍数", "2 倍最稳、最通用；4 倍更清晰但更慢，也更吃显存。"), self.scale)
        form.addRow(label_tip("降噪等级", "放大前先抹掉噪点；噪点多选中/高，干净图选无降噪。"), self.noise)
        form.addRow("", self.chk_tta)

        if self.mode == "image":
            self.chk_custom = QCheckBox("自定义分辨率")
            cw = QSpinBox(); cw.setRange(16, 16384); cw.setValue(int(self.cfg.get("cust_w", 1920)))
            ch = QSpinBox(); ch.setRange(16, 16384); ch.setValue(int(self.cfg.get("cust_h", 1080)))
            self.cust_w, self.cust_h = cw, ch
            self.chk_aspect = QCheckBox("保持纵横比")
            self.chk_aspect.setChecked(True)
            self.chk_auto_skip = QCheckBox("已达标自动跳过")
            cr = QHBoxLayout(); cr.addWidget(QLabel("宽")); cr.addWidget(cw); cr.addWidget(QLabel("高")); cr.addWidget(ch)
            form.addRow("", self.chk_custom)
            form.addRow(cr)
            form.addRow("", self.chk_aspect)
            form.addRow("", self.chk_auto_skip)
            self.chk_no_up = QCheckBox("仅转格式 / 不放大")
            form.addRow("", self.chk_no_up)
            self.fmt = QComboBox()
            for label, val in [("保持原格式", "keep"), ("PNG", "png"), ("JPG", "jpg"), ("WEBP", "webp"),
                               ("BMP", "bmp"), ("TIFF", "tiff"), ("AVIF", "avif")]:
                self.fmt.addItem(label, val)
            self.fmt.setToolTip("输出格式：保持原格式最省心；PNG 无损但大；JPG 小；WebP 更小。")
            idx = self.fmt.findData(str(self.cfg.get("fmt", "keep") or "keep"))
            if idx >= 0:
                self.fmt.setCurrentIndex(idx)
            self.quality = QSpinBox(); self.quality.setRange(1, 100); self.quality.setValue(int(self.cfg.get("quality", 95)))
            self.quality.setToolTip("图片质量：1–100，越高越清晰、文件越大；JPG/WebP 才生效。")
            self.prefix = QLineEdit(self.cfg.get("rename_prefix", "")); self.prefix.setPlaceholderText("前缀")
            self.prefix.setToolTip("批量改名时加在文件名前面；留空表示不改名。")
            self.suffix = QLineEdit(self.cfg.get("rename_suffix", "")); self.suffix.setPlaceholderText("留空自动")
            self.suffix.setToolTip("批量改名时加在文件名后面；留空表示自动。")
            self.chk_index = QCheckBox("文件名加序号")
            self.chk_preserve = QCheckBox("保留子文件夹结构")
            self.chk_preserve.setChecked(True)
            self.chk_preserve.setToolTip("输出时按源目录结构创建子文件夹；关掉后全部平铺到输出目录。")
            form.addRow(label_tip("输出格式", "保持原格式最省心；PNG 无损但大；JPG 小；WebP 更小。"), self.fmt)
            form.addRow(label_tip("图片质量", "1–100，越高越清晰、文件越大；JPG/WebP 才生效。"), self.quality)
            form.addRow("文件名前缀", self.prefix)
            form.addRow("文件名后缀", self.suffix)
            form.addRow("", self.chk_index)
            form.addRow("", self.chk_preserve)
            self.chk_custom.toggled.connect(lambda on: [w.setEnabled(on) for w in (cw, ch, self.chk_aspect, self.chk_auto_skip)])
            self.chk_custom.setChecked(bool(self.cfg.get("custom_res")))
            for w in (cw, ch, self.chk_aspect, self.chk_auto_skip):
                w.setEnabled(self.chk_custom.isChecked())
            self.vfmt = None; self.chk_interp = None; self.chk_upscale = None
        elif self.mode == "gif":
            self.chk_upscale = QCheckBox("放大动图分辨率")
            self.chk_upscale.setChecked(True)
            self.chk_interp = QCheckBox("同时插帧（勾选后执行）")
            self.ie = QComboBox()
            fill_engine_combo(self.ie, INTERP_SPEC, INTERP_ENGINE_GUIDE)
            self.im = QComboBox()
            self.isc = QComboBox()
            for s in (2, 4):
                self.isc.addItem(f"{s} 倍", s)
            self.gfmt = QComboBox()
            for label, val in [("GIF", "gif"), ("APNG", "apng"), ("动态 WEBP", "webp"),
                               ("MP4 视频", "mp4"), ("WEBM 视频", "webm")]:
                self.gfmt.addItem(label, val)
            idx = self.gfmt.findData(str(self.cfg.get("gif_format", "gif") or "gif"))
            if idx >= 0:
                self.gfmt.setCurrentIndex(idx)
            self.gloop = QSpinBox(); self.gloop.setRange(0, 100)
            self.gloop.setValue(max(0, min(100, int(self.cfg.get("gif_loop", 0)))))
            self.gcolors = QSpinBox(); self.gcolors.setRange(16, 256); self.gcolors.setValue(256)
            self.gcolors.setValue(max(16, min(256, int(self.cfg.get("gif_colors", 256)))))
            self.goptimize = QComboBox()
            for label, val in [("关闭", 0), ("标准", 1), ("强", 2), ("最大", 3)]:
                self.goptimize.addItem(label, val)
            idx = self.goptimize.findData(int(self.cfg.get("gif_optimize", 1)))
            if idx >= 0:
                self.goptimize.setCurrentIndex(idx)
            self.galpha = QCheckBox("保留透明通道")
            self.galpha.setChecked(bool(self.cfg.get("gif_alpha", True)))
            self.galpha.setToolTip("GIF/APNG/WebP 保留 alpha；GIF 是 1-bit 透明，半透明会按阈值取舍。")
            self.gloopopt = QCheckBox("优化循环 GIF")
            self.gloopopt.setChecked(bool(self.cfg.get("gif_loop_optimize", True)))
            self.gloopopt.setToolTip("多帧统一调色板，减少循环播放跳色；只对 GIF 有效。")
            self.gquality = QSpinBox(); self.gquality.setRange(1, 100); self.gquality.setValue(90)
            self.gquality.setValue(max(1, min(100, int(self.cfg.get("gif_quality", 90)))))
            form.addRow("", self.chk_upscale)
            form.addRow("", self.chk_interp)
            form.addRow("插帧引擎", self.ie)
            form.addRow("插帧模型", self.im)
            form.addRow("插帧倍数", self.isc)
            self.gfmt.setToolTip("GIF 兼容性最好；APNG/WebP 保留完整透明；MP4/WebM 是视频格式，适合发短视频平台。")
            form.addRow(label_tip("输出格式", "GIF 兼容性最好；APNG/WebP 保留完整透明；MP4/WebM 是视频格式，适合发短视频平台。"), self.gfmt)
            form.addRow(label_tip("循环次数", "0 表示无限循环；填 1–100 表示播放几遍后停。"), self.gloop)
            form.addRow(label_tip("颜色数", "GIF 最多 256 色；颜色越多越细腻，但文件更大。"), self.gcolors)
            form.addRow(label_tip("优化等级", "0 关闭；标准/强/最大逐级压缩体积，最大会减少颜色/抖动，可能更小但有轻微色阶。"), self.goptimize)
            form.addRow("", self.galpha)
            form.addRow("", self.gloopopt)
            form.addRow(label_tip("动图质量", "WebP/MP4/WebM 的质量或 CRF 参考；数值越高越清晰、文件越大。"), self.gquality)
            self.chk_interp.toggled.connect(self._toggle_interp)
            self.ie.currentIndexChanged.connect(self._refresh_video_interp_models)
            self.im.currentIndexChanged.connect(self._update_guides)
            self._refresh_video_interp_models()
            self._toggle_interp(False)
            self.chk_custom = None; self.vfmt = None
        else:
            self.vfmt = QComboBox()
            for label, val in [("跟随设置", "settings"), ("MP4", "mp4"), ("MKV", "mkv"),
                               ("MOV", "mov"), ("WEBM", "webm"), ("GIF 动图", "gif"),
                               ("APNG 动图", "apng"), ("动态 WEBP", "webp"),
                               ("保持原格式", "keep")]:
                self.vfmt.addItem(label, val)
            idx = self.vfmt.findData(str(self.cfg.get("vfmt", "settings") or "settings"))
            if idx >= 0:
                self.vfmt.setCurrentIndex(idx)
            self.chk_interp = QCheckBox("超分后同时插帧（勾选后执行）")
            self.ie = QComboBox()
            fill_engine_combo(self.ie, INTERP_SPEC, INTERP_ENGINE_GUIDE)
            self.im = QComboBox()
            self.isc = QComboBox()
            for s in (2, 4):
                self.isc.addItem(f"{s} 倍", s)
            self.target_fps = QSpinBox(); self.target_fps.setRange(0, 240)
            self.target_fps.setSpecialValueText("保持原样"); self.target_fps.setSuffix(" fps")
            self.chk_scene = QCheckBox("转场保护")
            self.trim_start = QDoubleSpinBox(); self.trim_start.setRange(0, 36000); self.trim_start.setDecimals(1); self.trim_start.setMinimumWidth(84)
            self.trim_end = QDoubleSpinBox(); self.trim_end.setRange(0, 36000); self.trim_end.setDecimals(1); self.trim_end.setMinimumWidth(84)
            self.chk_no_up = QCheckBox("仅转格式 / 不放大")
            self.chk_turbo = QCheckBox("Turbo 极速模式（先快速出片，画质略降）")
            self.anim_opt = QComboBox()
            for label, val in [("关闭", 0), ("标准", 1), ("强", 2), ("最大", 3)]:
                self.anim_opt.addItem(label, val)
            idx = self.anim_opt.findData(int(self.cfg.get("gif_optimize", 1)))
            if idx >= 0:
                self.anim_opt.setCurrentIndex(idx)
            self.anim_alpha = QCheckBox("保留透明通道")
            self.anim_alpha.setChecked(bool(self.cfg.get("gif_alpha", True)))
            self.anim_loop = QSpinBox(); self.anim_loop.setRange(0, 100)
            self.anim_loop.setValue(int(self.cfg.get("gif_loop", 0)))
            self.anim_quality = QSpinBox(); self.anim_quality.setRange(1, 100)
            self.anim_quality.setValue(int(self.cfg.get("gif_quality", 90)))
            self.venc_platform = QComboBox()
            for label, val in ENC_PLATFORM_ITEMS:
                self.venc_platform.addItem(label, val)
            idx = self.venc_platform.findData(str(self.cfg.get("venc_platform", "auto") or "auto"))
            if idx >= 0:
                self.venc_platform.setCurrentIndex(idx)
            self.venc_codec = QComboBox()
            for label, val in ENC_CODEC_ITEMS:
                self.venc_codec.addItem(label, val)
            idx = self.venc_codec.findData(str(self.cfg.get("venc_codec", "h264") or "h264"))
            if idx >= 0:
                self.venc_codec.setCurrentIndex(idx)
            self.quality_mode = QComboBox()
            self.quality_mode.addItem("CRF 质量", "crf")
            self.quality_mode.addItem("固定码率", "bitrate")
            idx = self.quality_mode.findData(str(self.cfg.get("quality_mode", "crf") or "crf"))
            if idx >= 0:
                self.quality_mode.setCurrentIndex(idx)
            self.crf = QSpinBox(); self.crf.setRange(0, 51)
            self.crf.setValue(int(self.cfg.get("crf", 23)))
            self.vbitrate = QLineEdit(str(self.cfg.get("vbitrate", "6000k")))
            self.vbitrate.setPlaceholderText("如 6000k")
            self.encoder_hint = QLabel("")
            self.encoder_hint.setStyleSheet("color:#9fb3c8; font-size:12px;")
            self.venc_platform.currentIndexChanged.connect(self._update_encoder_hint)
            self.venc_codec.currentIndexChanged.connect(self._update_encoder_hint)
            self.quality_mode.currentIndexChanged.connect(self._toggle_quality_mode)
            self.vfmt.currentIndexChanged.connect(self._update_encoder_hint)
            self._update_encoder_hint()
            trim_row = QHBoxLayout(); trim_row.addWidget(QLabel("始")); trim_row.addWidget(self.trim_start, 1)
            trim_row.addWidget(QLabel("终")); trim_row.addWidget(self.trim_end, 1)
            qrow = QHBoxLayout()
            qrow.addWidget(self.quality_mode, 1)
            qrow.addWidget(self.crf)
            self.vfmt.setToolTip("视频输出格式：MP4 最通用；MKV 适合多轨；GIF/APNG/WebP 是动图。")
            self.chk_no_up.setToolTip("只转格式/不放大：保留原分辨率，只换封装或编码，速度快很多。")
            self.chk_turbo.setToolTip("Turbo 极速模式：自动换成“动漫快速模型 + RIFE 补帧”，牺牲一点细节换速度；\n赶时间或先看效果时开，成片要求高时关掉。")
            form.addRow(label_tip("输出格式", "MP4 最通用；MKV 适合多轨；GIF/APNG/WebP 是动图。"), self.vfmt)
            form.addRow(label_tip("编码平台", "NVIDIA/AMD/Intel 用硬件编码，速度最快；软件编码兼容性最好。\n硬件不可用时会自动回退软件，不会让任务失败。"), self.venc_platform)
            form.addRow(label_tip("编码格式", "H.264 兼容性最好；H.265 体积更小；AV1 压缩率最高但更慢；ProRes 适合剪辑中间格式，建议 MOV。"), self.venc_codec)
            form.addRow(label_tip("视频质量", "CRF 数值越小越清晰、文件越大；固定码率适合平台限制。\n常用 CRF 18–26；6 Mbps 适合 1080p 上传。"), qrow)
            self.bitrate_label = label_tip("目标码率", "固定码率模式使用，例如 6000k（约 6 Mbps）；CRF 模式不会用到这一项。")
            form.addRow(self.bitrate_label, self.vbitrate)
            form.addRow("", self.encoder_hint)
            form.addRow("", self.chk_no_up)
            form.addRow("", self.chk_turbo)
            form.addRow("", self.chk_interp)
            form.addRow(label_tip("插帧引擎", "插帧：在相邻帧之间补过渡帧，让运动更顺；不同显卡适合不同引擎。"), self.ie)
            form.addRow(label_tip("插帧模型", "按动画/实拍选模型；选错会出现重影或果冻感。"), self.im)
            form.addRow(label_tip("插帧倍数", "2 倍=帧率翻倍；4 倍更顺但编码更慢、文件更大。"), self.isc)
            form.addRow(label_tip("指定帧率", "填 0 表示保持原帧率、只按倍数补；填具体值则统一输出到该帧率。"), self.target_fps)
            form.addRow("", self.chk_scene)
            hint = QLabel("裁剪片段（秒，0 表示不裁剪）"); hint.setStyleSheet("color:#9fb3c8;")
            form.addRow(hint)
            form.addRow(trim_row)
            self.anim_alpha.setToolTip("GIF/APNG/WebP 保留透明；MP4 不保留，WebM 的 alpha 也取决于播放器。")
            self.anim_opt.setToolTip("只在输出 GIF/APNG/WebP 时生效；MP4/MKV 导出不会用到这一项。")
            self.anim_loop.setToolTip("0 表示无限循环；1–100 表示播放几遍后停。")
            self.anim_quality.setToolTip("WebP/MP4/WebM 的质量参考；GIF 主要看颜色数和优化等级。")
            form.addRow(label_tip("动图优化等级", "输出 GIF/APNG/WebP 时生效；GIF 逐级压缩调色板，最大体积最小。"), self.anim_opt)
            form.addRow("", self.anim_alpha)
            form.addRow("动图循环次数", self.anim_loop)
            form.addRow(label_tip("动图质量", "WebP/MP4/WebM 的质量参考；GIF 看颜色数和优化等级。"), self.anim_quality)
            self.chk_custom = None
            self.chk_turbo.toggled.connect(self._toggle_turbo)
            self.chk_interp.toggled.connect(self._toggle_interp)
            self.ie.currentIndexChanged.connect(self._refresh_video_interp_models)
            self.im.currentIndexChanged.connect(self._update_guides)
            self.vfmt.currentIndexChanged.connect(self._toggle_anim_options)
            self._refresh_video_interp_models()
            self._toggle_interp(False)
            self._toggle_anim_options()
            QTimer.singleShot(0, self._toggle_quality_mode)

        self.lbl_summary = QLabel("")
        self.lbl_summary.setWordWrap(True)
        self.lbl_summary.setStyleSheet("color:#8b98a8; font-size:12px;")
        form.addRow("", self.lbl_summary)
        self.engine.currentIndexChanged.connect(self._refresh_engine)
        self.style.currentIndexChanged.connect(self._apply_style)
        self.model.currentIndexChanged.connect(self._update_summary)
        self.model.currentIndexChanged.connect(self._update_guides)
        self.scale.currentIndexChanged.connect(self._update_summary)
        self.noise.currentIndexChanged.connect(self._update_summary)

        for c in self.findChildren(QComboBox):
            c.setMaximumWidth(215)
            c.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            c.setMinimumContentsLength(7)
        for s in self.findChildren(QSpinBox):
            s.setMaximumWidth(112)
        for d in self.findChildren(QDoubleSpinBox):
            d.setMaximumWidth(100)
        for e in self.findChildren(QLineEdit):
            if e is not self.outdir:
                e.setMaximumWidth(215)
        if hasattr(self, "ie"):
            self.ie.setMaximumWidth(100)
            self.im.setMaximumWidth(150)
            self.isc.setMaximumWidth(78)
        if hasattr(self, "anim_quality"):
            self.anim_quality.setMaximumWidth(112)
        if hasattr(self, "crf"):
            self.crf.setMaximumWidth(90)
            self.vbitrate.setMaximumWidth(110)
            self.quality_mode.setMaximumWidth(125)
            self.venc_platform.setMaximumWidth(180)
            self.venc_codec.setMaximumWidth(150)
        if hasattr(self, "trim_start"):
            self.trim_start.setMaximumWidth(100)
            self.trim_end.setMaximumWidth(100)

    # ---------- 动态选项 ----------
    def _refresh_engine(self):
        if self.mode == "interp":
            return
        eng = str(self.engine.currentData() or "Real-ESRGAN")
        spec = ENGINE_SPEC[eng]
        previous = self.model.currentData()
        self.model.clear()
        self.model.addItem("自动选择（推荐）", "auto")
        self.model.setItemData(0, model_item_tip(eng, "auto"), Qt.ToolTipRole)
        for val, label in spec["models"]:
            self.model.addItem(label, val)
            self.model.setItemData(self.model.count() - 1, model_item_tip(eng, val), Qt.ToolTipRole)
        if previous == "auto":
            self.model.setCurrentIndex(0)
        elif previous:
            idx = self.model.findData(previous)
            if idx >= 0:
                self.model.setCurrentIndex(idx)
        self.scale.clear()
        for s in spec["scales"]:
            self.scale.addItem(f"{s} 倍", s)
        self.noise.blockSignals(True)
        self.noise.clear()
        if spec["noise"] is None:
            self.noise.addItem("不适用", 0)
            self.noise.setEnabled(False)
        else:
            lo, hi = spec["noise"]
            defaults = {0: "0 - 无/保守", 1: "1 - 轻度", 2: "2 - 中等", 3: "3 - 较强"}
            for n in range(lo, hi + 1):
                label = f"{n} - 无降噪" if n < 0 else defaults.get(n, f"{n} - 更强")
                self.noise.addItem(label, n)
            self.noise.setEnabled(True)
            self.noise.setCurrentIndex(max(0, self.noise.findData(0 if eng == "Real-CUGAN" else 3)))
        self.noise.blockSignals(False)
        self.chk_tta.setEnabled(bool(spec["tta"]))
        if not spec["tta"]:
            self.chk_tta.setChecked(False)
        self._update_summary()
        self._update_guides()

    def _update_guides(self):
        """把人话提示挂到下拉框/模型项上，不再在下面塞深色说明条。"""
        try:
            if self.mode == "interp":
                eng = str(self.ieng.currentData() or "RIFE")
                model = self.imodel.currentData()
                short, detail = INTERP_ENGINE_GUIDE.get(eng, ("", "适合当前视频"))
                self.ieng.setToolTip(f"{short}：{detail}" if short else detail)
                self.imodel.setToolTip(model_item_tip(eng, str(model or "")))
                return

            if self.mode == "image":
                eng = str(self.engine.currentData() or "Real-ESRGAN")
                model = self.model.currentData()
                short, detail = ENGINE_GUIDE.get(eng, ("", "适合当前素材"))
                self.engine.setToolTip(f"{short}：{detail}" if short else detail)
                self.model.setToolTip(model_item_tip(eng, str(model or "")))
                return

            if hasattr(self, "ie") and hasattr(self, "im"):
                eng = str(self.ie.currentData() or "RIFE")
                model = self.im.currentData()
                short, detail = INTERP_ENGINE_GUIDE.get(eng, ("", "适合当前视频"))
                self.ie.setToolTip(f"{short}：{detail}" if short else detail)
                self.im.setToolTip(model_item_tip(eng, str(model or "")))
        except Exception:
            pass

    def _refresh_interp(self):
        eng = str(self.ieng.currentData() or "RIFE")
        previous = self.imodel.currentData()
        self.imodel.clear()
        self.imodel.addItem("自动选择（推荐）", "auto")
        self.imodel.setItemData(0, model_item_tip(eng, "auto"), Qt.ToolTipRole)
        for val, label in INTERP_SPEC[eng]["models"]:
            self.imodel.addItem(label, val)
            self.imodel.setItemData(self.imodel.count() - 1, model_item_tip(eng, val), Qt.ToolTipRole)
        idx = 0 if previous == "auto" else self.imodel.findData(previous)
        self.imodel.setCurrentIndex(max(0, idx))
        self._update_guides()

    def _refresh_video_interp_models(self):
        if not hasattr(self, "ie") or self.ie is None:
            return
        eng = str(self.ie.currentData() or "RIFE")
        previous = self.im.currentData()
        self.im.clear()
        self.im.addItem("自动选择（推荐）", "auto")
        self.im.setItemData(0, model_item_tip(eng, "auto"), Qt.ToolTipRole)
        for val, label in INTERP_SPEC[eng]["models"]:
            self.im.addItem(label, val)
            self.im.setItemData(self.im.count() - 1, model_item_tip(eng, val), Qt.ToolTipRole)
        idx = 0 if previous == "auto" else self.im.findData(previous)
        self.im.setCurrentIndex(max(0, idx))
        self._update_guides()

    def _update_encoder_hint(self):
        if not hasattr(self, "venc_platform") or not hasattr(self, "venc_codec"):
            return
        platform = str(self.venc_platform.currentData() or "auto")
        codec = str(self.venc_codec.currentData() or "h264")
        enc = resolve_video_encoder(platform, codec)
        self.cfg["venc_platform"] = platform
        self.cfg["venc_codec"] = codec
        self.encoder_hint.setText(f"实际编码器：{enc}")
        self.encoder_hint.setToolTip(f"当前平台 {platform}，格式 {codec}，实际调用 {enc}")

    def _toggle_quality_mode(self):
        if not hasattr(self, "quality_mode"):
            return
        bitrate = str(self.quality_mode.currentData()) == "bitrate"
        self.crf.setEnabled(not bitrate)
        self.crf.setVisible(not bitrate)
        if hasattr(self, "bitrate_label"):
            self.bitrate_label.setVisible(bitrate)
        self.vbitrate.setVisible(bitrate)
        self.vbitrate.setEnabled(bitrate)

    def _set_combo_data(self, combo, value):
        if combo is None:
            return
        idx = combo.findData(value)
        if idx >= 0:
            combo.setCurrentIndex(idx)

    def _toggle_turbo(self, on: bool):
        if not on:
            return
        self._set_combo_data(self.engine, "Real-ESRGAN")
        idx = self.model.findData("realesr-animevideov3")
        if idx >= 0:
            self.model.setCurrentIndex(idx)
        self.chk_tta.setChecked(False)
        self._set_combo_data(self.ie, "RIFE")
        self._refresh_video_interp_models()
        idx = self.im.findData("rife-v4.6")
        if idx >= 0:
            self.im.setCurrentIndex(idx)
        if hasattr(self, "chk_interp"):
            self.chk_interp.setChecked(True)

    def _toggle_interp(self, on: bool):
        # 这些控件始终可选：勾选框只决定“本次是否执行插帧”，
        # 不勾也能先把引擎/模型/帧率选好，避免整排灰掉让人以为坏了。
        for w in (getattr(self, "ie", None), getattr(self, "im", None), getattr(self, "isc", None),
                  getattr(self, "target_fps", None), getattr(self, "chk_scene", None)):
            if w is not None:
                w.setEnabled(True)
                if hasattr(w, "setToolTip"):
                    w.setToolTip("先选好即可；只有勾选上面的“同时插帧/超分后同时插帧”才会执行。")

    def _toggle_anim_options(self):
        if not hasattr(self, "anim_opt"):
            return
        anim = str(self.vfmt.currentData()) in ("gif", "apng", "webp")
        # 动图参数也保持可选，方便先设好再切输出格式；是否生效由格式决定。
        for w in (self.anim_opt, self.anim_alpha, self.anim_loop, self.anim_quality):
            w.setEnabled(True)
        for w in (getattr(self, "venc_platform", None), getattr(self, "venc_codec", None),
                  getattr(self, "quality_mode", None), getattr(self, "crf", None),
                  getattr(self, "vbitrate", None)):
            if w is not None:
                w.setEnabled(not anim)
        if hasattr(self, "encoder_hint"):
            if anim:
                self.encoder_hint.setText("动图输出：不需要视频编码器")
            else:
                self._update_encoder_hint()

    def _update_summary(self):
        if self.mode == "interp":
            return
        try:
            self.lbl_summary.setText(
                f"{self.engine.currentData()} · {self.model.currentData()} · "
                f"{self.scale.currentData()}x · 降噪 {self.noise.currentData()}")
        except Exception:
            pass

    def _apply_preset(self, idx: int):
        if idx <= 0 or idx >= len(self.PRESETS):
            return
        d = self.PRESETS[idx][1]
        if self.mode == "interp":
            if d.get("interp_engine"):
                self._set_combo_data(self.ieng, d["interp_engine"])
                self._refresh_interp()
            if d.get("interp_model"):
                j = self.imodel.findData(d["interp_model"])
                if j >= 0:
                    self.imodel.setCurrentIndex(j)
            if d.get("interp_scale"):
                j = self.mult.findData(d["interp_scale"])
                if j >= 0:
                    self.mult.setCurrentIndex(j)
            if d.get("target_fps"):
                self.target_fps.setValue(d["target_fps"])
            return
        if d.get("engine"):
            self._set_combo_data(self.engine, d["engine"])
        if self.mode in ("gif", "video"):
            if d.get("interp_engine"):
                self._set_combo_data(self.ie, d["interp_engine"])
                self._refresh_video_interp_models()
            if d.get("interp_model"):
                j = self.im.findData(d["interp_model"])
                if j >= 0:
                    self.im.setCurrentIndex(j)
            if d.get("interp_scale"):
                j = self.isc.findData(d["interp_scale"])
                if j >= 0:
                    self.isc.setCurrentIndex(j)
        if d.get("model"):
            j = self.model.findData(d["model"])
            if j >= 0:
                self.model.setCurrentIndex(j)
        if d.get("scale"):
            j = self.scale.findData(d["scale"])
            if j >= 0:
                self.scale.setCurrentIndex(j)
        if d.get("noise") is not None:
            j = self.noise.findData(d["noise"])
            if j >= 0:
                self.noise.setCurrentIndex(j)
        if d.get("no_upscale") and hasattr(self, "chk_no_up"):
            self.chk_no_up.setChecked(True)
        if self.mode in ("gif", "video") and d.get("interp") is not None:
            self.chk_interp.setChecked(bool(d["interp"]))

    def _apply_style(self, idx: int):
        """画风只做参数映射；选“自动”不强行改用户当前参数。"""
        if self.mode == "interp" or idx <= 0 or idx >= len(self.STYLE_PRESETS):
            return
        d = self.STYLE_PRESETS[idx][1]
        if not d:
            return
        widgets = [self.engine, self.model, self.scale, self.noise, self.chk_tta]
        old = [w.blockSignals(True) for w in widgets]
        try:
            if d.get("engine"):
                self._set_combo_data(self.engine, d["engine"])
                self._refresh_engine()
            if self.model.currentData() != "auto" and d.get("model"):
                j = self.model.findData(d["model"])
                if j >= 0:
                    self.model.setCurrentIndex(j)
            if d.get("scale"):
                j = self.scale.findData(d["scale"])
                if j >= 0:
                    self.scale.setCurrentIndex(j)
            if d.get("noise") is not None:
                j = self.noise.findData(d["noise"])
                if j >= 0:
                    self.noise.setCurrentIndex(j)
            if d.get("tta") is not None:
                self.chk_tta.setChecked(bool(d["tta"]))
        finally:
            for w, state in zip(widgets, old):
                w.blockSignals(state)
        self._update_summary()

    # ---------- 列表 ----------
    def _supported_exts(self) -> set:
        if self.mode == "image":
            return IMAGE_EXT
        if self.mode == "gif":
            return ANIM_EXT
        return VIDEO_EXT | GIF_EXT

    def _filter(self) -> str:
        if self.mode == "image":
            return "图片 (*.png *.jpg *.jpeg *.webp *.bmp *.tif *.tiff *.jfif *.psd *.avif *.heic *.heif)"
        if self.mode == "gif":
            return "动图 (*.gif *.apng *.webp)"
        return "视频/动图 (*.mp4 *.mov *.mkv *.avi *.webm *.wmv *.flv *.m4v *.mpg *.mpeg *.gif *.apng *.ts *.3gp)"

    def _path_key(self, p: Path) -> str:
        try:
            return os.path.normcase(str(Path(p).resolve()))
        except Exception:
            return os.path.normcase(str(Path(p).absolute()))

    def _init_watch(self):
        self.watch_timer = QTimer(self)
        self.watch_timer.setInterval(5000)
        self.watch_timer.timeout.connect(self._scan_watch)
        self.chk_watch.toggled.connect(self._toggle_watch)
        self._update_watch_label()
        enabled = bool(self.cfg.get(f"watch_enabled_{self.mode}", False)) and bool(self.watch_dir)
        self.chk_watch.setEnabled(bool(self.watch_dir))
        self.chk_watch.blockSignals(True)
        self.chk_watch.setChecked(enabled)
        self.chk_watch.blockSignals(False)
        if enabled:
            self.watch_timer.start()
            QTimer.singleShot(1200, self._scan_watch)

    def _update_watch_label(self):
        if not hasattr(self, "watch_lbl"):
            return
        if self.watch_dir:
            self.watch_lbl.setText("工作文件夹：" + self.watch_dir)
            self.watch_lbl.setToolTip(self.watch_dir)
        else:
            self.watch_lbl.setText("工作文件夹：未选择")
            self.watch_lbl.setToolTip("点左侧“选择工作文件夹”设置长期素材目录")

    def _save_watch_cfg(self):
        self.cfg[f"watch_dir_{self.mode}"] = self.watch_dir
        self.cfg[f"watch_enabled_{self.mode}"] = bool(self.chk_watch.isChecked())
        save_cfg(self.cfg)

    def _toggle_watch(self, on: bool):
        if not hasattr(self, "watch_timer"):
            return
        self._save_watch_cfg()
        if on and self.watch_dir:
            self.watch_timer.start()
            self._scan_watch()
        else:
            self.watch_timer.stop()

    def showEvent(self, event):
        super().showEvent(event)
        # 只让当前可见的标签页轮询“持续读取”，隐藏页不扫盘、不占 CPU。
        if getattr(self, "watch_timer", None) and self.chk_watch.isChecked() and self.watch_dir:
            if not self.watch_timer.isActive():
                self.watch_timer.start()
                QTimer.singleShot(800, self._scan_watch)

    def hideEvent(self, event):
        if getattr(self, "watch_timer", None):
            self.watch_timer.stop()
        super().hideEvent(event)

    def _scan_watch(self):
        if not self.chk_watch.isChecked() or not self.watch_dir:
            return
        root = Path(self.watch_dir)
        if not root.is_dir():
            self._set_status("工作文件夹不存在")
            return
        outdir = Path(self.outdir.text().strip() or self.cfg.get("outdir", ""))
        try:
            outdir = outdir.resolve()
        except Exception:
            outdir = None
        new = []
        try:
            for p in root.rglob("*"):
                if not p.is_file() or p.suffix.lower() not in self._supported_exts():
                    continue
                if outdir is not None:
                    try:
                        if p.resolve() == outdir or outdir in p.resolve().parents:
                            continue
                    except Exception:
                        pass
                key = self._path_key(p)
                if key not in self._watch_seen:
                    new.append(p)
        except Exception as e:
            self._set_status(f"读取失败：{e}")
            return
        if new:
            self.add_paths(new, root)
            self._set_status(f"持续读取：新增 {len(new)} 个文件")

    def _pick_files(self):
        files, _ = QFileDialog.getOpenFileNames(self, "选择文件", "", self._filter())
        if files:
            self.add_paths([Path(f) for f in files])

    def _pick_dir(self):
        d = QFileDialog.getExistingDirectory(self, "选择工作文件夹")
        if not d:
            return
        self.watch_dir = d
        self._watch_seen.clear()
        self._update_watch_label()
        self.chk_watch.setEnabled(True)
        self.chk_watch.blockSignals(True)
        self.chk_watch.setChecked(True)
        self.chk_watch.blockSignals(False)
        self._save_watch_cfg()
        base = Path(d)
        self.add_paths([p for p in base.rglob("*") if p.suffix.lower() in self._supported_exts()], base)
        if hasattr(self, "watch_timer"):
            self.watch_timer.start()

    def _pick_outdir(self):
        d = QFileDialog.getExistingDirectory(self, "选择输出目录", self.outdir.text())
        if d:
            self.outdir.setText(d)

    def _open_outdir(self):
        d = self.outdir.text().strip() or self.cfg["outdir"]
        Path(d).mkdir(parents=True, exist_ok=True)
        open_path(d)

    def _settings(self):
        dlg = SettingsDialog(self.cfg, self)
        if dlg.exec():
            if self.cfg.get("param_memory") == "default" and hasattr(self, "venc_platform"):
                idx = self.venc_platform.findData("auto")
                if idx >= 0:
                    self.venc_platform.setCurrentIndex(idx)
                self._update_encoder_hint()
            self.outdir.setText(self.cfg.get("outdir", ""))
            apply_theme(self.cfg)
            self.log.emit("设置已保存")

    def add_paths(self, paths, base: Path | None = None):
        existing = set()
        for r in range(self.table.rowCount()):
            item = self.table.item(r, 0)
            if item is not None:
                key = item.data(Qt.UserRole)
                if key:
                    existing.add(self._path_key(Path(str(key))))
        for p in paths:
            if not p.is_file():
                continue
            key = self._path_key(p)
            if key in existing:
                continue
            ext = p.suffix.lower()
            if self.mode == "image" and ext not in IMAGE_EXT:
                continue
            if self.mode == "gif" and ext not in (GIF_EXT | {".apng", ".webp"}):
                continue
            if self.mode == "video" and ext not in (VIDEO_EXT | GIF_EXT):
                continue
            if self.mode == "interp" and ext not in (VIDEO_EXT | GIF_EXT):
                continue
            r = self.table.rowCount()
            self.table.insertRow(r)
            it = QTableWidgetItem(p.name)
            it.setData(Qt.UserRole, str(p))
            rel = None
            if base is not None:
                try:
                    rel = p.relative_to(base)
                except Exception:
                    rel = None
            if rel is not None:
                it.setData(ROLE_REL, str(rel))
                it.setToolTip(f"{p}\n相对路径：{rel}")
            else:
                it.setToolTip(str(p))
            self.table.setItem(r, 0, it)
            kind = {"image": "图片", "gif": "动图", "video": ("动图" if ext in GIF_EXT else "视频"), "interp": "视频"}[self.mode]
            self.table.setItem(r, 1, QTableWidgetItem(kind))
            s = QTableWidgetItem("等待")
            s.setForeground(QColor("#9fb3c8"))
            self.table.setItem(r, 2, s)
            self.table.setItem(r, 3, QTableWidgetItem("—"))
            self.table.setItem(r, 4, QTableWidgetItem(""))
            existing.add(key)
            self._watch_seen.add(key)
        self._set_status(f"共 {self.table.rowCount()} 个文件")

    def analyze(self):
        path = None
        row = self.table.currentRow()
        if row >= 0:
            item = self.table.item(row, 0)
            if item is not None and item.data(Qt.UserRole):
                path = Path(str(item.data(Qt.UserRole)))
        if path is None and self.table.rowCount():
            item = self.table.item(0, 0)
            if item is not None and item.data(Qt.UserRole):
                path = Path(str(item.data(Qt.UserRole)))
        AnalyzeDialog(path, self.apply_recommend, self).exec()

    def apply_recommend(self, rec: dict):
        if not rec or self.mode == "interp":
            return
        eng = str(rec.get("engine") or "")
        if eng and eng in ENGINE_SPEC:
            self._set_combo_data(self.engine, eng)
            self._refresh_engine()
        idx = self.model.findData(rec.get("model"))
        if idx >= 0:
            self.model.setCurrentIndex(idx)
        idx = self.scale.findData(rec.get("scale"))
        if idx >= 0:
            self.scale.setCurrentIndex(idx)
        idx = self.noise.findData(rec.get("noise"))
        if idx >= 0:
            self.noise.setCurrentIndex(idx)
        self._update_summary()
        self._set_status(f"已应用推荐：{rec.get('preset','')}")

    def _remove_selected(self):
        if self.worker and self.worker.isRunning():
            return
        rows = sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True)
        for r in rows:
            self.table.removeRow(r)

    def _clear(self):
        if self.worker and self.worker.isRunning():
            return
        self._clear_active_job()
        self.table.setRowCount(0)
        self.progress.setValue(0)
        self._set_status("就绪")

    def _set_status(self, text):
        self.eta.setText(text)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths, base = [], None
        for url in e.mimeData().urls():
            p = Path(url.toLocalFile())
            if p.is_dir():
                exts = self._supported_exts()
                if base is None:
                    base = p
                paths += [x for x in p.rglob("*") if x.suffix.lower() in exts]
            elif p.is_file():
                paths.append(p)
        if paths:
            self.add_paths(paths, base)

    def closeEvent(self, e):
        if hasattr(self, "watch_timer"):
            self.watch_timer.stop()
        if self.worker and self.worker.isRunning():
            self._save_active_job(force=True)
        super().closeEvent(e)

    def _menu(self, pos):
        item = self.table.itemAt(pos)
        if not item:
            return
        row = item.row()
        menu = QMenu(self)
        act_open = menu.addAction("打开源文件")
        act_folder = menu.addAction("打开所在文件夹")
        act_remove = menu.addAction("从列表移除")
        act = menu.exec(self.table.viewport().mapToGlobal(pos))
        path = Path(self.table.item(row, 0).data(Qt.UserRole))
        if act == act_open:
            open_path(str(path))
        elif act == act_folder:
            open_path(str(path.parent))
        elif act == act_remove:
            self.table.removeRow(row)

    # ---------- 运行 ----------
    def _collect_cfg(self) -> dict:
        c = copy.deepcopy(self.cfg)
        c["outdir"] = self.outdir.text().strip() or self.cfg.get("outdir")
        if self.mode == "interp":
            c["interp"] = True
            c["interp_engine"] = str(self.ieng.currentData() or "RIFE")
            model = self.imodel.currentData()
            c["interp_model"] = (resolve_auto_interp_model(c["interp_engine"], self.style.currentData() if hasattr(self, "style") else "")
                                 if model == "auto" else model)
            c["interp_scale"] = self.mult.currentData()
            c["target_fps"] = self.target_fps.value()
            c["scene_protect"] = self.chk_scene.isChecked()
            c["rename_suffix"] = self.cfg.get("rename_suffix", "") or f"_{c['interp_scale']}倍帧"
            return c
        c["engine"] = str(self.engine.currentData() or "Real-ESRGAN")
        model = self.model.currentData()
        c["model"] = (resolve_auto_model(c["engine"], str(self.style.currentData() or ""), self.mode)
                      if model == "auto" else model)
        c["scale"] = self.scale.currentData()
        c["noise"] = self.noise.currentData() if self.noise.isEnabled() else 0
        c["style"] = self.style.currentData()
        c["tta"] = bool(self.chk_tta.isChecked())
        if self.mode == "image":
            c["custom_res"] = self.chk_custom.isChecked()
            c["cust_w"] = self.cust_w.value()
            c["cust_h"] = self.cust_h.value()
            c["keep_aspect"] = self.chk_aspect.isChecked()
            c["auto_skip"] = self.chk_auto_skip.isChecked()
            c["fmt"] = self.fmt.currentData()
            c["quality"] = self.quality.value()
            c["rename_prefix"] = self.prefix.text()
            c["rename_suffix"] = self.suffix.text()
            c["rename_index"] = self.chk_index.isChecked()
            c["preserve"] = self.chk_preserve.isChecked()
            c["no_upscale"] = self.chk_no_up.isChecked()
        if self.mode == "gif":
            c["upscale"] = self.chk_upscale.isChecked()
            c["interp"] = self.chk_interp.isChecked()
            c["interp_engine"] = str(self.ie.currentData() or "RIFE")
            c["interp_model"] = self.im.currentData()
            if c["interp_model"] == "auto":
                c["interp_model"] = resolve_auto_interp_model(c["interp_engine"], c.get("style", ""))
            c["interp_scale"] = self.isc.currentData()
            c["gif_format"] = self.gfmt.currentData()
            c["gif_loop"] = self.gloop.value()
            c["gif_colors"] = self.gcolors.value()
            c["gif_optimize"] = int(self.goptimize.currentData())
            c["gif_alpha"] = self.galpha.isChecked()
            c["gif_loop_optimize"] = self.gloopopt.isChecked()
            c["gif_quality"] = self.gquality.value()
        if self.mode == "video":
            c["interp"] = self.chk_interp.isChecked()
            c["interp_engine"] = str(self.ie.currentData() or "RIFE")
            c["interp_model"] = self.im.currentData()
            if c["interp_model"] == "auto":
                c["interp_model"] = resolve_auto_interp_model(c["interp_engine"], c.get("style", ""))
            c["interp_scale"] = self.isc.currentData()
            c["target_fps"] = self.target_fps.value()
            c["scene_protect"] = self.chk_scene.isChecked()
            c["trim_start"] = float(self.trim_start.value())
            c["trim_end"] = float(self.trim_end.value())
            c["vfmt"] = self.vfmt.currentData()
            c["venc_platform"] = str(self.venc_platform.currentData() or "auto")
            c["venc_codec"] = str(self.venc_codec.currentData() or "h264")
            c["encoder"] = "auto"
            c["quality_mode"] = str(self.quality_mode.currentData() or "crf")
            c["crf"] = self.crf.value()
            c["vbitrate"] = self.vbitrate.text().strip() or "6000k"
            if c["vfmt"] in ("mp4", "mkv", "mov", "webm"):
                c["container"] = c["vfmt"]
            elif c["vfmt"] == "settings":
                c["container"] = self.cfg.get("container", "mp4")
            c["gif_optimize"] = int(self.anim_opt.currentData())
            c["gif_alpha"] = self.anim_alpha.isChecked()
            c["gif_loop"] = self.anim_loop.value()
            c["gif_quality"] = self.anim_quality.value()
            c["gif_loop_optimize"] = bool(self.cfg.get("gif_loop_optimize", True))
            c["no_upscale"] = self.chk_no_up.isChecked()
            c["turbo"] = self.chk_turbo.isChecked()
            if c["turbo"]:
                c["engine"] = "Real-ESRGAN"
                c["model"] = "realesr-animevideov3"
                c["tta"] = False
                c["interp"] = True
                c["interp_engine"] = "RIFE"
                c["interp_model"] = "rife-v4.6"
        if not c.get("rename_suffix"):
            c["rename_suffix"] = self.cfg.get("rename_suffix", "") or ""
        return c

    def _jobs_from_table(self, rows, cfg: dict):
        jobs = []
        for r in rows:
            it = self.table.item(r, 0)
            if it is None:
                continue
            status_item = self.table.item(r, 2)
            if status_item is not None and status_item.text() == "完成" and not cfg.get("reprocess"):
                continue
            rel = it.data(ROLE_REL)
            jobs.append(Job(r, Path(it.data(Qt.UserRole)), Path(rel) if rel else None))
            if status_item is not None:
                status_item.setText("等待")
                status_item.setForeground(QColor("#9fb3c8"))
            if self.table.item(r, 3) is not None:
                self.table.item(r, 3).setText("—")
            if self.table.item(r, 4) is not None:
                self.table.item(r, 4).setText("")
        return jobs

    def _launch_worker(self, jobs, cfg: dict, outdir: Path, resume: bool = False):
        if not jobs:
            return
        self.worker = Worker(jobs, self.mode, cfg, outdir)
        self.worker.sig_item.connect(self._on_item)
        self.worker.sig_log.connect(self.log.emit)
        self.worker.sig_eta.connect(self.eta.setText)
        self.worker.sig_done.connect(self._on_done)
        self._active_cfg = copy.deepcopy(cfg)
        self._active_outdir = Path(outdir)
        self._active_rows = {j.row for j in jobs}
        self._paused = False
        self._shutting_down = False
        self._user_cancelled = False
        self.worker.start()
        self.btn_start.setEnabled(False)
        self.btn_del.setEnabled(False)
        self.btn_clear.setEnabled(False)
        self.btn_pause.setEnabled(True)
        self.btn_pause.setText("暂停")
        self.btn_stop.setEnabled(True)
        self.progress.setValue(0)
        self._set_status("继续上次任务：从第 1 个未完成文件接着跑…" if resume else "正在处理…（参数已锁定到本次任务）")
        self._save_active_job(force=True)

    def start(self):
        if self.worker and self.worker.isRunning():
            return
        rows = list(range(self.table.rowCount()))
        if not rows:
            QMessageBox.information(self, APP_NAME, "请先添加文件")
            return
        outdir = Path(self.outdir.text().strip() or self.cfg["outdir"])
        try:
            outdir.mkdir(parents=True, exist_ok=True)
        except Exception as e:
            QMessageBox.warning(self, APP_NAME, f"输出目录不可用：{e}")
            return
        cfg = copy.deepcopy(self._collect_cfg())
        if cfg.get("delete_source") or cfg.get("replace_original"):
            msg = "将修改/删除源文件，确定继续？" if cfg.get("replace_original") else "成功后删除源文件，确定继续？"
            if QMessageBox.question(self, "确认", msg) != QMessageBox.Yes:
                return
        jobs = self._jobs_from_table(rows, cfg)
        if not jobs:
            QMessageBox.information(self, APP_NAME, "没有需要处理的文件")
            return
        self._launch_worker(jobs, cfg, outdir)

    # ---------- 任务状态持久化 ----------
    def _job_state_rows(self):
        rows = []
        for r in range(self.table.rowCount()):
            if self._active_rows is not None and r not in self._active_rows:
                continue
            it = self.table.item(r, 0)
            if it is None:
                continue
            st = self.table.item(r, 2)
            status = st.text() if st is not None else "等待"
            pct_item = self.table.item(r, 3)
            pct = 0
            try:
                pct = int(str(pct_item.text()).replace("%", "")) if pct_item is not None else 0
            except Exception:
                pct = 0
            out_item = self.table.item(r, 4)
            rows.append({
                "path": str(it.data(Qt.UserRole) or ""),
                "rel": it.data(ROLE_REL) or "",
                "status": status,
                "pct": pct,
                "out": out_item.text() if out_item is not None else "",
            })
        return rows

    def _save_active_job(self, force: bool = False):
        if not self._active_cfg:
            return
        now = time.time()
        if not force and now - self._last_state_save < 1.5:
            return
        self._last_state_save = now
        data = read_active_jobs()
        data[self.mode] = {
            "mode": self.mode,
            "cfg": copy.deepcopy(self._active_cfg),
            "outdir": str(self._active_outdir or ""),
            "jobs": self._job_state_rows(),
            "progress": self.progress.value(),
            "paused": bool(self._paused or self._shutting_down),
            "updated": now,
        }
        write_active_jobs(data)

    def _clear_active_job(self):
        try:
            data = read_active_jobs()
            data.pop(self.mode, None)
            write_active_jobs(data)
        except Exception:
            pass
        self._active_cfg = None
        self._active_outdir = None
        self._active_rows = None

    def _restore_active_job(self, state: dict, auto_start: bool = True):
        """把上次关掉/暂停的任务恢复到列表；已完成的不再跑，当前文件从头重跑。"""
        if not isinstance(state, dict) or state.get("mode") != self.mode:
            return False
        if self.worker and self.worker.isRunning():
            return False
        cfg = state.get("cfg")
        jobs_state = state.get("jobs") or []
        if not isinstance(cfg, dict) or not jobs_state:
            return False
        outdir = str(state.get("outdir") or cfg.get("outdir") or "")
        if not outdir:
            return False
        outdir_p = Path(outdir)
        try:
            outdir_p.mkdir(parents=True, exist_ok=True)
        except Exception:
            return False
        paths = []
        for j in jobs_state:
            p = Path(str(j.get("path") or ""))
            if p.is_file():
                paths.append(p)
        if not paths:
            self._clear_active_job()
            return False

        self.table.setRowCount(0)
        self.add_paths(paths)
        # 按源路径回填相对目录、已完成状态和输出。
        state_by_key = {self._path_key(Path(str(j.get("path", "")))): j for j in jobs_state}
        for r in range(self.table.rowCount()):
            it = self.table.item(r, 0)
            if it is None:
                continue
            key = self._path_key(Path(str(it.data(Qt.UserRole))))
            saved = state_by_key.get(key)
            if not saved:
                continue
            if saved.get("rel"):
                it.setData(ROLE_REL, saved["rel"])
            old = str(saved.get("status", "等待"))
            st = self.table.item(r, 2)
            if st is not None:
                st.setText(old if old in ("完成", "失败") else "等待")
                st.setForeground(QColor("#4ade80" if old == "完成" else "#f87171" if old == "失败" else "#9fb3c8"))
            if self.table.item(r, 3) is not None:
                self.table.item(r, 3).setText(f"{int(saved.get('pct', 0) or 0)}%" if old == "处理中" else ("100%" if old == "完成" else "—"))
            if self.table.item(r, 4) is not None:
                self.table.item(r, 4).setText(str(saved.get("out", "") or ""))
        self.outdir.setText(outdir)
        self._active_cfg = copy.deepcopy(cfg)
        self._active_outdir = outdir_p
        self._active_rows = {r for r in range(self.table.rowCount())}
        self._shutting_down = False
        self._user_cancelled = False
        done_count = sum(1 for r in range(self.table.rowCount())
                         if self.table.item(r, 2) is not None and self.table.item(r, 2).text() == "完成")
        if self.table.rowCount():
            self.progress.setValue(int(done_count * 100 / self.table.rowCount()))

        # 上次正在处理/等待的文件都从头重跑；已完成的跳过。
        resume_rows = []
        for r in range(self.table.rowCount()):
            st = self.table.item(r, 2)
            if st is not None and st.text() == "完成":
                continue
            resume_rows.append(r)
            if st is not None:
                st.setText("等待")
        if not resume_rows:
            self._clear_active_job()
            self._set_status("上次任务已全部完成")
            return False
        jobs = []
        for r in resume_rows:
            it = self.table.item(r, 0)
            rel = it.data(ROLE_REL)
            jobs.append(Job(r, Path(it.data(Qt.UserRole)), Path(rel) if rel else None))
        if auto_start:
            self._launch_worker(jobs, cfg, outdir_p, resume=True)
            first = jobs[0].path.name
            self.progress.setValue(int(done_count * 100 / self.table.rowCount()))
            self._set_status(
                f"已恢复上次任务：已完成 {done_count} 个；从“{first}”继续（当前文件从头重跑）"
            )
        else:
            self._set_status("已恢复上次任务；点“开始处理”继续（使用上次提交的参数）")
        return True

    def _pause(self):
        if not self.worker or not self.worker.isRunning():
            return
        self._paused = not self._paused
        if self._paused:
            self.worker.pause()
            self.btn_pause.setText("继续")
            self._set_status("已暂停（后台挂着，点继续原地恢复）")
        else:
            self.worker.resume()
            self.btn_pause.setText("暂停")
            self._set_status("继续处理…（参数仍按提交时的快照）")
        self._save_active_job(force=True)

    def stop(self):
        if self.worker and self.worker.isRunning():
            self._user_cancelled = True
            self._paused = False
            self._clear_active_job()
            self.worker.cancel()
            self._set_status("正在取消…")

    def shutdown(self):
        """真正退出程序时调用：先保存任务现场，再终止当前子进程。"""
        try:
            self._shutting_down = True
            self._save_active_job(force=True)
            if getattr(self, "watch_timer", None):
                self.watch_timer.stop()
            if self.worker and self.worker.isRunning():
                self.worker.cancel()
                self.worker.wait(3000)
            self._save_active_job(force=True)
        except Exception:
            pass

    def suspend_for_background(self):
        """点窗口 X 后进入后台待机：停持续读取，暂停队列（不杀当前文件）。
        恢复窗口时自动继续，不在后台占 CPU/显卡。"""
        self._bg_auto_paused = False
        try:
            if getattr(self, "watch_timer", None):
                self.watch_timer.stop()
        except Exception:
            pass
        if self.worker and self.worker.isRunning() and not self._paused:
            self._bg_auto_paused = True
            self._pause()
            self._save_active_job(force=True)
            self._set_status("后台待机：当前这一小段收尾后暂停，双击托盘恢复")

    def resume_from_background(self):
        if self._bg_auto_paused and self.worker and self.worker.isRunning() and self._paused:
            self._pause()
        self._bg_auto_paused = False
        try:
            if getattr(self, "watch_timer", None) and self.chk_watch.isChecked() and self.watch_dir:
                self.watch_timer.start()
        except Exception:
            pass

    def _on_item(self, row: int, status: str, pct: int, msg: str):
        if row < 0 or row >= self.table.rowCount():
            return
        s = self.table.item(row, 2)
        if s is None:
            return
        s.setText(status)
        color = {"完成": "#4ade80", "失败": "#f87171", "处理中": "#60a5fa"}.get(status, "#9fb3c8")
        s.setForeground(QColor(color))
        if pct >= 0 and status in ("处理中", "完成"):
            p = self.table.item(row, 3)
            if p is not None:
                p.setText(f"{max(0, min(100, int(pct)))}%")
        if status in ("完成", "失败") and msg:
            it = self.table.item(row, 4)
            if it is not None:
                it.setText(msg)
                it.setToolTip(msg)
        if self._active_rows:
            done = sum(1 for r in self._active_rows
                       if 0 <= r < self.table.rowCount() and self.table.item(r, 2) is not None
                       and self.table.item(r, 2).text() == "完成")
            total = max(1, len(self._active_rows))
        else:
            done = sum(1 for r in range(self.table.rowCount()) if self.table.item(r, 2).text() == "完成")
            total = max(1, self.table.rowCount())
        self.progress.setValue(int((done * 100 + pct) / total))
        # 处理中按 1.5 秒节流；完成/失败立即落盘，崩溃/关机也能知道做到哪。
        self._save_active_job(force=status in ("完成", "失败"))

    def _on_done(self, ok: bool):
        self.btn_start.setEnabled(True)
        self.btn_pause.setEnabled(False)
        self.btn_pause.setText("暂停")
        self._paused = False
        self.btn_stop.setEnabled(False)
        self.btn_del.setEnabled(True)
        self.btn_clear.setEnabled(True)
        if self._shutting_down:
            self._save_active_job(force=True)
            self._set_status("任务现场已保存，下次启动自动继续")
            return
        task_cfg = copy.deepcopy(self._active_cfg or self.cfg)
        task_outdir = str(self._active_outdir or self.outdir.text().strip() or task_cfg.get("outdir", ""))
        self._set_status("全部完成" if ok else "已结束（有失败或取消）")
        if ok:
            self.progress.setValue(100)
        if self._active_rows:
            rows = [r for r in self._active_rows if 0 <= r < self.table.rowCount()]
            done = sum(1 for r in rows if self.table.item(r, 2) is not None and self.table.item(r, 2).text() == "完成")
            failed = sum(1 for r in rows if self.table.item(r, 2) is not None and self.table.item(r, 2).text() == "失败")
        else:
            done = sum(1 for r in range(self.table.rowCount()) if self.table.item(r, 2).text() == "完成")
            failed = sum(1 for r in range(self.table.rowCount()) if self.table.item(r, 2).text() == "失败")
        # 正常结束/用户取消都清掉续跑现场；只有退出程序时才保留。
        self._clear_active_job()
        if task_cfg.get("summary_popup"):
            QMessageBox.information(self, "处理完成", f"完成 {done} 个，失败 {failed} 个。")
        if ok and task_cfg.get("auto_clear"):
            self.table.setRowCount(0)
        if task_cfg.get("finish_sound") and winsound:
            try:
                winsound.MessageBeep()
            except Exception:
                pass
        if ok and task_cfg.get("open_after"):
            open_path(task_outdir)
        if ok and task_cfg.get("shutdown_after"):
            os.system("shutdown /s /t 60")

    def _preview_selected(self):
        row = self.table.currentRow()
        if row < 0:
            QMessageBox.information(self, "预览", "请先在列表里选择一个文件。")
            return
        self._preview(self.table.item(row, 0))

    def _preview_source(self, src: Path):
        if PREVIEW_FN:
            try:
                PREVIEW_FN(str(src), self)
                return
            except Exception:
                pass
        open_path(str(src))

    def _preview(self, item):
        r = item.row()
        out = self.table.item(r, 4).text()
        src = Path(self.table.item(r, 0).data(Qt.UserRole))
        if not out:
            self._preview_source(src)
            return
        p = Path(out)
        if not p.exists():
            self._preview_source(src)
            return
        if self.mode == "image":
            CompareDialog(src, p, self).exec()
        else:
            VideoCompareDialog(src, p, self).exec()


class VideoCompareDialog(QDialog):
    def __init__(self, src: Path, out: Path, parent=None):
        super().__init__(parent)
        self.setWindowTitle("视频画面对比（同一时间点）")
        self.resize(1120, 700)
        lay = QVBoxLayout(self)
        self.view = None
        info = probe_video(out)
        t = max(0.1, (info["duration"] or 1) * 0.4)
        tmp = Path(tempfile.mkdtemp(prefix="aiq_cmp_"))
        a = tmp / "a.png"
        b = tmp / "b.png"
        for srcp, dst in ((src, a), (out, b)):
            subprocess.run([str(FFMPEG), "-hide_banner", "-loglevel", "error", "-y",
                            "-ss", f"{t:.2f}", "-i", str(srcp), "-frames:v", "1", str(dst)],
                           creationflags=CREATE_NO_WINDOW)
        if a.exists() and b.exists():
            self.view = CompareView(a, b)
            lay.addWidget(self.view, 1)
            tip = QLabel(f"取第 {t:.1f} 秒画面 · 拖动分割线对比 · 滚轮缩放")
        else:
            tip = QLabel("无法提取对比帧（源文件可能已删除）")
        tip.setStyleSheet("color:#7f8b9c;")
        lay.addWidget(tip)


class DlssToolCard(QGroupBox):
    """第三方 DLSS 5 工具的启动卡片。

    这里只保存用户本机 exe 路径并启动外部程序，不复制、不打包对方的
    代码、模型或 NVIDIA 运行时；因此不会改变LumaDesk自身的许可证边界。
    """

    def __init__(self, cfg: dict, cfg_key: str, title: str, description: str,
                 repo_url: str, exe_names: list[str], log_fn=None,
                 allow_video: bool = False, parent=None):
        super().__init__(title, parent)
        self.cfg = cfg
        self.cfg_key = cfg_key
        self.repo_url = repo_url
        self.exe_names = exe_names
        self.log_fn = log_fn or (lambda _text: None)
        self.allow_video = allow_video
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

        lay = QVBoxLayout(self)
        lay.setSpacing(8)

        desc = QLabel(description)
        desc.setWordWrap(True)
        desc.setTextFormat(Qt.RichText)
        desc.setOpenExternalLinks(True)
        desc.setStyleSheet("color:#9fb3c8;font-size:12px;line-height:150%;")
        lay.addWidget(desc)

        self.path = QLineEdit(str(self.cfg.get(cfg_key, "") or ""))
        self.path.setPlaceholderText("点“浏览”选择 " + " / ".join(exe_names))
        self.path.setClearButtonEnabled(True)
        self.path.editingFinished.connect(self._save_path)
        brow = QHBoxLayout()
        brow.addWidget(self.path, 1)
        self.btn_browse = QPushButton("浏览")
        self.btn_browse.clicked.connect(self._browse)
        brow.addWidget(self.btn_browse)
        lay.addLayout(brow)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("font-size:11px;")
        lay.addWidget(self.status)

        actions = QHBoxLayout()
        self.btn_launch = QPushButton("启动")
        self.btn_launch.setObjectName("primary")
        self.btn_launch.clicked.connect(self._launch)
        actions.addWidget(self.btn_launch)
        if allow_video:
            self.btn_try = QPushButton("选视频试")
            self.btn_try.setToolTip("选择一个本地视频，启动 Veyra 并直接打开它")
            self.btn_try.clicked.connect(self._try_video)
            actions.addWidget(self.btn_try)
        self.btn_download = QPushButton("下载 / 更新")
        self.btn_download.clicked.connect(self._download)
        actions.addWidget(self.btn_download)
        actions.addStretch()
        lay.addLayout(actions)

        self._refresh_status()

    def _resolve(self) -> Path | None:
        raw = self.path.text().strip().strip('"')
        if not raw:
            return None
        p = Path(raw)
        if p.is_dir():
            # 便携包常见结构：根目录/版本名/Veyra.exe；允许用户直接选上层目录。
            for pattern in (None, "*", "*/*"):
                for name in self.exe_names:
                    candidates = [p / name] if pattern is None else list(p.glob(pattern + "/" + name))
                    for candidate in candidates:
                        if candidate.is_file():
                            return candidate
            return None
        return p if p.is_file() else None

    def _refresh_status(self):
        p = self._resolve()
        if p is not None:
            self.status.setText("● 已找到：" + str(p))
            self.status.setStyleSheet("color:#4ade80;font-size:11px;")
            return
        if self.path.text().strip():
            self.status.setText("● 路径不存在，请重新选择")
            self.status.setStyleSheet("color:#f59e0b;font-size:11px;")
            return
        self.status.setText("● 未配置：先下载，解压后选择程序")
        self.status.setStyleSheet("color:#8fa6bd;font-size:11px;")

    def _save_path(self):
        self.cfg[self.cfg_key] = self.path.text().strip().strip('"')
        save_cfg(self.cfg)
        self._refresh_status()

    def _browse(self):
        p = self._resolve()
        start = str(p.parent if p is not None else Path.home())
        filename, _ = QFileDialog.getOpenFileName(
            self, "选择 " + self.title() + " 程序", start,
            "程序 (*.exe *.vbs);;所有文件 (*)",
        )
        if filename:
            self.path.setText(filename)
            self._save_path()

    def _download(self):
        QDesktopServices.openUrl(QUrl(self.repo_url + "/releases/latest"))

    def _warn_missing(self):
        QMessageBox.warning(
            self, "DLSS 5 实验",
            "还没有找到这个工具。\n\n"
            "请先点“下载 / 更新”到官方 GitHub Releases 下载，解压后点“浏览”选择程序；"
            "不要把第三方 DLL 或运行时直接放进LumaDesk的安装目录。",
        )

    def _popen(self, args: list[str], cwd: str, label: str):
        # 第三方 GUI 不能继承LumaDesk测试/离屏模式的 Qt 环境，否则会卡在
        # qapplication-start，主窗口一直不出来。标准流指到空设备，避免
        # Python 退出后断开管道把第三方 GUI 卡住。
        env = os.environ.copy()
        for key in ("QT_QPA_PLATFORM", "QT_QPA_PLATFORM_PLUGIN_PATH"):
            env.pop(key, None)
        subprocess.Popen(
            args,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.log_fn("[DLSS5] 已启动 " + label)

    def _launch(self):
        p = self._resolve()
        if p is None:
            self._warn_missing()
            return
        try:
            if p.suffix.lower() == ".vbs":
                self._popen(["wscript.exe", str(p)], str(p.parent), p.name)
            else:
                self._popen([str(p)], str(p.parent), p.name)
        except Exception as exc:
            QMessageBox.critical(self, "DLSS 5 实验", "启动失败：" + str(exc))

    def _try_video(self):
        p = self._resolve()
        if p is None:
            self._warn_missing()
            return
        filename, _ = QFileDialog.getOpenFileName(
            self, "选择要用 Veyra 试的视频", str(Path.home()),
            "视频 (*.mp4 *.mkv *.mov *.webm *.avi *.m4v *.ts *.flv);;所有文件 (*)",
        )
        if not filename:
            return
        try:
            self._popen([str(p), filename], str(p.parent), p.name + " → " + Path(filename).name)
        except Exception as exc:
            QMessageBox.critical(self, "DLSS 5 实验", "启动失败：" + str(exc))


class DlssLabPanel(QWidget):
    """DLSS 5 实验页：只把外部工具接成入口，不改现有画质处理链。"""

    def __init__(self, cfg: dict, log_fn=None, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        host = QWidget()
        lay = QVBoxLayout(host)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)

        title = QLabel("DLSS 5 实验")
        title.setStyleSheet("font-size:18px;font-weight:700;color:#ffffff;")
        lay.addWidget(title)
        intro = QLabel(
            "这里不是把 DLSS 5 模型塞进LumaDesk的画质链，而是把两个社区工具接成外部实验入口。"
            "它们做的是“把画面当视频帧重新生成外观”，不是单纯超分；实际效果、显卡兼容和授权以各自项目为准。"
        )
        intro.setWordWrap(True)
        intro.setStyleSheet("color:#9fb3c8;font-size:12px;line-height:160%;")
        lay.addWidget(intro)

        cards = QHBoxLayout()
        cards.setSpacing(12)
        self.veyra = DlssToolCard(
            cfg, "dlss_veyra_exe", "Veyra-NRVideo · 视频 / 动漫实时增强",
            "Windows 实时视频增强器：读取本地视频、窗口、采集卡或串流，"
            "把超分、降噪、补帧和 DLSS 5 神经渲染串成一条链。"
            "适合看番、试片和实时预览；不是LumaDesk的内置引擎。<br>"
            "<span style='color:#8fa6bd'>GPL-3.0 · 需自行安装 · 官方 GitHub Releases</span><br>"
            "<span style='color:#d8a640'>启动后效果默认关闭；请在 Pro（专业）页“NR 画面增强”里添加 NR 层并打开</span><br>"
            "<span style='color:#d8a640'>下载选 NVIDIA portable zip，不要 AMD 包或 setup.exe</span><br>"
            "<a href='https://github.com/Likely7/Veyra-NRVideo'>打开项目主页</a>",
            "https://github.com/Likely7/Veyra-NRVideo",
            ["Veyra.exe"], log_fn, allow_video=True,
        )
        self.neuro = DlssToolCard(
            cfg, "dlss_neuralscreen_exe", "NeuralScreen · 全屏 / 单窗口滤镜",
            "把 DLSS 5 神经渲染套在整个 Windows 桌面或单个窗口上，"
            "视频、图片、浏览器画面都能被它当屏幕内容处理。"
            "它不处理文件，只做实时覆盖层。<br>"
            "<span style='color:#8fa6bd'>非商业许可 · 需自行安装 · 官方 GitHub Releases</span><br>"
            "<span style='color:#d8a640'>下载 full.zip，解压后选根目录 NeuralScreen.exe 或 .vbs</span><br>"
            "<a href='https://github.com/perseval-BLR/NeuralScreen'>打开项目主页</a>",
            "https://github.com/perseval-BLR/NeuralScreen",
            ["NeuralScreen.exe", "NeuralScreen.vbs"], log_fn,
        )
        cards.addWidget(self.veyra, 1)
        cards.addWidget(self.neuro, 1)
        lay.addLayout(cards)

        note = QLabel(
            "为什么不做成内置引擎：Veyra 的代码是 GPL-3.0，且包含第三方运行库；"
            "NeuralScreen 使用非商业许可并带有 NVIDIA 运行时。"
            "LumaDesk在这里只保存本机路径并启动外部程序，不复制、不打包它们的代码、模型或 DLL。"
            "只从 GitHub Releases 下载；Veyra 有假冒站带木马，别从陌生域名下。"
        )
        note.setWordWrap(True)
        note.setStyleSheet(
            "background:#18222d;border-left:3px solid #d8a640;border-radius:6px;"
            "padding:8px 10px;color:#c8d1dc;font-size:11px;line-height:160%;"
        )
        lay.addWidget(note)
        lay.addStretch()
        scroll.setWidget(host)
        outer.addWidget(scroll)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.cfg = load_cfg()
        self._app_shutting_down = False
        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION}")
        w = int(self.cfg.get("win_w", 1400)) if self.cfg.get("remember_size") else 1400
        h = int(self.cfg.get("win_h", 900)) if self.cfg.get("remember_size") else 900
        self.resize(w, h)
        self.setMinimumSize(1280, 800)

        central = QWidget()
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        head = QWidget()
        head.setObjectName("Head")
        hh = QHBoxLayout(head)
        hh.setContentsMargins(16, 10, 16, 10)
        title = QLabel(APP_NAME)
        title.setObjectName("Title")
        sub = QLabel("12 个超分 / 插帧引擎 · 图片 动图 视频 · DLSS 5 外部实验入口")
        sub.setObjectName("Sub")
        hh.addWidget(title)
        hh.addWidget(sub)
        hh.addWidget(info_tip(
            "功能说明：常用项都在主界面右栏，不需要打开高级设置。\n"
            "已补齐：waifu2x-caffe / waifu2x-converter、Frame Analysis 画面分析、"
            "多显卡（显卡 ID 填 0,1 由引擎原生分流）、Anime4K ACNet、Alpha clarity、sRGB 转换。\n"
            "仍需外部条件：RTX VSR（需 NVIDIA Maxine SDK，本机未装）、RAM Cache、多语言界面。"
        ))
        hh.addStretch()
        self.head_media_btn = QPushButton("压缩 / 模糊")
        self.head_media_btn.setToolTip("图片、视频、音频压缩；图片/视频画面高斯模糊。")
        self.head_set_btn = QPushButton("⚙ 设置")
        self.head_about_btn = QPushButton("关于")
        hh.addWidget(self.head_media_btn)
        hh.addWidget(self.head_set_btn)
        hh.addWidget(self.head_about_btn)
        lay.addWidget(head)

        self.tabs = QTabWidget()
        self.panels = []
        for mode, name in (("image", "图片超分"), ("gif", "动图 GIF"), ("video", "视频超分"), ("interp", "视频插帧")):
            p = TaskPanel(mode, self.cfg)
            p.log.connect(self.append_log)
            self.tabs.addTab(p, name)
            self.panels.append(p)
        self.dlss_lab = DlssLabPanel(self.cfg, self.append_log, self)
        self.tabs.addTab(self.dlss_lab, "DLSS 5 实验")
        lay.addWidget(self.tabs, 1)

        self.logbox = QPlainTextEdit()
        self.logbox.setReadOnly(True)
        self.logbox.setMaximumBlockCount(600)
        self.logbox.setFixedHeight(110)
        self.logbox.setPlaceholderText("运行日志…")
        lay.addWidget(self.logbox)
        self.setCentralWidget(central)

        self.head_set_btn.clicked.connect(self._settings)
        self.head_media_btn.clicked.connect(self._open_media_tools)
        self.head_about_btn.clicked.connect(self._about)
        self.append_log(f"{APP_NAME} v{APP_VERSION} 就绪｜6 超分 + 4 插帧引擎｜DLSS 5 外部实验入口")

        self.tray = None
        if self.cfg.get("tray") and QSystemTrayIcon.isSystemTrayAvailable():
            icon = QIcon(str(app_dir() / "app.ico"))
            self.tray = QSystemTrayIcon(icon, self)
            menu = QMenu()
            act_show = menu.addAction("显示窗口")
            act_show.triggered.connect(self.showNormal)
            act_quit = menu.addAction("退出")
            act_quit.triggered.connect(self.quit_from_tray)
            self.tray.setContextMenu(menu)
            self.tray.activated.connect(lambda reason: self.showNormal() if reason == QSystemTrayIcon.DoubleClick else None)
            self.tray.show()

        if self.cfg.get("auto_restore_queue"):
            self._restore_queue()
        if self.cfg.get("auto_resume_active", True):
            QTimer.singleShot(180, self._restore_active_jobs)

    def append_log(self, text: str):
        line = time.strftime("[%H:%M:%S] ") + _translate_text(text)
        self.logbox.appendPlainText(line)
        if self.cfg.get("log_file"):
            try:
                CFG_DIR.mkdir(parents=True, exist_ok=True)
                with open(CFG_DIR / "run.log", "a", encoding="utf-8") as f:
                    f.write(line + "\n")
            except Exception:
                pass

    def _open_media_tools(self):
        dlg = MediaToolsDialog(self, self.cfg)
        dlg.exec()

    def _settings(self):
        dlg = SettingsDialog(self.cfg, self)
        if dlg.exec():
            if self.cfg.get("param_memory") == "default":
                # 编码平台是最容易被误解的一项，切到“作者默认”时立即回自动；
                # 其余画质参数在下次启动时统一恢复作者默认。
                self.cfg["venc_platform"] = "auto"
                for p in self.panels:
                    if hasattr(p, "venc_platform"):
                        idx = p.venc_platform.findData("auto")
                        if idx >= 0:
                            p.venc_platform.setCurrentIndex(idx)
                        if hasattr(p, "_update_encoder_hint"):
                            p._update_encoder_hint()
            for p in self.panels:
                p.outdir.setText(self.cfg.get("outdir", ""))
                p.quality.setValue(int(self.cfg.get("quality", 95))) if hasattr(p, "quality") else None
            apply_theme(self.cfg)
            self.append_log("设置已保存" + ("；下次启动恢复作者默认画质参数" if self.cfg.get("param_memory") == "default" else ""))

    def _about(self):
        QMessageBox.about(
            self, f"关于 {APP_NAME}",
            f"<h3>{APP_NAME} v{APP_VERSION}</h3>"
            "<p>完全本地运行，不联网、不上传，没有任何会员限制。</p>"
            "<p><b>超分：</b>Real-ESRGAN、Real-CUGAN、waifu2x、SRMD、RealSR、Anime4K、waifu2x-caffe、waifu2x-converter<br>"
            "<b>插帧：</b>RIFE、IFRNet、CAIN、DAIN<br><b>视频：</b>FFmpeg</p>"
            "<p><b>DLSS 5 实验：</b>外部启动 Veyra-NRVideo / NeuralScreen，"
            "程序和 NVIDIA 运行时不随LumaDesk分发；不是 NVIDIA 官方集成。</p>"
            "<p>以上均为开源项目；FFmpeg 为 GPL 构建。</p>"
        )

    def _restore_queue(self):
        qf = CFG_DIR / "queue.json"
        if not qf.exists():
            return
        try:
            data = json.loads(qf.read_text(encoding="utf-8"))
        except Exception:
            return
        mapping = {"image": 0, "gif": 1, "video": 2, "interp": 3}
        for mode, items in data.items():
            if mode not in mapping:
                continue
            p = self.panels[mapping[mode]]
            for it in items:
                path = Path(it.get("path", ""))
                if not path.is_file():
                    continue
                before = p.table.rowCount()
                p.add_paths([path])
                if p.table.rowCount() <= before:
                    continue
                rel = it.get("rel")
                cell = p.table.item(before, 0)
                if cell is not None and rel:
                    cell.setData(ROLE_REL, rel)
                status = str(it.get("status", "等待"))
                if status in ("完成", "失败"):
                    sc = p.table.item(before, 2)
                    if sc is not None:
                        sc.setText(status)
                        sc.setForeground(QColor("#4ade80" if status == "完成" else "#f87171"))
                    pc = p.table.item(before, 3)
                    if pc is not None:
                        pc.setText(str(it.get("pct", "100%" if status == "完成" else "—")))
                    oc = p.table.item(before, 4)
                    if oc is not None:
                        oc.setText(str(it.get("out", "") or ""))

    def _save_queue(self):
        if not self.cfg.get("auto_restore_queue"):
            return
        data = {}
        for mode, p in zip(("image", "gif", "video", "interp"), self.panels):
            items = []
            for r in range(p.table.rowCount()):
                it = p.table.item(r, 0)
                if not it:
                    continue
                st = p.table.item(r, 2)
                pc = p.table.item(r, 3)
                oc = p.table.item(r, 4)
                items.append({
                    "path": it.data(Qt.UserRole),
                    "rel": it.data(ROLE_REL),
                    "status": st.text() if st is not None else "等待",
                    "pct": pc.text() if pc is not None else "",
                    "out": oc.text() if oc is not None else "",
                })
            data[mode] = items
        try:
            CFG_DIR.mkdir(parents=True, exist_ok=True)
            (CFG_DIR / "queue.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    def _restore_active_jobs(self):
        """启动时恢复上次被关闭/暂停的任务；已完成跳过，当前文件从头重跑。"""
        if self._app_shutting_down:
            return
        data = read_active_jobs()
        mapping = {"image": 0, "gif": 1, "video": 2, "interp": 3}
        restored = 0
        for mode, state in data.items():
            if mode not in mapping or not isinstance(state, dict):
                continue
            p = self.panels[mapping[mode]]
            if p.worker and p.worker.isRunning():
                continue
            try:
                if p._restore_active_job(state, auto_start=True):
                    restored += 1
                    p.log.emit(f"已恢复上次未完成任务：{mode}")
            except Exception as e:
                p.log.emit(f"恢复上次任务失败（{mode}）：{e}")
        if restored:
            self.append_log(f"已恢复 {restored} 个上次未完成任务")

    def _save_active_jobs(self):
        for p in getattr(self, "panels", []):
            if getattr(p, "_active_cfg", None) and getattr(p, "worker", None) and p.worker.isRunning():
                p._save_active_job(force=True)

    def shutdown(self):
        """主窗口真正退出时调用，保证把任务现场写盘后再结束线程。"""
        self._app_shutting_down = True
        for p in getattr(self, "panels", []):
            try:
                p.shutdown()
            except Exception:
                pass
        for p in getattr(self, "panels", []):
            try:
                p.watch_timer.stop()
            except Exception:
                pass
        if self.cfg.get("remember_size"):
            self.cfg["win_w"] = self.width()
            self.cfg["win_h"] = self.height()
        save_cfg(self.cfg)
        self._save_queue()

    def quit_from_tray(self):
        """从托盘菜单真正退出：先把任务现场写盘，再结束事件循环。"""
        self.shutdown()
        QApplication.quit()

    def closeEvent(self, e):
        self._save_active_jobs()
        if self.cfg.get("remember_size"):
            self.cfg["win_w"] = self.width()
            self.cfg["win_h"] = self.height()
        save_cfg(self.cfg)
        self._save_queue()
        if self.cfg.get("tray") and self.tray is not None:
            e.ignore()
            self.hide()
            self.tray.showMessage(APP_NAME, "已最小化到托盘")
        else:
            self.shutdown()
            e.accept()


STYLE = """
QWidget { background:#16181d; color:#e6e9ee; font-family:"Microsoft YaHei UI","Segoe UI"; font-size:13px; }
#Head { background:#1c1f26; border-bottom:1px solid #2a2f38; }
#Title { font-size:19px; font-weight:700; color:#ffffff; }
#Sub { color:#7f8b9c; margin-left:10px; }
QTabWidget::pane { border:none; }
QTabBar::tab { background:#1c1f26; color:#9aa5b5; padding:9px 22px; border:none; }
QTabBar::tab:selected { background:#16181d; color:#ffffff; border-bottom:2px solid #3b82f6; }
QTabBar::tab:hover { color:#ffffff; }
QPushButton { background:#242932; border:1px solid #323845; border-radius:6px; padding:7px 14px; color:#dfe5ee; }
QPushButton:hover { background:#2c333e; border-color:#3d4552; }
QPushButton:pressed { background:#20252d; }
QPushButton:disabled { color:#5b6472; background:#1e222a; }
QPushButton#primary { background:#3b82f6; border:none; color:#ffffff; font-weight:600; }
QPushButton#primary:hover { background:#4b8ff8; }
QPushButton#primary:disabled { background:#2a4a7d; color:#9db6dd; }
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox { background:#20242b; border:1px solid #323845; border-radius:6px; padding:5px 8px; selection-background-color:#3b82f6; }
QComboBox::drop-down { border:none; width:18px; }
QComboBox QAbstractItemView { background:#20242b; border:1px solid #323845; selection-background-color:#3b82f6; }
QTableWidget { background:#1a1d23; alternate-background-color:#1e2229; gridline-color:#262b34; border:1px solid #262b34; border-radius:8px; }
QHeaderView::section { background:#222731; color:#9aa5b5; border:none; border-bottom:1px solid #2a2f38; padding:7px 8px; }
QTableWidget::item { padding:4px 6px; }
QProgressBar { background:#20242b; border:none; border-radius:6px; height:10px; }
QProgressBar::chunk { background:#3b82f6; border-radius:6px; }
QGroupBox { border:1px solid #2a2f38; border-radius:8px; margin-top:10px; padding:12px 10px 10px 10px; font-weight:600; }
QGroupBox::title { subcontrol-origin: margin; left:10px; padding:0 4px; color:#9fb3c8; }
QCheckBox { color:#c8d1dc; }
QPlainTextEdit { background:#12141a; border:1px solid #262b34; color:#8b98a8; font-family:Consolas,"Microsoft YaHei UI"; font-size:12px; }
QMessageBox { background:#1c1f26; }
QLabel { color:#c8d1dc; }
QSlider::groove:horizontal { height:6px; background:#20242b; border-radius:3px; }
QSlider::handle:horizontal { width:16px; background:#3b82f6; border-radius:8px; margin:-5px 0; }
"""

LIGHT_STYLE = """
QWidget { background:#f5f6f8; color:#1f2937; font-family:"Microsoft YaHei UI","Segoe UI"; font-size:13px; }
#Head { background:#ffffff; border-bottom:1px solid #dfe3e8; }
#Title { font-size:19px; font-weight:700; color:#111827; }
#Sub { color:#6b7280; margin-left:10px; }
QTabWidget::pane { border:none; }
QTabBar::tab { background:#eef1f5; color:#4b5563; padding:9px 22px; border:none; }
QTabBar::tab:selected { background:#f5f6f8; color:#111827; border-bottom:2px solid #2563eb; }
QPushButton { background:#ffffff; border:1px solid #d1d5db; border-radius:6px; padding:7px 14px; color:#1f2937; }
QPushButton:hover { background:#f0f4ff; border-color:#93b4f5; }
QPushButton#primary { background:#2563eb; border:none; color:#ffffff; font-weight:600; }
QPushButton#primary:disabled { background:#93b4f5; color:#eef2ff; }
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox { background:#ffffff; border:1px solid #d1d5db; border-radius:6px; padding:5px 8px; }
QComboBox QAbstractItemView { background:#ffffff; border:1px solid #d1d5db; selection-background-color:#2563eb; selection-color:#ffffff; }
QTableWidget { background:#ffffff; alternate-background-color:#f7f8fa; gridline-color:#e5e7eb; border:1px solid #dfe3e8; border-radius:8px; }
QHeaderView::section { background:#eef1f5; color:#4b5563; border:none; border-bottom:1px solid #dfe3e8; padding:7px 8px; }
QProgressBar { background:#e5e7eb; border:none; border-radius:6px; height:10px; }
QProgressBar::chunk { background:#2563eb; border-radius:6px; }
QGroupBox { border:1px solid #dfe3e8; border-radius:8px; margin-top:10px; padding:12px 10px 10px 10px; font-weight:600; }
QGroupBox::title { subcontrol-origin: margin; left:10px; padding:0 4px; color:#374151; }
QPlainTextEdit { background:#ffffff; border:1px solid #dfe3e8; color:#4b5563; font-family:Consolas,"Microsoft YaHei UI"; font-size:12px; }
QLabel { color:#374151; }
QCheckBox { color:#374151; }
"""


def apply_theme(cfg: dict):
    app = QApplication.instance()
    if app is None:
        return
    app.setStyleSheet(LIGHT_STYLE if cfg.get("theme") == "light" else STYLE)
    size = int(cfg.get("font_size", 13) or 13)
    family = str(cfg.get("font_family", "Microsoft YaHei UI") or "Microsoft YaHei UI")
    f = QFont(family, size)
    app.setFont(f)


def selftest():
    from PySide6.QtGui import QImage, QColor
    tmp = Path(tempfile.mkdtemp(prefix="aiq_self_"))
    src = tmp / "t.png"
    im = QImage(96, 64, QImage.Format_RGB32)
    im.fill(QColor("#2b6cb0"))
    im.save(str(src))
    out = tmp / "out"
    results = []
    for eng in ENGINE_SPEC:
        cfg = dict(gpu="0", tile="0", crf=23, suffix=f"_{eng}", engine=eng,
                   model=ENGINE_SPEC[eng]["models"][0][0],
                   scale=ENGINE_SPEC[eng]["scales"][0], noise=0, tta=False,
                   fmt="png", outdir=str(out), anime_proc="cuda")
        job = Job(0, src)
        Worker([job], "image", cfg, out).run()
        results.append(f"{eng}:{'ok' if job.out and job.out.exists() else 'FAIL'}")
    (app_dir() / "selftest_result.txt").write_text(" ".join(results), encoding="utf-8")


def run_headless(payload_path: str) -> int:
    """供 VideoDesk 网页端调用的无界面批处理入口。

    用一行一个 JSON（前缀 @@QJ ）把进度写到 stdout，父进程负责解析。
    不创建 QApplication，也不启动 QThread；直接在当前线程跑 Worker.run()，
    这样命令行调用不需要窗口环境。
    """
    import json

    app = QCoreApplication.instance() or QCoreApplication([])
    payload = json.loads(Path(payload_path).read_text(encoding="utf-8"))
    mode = str(payload.get("mode") or "image")
    if mode not in ("image", "gif", "video", "interp"):
        print("@@QJ " + json.dumps({"event": "error", "text": f"未知模式 {mode}"}, ensure_ascii=False), flush=True)
        return 2
    cfg = dict(DEFAULT_CFG)
    cfg.update(payload.get("cfg") or {})
    outdir = Path(payload.get("outdir") or cfg.get("outdir") or (Path.home() / "AI画质输出"))
    jobs = []
    for i, item in enumerate(payload.get("paths") or []):
        if isinstance(item, dict):
            p = Path(item.get("path", ""))
            rel = item.get("rel")
        else:
            p = Path(str(item))
            rel = None
        if p.is_file():
            jobs.append(Job(i, p, Path(rel) if rel else None))
    if not jobs:
        print("@@QJ " + json.dumps({"event": "error", "text": "没有可处理的文件"}, ensure_ascii=False), flush=True)
        return 2

    def emit(kind, **kw):
        print("@@QJ " + json.dumps({"event": kind, **kw}, ensure_ascii=False), flush=True)

    worker = Worker(jobs, mode, cfg, outdir)
    worker.sig_item.connect(lambda row, st, pct, msg: emit("item", row=row, status=st, pct=pct, msg=msg))
    worker.sig_log.connect(lambda text: emit("log", text=text))
    worker.sig_eta.connect(lambda text: emit("eta", text=text))
    worker.sig_done.connect(lambda ok: emit("done", ok=ok))
    emit("start", count=len(jobs), mode=mode, outdir=str(outdir))
    try:
        worker.run()
    except Exception as e:  # Worker.run 内部已兜底，这里只防御最后一道
        emit("crash", text=str(e))
        return 1
    outs = [{"row": j.row, "path": str(j.path), "out": str(j.out) if j.out else "", "ok": bool(j.out and Path(j.out).exists())} for j in jobs]
    emit("result", files=outs)
    return 0


def main():
    if "--headless" in sys.argv:
        idx = sys.argv.index("--headless")
        payload = sys.argv[idx + 1] if len(sys.argv) > idx + 1 else ""
        if not payload or not Path(payload).exists():
            print("@@QJ " + json.dumps({"event": "error", "text": "缺少 job.json"}, ensure_ascii=False), flush=True)
            return 2
        return run_headless(payload)

    app = QApplication(sys.argv)
    if "--selftest" in sys.argv:
        selftest()
        return
    app.setApplicationName(APP_NAME)
    app.setStyleSheet(STYLE)
    icon = app_dir() / "app.ico"
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))
    w = MainWindow()
    apply_theme(w.cfg)
    w.show()
    for arg in sys.argv[1:]:
        p = Path(arg)
        if not p.exists() or p.is_dir():
            continue
        ext = p.suffix.lower()
        if ext in IMAGE_EXT:
            w.panels[0].add_paths([p])
        elif ext in GIF_EXT:
            w.panels[1].add_paths([p])
        elif ext in VIDEO_EXT:
            w.panels[2].add_paths([p])
    if "--autostart" in sys.argv:
        idx = 0
        for arg in sys.argv[1:]:
            p = Path(arg)
            if not p.exists():
                continue
            ext = p.suffix.lower()
            if ext in VIDEO_EXT:
                idx = 2
                break
            if ext in GIF_EXT:
                idx = 1
                break
            if ext in IMAGE_EXT:
                idx = 0
                break
        QTimer.singleShot(800, w.panels[idx].start)
    if "--smoke" in sys.argv:
        QTimer.singleShot(2000, app.quit)
    sys.exit(app.exec())


if __name__ == "__main__":
    sys.exit(main())

