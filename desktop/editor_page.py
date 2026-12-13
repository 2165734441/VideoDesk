"""剪辑页主界面：素材库 + 节目监视器 + 三轨时间线 + 参数面板。"""
from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from pathlib import Path

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import (QAbstractSpinBox, QApplication, QCheckBox, QColorDialog,
                               QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFormLayout,
                               QFrame, QGroupBox, QHBoxLayout, QKeySequenceEdit, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox,
                               QPlainTextEdit, QPushButton, QScrollArea, QScrollBar,
                               QSizePolicy, QSlider, QSpinBox, QSplitter, QStackedWidget,
                               QVBoxLayout, QWidget)

try:
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
    MULTIMEDIA = True
except Exception:  # pragma: no cover
    QAudioOutput = QMediaPlayer = None
    MULTIMEDIA = False

from desktop.editor import (AUDIO_EXT, EDITOR_QSS, EDITOR_QSS_LIGHT, CropDialog,
                            ExportDialog,
                            IMAGE_EXT, VIDEO_EXT, Clip, Project, ProjectHistory,
                            TimelineWidget, fmt_time, grab_frame, media_kind,
                            probe_media)


class ShortcutDialog(QDialog):
    """Custom shortcut editor; one primary key sequence per action."""

    def __init__(self, specs, values, parent=None):
        super().__init__(parent)
        self.setWindowTitle('自定义剪辑快捷键')
        self.setMinimumSize(680, 700)
        self.setStyleSheet(parent.styleSheet() if parent is not None else '')
        self.specs = list(specs)
        self.aliases = {s[0]: s[3] for s in self.specs}
        self.edits = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(8)
        title = QLabel('快捷键设置')
        title.setStyleSheet('color:#e6f4ff;font-size:16px;font-weight:600;')
        root.addWidget(title)
        hint = QLabel('点击输入框后按下新的组合键；清空表示停用该操作。设置会保存到本机，重新打开软件仍生效。'
                     '单键、Ctrl/Shift/Alt 组合键都支持。')
        hint.setObjectName('EditorHint')
        hint.setWordWrap(True)
        root.addWidget(hint)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QWidget()
        form = QVBoxLayout(content)
        form.setContentsMargins(4, 4, 4, 4)
        form.setSpacing(5)
        for action_id, label, default, aliases in self.specs:
            row = QWidget()
            rh = QHBoxLayout(row)
            rh.setContentsMargins(0, 0, 0, 0)
            rh.setSpacing(6)
            name = QLabel(label)
            name.setFixedWidth(168)
            rh.addWidget(name)
            edit = QKeySequenceEdit(QKeySequence(values.get(action_id, default)))
            edit.setMaximumWidth(250)
            edit.setToolTip('按下新的快捷键；Delete 清空当前输入')
            self.edits[action_id] = edit
            rh.addWidget(edit, 1)
            clear = QPushButton('清除')
            clear.setObjectName('ToolButton')
            clear.setFixedWidth(55)
            clear.clicked.connect(lambda _=False, e=edit: e.setKeySequence(QKeySequence()))
            rh.addWidget(clear)
            reset = QPushButton('默认')
            reset.setObjectName('ToolButton')
            reset.setFixedWidth(55)
            reset.clicked.connect(lambda _=False, e=edit, d=default: e.setKeySequence(QKeySequence(d)))
            rh.addWidget(reset)
            rh.addStretch()
            form.addWidget(row)
        form.addStretch()
        scroll.setWidget(content)
        root.addWidget(scroll, 1)

        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton('取消')
        cancel.setObjectName('ToolButton')
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        save = QPushButton('保存快捷键')
        save.setObjectName('AccentButton')
        save.clicked.connect(self._accept_if_valid)
        buttons.addWidget(save)
        root.addLayout(buttons)

    def values(self):
        out = {}
        for action_id, edit in self.edits.items():
            seq = edit.keySequence().toString(QKeySequence.PortableText).strip()
            out[action_id] = seq
        return out

    def _accept_if_valid(self):
        values = self.values()
        labels = {s[0]: s[1] for s in self.specs}
        used = {}
        for action_id, seq in values.items():
            if not seq:
                continue
            key = QKeySequence(seq).toString(QKeySequence.PortableText)
            if key in used:
                other = labels.get(used[key], used[key])
                QMessageBox.warning(self, '快捷键冲突',
                                    f'{key} 已被「{other}」使用，请换一个组合键。')
                return
            used[key] = action_id
            for alias in self.aliases.get(action_id, ()): 
                alias_key = QKeySequence(alias).toString(QKeySequence.PortableText)
                if alias_key and alias_key not in used:
                    used[alias_key] = action_id
                elif alias_key and alias_key in used and used[alias_key] != action_id:
                    other = labels.get(used[alias_key], used[alias_key])
                    QMessageBox.warning(self, '快捷键冲突',
                                        f'备用键 {alias_key} 与「{other}」冲突，请改主键或恢复默认。')
                    return
        self.accept()


