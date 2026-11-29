"""映格 VideoDesk Studio 的内置剪辑页。

这是一个不依赖剪映/第三方剪辑 SDK 的原生剪辑工作区：
- 素材库、三轨时间线、播放头、缩放、吸附、拖动排序；
- 分割、左右裁边、四点裁切、旋转、缩放、位置、透明度、调色、速度、音量、淡入淡出；
- 文字/图片叠加、音量混音；
- 撤销/重做、工程保存/打开、ffmpeg 分段导出、进度条与取消；
- 剪辑快捷键与主窗口 Ctrl+4 入口。
"""
from __future__ import annotations

import json
import math
import os
import shutil
import tempfile
import time
import uuid
from pathlib import Path

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import (QBrush, QColor, QFont, QIcon, QKeySequence, QLinearGradient,
                           QPainter, QPainterPath, QPen, QPixmap, QShortcut)
from PySide6.QtWidgets import (QAbstractSpinBox, QApplication, QCheckBox, QColorDialog,
                               QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
                               QFileDialog, QFormLayout, QFrame, QGridLayout, QGroupBox,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
                               QScrollArea, QScrollBar, QSizePolicy, QSlider, QSpinBox,
                               QSplitter, QStackedWidget, QStyle, QVBoxLayout, QWidget)

try:  # QtMultimedia 在打包环境已存在；缺失时仍允许时间线/导出，只是没有内置预览。
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
    from PySide6.QtMultimediaWidgets import QVideoWidget
    MULTIMEDIA = True
except Exception:  # pragma: no cover - 仅在裁剪运行时触发
    QAudioOutput = QMediaPlayer = QVideoWidget = None
    MULTIMEDIA = False

from integrations.editor import (AUDIO_EXT, IMAGE_EXT, VIDEO_EXT, Clip, EditorError,
                                 Project, RenderCancelled, grab_frame, media_kind,
                                 probe_media, render_project)