class EditorPage(QWidget):
    def __init__(self, ffmpeg, ffprobe, data_dir, parent=None):
        super().__init__(parent)
        self.ffmpeg = str(ffmpeg)
        self.ffprobe = str(ffprobe)
        self.data_dir = Path(data_dir)
        self.cache_dir = self.data_dir / 'editor-cache'
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.project = Project()
        self.project_path = None
        self.history = ProjectHistory()
        self.selected_id = ''
        self.playhead = 0.0
        self._playing = False
        self._preview_source = ''
        self._preview_clip = ''
        self._last_tick = 0.0
        self._load_guard = False
        self._inspector_loading = False
        self._project_loading = False
        self._muted = False
        self._last_volume = 55
        self._shortcuts = []
        self.shortcut_path = self.data_dir / 'editor-shortcuts.json'
        self.shortcut_map = {}
        self._thumb_memory = {}
        self.clipboard = None

        self.setObjectName('EditorRoot')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFont(QFont('Microsoft YaHei UI', 10))
        self.setStyleSheet(EDITOR_QSS)
        self._build_ui()
        self._build_shortcuts()
        self._refresh_shortcut_tooltips()
        self._refresh_all()

    # ---------------------------------------------------------------- 构建界面
    def _tool(self, text, slot, tip='', checkable=False, object_name='ToolButton'):
        btn = QPushButton(text)
        btn.setObjectName(object_name)
        btn.setCursor(Qt.PointingHandCursor)
        btn.setToolTip(tip or text)
        if checkable:
            btn.setCheckable(True)
        btn.clicked.connect(slot)
        return btn

    def _group(self, title):
        box = QGroupBox(title)
        form = QFormLayout(box)
        form.setContentsMargins(8, 8, 8, 8)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(6)
        form.setLabelAlignment(Qt.AlignLeft)
        return box, form

    def _shrinkable(self, widget, minimum=50):
        widget.setMinimumWidth(minimum)
        widget.setMaximumWidth(170)
        widget.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        return widget

    def _hint(self, text):
        label = QLabel(text)
        label.setObjectName('EditorFieldHint')
        label.setWordWrap(True)
        label.setToolTip(text)
        return label

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(8)

        # 顶部工具栏
        toolbar = QFrame()
        toolbar.setObjectName('EditorToolbar')
        tb = QHBoxLayout(toolbar)
        tb.setContentsMargins(10, 7, 10, 7)
        tb.setSpacing(5)
        title = QLabel('✂  剪辑工作台')
        title.setObjectName('EditorTitle')
        tb.addWidget(title)
        tb.addSpacing(8)
        self.btn_new = self._tool('新建', self.new_project, '新建工程（Ctrl+N）')
        self.btn_open = self._tool('打开', self.open_project, '打开工程（Ctrl+O）')
        self.btn_save = self._tool('保存', self.save_project, '保存工程（Ctrl+S）')
        for b in (self.btn_new, self.btn_open, self.btn_save):
            tb.addWidget(b)
        self.btn_shortcuts = self._tool('⌨ 快捷键', self.open_shortcut_dialog, '自定义剪辑快捷键')
        tb.addWidget(self.btn_shortcuts)
        sep = QFrame()
        sep.setFrameShape(QFrame.VLine)
        sep.setStyleSheet('color:#2a3c52;')
        tb.addWidget(sep)
        self.btn_undo = self._tool('↶ 撤销', self.undo, '撤销（Ctrl+Z）')
        self.btn_redo = self._tool('↷ 重做', self.redo, '重做（Ctrl+Y）')
        tb.addWidget(self.btn_undo)
        tb.addWidget(self.btn_redo)
        tb.addSpacing(4)
        self.btn_split = self._tool('✂ 分割', self.split_at_playhead, '在播放头分割（S）')
        self.btn_crop = self._tool('裁切', self.open_crop_dialog, '四点裁切（C）')
        self.btn_dup = self._tool('复制', self.duplicate_selected, '复制片段（Ctrl+D）')
        self.btn_del = self._tool('删除', self.delete_selected, '删除片段（Delete）', object_name='DangerButton')
        for b in (self.btn_split, self.btn_crop, self.btn_dup, self.btn_del):
            tb.addWidget(b)
        tb.addStretch()
        self.zoom_out_btn = self._tool('－', lambda: self._set_zoom(self.timeline.zoom / 1.25), '缩小时间线')
        self.zoom_value = QLabel('78 px/s')
        self.zoom_value.setObjectName('EditorHint')
        self.zoom_in_btn = self._tool('＋', lambda: self._set_zoom(self.timeline.zoom * 1.25), '放大时间线')
        self.snap_btn = self._tool('吸附', self._toggle_snap, '吸附到 0.25 秒（Ctrl+Shift+S）', checkable=True)
        self.snap_btn.setChecked(True)
        for w in (self.zoom_out_btn, self.zoom_value, self.zoom_in_btn, self.snap_btn):
            tb.addWidget(w)
        self.btn_export = self._tool('导出视频  ▶', self.export_video, '导出 MP4（Ctrl+E）', object_name='AccentButton')
        tb.addWidget(self.btn_export)
        root.addWidget(toolbar)

        body = QSplitter(Qt.Horizontal)
        body.setChildrenCollapsible(False)
        body.setHandleWidth(4)

        # 左：素材库
        media = QFrame()
        media.setObjectName('EditorPanel')
        media.setMinimumWidth(200)
        media.setMaximumWidth(285)
        ml = QVBoxLayout(media)
        ml.setContentsMargins(9, 9, 9, 9)
        ml.setSpacing(7)
        mh = QHBoxLayout()
        mt = QLabel('素材库')
        mt.setObjectName('EditorTitle')
        mh.addWidget(mt)
        mh.addStretch()
        self.import_btn = self._tool('＋ 导入', self.import_files, '导入视频/图片/音频')
        mh.addWidget(self.import_btn)
        ml.addLayout(mh)
        self.media_list = QListWidget()
        self.media_list.setObjectName('MediaList')
        self.media_list.setIconSize(QSize(88, 50))
        self.media_list.setMinimumHeight(260)
        self.media_list.setSpacing(1)
        self.media_list.setDragEnabled(True)
        ml.addWidget(self.media_list, 1)
        self.media_count = QLabel('0 个素材')
        self.media_count.setObjectName('EditorHint')
        ml.addWidget(self.media_count)
        row1 = QHBoxLayout()
        self.btn_add_text = self._tool('＋ 文字', self.add_text, '在播放头加文字')
        self.btn_add_image = self._tool('＋ 图片', lambda: self._import_kind('image'), '把图片放到贴纸轨')
        self.btn_add_audio = self._tool('＋ 音频', lambda: self._import_kind('audio'), '把音频放到音频轨')
        row1.addWidget(self.btn_add_text)
        row1.addWidget(self.btn_add_image)
        row1.addWidget(self.btn_add_audio)
        ml.addLayout(row1)
        hint = QLabel('主视频轨用于拼接；贴纸/文字轨的起始时间可以独立拖动；音频轨叠加混音。')
        hint.setObjectName('EditorHint')
        hint.setWordWrap(True)
        ml.addWidget(hint)
        body.addWidget(media)

        # 中：预览 + 时间线
        center = QWidget()
        cl = QVBoxLayout(center)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(7)
        preview = QFrame()
        preview.setObjectName('EditorPanel')
        pl = QVBoxLayout(preview)
        pl.setContentsMargins(9, 7, 9, 7)
        pl.setSpacing(5)
        ph = QHBoxLayout()
        pt = QLabel('节目监视器')
        pt.setObjectName('EditorTitle')
        ph.addWidget(pt)
        self.preview_info = QLabel('')
        self.preview_info.setObjectName('EditorHint')
        ph.addWidget(self.preview_info, 1, Qt.AlignRight)
        pl.addLayout(ph)
        self.preview_stack = QStackedWidget()
        self.preview_stack.setMinimumHeight(210)
        self.preview_stack.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.video_widget = None
        if MULTIMEDIA:
            try:
                from PySide6.QtMultimediaWidgets import QVideoWidget
                self.video_widget = QVideoWidget()
                self.video_widget.setMinimumHeight(190)
                self.preview_stack.addWidget(self.video_widget)
            except Exception:
                self.video_widget = None
        self.preview_placeholder = QLabel('把素材导入时间线后，这里会显示画面。\n拖播放头可以逐帧查看。')
        self.preview_placeholder.setAlignment(Qt.AlignCenter)
        self.preview_placeholder.setStyleSheet('background:#05080d;color:#7f96ad;font-size:13px;')
        self.preview_stack.addWidget(self.preview_placeholder)
        self.image_preview = QLabel()
        self.image_preview.setAlignment(Qt.AlignCenter)
        self.image_preview.setStyleSheet('background:#05080d;color:#dcecff;font-size:12px;')
        self.preview_stack.addWidget(self.image_preview)
        self.preview_stack.setCurrentWidget(self.preview_placeholder)
        pl.addWidget(self.preview_stack, 1)

        transport = QHBoxLayout()
        transport.setSpacing(4)
        self.btn_home = self._tool('|◀', lambda: self.seek(0), '到开头（Home）', object_name='TransportButton')
        self.btn_prev = self._tool('◀', lambda: self.step_frames(-1), '上一帧（←）', object_name='TransportButton')
        self.play_btn = self._tool('▶', self.toggle_play, '播放/暂停（空格）', object_name='PlayButton')
        self.btn_next = self._tool('▶', lambda: self.step_frames(1), '下一帧（→）', object_name='TransportButton')
        self.btn_end = self._tool('▶|', lambda: self.seek(self.project.duration()), '到结尾（End）', object_name='TransportButton')
        for b in (self.btn_home, self.btn_prev, self.play_btn, self.btn_next, self.btn_end):
            transport.addWidget(b)
        self.loop_btn = self._tool('循环', self._toggle_loop, '循环整个工程', checkable=True, object_name='TransportButton')
        transport.addWidget(self.loop_btn)
        self.time_label = QLabel('00:00 / 00:00')
        self.time_label.setObjectName('EditorHint')
        self.time_label.setFixedWidth(140)
        self.time_label.setToolTip('当前时间 / 总时长；按住时间滑条可快速定位')
        transport.addWidget(self.time_label)
        self.time_slider = QSlider(Qt.Horizontal)
        self.time_slider.setRange(0, 1000)
        self.time_slider.setValue(0)
        self.time_slider.sliderMoved.connect(self._seek_fraction)
        transport.addWidget(self.time_slider, 1)
        transport.addSpacing(6)
        transport.addWidget(QLabel('🔊'))
        self.volume_slider = QSlider(Qt.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(55)
        self.volume_slider.setFixedWidth(72)
        self.volume_slider.valueChanged.connect(self._set_volume)
        transport.addWidget(self.volume_slider)
        pl.addLayout(transport)
        cl.addWidget(preview, 1)

        # 时间线
        timeline_panel = QFrame()
        timeline_panel.setObjectName('EditorPanel')
        tl = QVBoxLayout(timeline_panel)
        tl.setContentsMargins(9, 6, 9, 6)
        tl.setSpacing(3)
        th = QHBoxLayout()
        tt = QLabel('时间线')
        tt.setObjectName('EditorTitle')
        th.addWidget(tt)
        self.timeline_info = QLabel('0 个片段 · 0.00 秒')
        self.timeline_info.setObjectName('EditorHint')
        self.timeline_info.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        th.addWidget(self.timeline_info, 1, Qt.AlignRight)
        ttip = QLabel('拖片段＝移动/排序 · 拖两端＝裁边 · 双击＝定位参数')
        ttip.setObjectName('EditorHint')
        th.addWidget(ttip)
        tl.addLayout(th)
        self.timeline = TimelineWidget(self.project)
        self.timeline.setMinimumHeight(222)
        self.timeline.set_zoom(78)
        self.timeline.editStarted.connect(self._checkpoint)
        self.timeline.editFinished.connect(self._on_timeline_edit_finished)
        self.timeline.seeked.connect(self.seek)
        self.timeline.selected.connect(self.select_clip)
        self.timeline.status.connect(self._set_status)
        self.timeline.doubleClicked.connect(self._on_timeline_double_click)
        self.timeline.scrolled.connect(lambda value: self.hscroll.setValue(int(value)))
        self.timeline.contextMenuRequested.connect(self._timeline_menu)
        self.timeline.filesDropped.connect(self._on_files_dropped)
        tl.addWidget(self.timeline, 1)
        self.hscroll = QScrollBar(Qt.Horizontal)
        self.hscroll.setRange(0, 0)
        self.hscroll.valueChanged.connect(lambda value: self.timeline.set_scroll(float(value)))
        tl.addWidget(self.hscroll)
        cl.addWidget(timeline_panel)
        body.addWidget(center)

        # 右：参数面板
        inspector = QFrame()
        inspector.setObjectName('EditorPanel')
        inspector.setMinimumWidth(290)
        inspector.setMaximumWidth(350)
        il = QVBoxLayout(inspector)
        il.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setObjectName('EditorInspectorScroll')
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.viewport().setAutoFillBackground(False)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        # 高缩放/Windows 原生滚动条有时会回退成白色；直接给这条滚动条上色，
        # 保证右侧参数栏从内容到滚动条都是同一套深色。
        scroll.verticalScrollBar().setStyleSheet(
            'QScrollBar:vertical{background:#0b111b;width:10px;margin:0;}'
            'QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical{background:#0b111b;}'
            'QScrollBar::handle:vertical{background:#2b4058;min-height:26px;border-radius:5px;}'
            'QScrollBar::handle:vertical:hover{background:#3d607f;}'
            'QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;}'
        )
        content = QWidget()
        content.setObjectName('EditorInspectorContent')
        content.setAttribute(Qt.WA_StyledBackground, True)
        form = QVBoxLayout(content)
        form.setContentsMargins(10, 9, 10, 9)
        form.setSpacing(7)
        self.clip_title = QLabel('未选中片段')
        self.clip_title.setObjectName('ClipName')
        form.addWidget(self.clip_title)
        self.clip_meta = QLabel('在时间线上点一个片段，参数会出现在这里。')
        self.clip_meta.setObjectName('ClipMeta')
        self.clip_meta.setWordWrap(True)
        form.addWidget(self.clip_meta)

        # 画面/变换
        self.transform_group, tf = self._group('变换与裁切')
        crop_row = QWidget()
        cr = QHBoxLayout(crop_row)
        cr.setContentsMargins(0, 0, 0, 0)
        cr.setSpacing(5)
        self.crop_btn = self._tool('裁切…', self.open_crop_dialog, '按百分比裁切画面')
        self.crop_reset_btn = self._tool('复原', self.reset_crop, '恢复完整画面')
        for b, width in ((self.crop_btn, 58), (self.crop_reset_btn, 46)):
            b.setMinimumWidth(width)
            b.setMaximumWidth(width)
            b.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        cr.addWidget(self.crop_btn)
        cr.addWidget(self.crop_reset_btn)
        cr.addStretch()
        tf.addRow('裁切', crop_row)
        self.rotate_combo = QComboBox()
        for label, value in (('不旋转', 0), ('顺时针 90°', 90), ('180°', 180), ('顺时针 270°', 270)):
            self.rotate_combo.addItem(label, value)
        tf.addRow('旋转', self.rotate_combo)
        self.scale_spin = QDoubleSpinBox()
        self.scale_spin.setRange(0.05, 4.0)
        self.scale_spin.setSingleStep(0.05)
        self.scale_spin.setDecimals(2)
        self.scale_spin.setValue(1.0)
        self.scale_spin.setSuffix(' ×')
        tf.addRow('缩放', self.scale_spin)
        pos_row = QWidget()
        pr = QHBoxLayout(pos_row)
        pr.setContentsMargins(0, 0, 0, 0)
        pr.setSpacing(5)
        self.x_spin = QSpinBox()
        self.x_spin.setRange(-6000, 6000)
        self.x_spin.setSuffix(' px')
        self.y_spin = QSpinBox()
        self.y_spin.setRange(-6000, 6000)
        self.y_spin.setSuffix(' px')
        self._shrinkable(self.x_spin, 50)
        self._shrinkable(self.y_spin, 50)
        pr.addWidget(QLabel('X'))
        pr.addWidget(self.x_spin, 1)
        pr.addWidget(QLabel('Y'))
        pr.addWidget(self.y_spin, 1)
        tf.addRow('位置', pos_row)
        op_row = QWidget()
        orow = QHBoxLayout(op_row)
        orow.setContentsMargins(0, 0, 0, 0)
        orow.setSpacing(5)
        self.opacity_slider = QSlider(Qt.Horizontal)
        self.opacity_slider.setRange(0, 100)
        self.opacity_slider.setValue(100)
        self.opacity_spin = QSpinBox()
        self.opacity_spin.setRange(0, 100)
        self.opacity_spin.setSuffix(' %')
        self.opacity_spin.setValue(100)
        orow.addWidget(self.opacity_slider, 1)
        orow.addWidget(self.opacity_spin)
        tf.addRow('不透明度', op_row)
        time_row = QWidget()
        tr = QHBoxLayout(time_row)
        tr.setContentsMargins(0, 0, 0, 0)
        tr.setSpacing(5)
        self.start_spin = QDoubleSpinBox()
        self.start_spin.setRange(0, 10000)
        self.start_spin.setDecimals(2)
        self.start_spin.setSingleStep(0.1)
        self.start_spin.setSuffix(' s')
        self.duration_spin = QDoubleSpinBox()
        self.duration_spin.setRange(0.08, 10000)
        self.duration_spin.setDecimals(2)
        self.duration_spin.setSingleStep(0.1)
        self.duration_spin.setSuffix(' s')
        self._shrinkable(self.start_spin, 52)
        self._shrinkable(self.duration_spin, 52)
        tr.addWidget(QLabel('起点'))
        tr.addWidget(self.start_spin, 1)
        tr.addWidget(QLabel('时长'))
        tr.addWidget(self.duration_spin, 1)
        tf.addRow('时间', time_row)
        tf.addRow(self._hint('缩放=整体放大/缩小；裁切=裁掉画面边缘；位置 X/Y=左右/上下移动；时间=片段起点和时长。'))
        self.transform_group.setToolTip('缩放是整体放大/缩小；裁切是裁掉边缘；位置 X/Y 是左右/上下偏移。')
        form.addWidget(self.transform_group)

        self.color_group, cf = self._group('画面调色')
        preset_row = QWidget()
        cpr = QHBoxLayout(preset_row)
        cpr.setContentsMargins(0, 0, 0, 0)
        cpr.setSpacing(3)
        for label, values in (
            ('原片', (0.0, 1.0, 1.0)), ('暖色', (0.06, 1.05, 1.16)),
            ('冷色', (-0.03, 1.05, 0.92)), ('黑白', (0.0, 1.05, 0.0)),
            ('高对比', (0.02, 1.35, 1.12)),
        ):
            b = QPushButton(label)
            b.setObjectName('ToolButton')
            b.setMinimumWidth(28)
            b.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
            b.clicked.connect(lambda _=False, v=values: self._apply_color_preset(v))
            cpr.addWidget(b, 1)
        cf.addRow('预设', preset_row)
        self.brightness_spin = QDoubleSpinBox()
        self.brightness_spin.setRange(-1.0, 1.0)
        self.brightness_spin.setSingleStep(0.05)
        self.brightness_spin.setDecimals(2)
        self.contrast_spin = QDoubleSpinBox()
        self.contrast_spin.setRange(0.0, 2.0)
        self.contrast_spin.setSingleStep(0.05)
        self.contrast_spin.setDecimals(2)
        self.contrast_spin.setValue(1.0)
        self.saturation_spin = QDoubleSpinBox()
        self.saturation_spin.setRange(0.0, 2.0)
        self.saturation_spin.setSingleStep(0.05)
        self.saturation_spin.setDecimals(2)
        self.saturation_spin.setValue(1.0)
        cf.addRow('亮度', self.brightness_spin)
        cf.addRow('对比度', self.contrast_spin)
        cf.addRow('饱和度', self.saturation_spin)
        cf.addRow(self._hint('亮度=画面明暗；对比度=明暗反差；饱和度=颜色浓淡。数值越大效果越强，0 附近变化最明显。'))
        self.color_group.setToolTip('亮度控制明暗，对比度控制明暗反差，饱和度控制颜色浓淡。')
        form.addWidget(self.color_group)

        self.audio_group, af = self._group('声音与速度')
        self.volume_spin = QSpinBox()
        self.volume_spin.setRange(0, 400)
        self.volume_spin.setValue(100)
        self.volume_spin.setSuffix(' %')
        self._shrinkable(self.volume_spin, 60)
        self.speed_spin = QDoubleSpinBox()
        self.speed_spin.setRange(0.25, 4.0)
        self.speed_spin.setSingleStep(0.05)
        self.speed_spin.setDecimals(2)
        self.speed_spin.setValue(1.0)
        self.speed_spin.setSuffix(' ×')
        self._shrinkable(self.speed_spin, 60)
        self.fade_in_spin = QDoubleSpinBox()
        self.fade_in_spin.setRange(0.0, 10.0)
        self.fade_in_spin.setSingleStep(0.1)
        self.fade_in_spin.setDecimals(2)
        self.fade_in_spin.setSuffix(' s')
        self.fade_out_spin = QDoubleSpinBox()
        self.fade_out_spin.setRange(0.0, 10.0)
        self.fade_out_spin.setSingleStep(0.1)
        self.fade_out_spin.setDecimals(2)
        self.fade_out_spin.setSuffix(' s')
        af.addRow('音量', self.volume_spin)
        af.addRow('速度', self.speed_spin)
        af.addRow('淡入', self.fade_in_spin)
        af.addRow('淡出', self.fade_out_spin)
        af.addRow(self._hint('音量=声音大小；速度=播放快慢；淡入/淡出=开头/结尾声音渐强/渐弱。'))
        self.audio_group.setToolTip('音量控制声音大小；速度控制播放快慢；淡入/淡出让声音平滑开始或结束。')
        form.addWidget(self.audio_group)

        self.text_group, xf = self._group('文字 / 贴纸')
        self.text_edit = QPlainTextEdit()
        self.text_edit.setPlaceholderText('输入字幕或标题；导出时烧录到画面')
        self.text_edit.setMaximumHeight(76)
        xf.addRow('内容', self.text_edit)
        self.font_size_spin = QSpinBox()
        self.font_size_spin.setRange(12, 200)
        self.font_size_spin.setValue(48)
        self.font_size_spin.setSuffix(' px')
        xf.addRow('字号', self.font_size_spin)
        self.color_btn = QPushButton('#ffffff')
        self.color_btn.setObjectName('ToolButton')
        self.color_btn.clicked.connect(self._choose_text_color)
        xf.addRow('颜色', self.color_btn)
        self.box_check = QCheckBox('加半透明底板')
        xf.addRow('样式', self.box_check)
        xf.addRow(self._hint('字号=文字大小；颜色=文字颜色；半透明底板=给文字加一层底色，避免和画面混在一起。'))
        self.text_group.setToolTip('字号控制文字大小；底板是文字后面的半透明背景，方便在复杂画面上阅读。')
        form.addWidget(self.text_group)

        self.project_group, pf = self._group('工程设置')
        self.project_name_edit = QLineEdit('未命名剪辑')
        self._shrinkable(self.project_name_edit, 70)
        self.canvas_combo = QComboBox()
        self.canvas_combo.addItem('1920 × 1080（横屏）', (1920, 1080))
        self.canvas_combo.addItem('1080 × 1920（竖屏）', (1080, 1920))
        self.canvas_combo.addItem('1080 × 1080（方形）', (1080, 1080))
        self.canvas_combo.addItem('1280 × 720（横屏）', (1280, 720))
        self._shrinkable(self.canvas_combo, 80)
        self.fps_combo = QComboBox()
        for fps in (24, 25, 30, 50, 60):
            self.fps_combo.addItem(f'{fps} fps', fps)
        self._shrinkable(self.fps_combo, 60)
        self.bg_btn = QPushButton('#000000')
        self.bg_btn.setObjectName('ToolButton')
        self._shrinkable(self.bg_btn, 60)
        self.bg_btn.clicked.connect(self._choose_bg)
        self.project_dur = QLabel('0.00 秒')
        self.project_dur.setObjectName('EditorHint')
        pf.addRow('工程名', self.project_name_edit)
        pf.addRow('画布', self.canvas_combo)
        pf.addRow('帧率', self.fps_combo)
        pf.addRow('底色', self.bg_btn)
        pf.addRow('时长', self.project_dur)
        pf.addRow(self._hint('画布=最终成片尺寸；帧率=每秒画面数（越大越流畅）；底色=画面空白处颜色。'))
        self.project_group.setToolTip('画布决定成片尺寸；帧率决定流畅度；底色是画面空白区域的颜色。')
        form.addWidget(self.project_group)
        form.addWidget(self._hint('看不懂专业词？点窗口右上角的「名词」，里面有超分、插帧、CRF、时间线等日常解释。'))
        form.addStretch()
        scroll.setWidget(content)
        il.addWidget(scroll)
        body.addWidget(inspector)
        body.setSizes([240, 620, 330])
        body.setStretchFactor(0, 0)
        body.setStretchFactor(1, 1)
        body.setStretchFactor(2, 0)
        root.addWidget(body, 1)

        status_row = QHBoxLayout()
        self.status_label = QLabel('就绪：导入视频后按空格播放，按 S 分割。')
        self.status_label.setObjectName('EditorHint')
        status_row.addWidget(self.status_label, 1)
        self.status_meta = QLabel('')
        self.status_meta.setObjectName('EditorHint')
        status_row.addWidget(self.status_meta)
        root.addLayout(status_row)

        # 播放器
        self.player = None
        self.audio_output = None
        if MULTIMEDIA and self.video_widget is not None:
            self.player = QMediaPlayer(self)
            self.audio_output = QAudioOutput(self)
            self.player.setAudioOutput(self.audio_output)
            self.player.setVideoOutput(self.video_widget)
            self.audio_output.setVolume(self.volume_slider.value() / 100.0)
            self.player.errorOccurred.connect(self._on_player_error)
        self.play_timer = QTimer(self)
        self.play_timer.setInterval(33)
        self.play_timer.timeout.connect(self._tick)

        # 所有参数信号
        self.rotate_combo.currentIndexChanged.connect(
            lambda: self._apply_clip('rotation', int(self.rotate_combo.currentData() or 0)))
        self.scale_spin.valueChanged.connect(lambda v: self._apply_clip('scale', v))
        self.x_spin.valueChanged.connect(lambda v: self._apply_clip('x', v))
        self.y_spin.valueChanged.connect(lambda v: self._apply_clip('y', v))
        self.opacity_slider.valueChanged.connect(self._opacity_from_slider)
        self.opacity_spin.valueChanged.connect(self._opacity_from_spin)
        self.start_spin.valueChanged.connect(self._apply_timing)
        self.duration_spin.valueChanged.connect(self._apply_timing)
        self.brightness_spin.valueChanged.connect(lambda v: self._apply_clip('brightness', v))
        self.contrast_spin.valueChanged.connect(lambda v: self._apply_clip('contrast', v))
        self.saturation_spin.valueChanged.connect(lambda v: self._apply_clip('saturation', v))
        self.volume_spin.valueChanged.connect(lambda v: self._apply_clip('volume', v / 100.0))
        self.speed_spin.valueChanged.connect(self._apply_speed)
        self.fade_in_spin.valueChanged.connect(lambda v: self._apply_clip('fade_in', v))
        self.fade_out_spin.valueChanged.connect(lambda v: self._apply_clip('fade_out', v))
        self.text_edit.textChanged.connect(self._apply_text)
        self.font_size_spin.valueChanged.connect(lambda v: self._apply_clip('font_size', v))
        self.box_check.toggled.connect(lambda v: self._apply_clip('box', bool(v)))
        self.project_name_edit.editingFinished.connect(self._apply_project_name)
        self.canvas_combo.currentIndexChanged.connect(self._apply_canvas)
        self.fps_combo.currentIndexChanged.connect(self._apply_fps)

    # ---------------------------------------------------------------- 快捷键
    def _shortcut_defs(self):
        return [
            ('play_pause', '播放 / 暂停', 'Space', (), self.toggle_play),
            ('split', '分割片段', 'S', (), self.split_at_playhead),
            ('crop', '四点裁切', 'C', (), self.open_crop_dialog),
            ('delete', '删除片段', 'Delete', ('Backspace',), self.delete_selected),
            ('undo', '撤销', 'Ctrl+Z', (), self._undo_shortcut),
            ('redo', '重做', 'Ctrl+Y', ('Ctrl+Shift+Z',), self._redo_shortcut),
            ('copy', '复制片段', 'Ctrl+C', (), self._copy_shortcut),
            ('paste', '粘贴片段', 'Ctrl+V', (), self._paste_shortcut),
            ('duplicate', '复制为副本', 'Ctrl+D', (), self.duplicate_selected),
            ('save', '保存工程', 'Ctrl+S', (), self.save_project),
            ('open', '打开工程', 'Ctrl+O', (), self.open_project),
            ('new', '新建工程', 'Ctrl+N', (), self.new_project),
            ('export', '导出视频', 'Ctrl+E', (), self.export_video),
            ('prev_frame', '上一帧', 'Left', (), lambda: self.step_frames(-1)),
            ('next_frame', '下一帧', 'Right', (), lambda: self.step_frames(1)),
            ('back_1s', '后退 1 秒', 'Shift+Left', (), lambda: self.step_frames(-1, 1.0)),
            ('forward_1s', '前进 1 秒', 'Shift+Right', (), lambda: self.step_frames(1, 1.0)),
            ('home', '到开头', 'Home', (), lambda: self.seek(0)),
            ('end', '到结尾', 'End', (), lambda: self.seek(self.project.duration())),
            ('jump_back', '后退并暂停', 'J', (), lambda: self.step_frames(-1, 1.0)),
            ('pause', '暂停', 'K', (), self.pause),
            ('jump_forward', '前进并暂停', 'L', (), lambda: self.step_frames(1, 1.0)),
            ('zoom_in', '放大时间线', '+', ('=',), lambda: self._set_zoom(self.timeline.zoom * 1.25)),
            ('zoom_out', '缩小时间线', '-', (), lambda: self._set_zoom(self.timeline.zoom / 1.25)),
            ('mute', '静音 / 恢复音量', 'M', (), self._toggle_mute),
            ('snap', '吸附开关', 'Ctrl+Shift+S', (), self._toggle_snap),
            ('loop', '循环播放', 'Ctrl+L', (), self._toggle_loop),
        ]

    def _default_shortcut_map(self):
        return {item[0]: item[2] for item in self._shortcut_defs()}

    def _load_shortcuts(self):
        defaults = self._default_shortcut_map()
        saved = {}
        try:
            if self.shortcut_path.is_file():
                payload = json.loads(self.shortcut_path.read_text(encoding='utf-8'))
                if isinstance(payload, dict) and isinstance(payload.get('shortcuts'), dict):
                    saved = payload['shortcuts']
        except Exception:
            saved = {}
        result = {}
        for action_id, default in defaults.items():
            value = saved.get(action_id, default)
            result[action_id] = value if isinstance(value, str) else default
        return result

    def _clear_shortcuts(self):
        for sc in self._shortcuts:
            try:
                sc.setEnabled(False)
                sc.deleteLater()
            except Exception:
                pass
        self._shortcuts = []

    def _set_shortcuts_enabled(self, enabled):
        for sc in self._shortcuts:
            try:
                sc.setEnabled(bool(enabled))
            except Exception:
                pass

    def _build_shortcuts(self):
        self._clear_shortcuts()
        if not self.shortcut_map:
            self.shortcut_map = self._load_shortcuts()
        for action_id, label, default, aliases, slot in self._shortcut_defs():
            sequences = []
            primary = str(self.shortcut_map.get(action_id, default) or '').strip()
            if primary:
                sequences.append(primary)
            for alias in aliases:
                if alias not in sequences:
                    sequences.append(alias)
            for seq in sequences:
                sc = QShortcut(QKeySequence(seq), self)
                sc.setContext(Qt.WidgetWithChildrenShortcut)
                sc.activated.connect(slot)
                self._shortcuts.append(sc)

    def _save_shortcuts(self):
        try:
            self.shortcut_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {'version': 1, 'shortcuts': self.shortcut_map}
            self.shortcut_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding='utf-8')
        except Exception as exc:
            self._set_status(f'快捷键保存失败：{exc}')

    def _apply_shortcuts(self, values):
        self.shortcut_map = dict(values)
        self._save_shortcuts()
        self._build_shortcuts()
        self._set_status('快捷键已保存，重新打开软件仍生效')
        self._refresh_shortcut_tooltips()

    def _refresh_shortcut_tooltips(self):
        def key(action_id):
            return self.shortcut_map.get(action_id, '') or '未设置'
        pairs = (
            (self.btn_new, 'new', '新建工程'),
            (self.btn_open, 'open', '打开工程'),
            (self.btn_save, 'save', '保存工程'),
            (self.btn_split, 'split', '分割片段'),
            (self.btn_crop, 'crop', '四点裁切'),
            (self.btn_dup, 'duplicate', '复制为副本'),
            (self.btn_del, 'delete', '删除片段'),
            (self.btn_export, 'export', '导出视频'),
        )
        for button, action_id, text in pairs:
            button.setToolTip(f'{text}（{key(action_id)}）')

    def open_shortcut_dialog(self):
        self._set_shortcuts_enabled(False)
        dlg = ShortcutDialog([(s[0], s[1], s[2], s[3]) for s in self._shortcut_defs()],
                             self.shortcut_map, self)
        try:
            accepted = dlg.exec()
        finally:
            self._set_shortcuts_enabled(True)
        if accepted:
            self._apply_shortcuts(dlg.values())

    def _typing(self):
        focus = QApplication.focusWidget()
        return isinstance(focus, (QLineEdit, QPlainTextEdit, QAbstractSpinBox))

    def _on_timeline_double_click(self, clip_id):
        self.select_clip(clip_id)
        clip = self.project.clip_by_id(clip_id)
        if clip and clip.kind == 'text':
            self.text_edit.setFocus()
        else:
            self.scale_spin.setFocus()

    def _set_status(self, text):
        self.status_label.setText(str(text or ''))

    # ---------------------------------------------------------------- 播放/预览
    def _video_at(self, t):
        for clip in self.project.video_clips():
            if clip.start <= t < clip.end:
                return clip
        return None

    def _overlay_image_at(self, t):
        found = None
        for clip in self.project.overlay_clips():
            if clip.kind == 'image' and clip.start <= t < clip.end:
                if found is None or clip.start >= found.start:
                    found = clip
        return found

    def _text_at(self, t):
        found = None
        for clip in self.project.overlay_clips():
            if clip.kind == 'text' and clip.start <= t < clip.end:
                if found is None or clip.start >= found.start:
                    found = clip
        return found

    def _sync_preview(self, force_seek=False):
        if self.preview_stack is None:
            return
        image = self._overlay_image_at(self.playhead)
        video = self._video_at(self.playhead)
        if image is not None and video is None:
            pm = QPixmap(image.source)
            if not pm.isNull():
                size = self.image_preview.size()
                self.image_preview.setPixmap(pm.scaled(size, Qt.KeepAspectRatio, Qt.SmoothTransformation))
                self.image_preview.setText('')
                self.preview_stack.setCurrentWidget(self.image_preview)
            else:
                self.image_preview.setText(Path(image.source).name)
                self.preview_stack.setCurrentWidget(self.image_preview)
            if self.player:
                self.player.pause()
            return
        if video is not None and self.player is not None:
            if self._preview_source != video.source:
                self._preview_source = video.source
                self.player.setSource(QUrl.fromLocalFile(video.source))
            if force_seek or self._preview_clip != video.id:
                self._preview_clip = video.id
                self.player.setPosition(int((video.in_point + (self.playhead - video.start) * max(0.01, video.speed)) * 1000))
            self.preview_stack.setCurrentWidget(self.video_widget)
            if self._playing:
                self.player.play()
            else:
                self.player.pause()
            return
        if self.player:
            self.player.pause()
        text = self._text_at(self.playhead)
        if text is not None:
            self.preview_placeholder.setText(f'{text.text}\n\n（文字会在导出时烧录进画面）')
        else:
            self.preview_placeholder.setText('当前时间点没有视频画面。\n把播放头拖到视频片段上，或继续拖时间线。')
        self.preview_stack.setCurrentWidget(self.preview_placeholder)

    def _on_player_error(self, _error, message):
        self._set_status(f'播放器：{message}')

    def seek(self, value):
        self.pause()
        self.playhead = max(0.0, min(float(value), self.project.duration()))
        self.timeline.set_playhead(self.playhead)
        self.time_slider.blockSignals(True)
        self.time_slider.setValue(int(round(1000 * self.playhead / max(0.05, self.project.duration()))))
        self.time_slider.blockSignals(False)
        self._update_time_label()
        self._sync_preview(force_seek=True)
        self._follow_playhead()

    def _seek_fraction(self, value):
        if self._load_guard:
            return
        self.seek(self.project.duration() * value / 1000.0)

    def step_frames(self, amount, seconds=None):
        if self._typing() and seconds is None:
            return
        step = seconds if seconds is not None else 1.0 / max(1.0, self.project.fps)
        self.seek(self.playhead + amount * step)

    def toggle_play(self):
        if self._typing():
            return
        if self._playing:
            self.pause()
        else:
            self.play()

    def play(self):
        if not self.project.clips:
            self._set_status('时间线是空的，先导入素材。')
            return
        if self.playhead >= self.project.duration() - 0.02:
            self.playhead = 0.0
        self._playing = True
        self._last_tick = time.monotonic()
        self.play_btn.setText('⏸')
        self._sync_preview(force_seek=True)
        if self.player:
            self.player.play()
        self.play_timer.start()
        self._set_status('正在播放预览（导出的贴纸/文字在预览里不叠加）')

    def pause(self):
        if self._playing:
            self._playing = False
            self.play_timer.stop()
            if self.player:
                self.player.pause()
            self.play_btn.setText('▶')

    def _toggle_loop(self, checked):
        self._set_status('循环播放已开' if checked else '循环播放已关')

    def _tick(self):
        if not self._playing:
            return
        now = time.monotonic()
        delta = min(0.2, max(0.0, now - self._last_tick))
        self._last_tick = now
        previous_video = self._video_at(self.playhead)
        self.playhead += delta
        if self.playhead >= self.project.duration():
            if self.loop_btn.isChecked() and self.project.duration() > 0.1:
                self.playhead = 0.0
                self._sync_preview(force_seek=True)
                if self.player:
                    self.player.play()
                self._set_status('循环播放')
            else:
                self.playhead = self.project.duration()
                self.pause()
                self._set_status('播放结束')
        current_video = self._video_at(self.playhead)
        if current_video is not previous_video:
            self._sync_preview(force_seek=True)
            if self.player and self._playing and current_video:
                self.player.play()
        self.timeline.set_playhead(self.playhead)
        self.time_slider.blockSignals(True)
        self.time_slider.setValue(int(round(1000 * self.playhead / max(0.05, self.project.duration()))))
        self.time_slider.blockSignals(False)
        self._update_time_label()
        self._follow_playhead()

    def _update_time_label(self):
        self.time_label.setText(f'{fmt_time(self.playhead)} / {fmt_time(self.project.duration())}')
        self.time_label.setToolTip(f'{fmt_time(self.playhead, True)} / {fmt_time(self.project.duration(), True)}')
        self.preview_info.setText(f'{self.project.canvas_width}×{self.project.canvas_height} · {self.project.fps:g} fps')

    def _follow_playhead(self):
        if self.timeline.width() <= 0:
            return
        x = self.timeline.x_for_time(self.playhead)
        if x > self.timeline.width() - 40:
            self.hscroll.setValue(max(0, int(x - self.timeline.width() + 90)))
        elif x < self.timeline.LABEL_W:
            self.hscroll.setValue(max(0, int(self.timeline.scroll_px + x - self.timeline.LABEL_W - 20)))

    def _set_volume(self, value):
        self._last_volume = int(value)
        if self.audio_output:
            self.audio_output.setVolume(int(value) / 100.0)
        if value == 0:
            self._muted = True

    def _toggle_mute(self):
        if self._typing():
            return
        self._muted = not self._muted
        self.volume_slider.setValue(0 if self._muted else max(1, self._last_volume))
        self._set_status('已静音' if self._muted else '恢复音量')

    # ---------------------------------------------------------------- 时间线操作
    def _checkpoint(self):
        self.history.checkpoint(self.project)

    def _on_timeline_edit_finished(self):
        self.project.layout_video()
        self._refresh_all()
        self._sync_preview()

    def select_clip(self, clip_id):
        self.selected_id = clip_id or ''
        self.timeline.set_selected(self.selected_id)
        self._update_inspector()
        self._sync_playhead_to_selection()

    def _sync_playhead_to_selection(self):
        clip = self.project.clip_by_id(self.selected_id)
        if clip and not (clip.start <= self.playhead < clip.end):
            self.seek(clip.start)

    def split_at_playhead(self):
        if self._typing():
            return
        clip = self.project.clip_by_id(self.selected_id)
        if not clip or not (clip.start < self.playhead < clip.end):
            clip = next((c for c in self.project.clips if c.start < self.playhead < c.end), None)
        if not clip:
            self._set_status('先把播放头放到一个片段内部，再按 S。')
            return
        self._checkpoint()
        try:
            self.project.split_clip(clip.id, self.playhead)
        except Exception as exc:
            self._set_status(str(exc))
            return
        self.selected_id = ''
        self._refresh_all()
        self._sync_preview(force_seek=True)
        self._set_status(f'已在 {fmt_time(self.playhead, True)} 分割')

    def delete_selected(self):
        if self._typing():
            return
        if not self.selected_id:
            self._set_status('先选一个片段。')
            return
        self._checkpoint()
        self.project.remove_clip(self.selected_id)
        self.selected_id = ''
        self._refresh_all()
        self._sync_preview(force_seek=True)
        self._set_status('已删除片段')

    def duplicate_selected(self):
        if self._typing():
            return
        clip = self.project.clip_by_id(self.selected_id)
        if not clip:
            self._set_status('先选一个片段。')
            return
        self._checkpoint()
        copy = Clip.from_dict(clip.to_dict())
        copy.id = uuid.uuid4().hex[:10]
        if clip.track == 'video':
            copy.order = clip.order + 0.5
            self.project.add_clip(copy)
        else:
            copy.start = clip.end
            self.project.add_clip(copy)
        self.selected_id = copy.id
        self._refresh_all()
        self._set_status('已复制片段')

    def copy_selected(self):
        clip = self.project.clip_by_id(self.selected_id)
        if not clip:
            self._set_status('先选一个片段再复制。')
            return
        self.clipboard = clip.to_dict()
        self._set_status(f'已复制到剪贴板：{clip.kind} 片段')

    def _copy_shortcut(self):
        if self._typing():
            focus = QApplication.focusWidget()
            if hasattr(focus, 'copy'):
                focus.copy()
                return
        self.copy_selected()

    def _paste_shortcut(self):
        if self._typing():
            focus = QApplication.focusWidget()
            if hasattr(focus, 'paste'):
                focus.paste()
                return
        self.paste_clip()

    def paste_clip(self):
        if self._typing():
            return
        if not self.clipboard:
            self._set_status('剪贴板为空，先按 Ctrl+C 复制片段。')
            return
        self._checkpoint()
        copy = Clip.from_dict(self.clipboard)
        copy.id = uuid.uuid4().hex[:10]
        if copy.track == 'video':
            copy.order = len(self.project.video_clips()) + 0.5
        else:
            copy.start = self.playhead
        self.project.add_clip(copy)
        self.selected_id = copy.id
        self._refresh_all()
        self._sync_preview(force_seek=True)
        self._set_status('已粘贴片段')

    def _timeline_menu(self, clip_id, pos):
        if clip_id:
            self.select_clip(clip_id)
        clip = self.project.clip_by_id(clip_id)
        menu = QMenu(self)
        act_copy = menu.addAction('复制片段 (Ctrl+C)')
        act_copy.triggered.connect(self.copy_selected)
        act_paste = menu.addAction('粘贴到播放头 (Ctrl+V)')
        act_paste.triggered.connect(self.paste_clip)
        menu.addSeparator()
        act_split = menu.addAction('在播放头分割 (S)')
        act_split.triggered.connect(self.split_at_playhead)
        act_dup = menu.addAction('复制一份 (Ctrl+D)')
        act_dup.triggered.connect(self.duplicate_selected)
        if clip and clip.kind in ('video', 'image'):
            act_crop = menu.addAction('四点裁切 (C)')
            act_crop.triggered.connect(self.open_crop_dialog)
            act_reset = menu.addAction('恢复完整画面')
            act_reset.triggered.connect(self.reset_crop)
        menu.addSeparator()
        act_del = menu.addAction('删除片段 (Delete)')
        act_del.triggered.connect(self.delete_selected)
        menu.exec(pos)

    def open_crop_dialog(self):
        if self._typing():
            return
        clip = self.project.clip_by_id(self.selected_id)
        if not clip or clip.kind not in ('video', 'image'):
            self._set_status('先选一个视频或图片片段，再裁切。')
            return
        preview = self.cache_dir / f'crop-{clip.id}.png'
        if clip.kind == 'image':
            preview = Path(clip.source)
        else:
            at = clip.in_point + min(max(0.5, clip.duration / 3), clip.duration)
            if not grab_frame(self.ffmpeg, clip.source, at, preview, width=720):
                preview = Path('')
        dlg = CropDialog(str(preview), clip.crop, '裁切画面', self)
        if dlg.exec() == QDialog.Accepted:
            self._checkpoint()
            clip.crop = dlg.crop_value()
            self._refresh_all()
            self._set_status('裁切已应用，导出时生效')

    def reset_crop(self):
        clip = self.project.clip_by_id(self.selected_id)
        if not clip:
            return
        self._checkpoint()
        clip.crop = {'x': 0.0, 'y': 0.0, 'w': 1.0, 'h': 1.0}
        self._refresh_all()
        self._set_status('已恢复完整画面')

    # ---------------------------------------------------------------- 素材
    def _import_kind(self, kind):
        filters = {
            'video': '视频 (*.mp4 *.mov *.mkv *.webm *.avi *.flv *.m4v *.ts);;所有文件 (*.*)',
            'image': '图片 (*.png *.jpg *.jpeg *.webp *.bmp *.gif);;所有文件 (*.*)',
            'audio': '音频 (*.mp3 *.wav *.m4a *.aac *.flac *.ogg *.opus);;所有文件 (*.*)',
        }
        paths, _ = QFileDialog.getOpenFileNames(self, '导入素材', '', filters.get(kind, '所有文件 (*.*)'))
        if paths:
            self._add_paths(paths, forced_kind=kind)

    def import_files(self):
        filters = ('媒体素材 (*.mp4 *.mov *.mkv *.webm *.avi *.flv *.m4v *.ts *.png *.jpg *.jpeg '
                   '*.webp *.bmp *.gif *.mp3 *.wav *.m4a *.aac *.flac *.ogg);;所有文件 (*.*)')
        paths, _ = QFileDialog.getOpenFileNames(self, '导入素材', '', filters)
        if paths:
            self._add_paths(paths)

    def _add_paths(self, paths, forced_kind=None):
        added = []
        self._checkpoint()
        for raw in paths:
            try:
                path = Path(raw)
                kind = forced_kind or media_kind(path)
                info = probe_media(path, self.ffprobe)
                if kind == 'video':
                    if info['duration'] <= 0:
                        raise ValueError('视频时长为 0 或无法解析')
                    clip = Clip(kind='video', source=str(path), duration=info['duration'],
                                source_duration=info['duration'], has_audio=info['has_audio'],
                                width=info['width'], height=info['height'])
                elif kind == 'image':
                    clip = Clip(kind='image', source=str(path), track='overlay',
                                start=self.playhead, duration=5.0, source_duration=0)
                elif kind == 'audio':
                    if info['duration'] <= 0:
                        raise ValueError('音频时长为 0 或无法解析')
                    clip = Clip(kind='audio', source=str(path), track='audio',
                                start=self.playhead, duration=info['duration'],
                                source_duration=info['duration'], volume=1.0)
                else:
                    raise ValueError('未知素材类型')
                self.project.add_clip(clip)
                added.append(clip)
            except Exception as exc:
                self._set_status(f'跳过 {Path(raw).name}：{exc}')
        if not added:
            return
        self.selected_id = added[-1].id
        self.playhead = added[-1].start
        self._refresh_all()
        self._sync_preview(force_seek=True)
        self._set_status(f'导入 {len(added)} 个素材')

    def _on_files_dropped(self, paths, at):
        self.playhead = max(0.0, min(float(at), self.project.duration()))
        self._add_paths(paths)
        self._set_status('已从拖入位置添加素材')

    def add_text(self):
        self._checkpoint()
        clip = Clip(kind='text', track='overlay', start=self.playhead, duration=5.0,
                    text='双击右侧文字框修改', x=80, y=max(60, int(self.project.canvas_height * 0.72)),
                    font_size=48, color='#ffffff', box=False)
        self.project.add_clip(clip)
        self.selected_id = clip.id
        self._refresh_all()
        self.text_edit.setFocus()
        self._set_status('已加文字片段，右侧可改内容、颜色和位置')

    def _thumb(self, path, kind):
        key = f'{kind}:{path}'
        if key in self._thumb_memory:
            return self._thumb_memory[key]
        digest = hashlib.md5(key.encode('utf-8')).hexdigest()[:12]
        cache = self.cache_dir / f'thumb-{digest}.png'
        pix = QPixmap()
        if kind == 'image':
            pix = QPixmap(str(path))
        elif kind == 'video':
            if cache.is_file():
                pix = QPixmap(str(cache))
            else:
                grab_frame(self.ffmpeg, path, 0.6, cache, width=180)
                pix = QPixmap(str(cache)) if cache.is_file() else QPixmap()
        if pix.isNull():
            pix = QPixmap(88, 50)
            pix.fill(QColor('#16283a'))
            p = QPainter(pix)
            p.setPen(QColor('#67e8f9'))
            p.setFont(QFont('Microsoft YaHei UI', 16, QFont.Bold))
            p.drawText(pix.rect(), Qt.AlignCenter, '♫' if kind == 'audio' else '▧')
            p.end()
        else:
            pix = pix.scaled(88, 50, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        self._thumb_memory[key] = pix
        return pix

    def _rebuild_media_list(self):
        self.media_list.clear()
        seen = set()
        for clip in self.project.clips:
            if clip.kind == 'text':
                continue
            key = (clip.source, clip.kind)
            if key in seen:
                continue
            seen.add(key)
            item = QListWidgetItem(QIcon(self._thumb(clip.source, clip.kind)),
                                   f'{clip.kind.upper()}  {Path(clip.source).name}\n{clip.source_duration:.1f}s')
            item.setData(Qt.UserRole, clip.source)
            item.setToolTip(clip.source)
            self.media_list.addItem(item)
        self.media_count.setText(f'{len(seen)} 个素材')

    # ---------------------------------------------------------------- 参数应用
    def _update_inspector(self):
        clip = self.project.clip_by_id(self.selected_id)
        self._inspector_loading = True
        try:
            if not clip:
                self.clip_title.setText('未选中片段')
                self.clip_meta.setText('在时间线上点一个片段，参数会出现在这里。')
                for group in (self.transform_group, self.color_group, self.audio_group, self.text_group):
                    group.setEnabled(False)
                self.text_edit.setPlainText('')
                return
            kind = {'video': '视频', 'image': '图片', 'text': '文字', 'audio': '音频'}.get(clip.kind, clip.kind)
            self.clip_title.setText(f'{kind}片段 · {clip.id[:6]}')
            src = Path(clip.source).name if clip.source else '文字'
            self.clip_meta.setText(f'{src}\n{fmt_time(clip.start)} → {fmt_time(clip.end)} · {clip.duration:.2f}s')
            self.transform_group.setEnabled(clip.kind != 'audio')
            self.color_group.setEnabled(clip.kind in ('video', 'image'))
            self.audio_group.setEnabled(clip.kind in ('video', 'audio'))
            self.text_group.setEnabled(clip.kind == 'text')
            self.crop_btn.setEnabled(clip.kind in ('video', 'image'))
            self.crop_reset_btn.setEnabled(clip.kind in ('video', 'image'))
            self.rotate_combo.setCurrentIndex(max(0, self.rotate_combo.findData(int(clip.rotation or 0))))
            self.scale_spin.setValue(float(clip.scale or 1.0))
            self.x_spin.setValue(int(clip.x or 0))
            self.y_spin.setValue(int(clip.y or 0))
            self.opacity_slider.setValue(int(round(float(clip.opacity or 1.0) * 100)))
            self.opacity_spin.setValue(int(round(float(clip.opacity or 1.0) * 100)))
            self.start_spin.setValue(float(clip.start or 0.0))
            self.start_spin.setEnabled(clip.track != 'video')
            self.duration_spin.setValue(float(clip.duration or 0.0))
            self.brightness_spin.setValue(float(clip.brightness or 0.0))
            self.contrast_spin.setValue(float(clip.contrast or 1.0))
            self.saturation_spin.setValue(float(clip.saturation or 1.0))
            self.volume_spin.setValue(int(round(float(clip.volume or 1.0) * 100)))
            self.speed_spin.setValue(float(clip.speed or 1.0))
            self.fade_in_spin.setValue(float(clip.fade_in or 0.0))
            self.fade_out_spin.setValue(float(clip.fade_out or 0.0))
            self.text_edit.setPlainText(clip.text or '')
            self.font_size_spin.setValue(int(clip.font_size or 48))
            self.color_btn.setText(clip.color or '#ffffff')
            self.color_btn.setStyleSheet(f'background:{clip.color or "#ffffff"};color:#000;')
            self.box_check.setChecked(bool(clip.box))
        finally:
            self._inspector_loading = False

    def _update_project_fields(self):
        self._project_loading = True
        try:
            self.project_name_edit.setText(self.project.name)
            idx = self.canvas_combo.findData((self.project.canvas_width, self.project.canvas_height))
            if idx < 0:
                self.canvas_combo.addItem(f'{self.project.canvas_width} × {self.project.canvas_height}',
                                          (self.project.canvas_width, self.project.canvas_height))
                idx = self.canvas_combo.count() - 1
            self.canvas_combo.setCurrentIndex(idx)
            idx = self.fps_combo.findData(int(round(self.project.fps)))
            if idx < 0:
                self.fps_combo.addItem(f'{self.project.fps:g} fps', float(self.project.fps))
                idx = self.fps_combo.count() - 1
            self.fps_combo.setCurrentIndex(idx)
            self.bg_btn.setText(self.project.background)
            self.bg_btn.setStyleSheet(f'background:{self.project.background};color:#fff;')
            self.project_dur.setText(f'{self.project.duration():.2f} 秒')
        finally:
            self._project_loading = False

    def _apply_clip(self, attr, value):
        if self._inspector_loading:
            return
        clip = self.project.clip_by_id(self.selected_id)
        if not clip:
            return
        if getattr(clip, attr, None) == value:
            return
        self._checkpoint()
        setattr(clip, attr, value)
        self.timeline.update()
        if attr == 'font_size' and clip.kind == 'text':
            pass
        if attr in ('x', 'y', 'scale', 'rotation', 'opacity'):
            self._sync_preview()
        self._set_status(f'已修改 {attr}')

    def _apply_text(self):
        if self._inspector_loading:
            return
        clip = self.project.clip_by_id(self.selected_id)
        if not clip or clip.kind != 'text':
            return
        text = self.text_edit.toPlainText()
        if clip.text == text:
            return
        self._checkpoint()
        clip.text = text
        self.timeline.update()
        self._sync_preview()

    def _apply_timing(self):
        if self._inspector_loading:
            return
        clip = self.project.clip_by_id(self.selected_id)
        if not clip:
            return
        new_start = max(0.0, float(self.start_spin.value()))
        new_duration = max(0.08, float(self.duration_spin.value()))
        if clip.track == 'video':
            new_start = clip.start
        if clip.kind in ('video', 'audio') and clip.source_duration > 0:
            max_duration = max(0.08, (clip.source_duration - clip.in_point) / max(0.01, clip.speed))
            new_duration = min(new_duration, max_duration)
        if abs(new_start - clip.start) < 0.001 and abs(new_duration - clip.duration) < 0.001:
            return
        self._checkpoint()
        if clip.track != 'video':
            clip.start = new_start
        clip.duration = new_duration
        if clip.track == 'video':
            self.project.layout_video()
        self._refresh_all()
        self._sync_preview(force_seek=True)
        self._set_status('时间范围已更新')

    def _apply_color_preset(self, values):
        clip = self.project.clip_by_id(self.selected_id)
        if not clip or clip.kind not in ('video', 'image'):
            self._set_status('先选一个视频或图片片段。')
            return
        self._checkpoint()
        clip.brightness, clip.contrast, clip.saturation = values
        self._refresh_all()
        self._set_status('已套用调色预设，导出时生效')

    def _apply_speed(self, value):
        if self._inspector_loading:
            return
        clip = self.project.clip_by_id(self.selected_id)
        if not clip:
            return
        self._checkpoint()
        try:
            self.project.set_speed(clip.id, value)
        except Exception as exc:
            self._set_status(str(exc))
        self._refresh_all()

    def _opacity_from_slider(self, value):
        if self._inspector_loading:
            return
        self.opacity_spin.blockSignals(True)
        self.opacity_spin.setValue(value)
        self.opacity_spin.blockSignals(False)
        self._apply_clip('opacity', value / 100.0)

    def _opacity_from_spin(self, value):
        if self._inspector_loading:
            return
        self.opacity_slider.blockSignals(True)
        self.opacity_slider.setValue(value)
        self.opacity_slider.blockSignals(False)
        self._apply_clip('opacity', value / 100.0)

    def _choose_text_color(self):
        color = QColorDialog.getColor(QColor(self.color_btn.text() or '#ffffff'), self, '文字颜色')
        if color.isValid():
            self.color_btn.setText(color.name())
            self.color_btn.setStyleSheet(f'background:{color.name()};color:#000;')
            self._apply_clip('color', color.name())

    def _choose_bg(self):
        color = QColorDialog.getColor(QColor(self.project.background or '#000000'), self, '画布底色')
        if color.isValid():
            self._checkpoint()
            self.project.background = color.name()
            self._update_project_fields()
            self._set_status('画布底色已更新')

    def _apply_project_name(self):
        if self._project_loading:
            return
        name = self.project_name_edit.text().strip() or '未命名剪辑'
        if name == self.project.name:
            return
        self._checkpoint()
        self.project.name = name
        self._refresh_all()
        self._set_status('工程名已更新')

    def _apply_canvas(self):
        if self._project_loading:
            return
        dims = self.canvas_combo.currentData()
        if not dims:
            return
        if (int(dims[0]), int(dims[1])) == (self.project.canvas_width, self.project.canvas_height):
            return
        self._checkpoint()
        self.project.canvas_width, self.project.canvas_height = int(dims[0]), int(dims[1])
        self._refresh_all()
        self._set_status(f'画布改为 {dims[0]}×{dims[1]}')

    def _apply_fps(self):
        if self._project_loading:
            return
        fps = float(self.fps_combo.currentData() or self.project.fps)
        if abs(fps - self.project.fps) < 0.01:
            return
        self._checkpoint()
        self.project.fps = fps
        self._refresh_all()
        self._set_status(f'帧率改为 {fps:g} fps')

    # ---------------------------------------------------------------- 工程/历史
    def _undo_shortcut(self):
        if self._typing():
            focus = QApplication.focusWidget()
            if hasattr(focus, 'undo'):
                focus.undo()
                return
        self.undo()

    def _redo_shortcut(self):
        if self._typing():
            focus = QApplication.focusWidget()
            if hasattr(focus, 'redo'):
                focus.redo()
                return
        self.redo()

    def undo(self):
        state = self.history.undo_state(self.project)
        if state is None:
            self._set_status('没有可撤销的操作。')
            return
        self.project = state
        if self.selected_id and not self.project.clip_by_id(self.selected_id):
            self.selected_id = ''
        self._refresh_all()
        self._sync_preview(force_seek=True)
        self._set_status('已撤销')

    def redo(self):
        state = self.history.redo_state(self.project)
        if state is None:
            self._set_status('没有可重做的操作。')
            return
        self.project = state
        if self.selected_id and not self.project.clip_by_id(self.selected_id):
            self.selected_id = ''
        self._refresh_all()
        self._sync_preview(force_seek=True)
        self._set_status('已重做')

    def new_project(self):
        if self.project.clips:
            answer = QMessageBox.question(self, '新建工程', '当前工程有片段，确定新建吗？未保存的修改会丢失。',
                                          QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if answer != QMessageBox.Yes:
                return
        self.project = Project()
        self.project_path = None
        self.history = ProjectHistory()
        self.selected_id = ''
        self.playhead = 0.0
        self._refresh_all()
        self._sync_preview(force_seek=True)
        self._set_status('已新建工程')

    def open_project(self):
        path, _ = QFileDialog.getOpenFileName(self, '打开剪辑工程', str(self.data_dir / 'editor-projects'),
                                              '剪辑工程 (*.vdesk-edit.json *.json)')
        if not path:
            return
        try:
            project = Project.load(path)
        except Exception as exc:
            QMessageBox.warning(self, '打开失败', str(exc))
            return
        self.project = project
        self.project_path = Path(path)
        self.history = ProjectHistory()
        self.selected_id = ''
        self.playhead = 0.0
        self._refresh_all()
        self._sync_preview(force_seek=True)
        self._set_status(f'已打开 {Path(path).name}')

    def save_project(self):
        if self.project_path is None:
            folder = self.data_dir / 'editor-projects'
            folder.mkdir(parents=True, exist_ok=True)
            default = folder / f'{self.project.name or "未命名剪辑"}.vdesk-edit.json'
            path, _ = QFileDialog.getSaveFileName(self, '保存剪辑工程', str(default),
                                                  '剪辑工程 (*.vdesk-edit.json);;JSON (*.json)')
            if not path:
                return
            if not path.endswith('.json'):
                path += '.vdesk-edit.json'
            self.project_path = Path(path)
        try:
            self.project.save(self.project_path)
        except Exception as exc:
            QMessageBox.warning(self, '保存失败', str(exc))
            return
        self._set_status(f'工程已保存：{self.project_path}')
        self._update_project_fields()

    def export_video(self):
        if self._typing():
            return
        if not self.project.clips:
            QMessageBox.information(self, '导出', '时间线是空的，先导入素材。')
            return
        dlg = ExportDialog(self.project, self.ffmpeg, self.ffprobe, self.data_dir, self)
        dlg.exec()
        self._set_status(f'上次导出：{dlg.status.text()}')

    # ---------------------------------------------------------------- 刷新
    def _refresh_all(self):
        self.project.layout_video()
        self.timeline.project = self.project
        self.timeline.set_selected(self.selected_id)
        self.timeline.refresh()
        self._update_inspector()
        self._update_project_fields()
        self._rebuild_media_list()
        self._update_time_label()
        self.timeline_info.setText(f'{len(self.project.clips)} 个片段 · {self.project.duration():.2f} 秒')
        self.status_meta.setText(f'{self.project.canvas_width}×{self.project.canvas_height} · '
                                 f'{self.project.fps:g} fps · 主视频 {len(self.project.video_clips())} 段')
        self.btn_undo.setEnabled(self.history.can_undo())
        self.btn_redo.setEnabled(self.history.can_redo())
        self.zoom_value.setText(f'{int(self.timeline.zoom)} px/s')
        QTimer.singleShot(0, self._sync_scroll)

    def _sync_scroll(self):
        if not hasattr(self, 'hscroll'):
            return
        max_value = max(0, int(self.timeline.content_width() - self.timeline.width()))
        self.hscroll.setRange(0, max_value)
        self.hscroll.setPageStep(max(10, self.timeline.width()))
        self.hscroll.setSingleStep(20)
        if self.hscroll.value() > max_value:
            self.hscroll.setValue(max_value)

    def _set_zoom(self, value):
        self.timeline.set_zoom(float(value))
        self.zoom_value.setText(f'{int(self.timeline.zoom)} px/s')
        self._sync_scroll()
        self._follow_playhead()

    def _toggle_snap(self, checked):
        self.timeline.set_snap(checked)
        self._set_status('吸附已开' if checked else '吸附已关')

    def set_theme(self, theme):
        self.setStyleSheet(EDITOR_QSS_LIGHT if theme == 'light' else EDITOR_QSS)

    def activate(self):
        self._refresh_all()
        QTimer.singleShot(0, lambda: self._sync_preview(force_seek=True))

    def deactivate(self):
        self.pause()
        if self.player:
            self.player.stop()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_scroll()

    def shutdown(self):
        self.pause()
        if self.player:
            self.player.stop()