def fmt_time(value, with_ms=False):
    value = max(0.0, float(value or 0))
    hours = int(value // 3600)
    minutes = int((value % 3600) // 60)
    seconds = value % 60
    if with_ms:
        return f'{hours:02d}:{minutes:02d}:{seconds:06.3f}'
    return f'{hours:02d}:{minutes:02d}:{int(seconds):02d}'


def _short(text, limit=22):
    text = str(text or '')
    return text if len(text) <= limit else text[:limit - 1] + '…'


EDITOR_QSS = """
#EditorRoot { background: #0b111b; }
QFrame#EditorToolbar { background: #111a26; border: 1px solid #243244; border-radius: 8px; }
QFrame#EditorPanel { background: #101823; border: 1px solid #243244; border-radius: 8px; }
QScrollArea#EditorInspectorScroll { background: transparent; border: 0; }
QWidget#EditorInspectorContent { background: #101823; }
QScrollArea#EditorInspectorScroll > QWidget > QWidget { background: #101823; }
QScrollBar:vertical { background: #0b111b; width: 10px; margin: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: #0b111b; }
QScrollBar::handle:vertical { background: #2b4058; min-height: 26px; border-radius: 5px; }
QScrollBar::handle:vertical:hover { background: #3d607f; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: #0b111b; height: 10px; margin: 0; }
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: #0b111b; }
QScrollBar::handle:horizontal { background: #2b4058; min-width: 26px; border-radius: 5px; }
QScrollBar::handle:horizontal:hover { background: #3d607f; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QFrame#EditorPanel QLabel { color: #c8d4e3; }
QLabel#EditorFieldHint { color: #7f8ea3; font-size: 10px; font-weight: 400; padding: 2px 0 1px 0; }
QLabel#EditorTitle { color: #f4f8ff; font-size: 15px; font-weight: 700; }
QLabel#EditorHint { color: #7f8ea3; font-size: 11px; }
QLabel#ClipName { color: #f4f8ff; font-size: 14px; font-weight: 700; }
QLabel#ClipMeta { color: #8da0b8; font-size: 11px; }
QPushButton#ToolButton { background: #172335; color: #cfe0f3; border: 1px solid #2b4058;
    border-radius: 6px; padding: 6px 10px; font-size: 12px; }
QPushButton#ToolButton:hover { background: #203553; border-color: #3d607f; }
QPushButton#ToolButton:pressed { background: #0f1a29; }
QPushButton#ToolButton:checked { background: #15405a; border-color: #38bdf8; color: #e0f6ff; }
QPushButton#AccentButton { background: #0e7490; color: white; border: 1px solid #22d3ee;
    border-radius: 6px; padding: 7px 14px; font-weight: 700; }
QPushButton#AccentButton:hover { background: #0891b2; }
QPushButton#DangerButton { background: #3a1e28; color: #ffd8e4; border: 1px solid #7f334d;
    border-radius: 6px; padding: 6px 10px; }
QPushButton#TransportButton { background: #16202e; color: #dcecff; border: 1px solid #2a3e55;
    border-radius: 5px; min-width: 34px; min-height: 26px; font-size: 13px; }
QPushButton#TransportButton:hover { background: #203a55; }
QPushButton#PlayButton { background: #0e7490; color: white; border: 1px solid #22d3ee;
    border-radius: 15px; min-width: 48px; min-height: 32px; font-size: 15px; font-weight: 700; }
QPushButton#PlayButton:hover { background: #0891b2; }
QListWidget#MediaList { background: #0b111b; border: 1px solid #1d2b3d; border-radius: 6px;
    color: #cbd8e8; outline: none; }
QListWidget#MediaList::item { padding: 4px; border-bottom: 1px solid #172335; }
QListWidget#MediaList::item:selected { background: #153b50; color: white; }
QLineEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background: #0c1420; color: #dce8f7; border: 1px solid #2a3c52;
    border-radius: 5px; padding: 4px 6px; selection-background-color: #0e7490; }
QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border-color: #38bdf8; }
QComboBox QAbstractItemView { background: #101823; color: #dce8f7; selection-background-color: #155e75; }
QSlider::groove:horizontal { height: 5px; background: #203044; border-radius: 3px; }
QSlider::sub-page:horizontal { background: #22d3ee; border-radius: 3px; }
QSlider::handle:horizontal { width: 13px; margin: -5px 0; background: #67e8f9;
    border: 1px solid #0891b2; border-radius: 7px; }
QProgressBar { background: #0c1420; border: 1px solid #2a3c52; border-radius: 5px;
    color: #dce8f7; text-align: center; min-height: 18px; }
QProgressBar::chunk { background: #06b6d4; border-radius: 4px; }
QScrollArea { border: 0; background: transparent; }
QGroupBox { color: #8fa4bc; border: 1px solid #243244; border-radius: 6px;
    margin-top: 10px; padding-top: 10px; font-size: 11px; }
QGroupBox::title { subcontrol-origin: margin; left: 8px; padding: 0 4px; color: #8fa4bc; }
QCheckBox { color: #b9c9db; font-size: 11px; }
QSplitter::handle { background: #1b2838; width: 3px; }
"""

EDITOR_QSS_LIGHT = """
#EditorRoot { background: #f2f6fb; }
QFrame#EditorToolbar { background: #ffffff; border: 1px solid #d5e0ec; border-radius: 8px; }
QFrame#EditorPanel { background: #ffffff; border: 1px solid #d5e0ec; border-radius: 8px; }
QScrollArea#EditorInspectorScroll { background: transparent; border: 0; }
QWidget#EditorInspectorContent { background: #ffffff; }
QScrollArea#EditorInspectorScroll > QWidget > QWidget { background: #ffffff; }
QScrollBar:vertical { background: #f1f5f9; width: 10px; margin: 0; }
QScrollBar::handle:vertical { background: #c4d3e1; min-height: 26px; border-radius: 5px; }
QScrollBar::handle:vertical:hover { background: #9ab8d4; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar:horizontal { background: #f1f5f9; height: 10px; margin: 0; }
QScrollBar::handle:horizontal { background: #c4d3e1; min-width: 26px; border-radius: 5px; }
QScrollBar::handle:horizontal:hover { background: #9ab8d4; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QFrame#EditorPanel QLabel { color: #26384c; }
QLabel#EditorFieldHint { color: #61758a; font-size: 10px; font-weight: 400; padding: 2px 0 1px 0; }
QLabel#EditorTitle { color: #132033; font-size: 15px; font-weight: 700; }
QLabel#EditorHint { color: #6b7d91; font-size: 11px; }
QLabel#ClipName { color: #132033; font-size: 14px; font-weight: 700; }
QLabel#ClipMeta { color: #61758a; font-size: 11px; }
QPushButton#ToolButton { background: #f4f8fc; color: #29405a; border: 1px solid #cddbea;
    border-radius: 6px; padding: 6px 10px; font-size: 12px; }
QPushButton#ToolButton:hover { background: #e6f1fb; border-color: #9ab8d4; }
QPushButton#ToolButton:checked { background: #d9f0fa; border-color: #0891b2; color: #075985; }
QPushButton#AccentButton { background: #0e7490; color: white; border: 1px solid #22d3ee;
    border-radius: 6px; padding: 7px 14px; font-weight: 700; }
QPushButton#DangerButton { background: #fff1f2; color: #9f1239; border: 1px solid #fecdd3;
    border-radius: 6px; padding: 6px 10px; }
QPushButton#TransportButton { background: #f4f8fc; color: #24384c; border: 1px solid #cddbea;
    border-radius: 5px; min-width: 34px; min-height: 26px; font-size: 13px; }
QPushButton#PlayButton { background: #0e7490; color: white; border: 1px solid #22d3ee;
    border-radius: 15px; min-width: 48px; min-height: 32px; font-size: 15px; font-weight: 700; }
QListWidget#MediaList { background: #fbfdff; border: 1px solid #d5e0ec; border-radius: 6px;
    color: #26384c; outline: none; }
QListWidget#MediaList::item { padding: 4px; border-bottom: 1px solid #e6eff8; }
QListWidget#MediaList::item:selected { background: #d9f0fa; color: #132033; }
QLineEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background: #ffffff; color: #1f3145; border: 1px solid #cddbea;
    border-radius: 5px; padding: 4px 6px; selection-background-color: #0e7490; }
QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border-color: #0891b2; }
QComboBox QAbstractItemView { background: #ffffff; color: #1f3145; selection-background-color: #d9f0fa; }
QSlider::groove:horizontal { height: 5px; background: #dce8f3; border-radius: 3px; }
QSlider::sub-page:horizontal { background: #0891b2; border-radius: 3px; }
QSlider::handle:horizontal { width: 13px; margin: -5px 0; background: #22d3ee;
    border: 1px solid #0891b2; border-radius: 7px; }
QProgressBar { background: #ffffff; border: 1px solid #cddbea; border-radius: 5px;
    color: #1f3145; text-align: center; min-height: 18px; }
QProgressBar::chunk { background: #06b6d4; border-radius: 4px; }
QGroupBox { color: #536a82; border: 1px solid #d5e0ec; border-radius: 6px;
    margin-top: 10px; padding-top: 10px; font-size: 11px; }
QGroupBox::title { subcontrol-origin: margin; left: 8px; padding: 0 4px; color: #536a82; }
QCheckBox { color: #3d5268; font-size: 11px; }
QSplitter::handle { background: #d5e0ec; width: 3px; }
"""


class ProjectHistory:
    def __init__(self, limit=80):
        self.limit = limit
        self.undo = []
        self.redo = []

    def checkpoint(self, project):
        try:
            state = json.dumps(project.to_dict(), ensure_ascii=False)
        except Exception:
            return
        if self.undo and self.undo[-1] == state:
            return
        self.undo.append(state)
        if len(self.undo) > self.limit:
            self.undo.pop(0)
        self.redo.clear()

    def can_undo(self):
        return bool(self.undo)

    def can_redo(self):
        return bool(self.redo)

    def undo_state(self, project):
        if not self.undo:
            return None
        current = json.dumps(project.to_dict(), ensure_ascii=False)
        self.redo.append(current)
        return Project.from_dict(json.loads(self.undo.pop()))

    def redo_state(self, project):
        if not self.redo:
            return None
        current = json.dumps(project.to_dict(), ensure_ascii=False)
        self.undo.append(current)
        return Project.from_dict(json.loads(self.redo.pop()))


class TimelineWidget(QWidget):
    """三轨时间线：主视频轨 / 贴纸·文字轨 / 音频轨。"""
    seeked = Signal(float)
    selected = Signal(str)
    editStarted = Signal()
    editFinished = Signal()
    status = Signal(str)
    doubleClicked = Signal(str)
    scrolled = Signal(float)
    contextMenuRequested = Signal(str, QPoint)
    filesDropped = Signal(list, float)

    LABEL_W = 78
    RULER_H = 28
    TRACK_GAP = 5
    TRACK_H = {'video': 72, 'overlay': 54, 'audio': 48}

    def __init__(self, project: Project | None = None, parent=None):
        super().__init__(parent)
        self.project = project or Project()
        self.selected_id = ''
        self.playhead = 0.0
        self.zoom = 78.0
        self.scroll_px = 0.0
        self.snap = True
        self._mode = None
        self._drag_clip = None
        self._drag_start_x = 0
        self._drag_initial = None
        self._drag_playhead = False
        self.setMouseTracking(True)
        self.setMinimumHeight(232)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAcceptDrops(True)

    # -------------------------------------------------- 数据/视图同步
    def set_project(self, project: Project):
        self.project = project
        self.selected_id = ''
        self.playhead = min(self.playhead, project.duration())
        self.update()

    def refresh(self):
        self.playhead = max(0.0, min(self.playhead, self.project.duration()))
        self.update()

    def set_selected(self, clip_id: str):
        self.selected_id = clip_id or ''
        self.update()

    def set_playhead(self, value: float):
        self.playhead = max(0.0, min(float(value), self.project.duration()))
        self.update()

    def set_zoom(self, value: float):
        self.zoom = max(12.0, min(420.0, float(value)))
        self.update()

    def set_scroll(self, value: float):
        self.scroll_px = max(0.0, float(value))
        self.update()

    def set_snap(self, enabled: bool):
        self.snap = bool(enabled)

    def duration(self):
        return max(5.0, self.project.duration())

    def content_width(self):
        return max(480, int(self.duration() * self.zoom + 120))

    # -------------------------------------------------- 几何
    def x_for_time(self, seconds):
        return self.LABEL_W + seconds * self.zoom - self.scroll_px

    def time_for_x(self, x):
        return max(0.0, (float(x) - self.LABEL_W + self.scroll_px) / max(1.0, self.zoom))

    def _track_rect(self, track):
        top = self.RULER_H
        if track == 'overlay':
            top += self.TRACK_H['video'] + self.TRACK_GAP
        elif track == 'audio':
            top += self.TRACK_H['video'] + self.TRACK_H['overlay'] + self.TRACK_GAP * 2
        return QRect(0, top, self.width(), self.TRACK_H[track])

    def _clip_rect(self, clip):
        track = self._track_rect(clip.track)
        left = self.x_for_time(clip.start)
        right = self.x_for_time(clip.end)
        return QRectF(left, track.top() + 4, max(2.0, right - left), track.height() - 8)

    def _hit(self, pos):
        for track in ('audio', 'overlay', 'video'):
            rect = self._track_rect(track)
            if pos.y() < rect.top() or pos.y() > rect.bottom():
                continue
            for clip in sorted(self.project.clips, key=lambda c: c.start):
                if clip.track != track:
                    continue
                box = self._clip_rect(clip)
                if box.adjusted(-3, -2, 3, 2).contains(pos):
                    zone = 'body'
                    if pos.x() <= box.left() + 7:
                        zone = 'left'
                    elif pos.x() >= box.right() - 7:
                        zone = 'right'
                    return clip, zone
            return None, 'track'
        return None, 'ruler' if pos.y() < self.RULER_H else 'empty'

    # -------------------------------------------------- 绘制
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.fillRect(self.rect(), QColor('#0b111b'))
        p.fillRect(QRect(0, 0, self.width(), self.RULER_H), QColor('#0e1724'))
        p.setPen(QPen(QColor('#1f2e42'), 1))
        p.drawLine(0, self.RULER_H - 1, self.width(), self.RULER_H - 1)
        self._paint_ruler(p)
        # 轨道背景和标签
        for track, name in (('video', '主视频'), ('overlay', '贴纸/文字'), ('audio', '音频')):
            rect = self._track_rect(track)
            p.fillRect(rect, QColor('#0d1622' if track != 'video' else '#0e1927'))
            p.setPen(QPen(QColor('#1a2a3d'), 1))
            p.drawLine(0, rect.bottom(), self.width(), rect.bottom())
            p.setPen(QColor('#8fa6be'))
            p.setFont(QFont('Microsoft YaHei UI', 9, QFont.DemiBold))
            p.drawText(QRect(5, rect.top() + 5, self.LABEL_W - 8, 20), Qt.AlignLeft | Qt.AlignVCenter, name)
            p.setPen(QColor('#526b84'))
            p.setFont(QFont('Microsoft YaHei UI', 8))
            label = {'video': 'V1', 'overlay': 'V2', 'audio': 'A1'}[track]
            p.drawText(QRect(5, rect.top() + 25, self.LABEL_W - 8, 18), Qt.AlignLeft | Qt.AlignVCenter, label)
        self._paint_clips(p)
        self._paint_playhead(p)
        if not self.project.clips:
            p.setPen(QColor('#60748a'))
            p.setFont(QFont('Microsoft YaHei UI', 12))
            p.drawText(QRect(self.LABEL_W, self.RULER_H, self.width() - self.LABEL_W, 120),
                       Qt.AlignCenter, '把视频拖进素材库，或点「＋ 导入」开始剪辑')

    def _paint_ruler(self, p):
        p.setPen(QColor('#7f97af'))
        p.setFont(QFont('Microsoft YaHei UI', 8))
        step = 1 if self.zoom >= 55 else 2 if self.zoom >= 24 else 5 if self.zoom >= 10 else 10
        start = max(0, int(self.time_for_x(self.LABEL_W) // step * step))
        end = int(self.time_for_x(self.width()) + step)
        p.setPen(QPen(QColor('#2a3b50'), 1))
        p.drawLine(self.LABEL_W, self.RULER_H - 1, self.width(), self.RULER_H - 1)
        for sec in range(start, max(start + step, end) + 1, step):
            x = self.x_for_time(sec)
            if x < self.LABEL_W - 1 or x > self.width() + 1:
                continue
            p.setPen(QPen(QColor('#425872'), 1))
            p.drawLine(int(x), 10, int(x), self.RULER_H - 1)
            p.setPen(QColor('#8fa6be'))
            p.drawText(int(x + 4), 20, fmt_time(sec))

    def _paint_clips(self, p):
        colors = {'video': ('#1f6f9e', '#39b6e8'), 'image': ('#8b5a2b', '#f6b35a'),
                  'audio': ('#166534', '#4ade80'), 'text': ('#6d28d9', '#c4b5fd')}
        for clip in sorted(self.project.clips, key=lambda c: c.start):
            box = self._clip_rect(clip)
            if box.right() < self.LABEL_W or box.left() > self.width():
                continue
            fill, stroke = colors.get(clip.kind, colors.get(clip.track, ('#334155', '#94a3b8')))
            if clip.track == 'video' and clip.kind == 'video':
                fill, stroke = colors['video']
            path = QPainterPath()
            path.addRoundedRect(box, 5, 5)
            p.fillPath(path, QColor(fill))
            # 上下渐变，让时间线不那么扁
            grad = QLinearGradient(box.topLeft(), box.bottomLeft())
            grad.setColorAt(0, QColor(stroke).lighter(105))
            grad.setColorAt(1, QColor(fill))
            p.fillPath(path, QBrush(grad))
            selected = clip.id == self.selected_id
            p.setPen(QPen(QColor('#67e8f9' if selected else stroke), 2 if selected else 1))
            p.drawPath(path)
            p.setPen(QColor('#f8fbff'))
            p.setFont(QFont('Microsoft YaHei UI', 9, QFont.DemiBold))
            label = clip.name if hasattr(clip, 'name') else ''
            if clip.kind == 'text':
                label = 'T  ' + _short(clip.text or '文字', 16)
            elif clip.kind == 'image':
                label = '▧  ' + _short(Path(clip.source).name or '图片', 18)
            elif clip.kind == 'audio':
                label = '♫  ' + _short(Path(clip.source).name or '音频', 18)
            else:
                label = _short(Path(clip.source).name or '视频', 20)
            p.drawText(box.adjusted(8, 5, -8, -12), Qt.AlignLeft | Qt.AlignVCenter, label)
            p.setPen(QColor('#d3e9f7'))
            p.setFont(QFont('Microsoft YaHei UI', 8))
            p.drawText(box.adjusted(8, 0, -8, -5), Qt.AlignLeft | Qt.AlignBottom,
                       f'{fmt_time(clip.start)}  ·  {clip.duration:.2f}s')
            if clip.kind == 'audio':
                # 用均匀波形占位，真实波形留给后续版本；现在让音频轨可辨识。
                p.setPen(QPen(QColor('#86efac'), 1))
                mid = box.center().y() + 12
                for i in range(int(box.left()) + 5, int(box.right()) - 4, 5):
                    h = 4 + (i * 7 % 11)
                    p.drawLine(i, int(mid - h), i, int(mid + h))
            if selected:
                p.setPen(QPen(QColor('#e0fbff'), 2))
                p.drawRect(QRectF(box.left(), box.top() + 3, 3, box.height() - 6))
                p.drawRect(QRectF(box.right() - 3, box.top() + 3, 3, box.height() - 6))

    def _paint_playhead(self, p):
        x = self.x_for_time(self.playhead)
        if x < self.LABEL_W - 1 or x > self.width() + 1:
            return
        p.setPen(QPen(QColor('#22d3ee'), 2))
        p.drawLine(int(x), 0, int(x), self.height())
        p.setBrush(QColor('#22d3ee'))
        p.setPen(Qt.NoPen)
        p.drawPolygon([QPoint(int(x) - 5, 0), QPoint(int(x) + 5, 0), QPoint(int(x), 9)])
        p.setBrush(QColor('#0e7490'))
        p.drawRoundedRect(QRectF(min(x + 3, self.width() - 54), 2, 51, 18), 4, 4)
        p.setPen(QColor('#e0fbff'))
        p.setFont(QFont('Microsoft YaHei UI', 8))
        p.drawText(QRectF(min(x + 3, self.width() - 54), 2, 51, 18), Qt.AlignCenter, fmt_time(self.playhead, True))

    # -------------------------------------------------- 鼠标
    def mousePressEvent(self, event):
        pos = event.position()
        if event.button() == Qt.LeftButton:
            if pos.y() < self.RULER_H:
                self._drag_playhead = True
                self.seeked.emit(self.time_for_x(pos.x()))
                return
            clip, zone = self._hit(pos)
            if clip and zone in ('body', 'left', 'right'):
                self.selected_id = clip.id
                self.selected.emit(clip.id)
                self._drag_clip = clip
                self._drag_start_x = pos.x()
                self._drag_initial = {
                    'start': clip.start, 'duration': clip.duration, 'in_point': clip.in_point,
                    'order': clip.order, 'end': clip.end,
                }
                self._mode = 'trim_left' if zone == 'left' else 'trim_right' if zone == 'right' else 'move'
                self.editStarted.emit()
                self.update()
                return
            self.seeked.emit(self.time_for_x(pos.x()))
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        pos = event.position()
        if self._drag_playhead:
            self.seeked.emit(self.time_for_x(pos.x()))
            return
        if not self._drag_clip or self._mode is None:
            clip, zone = self._hit(pos)
            if clip and zone in ('left', 'right'):
                self.setCursor(Qt.SizeHorCursor)
            elif clip:
                self.setCursor(Qt.OpenHandCursor)
            else:
                self.setCursor(Qt.ArrowCursor)
            return
        clip = self._drag_clip
        dx = (pos.x() - self._drag_start_x) / max(1.0, self.zoom)
        initial = self._drag_initial
        if self._mode == 'trim_right':
            clip.duration = max(0.08, initial['duration'] + dx)
            if clip.track == 'video' and clip.kind != 'image' and clip.source_duration > 0:
                max_duration = max(0.08, (clip.source_duration - clip.in_point) / max(0.01, clip.speed))
                clip.duration = min(clip.duration, max_duration)
            if self.snap:
                clip.duration = max(0.08, round(clip.duration * 4) / 4)
            if clip.track == 'video':
                self.project.layout_video()
        elif self._mode == 'trim_left':
            amount = min(max(-initial['start'] if clip.track != 'video' else -initial['in_point'], dx),
                         initial['duration'] - 0.08)
            if self.snap:
                amount = round(amount * 4) / 4
            if clip.track == 'video':
                clip.in_point = max(0.0, initial['in_point'] + amount * max(0.01, clip.speed))
                clip.duration = max(0.08, initial['duration'] - amount)
                self.project.layout_video()
            else:
                clip.start = max(0.0, initial['start'] + amount)
                clip.duration = max(0.08, initial['duration'] - amount)
        else:
            if clip.track == 'video':
                # 视频轨拖动=排序；按落点中心换 order。
                center = initial['start'] + initial['duration'] / 2 + dx
                target = 0
                for other in self.project.video_clips():
                    if other.id == clip.id:
                        continue
                    if center > other.start + other.duration / 2:
                        target += 1
                clip.order = target
                self.project.layout_video()
            else:
                clip.start = max(0.0, initial['start'] + dx)
                if self.snap:
                    clip.start = round(clip.start * 4) / 4
        self.playhead = clip.end if self._mode == 'trim_right' else self.playhead
        self.update()
        self.status.emit(f'{_short(Path(clip.source).name, 20) or clip.kind} · {clip.duration:.2f}s')

    def mouseReleaseEvent(self, event):
        if self._drag_clip or self._drag_playhead:
            if self._drag_clip:
                self.selected.emit(self._drag_clip.id)
            self._drag_clip = None
            self._drag_playhead = False
            self._mode = None
            self.editFinished.emit()
            self.update()
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        clip, zone = self._hit(event.position())
        if clip:
            self.selected_id = clip.id
            self.selected.emit(clip.id)
            self.doubleClicked.emit(clip.id)
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event):
        clip, _ = self._hit(event.pos())
        if clip:
            self.selected_id = clip.id
            self.selected.emit(clip.id)
        self.contextMenuRequested.emit(clip.id if clip else '', event.globalPos())

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        if paths:
            self.filesDropped.emit(paths, self.time_for_x(event.position().x()))
            event.acceptProposedAction()
        else:
            event.ignore()

    def wheelEvent(self, event):
        if event.modifiers() & Qt.ControlModifier:
            delta = event.angleDelta().y()
            if delta:
                self.zoom = max(12.0, min(420.0, self.zoom * (1.12 if delta > 0 else 0.89)))
                self.update()
                event.accept()
                return
        # 普通滚轮左右滚动，Shift 滚轮更快。
        step = 70 if event.modifiers() & Qt.ShiftModifier else 32
        self.scroll_px = max(0.0, self.scroll_px - event.angleDelta().y() * step / 120)
        self.scrolled.emit(self.scroll_px)
        self.update()
        event.accept()


class CropView(QWidget):
    """裁切对话框里的预览画布：显示原图/视频帧，并把裁切框外区域压暗。"""

    def __init__(self, image_path: str | Path, parent=None):
        super().__init__(parent)
        self.pixmap = QPixmap(str(image_path)) if image_path else QPixmap()
        self.crop = {'x': 0.0, 'y': 0.0, 'w': 1.0, 'h': 1.0}
        self._image_rect = QRectF()
        self._drag = None
        self._drag_origin = QPoint()
        self._drag_crop = None
        self.setMinimumSize(560, 315)
        self.setMouseTracking(True)

    def set_crop(self, crop):
        self.crop = {**self.crop, **(crop or {})}
        self.update()

    def _fit_rect(self):
        if self.pixmap.isNull():
            return QRectF(10, 10, self.width() - 20, self.height() - 20)
        iw, ih = self.pixmap.width(), self.pixmap.height()
        scale = min((self.width() - 24) / max(1, iw), (self.height() - 24) / max(1, ih))
        w, h = iw * scale, ih * scale
        return QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h)

    def _crop_rect(self):
        base = self._fit_rect()
        return QRectF(base.left() + base.width() * self.crop['x'],
                      base.top() + base.height() * self.crop['y'],
                      base.width() * self.crop['w'], base.height() * self.crop['h'])

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.fillRect(self.rect(), QColor('#080d14'))
        base = self._fit_rect()
        if not self.pixmap.isNull():
            p.drawPixmap(base, self.pixmap, QRectF(self.pixmap.rect()))
        else:
            p.setPen(QColor('#6b7f94'))
            p.drawText(base, Qt.AlignCenter, '无法生成预览帧，仍可按数值裁切')
        shade = QColor(0, 0, 0, 155)
        crop = self._crop_rect()
        # 四块遮罩
        p.fillRect(QRectF(base.left(), base.top(), base.width(), crop.top() - base.top()), shade)
        p.fillRect(QRectF(base.left(), crop.bottom(), base.width(), base.bottom() - crop.bottom()), shade)
        p.fillRect(QRectF(base.left(), crop.top(), crop.left() - base.left(), crop.height()), shade)
        p.fillRect(QRectF(crop.right(), crop.top(), base.right() - crop.right(), crop.height()), shade)
        p.setPen(QPen(QColor('#22d3ee'), 2))
        p.drawRect(crop)
        p.setPen(QPen(QColor(255, 255, 255, 45), 1, Qt.DashLine))
        for i in (1, 2):
            x = crop.left() + crop.width() * i / 3
            y = crop.top() + crop.height() * i / 3
            p.drawLine(QPointF(x, crop.top()), QPointF(x, crop.bottom()))
            p.drawLine(QPointF(crop.left(), y), QPointF(crop.right(), y))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor('#22d3ee'))
        for x, y in ((crop.left(), crop.top()), (crop.right(), crop.top()),
                     (crop.left(), crop.bottom()), (crop.right(), crop.bottom())):
            p.drawRect(QRectF(x - 3, y - 3, 6, 6))
        p.setPen(QColor('#dcecff'))
        p.setFont(QFont('Microsoft YaHei UI', 9))
        p.drawText(QRectF(crop.left() + 6, crop.top() + 6, 180, 20), Qt.AlignLeft,
                   f'{self.crop["w"] * 100:.0f}% × {self.crop["h"] * 100:.0f}%')

    def _hit_zone(self, pos):
        crop = self._crop_rect()
        margin = 8
        zones = []
        if abs(pos.x() - crop.left()) <= margin:
            zones.append('left')
        if abs(pos.x() - crop.right()) <= margin:
            zones.append('right')
        if abs(pos.y() - crop.top()) <= margin:
            zones.append('top')
        if abs(pos.y() - crop.bottom()) <= margin:
            zones.append('bottom')
        if zones:
            return '-'.join(zones)
        if crop.contains(pos):
            return 'move'
        return None

    def mousePressEvent(self, event):
        zone = self._hit_zone(event.position())
        if zone:
            self._drag = zone
            self._drag_origin = event.position()
            self._drag_crop = dict(self.crop)
            self.setCursor(Qt.ClosedHandCursor if zone == 'move' else Qt.SizeAllCursor)

    def mouseMoveEvent(self, event):
        if not self._drag:
            zone = self._hit_zone(event.position())
            self.setCursor(Qt.ClosedHandCursor if zone == 'move' else
                           Qt.SizeVerCursor if zone in ('top', 'bottom') else
                           Qt.SizeHorCursor if zone in ('left', 'right') else Qt.ArrowCursor)
            return
        base = self._fit_rect()
        dx = (event.position().x() - self._drag_origin.x()) / max(1, base.width())
        dy = (event.position().y() - self._drag_origin.y()) / max(1, base.height())
        c = dict(self._drag_crop)
        if 'move' in self._drag:
            c['x'] = min(1 - c['w'], max(0, c['x'] + dx))
            c['y'] = min(1 - c['h'], max(0, c['y'] + dy))
        else:
            if 'left' in self._drag:
                new_x = min(c['x'] + c['w'] - 0.02, max(0, c['x'] + dx))
                c['w'] += c['x'] - new_x
                c['x'] = new_x
            if 'right' in self._drag:
                c['w'] = min(1 - c['x'], max(0.02, c['w'] + dx))
            if 'top' in self._drag:
                new_y = min(c['y'] + c['h'] - 0.02, max(0, c['y'] + dy))
                c['h'] += c['y'] - new_y
                c['y'] = new_y
            if 'bottom' in self._drag:
                c['h'] = min(1 - c['y'], max(0.02, c['h'] + dy))
        self.crop = c
        self.update()

    def mouseReleaseEvent(self, event):
        self._drag = None
        self.setCursor(Qt.ArrowCursor)


class CropDialog(QDialog):
    def __init__(self, image_path, crop=None, title='裁切画面', parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumSize(700, 560)
        self.view = CropView(image_path, self)
        self.spins = {}
        grid = QGridLayout()
        labels = (('x', '左边距'), ('y', '上边距'), ('w', '裁切宽度'), ('h', '裁切高度'))
        for row, (key, label) in enumerate(labels):
            grid.addWidget(QLabel(label), row, 0)
            spin = QDoubleSpinBox()
            spin.setRange(0, 100 if key in ('x', 'y') else 100)
            spin.setDecimals(1)
            spin.setSuffix(' %')
            spin.setSingleStep(1)
            spin.setValue(float((crop or {}).get(key, {'x': 0, 'y': 0, 'w': 1, 'h': 1}[key]) * 100))
            grid.addWidget(spin, row, 1)
            self.spins[key] = spin
        preset_row = QHBoxLayout()
        for label, box in (
            ('全画面', (0, 0, 100, 100)), ('16:9 居中', (0, 12.5, 100, 75)),
            ('9:16 居中', (28.1, 0, 43.8, 100)), ('1:1 居中', (25, 12.5, 50, 75)),
        ):
            btn = QPushButton(label)
            btn.setObjectName('ToolButton')
            btn.clicked.connect(lambda _=False, b=box: self._set_percent(b))
            preset_row.addWidget(btn)
        side = QVBoxLayout()
        side.addWidget(QLabel('拖动画面中的框，或直接填数值；导出时按源画面比例裁切。'))
        side.addLayout(grid)
        side.addLayout(preset_row)
        side.addStretch()
        bottom = QHBoxLayout()
        reset = QPushButton('恢复全画面')
        reset.setObjectName('ToolButton')
        reset.clicked.connect(lambda: self._set_percent((0, 0, 100, 100)))
        bottom.addWidget(reset)
        bottom.addStretch()
        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        bottom.addWidget(box)
        side.addLayout(bottom)
        layout = QHBoxLayout(self)
        layout.addWidget(self.view, 1)
        layout.addLayout(side, 0)
        self.view.set_crop({k: v / 100 for k, v in self._percent().items()})
        for spin in self.spins.values():
            spin.valueChanged.connect(self._sync_preview)

    def _percent(self):
        return {k: s.value() for k, s in self.spins.items()}

    def _sync_preview(self):
        vals = self._percent()
        x, y, w, h = vals['x'], vals['y'], vals['w'], vals['h']
        x = min(x, 100 - 1)
        y = min(y, 100 - 1)
        w = max(1, min(w, 100 - x))
        h = max(1, min(h, 100 - y))
        self.view.set_crop({'x': x / 100, 'y': y / 100, 'w': w / 100, 'h': h / 100})

    def _set_percent(self, values):
        for key, value in zip(('x', 'y', 'w', 'h'), values):
            self.spins[key].blockSignals(True)
            self.spins[key].setValue(value)
            self.spins[key].blockSignals(False)
        self._sync_preview()

    def crop_value(self):
        vals = self._percent()
        x, y, w, h = vals['x'] / 100, vals['y'] / 100, vals['w'] / 100, vals['h'] / 100
        return {'x': max(0.0, min(0.99, x)), 'y': max(0.0, min(0.99, y)),
                'w': max(0.01, min(1.0 - x, w)), 'h': max(0.01, min(1.0 - y, h))}


class ExportWorker(QThread):
    progress = Signal(int, str)
    done = Signal(str)
    failed = Signal(str)

    def __init__(self, project, ffmpeg, ffprobe, output, parent=None):
        super().__init__(parent)
        self.project = Project.from_dict(project.to_dict())
        self.ffmpeg = str(ffmpeg)
        self.ffprobe = str(ffprobe)
        self.output = str(output)
        self._cancel = False
        self._last = -1
        self._started = time.monotonic()

    def cancel(self):
        self._cancel = True

    def _progress(self, value):
        percent = max(0, min(100, int(round(float(value) * 100))))
        if percent == self._last:
            return
        self._last = percent
        elapsed = max(0.1, time.monotonic() - self._started)
        eta = (elapsed * (100 - percent) / max(1, percent)) if percent else 0
        self.progress.emit(percent, f'导出中 {percent}% · 已用 {fmt_time(elapsed)} · 剩余约 {fmt_time(eta)}')

    def run(self):
        try:
            output = render_project(self.project, self.ffmpeg, self.output,
                                    ffprobe=self.ffprobe, progress=self._progress,
                                    cancel=lambda: self._cancel)
            self.progress.emit(100, '导出完成')
            self.done.emit(str(output))
        except RenderCancelled:
            self.failed.emit('已取消导出')
        except Exception as exc:
            self.failed.emit(str(exc))


class ExportDialog(QDialog):
    def __init__(self, project, ffmpeg, ffprobe, data_dir, parent=None):
        super().__init__(parent)
        self.setWindowTitle('导出剪辑')
        self.setMinimumSize(600, 360)
        self.project = project
        self.ffmpeg = ffmpeg
        self.ffprobe = ffprobe
        self.data_dir = Path(data_dir)
        self.worker = None
        self.output_path = None
        self.setStyleSheet(EDITOR_QSS)

        layout = QVBoxLayout(self)
        title = QLabel('导出视频')
        title.setObjectName('EditorTitle')
        layout.addWidget(title)
        hint = QLabel('先逐段标准化，再拼接、叠加贴纸/文字并混音；导出期间可以取消。')
        hint.setObjectName('EditorHint')
        hint.setWordWrap(True)
        layout.addWidget(hint)

        form = QFormLayout()
        self.path_edit = QLineEdit(str(self._default_output()))
        browse = QPushButton('选择…')
        browse.setObjectName('ToolButton')
        browse.clicked.connect(self._browse)
        path_row = QHBoxLayout()
        path_row.addWidget(self.path_edit, 1)
        path_row.addWidget(browse)
        form.addRow('输出文件', path_row)
        self.preset = QComboBox()
        self.preset.addItem('跟随工程画布', None)
        self.preset.addItem('1920 × 1080（横屏）', (1920, 1080))
        self.preset.addItem('1280 × 720（横屏）', (1280, 720))
        self.preset.addItem('1080 × 1920（竖屏）', (1080, 1920))
        self.preset.addItem('1080 × 1080（方形）', (1080, 1080))
        form.addRow('导出尺寸', self.preset)
        self.fps_combo = QComboBox()
        for fps in (24, 25, 30, 50, 60):
            self.fps_combo.addItem(f'{fps} fps', fps)
        self.fps_combo.setCurrentIndex(max(0, [24, 25, 30, 50, 60].index(int(project.fps)) if int(project.fps) in (24, 25, 30, 50, 60) else 2))
        form.addRow('帧率', self.fps_combo)
        layout.addLayout(form)

        self.meta = QLabel('')
        self.meta.setObjectName('EditorHint')
        layout.addWidget(self.meta)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        layout.addWidget(self.bar)
        self.status = QLabel('准备导出。')
        self.status.setObjectName('EditorHint')
        layout.addWidget(self.status)
        buttons = QHBoxLayout()
        self.start_btn = QPushButton('开始导出')
        self.start_btn.setObjectName('AccentButton')
        self.start_btn.clicked.connect(self._start)
        self.cancel_btn = QPushButton('取消')
        self.cancel_btn.setObjectName('ToolButton')
        self.cancel_btn.clicked.connect(self._cancel)
        self.close_btn = QPushButton('关闭')
        self.close_btn.setObjectName('ToolButton')
        self.close_btn.clicked.connect(self.reject)
        self.open_btn = QPushButton('打开输出目录')
        self.open_btn.setObjectName('ToolButton')
        self.open_btn.clicked.connect(self._open_dir)
        self.open_btn.setEnabled(False)
        for b in (self.start_btn, self.cancel_btn, self.close_btn, self.open_btn):
            buttons.addWidget(b)
        buttons.addStretch()
        layout.addLayout(buttons)
        self._update_meta()

    def _default_output(self):
        folder = self.data_dir / 'editor-output'
        folder.mkdir(parents=True, exist_ok=True)
        name = (self.project.name or '未命名剪辑').replace('/', '_').replace('\\', '_')
        return folder / f'{name}-{time.strftime("%Y%m%d-%H%M%S")}.mp4'

    def _browse(self):
        path, _ = QFileDialog.getSaveFileName(self, '导出为 MP4', str(self.path_edit.text()),
                                              'MP4 视频 (*.mp4)')
        if path:
            self.path_edit.setText(path)

    def _update_meta(self):
        canvas = self.project
        preset = self.preset.currentData()
        if preset:
            canvas = Project.from_dict(self.project.to_dict())
            canvas.canvas_width, canvas.canvas_height = preset
        self.meta.setText(f'画布 {canvas.canvas_width}×{canvas.canvas_height} · '
                          f'{self.fps_combo.currentData()} fps · 时长 {fmt_time(self.project.duration())}')

    def _start(self):
        if self.worker and self.worker.isRunning():
            return
        output = Path(self.path_edit.text()).expanduser()
        if output.suffix.lower() != '.mp4':
            output = output.with_suffix('.mp4')
        try:
            output.parent.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            QMessageBox.warning(self, '导出失败', f'无法创建输出目录：{exc}')
            return
        copy = Project.from_dict(self.project.to_dict())
        preset = self.preset.currentData()
        if preset:
            copy.canvas_width, copy.canvas_height = preset
        copy.fps = float(self.fps_combo.currentData() or copy.fps)
        self.output_path = output
        self.path_edit.setText(str(output))
        self.worker = ExportWorker(copy, self.ffmpeg, self.ffprobe, output, self)
        self.worker.progress.connect(self._on_progress)
        self.worker.done.connect(self._on_done)
        self.worker.failed.connect(self._on_failed)
        self.start_btn.setEnabled(False)
        self.preset.setEnabled(False)
        self.fps_combo.setEnabled(False)
        self.path_edit.setEnabled(False)
        self.bar.setValue(0)
        self.status.setText('正在准备编码…')
        self.worker.start()

    def _on_progress(self, percent, text):
        self.bar.setValue(percent)
        self.status.setText(text)

    def _on_done(self, path):
        self.bar.setValue(100)
        self.status.setText(f'完成：{path}')
        self.start_btn.setText('再次导出')
        self.start_btn.setEnabled(True)
        self.cancel_btn.setEnabled(False)
        self.open_btn.setEnabled(True)
        self.preset.setEnabled(True)
        self.fps_combo.setEnabled(True)
        self.path_edit.setEnabled(True)

    def _on_failed(self, message):
        self.status.setText('导出失败：' + message)
        if '已取消' in message:
            self.bar.setValue(0)
        self.start_btn.setEnabled(True)
        self.cancel_btn.setEnabled(True)
        self.preset.setEnabled(True)
        self.fps_combo.setEnabled(True)
        self.path_edit.setEnabled(True)

    def _cancel(self):
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.status.setText('正在取消…')
            self.cancel_btn.setEnabled(False)
        else:
            self.reject()

    def _open_dir(self):
        if self.output_path:
            os.startfile(str(Path(self.output_path).parent))  # noqa: S606 - 用户明确点按

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.worker.wait(5000)
        super().closeEvent(event)

