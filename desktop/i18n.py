"""Small built-in English layer for the LumaDesk desktop shell.

The app is written in Chinese.  This module keeps the Chinese text as the
source of truth and translates the visible Qt text at runtime, so switching
language never rebuilds the interface or changes widget ids / behaviour.
"""
from __future__ import annotations

import json
import re
from html.parser import HTMLParser
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QComboBox, QGroupBox, QLabel, QLineEdit,
    QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QTabWidget, QTableWidget,
    QTextEdit, QWidget,
)

ROOT = Path(__file__).resolve().parents[1]
_DATA_FILE = ROOT / "desktop" / "i18n_data.json"
_DICT: dict[str, str] = {}
try:
    _DICT = json.loads(_DATA_FILE.read_text(encoding="utf-8"))
except Exception:
    _DICT = {}

LANG = "en"

# Longest first.  These are a safety net for labels that arrive from a
# template or are created after the dictionary was generated.
TERMS = [
    ("视频工作台", "Video Workbench"), ("画质增强", "Enhance"),
    ("剪辑工作台", "Editor"), ("使用说明", "Help"),
    ("采集与发现", "Collect & Discover"), ("视频抽帧", "Frame Extraction"),
    ("AI 视频分析", "AI Video Analysis"), ("字幕截图", "Subtitle Capture"),
    ("已有素材", "Library"), ("音频与自动化", "Audio & Automation"),
    ("账号与模型", "Accounts & Models"),
    ("链接采集", "Link Capture"), ("平台采集", "Platform Capture"),
    ("网页录制", "Web Recording"), ("直播采集", "Live Capture"),
    ("搜索与标签", "Search & Tags"), ("追更与关注", "Follow & Watch"),
    ("保存位置", "Output Folder"), ("选择文件夹", "Choose Folder"),
    ("保存设置", "Save Settings"), ("全局搜索", "Global Search"),
    ("快速修改", "Quick Edit"), ("内存", "Memory"),
    ("连接本机服务中", "Connecting to local service"),
    ("本机工作空间", "Local workspace"), ("工作空间", "Workspace"),
    ("本机服务", "Local service"),
    ("主导航", "Main navigation"), ("采集方式", "Capture method"),
    ("视频链接", "Video link"), ("本机素材", "Local files"),
    ("选择视频", "Choose video"), ("选择素材", "Choose item"),
    ("在线处理方式", "Online processing"), ("缓存分析", "Cache analysis"),
    ("直接读取", "Read directly"), ("网站登录凭据文件", "Site credential file"),
    ("生成 AI 视频资料", "Build an AI video package"),
    ("镜头分镜 + 对齐台词 + 分析包", "Storyboard, aligned transcript and analysis package"),
    ("按频率抽帧", "Fixed-rate frame extraction"),
    ("字幕截图长图", "Subtitle contact sheet"),
    ("生成分镜与台词", "Build storyboard and transcript"),
    ("推荐设置，随时可改。", "Recommended settings, editable anytime."),
    ("分镜清晰度", "Storyboard detail"), ("台词来源", "Transcript source"),
    ("高级设置 · 完整策略与字幕带", "Advanced: full strategy and subtitle band"),
    ("起始秒数", "Start (seconds)"), ("处理时长（秒）", "Duration (seconds)"),
    ("保留原分辨率单图", "Keep full-resolution frames"),
    ("另存音轨", "Save audio track"), ("导出 AI 分析包", "Export AI analysis package"),
    ("打包导出", "Build package"), ("打开目录", "Open folder"),
    ("分镜与片段", "Storyboard & clips"), ("完整台词", "Full transcript"),
    ("原图与文件", "Frames & files"), ("重新处理", "Process again"),
    ("正在连接本机工作台…", "Connecting to the local workbench…"),
    ("正在连接本机服务", "Connecting to the local service"),
    ("本机服务已连接", "Local service connected"), ("网页加载失败", "Web page failed to load"),
    ("保存并继续", "Save and continue"), ("开始处理", "Start"), ("开始", "Start"),
    ("停止", "Stop"), ("暂停", "Pause"), ("继续", "Resume"), ("取消", "Cancel"),
    ("关闭", "Close"), ("保存", "Save"), ("删除", "Delete"), ("清空", "Clear"),
    ("刷新", "Refresh"), ("重试", "Retry"), ("打开", "Open"), ("浏览", "Browse"),
    ("设置", "Settings"), ("关于", "About"), ("帮助", "Help"),
    ("输出目录", "Output folder"), ("输入", "Input"), ("输出", "Output"),
    ("文件名", "File name"), ("格式", "Format"), ("质量", "Quality"),
    ("分辨率", "Resolution"), ("帧率", "Frame rate"), ("时长", "Duration"),
    ("开始时间", "Start time"), ("结束时间", "End time"), ("大小", "Size"),
    ("状态", "Status"), ("进度", "Progress"), ("任务", "Task"),
    ("已完成", "Completed"), ("失败", "Failed"), ("等待中", "Waiting"),
    ("处理中", "Processing"), ("已取消", "Cancelled"),
    ("图片", "Image"), ("视频", "Video"), ("音频", "Audio"), ("字幕", "Subtitles"),
    ("字体", "Font"), ("颜色", "Color"), ("位置", "Position"),
    ("顶部", "Top"), ("底部", "Bottom"), ("居中", "Center"),
    ("宽度", "Width"), ("高度", "Height"), ("分钟", "minutes"),
    ("2倍", "2x"), ("3倍", "3x"), ("4倍", "4x"), ("8倍", "8x"),
    ("2 倍", "2x"), ("3 倍", "3x"), ("4 倍", "4x"), ("8 倍", "8x"),
    ("清晰度", "Clarity"), ("超分", "Upscale"), ("插帧", "Frame interpolation"),
    ("降噪", "Denoise"), ("锐化", "Sharpen"), ("对比度", "Contrast"),
    ("亮度", "Brightness"), ("饱和度", "Saturation"),
    ("导出", "Export"), ("导入", "Import"), ("上传", "Upload"), ("下载", "Download"),
    ("新建", "New"), ("添加", "Add"), ("编辑", "Edit"), ("预览", "Preview"),
    ("恢复", "Restore"), ("应用", "Apply"), ("确定", "OK"),
]

BRAND_REPLACEMENTS = [
    ("映格 VideoDesk Studio", "LumaDesk Studio"),
    ("映格VideoDesk Studio", "LumaDesk Studio"),
    ("映格 VideoDesk", "LumaDesk"),
    ("映格VideoDesk", "LumaDesk"),
    ("VideoDesk Studio", "LumaDesk Studio"),
    ("VIDEO DESK STUDIO", "LUMADESK STUDIO"),
    ("映格画质工作室", "LumaDesk Studio"),
    ("映格", "LumaDesk"),
    ("Yingge VideoDesk Studio", "LumaDesk Studio"),
    ("Yingge VideoDesk", "LumaDesk"),
    ("Yingge", "LumaDesk"),
]

_CJK = re.compile(r"[\u3400-\u9fff]")

# Mixed strings (for example "Real-ESRGAN | 通用首选") are not dictionary
# keys themselves.  Match the longest known Chinese phrase inside them so a
# value appended to a model name still becomes English.
_PHRASES = [
    (key.strip(), value)
    for key, value in _DICT.items()
    if key and value and _CJK.search(key) and len(key.strip()) >= 2
]
_PHRASES.sort(key=lambda item: len(item[0]), reverse=True)


def has_cjk(text: str) -> bool:
    return bool(text and _CJK.search(text))


def _replace_brand(text: str) -> str:
    for old, new in BRAND_REPLACEMENTS:
        text = text.replace(old, new)
    return text


def _fallback_terms(text: str) -> str:
    for zh, en in _PHRASES:
        if zh in text:
            text = text.replace(zh, en)
    for zh, en in TERMS:
        if zh in text:
            text = text.replace(zh, en)
    return text


def t(text: str) -> str:
    """Translate one visible string.  Unknown text gets a term-level fallback."""
    if not text or LANG != "en":
        return text
    lead = text[: len(text) - len(text.lstrip())]
    tail = text[len(text.rstrip()):]
    core = text.strip()
    if not core:
        return text
    translated = _DICT.get(core)
    if not translated:
        # A few labels still contain the old brand in the source dictionary;
        # the app itself has already been renamed, so try the old spelling.
        for candidate in (
            core.replace("LumaDesk Studio", "映格 VideoDesk Studio").replace("LumaDesk", "映格"),
            core.replace("LumaDesk", "映格"),
        ):
            translated = _DICT.get(candidate)
            if translated:
                break
    if translated:
        out = _replace_brand(translated)
        return lead + out + tail
    if "\n" in core:
        # Labels often combine a value line and a status line.  Translate each
        # line so a dictionary hit on the status half is not lost.
        return lead + "\n".join(t(line) for line in core.split("\n")) + tail
    out = _replace_brand(core)
    if has_cjk(out):
        out = _fallback_terms(out)
    return lead + out + tail


class _HTMLTranslation(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.parts: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        self.parts.append(self.get_starttag_text())
    def handle_startendtag(self, tag, attrs):
        self.parts.append(self.get_starttag_text())
    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.skip:
            self.skip -= 1
        self.parts.append(f"</{tag}>")
    def handle_data(self, data):
        self.parts.append(data if self.skip else t(data))
    def handle_entityref(self, name):
        self.parts.append(f"&{name};")
    def handle_charref(self, name):
        self.parts.append(f"&#{name};")


def translate_html(text: str) -> str:
    if not text or LANG != "en" or not has_cjk(text):
        return _replace_brand(text) if LANG == "en" else text
    parser = _HTMLTranslation()
    try:
        parser.feed(text)
        parser.close()
        return "".join(parser.parts)
    except Exception:
        return t(text)


def html(text: str) -> str:
    return translate_html(text) if LANG == "en" else text


def set_language(lang: str):
    global LANG
    LANG = "en" if str(lang).lower().startswith("en") else "zh"


class LanguageManager(QObject):
    """Translate visible Qt text, including labels created after startup."""

    def __init__(self, app: QApplication):
        super().__init__(app)
        self.app = app
        app.installEventFilter(self)

    def start(self):
        QTimer.singleShot(0, self.refresh)

    def eventFilter(self, obj, event):
        # Translate when a widget is shown or re-polished; the old 900ms sweep
        # over allWidgets() cost ~17-20ms of the GUI thread 66 times a minute
        # for widgets that had not changed (issue 35). Switching language
        # still calls refresh() explicitly.
        if LANG != "en" or not isinstance(obj, QWidget):
            return False
        if event.type() in (QEvent.Show, QEvent.Polish):
            QTimer.singleShot(0, lambda w=obj: self.translate_widget(w))
        return False

    def refresh(self):
        if LANG != "en":
            return
        for w in self.app.allWidgets():
            try:
                self.translate_widget(w)
            except Exception:
                pass

    def translate_widget(self, w: QWidget):
        if not w or not w.isWidgetType():
            return
        if isinstance(w, QLabel):
            self._translate_label(w)
        elif isinstance(w, QAbstractButton):
            self._set_text(w, w.text())
        if isinstance(w, QGroupBox):
            self._set_title(w, w.title())
        if isinstance(w, QLineEdit):
            self._set_placeholder(w, w.placeholderText())
        if isinstance(w, (QTextEdit, QPlainTextEdit)):
            self._set_placeholder(w, w.placeholderText())
        if isinstance(w, QComboBox):
            self._translate_combo(w)
        if isinstance(w, QTabWidget):
            self._translate_tabs(w)
        if isinstance(w, QTableWidget):
            self._translate_table(w)
        if isinstance(w, (QMainWindow, QWidget)) and w.windowTitle():
            self._set_window_title(w)
        if w.toolTip():
            self._set_tooltip(w)
        if w.accessibleName():
            self._set_accessible_name(w)
        if isinstance(w, QMenu):
            for act in w.actions():
                self._translate_action(act)
        # Actions attached directly to a widget are uncommon but useful for
        # context menus and the tray menu.
        for act in w.actions():
            self._translate_action(act)

    def _orig(self, w, prop: str, cur: str, en_prop: str):
        old = w.property(prop)
        last_en = w.property(en_prop)
        if old is None or (cur != old and cur != last_en):
            old = cur
            w.setProperty(prop, old)
        return old

    def _translate_label(self, w: QLabel):
        cur = w.text()
        if not cur:
            return
        orig = self._orig(w, "_vd_zh_label", cur, "_vd_en_label")
        is_rich = w.textFormat() == Qt.RichText or ("<" in orig and ">" in orig)
        out = translate_html(orig) if is_rich else t(orig)
        w.setProperty("_vd_en_label", out)
        if out != cur:
            w.setText(out)

    def _set_text(self, w, cur: str):
        if not cur:
            return
        orig = self._orig(w, "_vd_zh_button", cur, "_vd_en_button")
        out = t(orig)
        w.setProperty("_vd_en_button", out)
        if out != cur:
            w.setText(out)

    def _set_title(self, w, cur: str):
        if not cur:
            return
        orig = self._orig(w, "_vd_zh_group", cur, "_vd_en_group")
        out = t(orig)
        w.setProperty("_vd_en_group", out)
        if out != cur:
            w.setTitle(out)

    def _set_placeholder(self, w, cur: str):
        if not cur:
            return
        orig = self._orig(w, "_vd_zh_ph", cur, "_vd_en_ph")
        out = t(orig)
        w.setProperty("_vd_en_ph", out)
        if out != cur:
            w.setPlaceholderText(out)

    def _set_window_title(self, w):
        cur = w.windowTitle()
        if not cur:
            return
        orig = self._orig(w, "_vd_zh_title", cur, "_vd_en_title")
        out = t(orig)
        w.setProperty("_vd_en_title", out)
        if out != cur:
            w.setWindowTitle(out)

    def _set_tooltip(self, w):
        cur = w.toolTip()
        if not cur:
            return
        orig = self._orig(w, "_vd_zh_tip", cur, "_vd_en_tip")
        out = translate_html(orig) if "<" in orig else t(orig)
        w.setProperty("_vd_en_tip", out)
        if out != cur:
            w.setToolTip(out)

    def _set_accessible_name(self, w):
        cur = w.accessibleName()
        if not cur:
            return
        orig = self._orig(w, "_vd_zh_acc", cur, "_vd_en_acc")
        out = t(orig)
        w.setProperty("_vd_en_acc", out)
        if out != cur:
            w.setAccessibleName(out)

    def _translate_combo(self, w: QComboBox):
        for i in range(w.count()):
            cur = w.itemText(i)
            old = w.itemData(i, Qt.UserRole + 101)
            if old is None or (cur != old and cur != w.itemData(i, Qt.UserRole + 102)):
                old = cur
                w.setItemData(i, old, Qt.UserRole + 101)
            out = t(str(old))
            w.setItemData(i, out, Qt.UserRole + 102)
            if out != cur:
                w.setItemText(i, out)

    def _translate_tabs(self, w: QTabWidget):
        for i in range(w.count()):
            cur = w.tabText(i)
            if not cur:
                continue
            old = w.property(f"_vd_zh_tab_{i}")
            last = w.property(f"_vd_en_tab_{i}")
            if old is None or (cur != old and cur != last):
                old = cur
                w.setProperty(f"_vd_zh_tab_{i}", old)
            out = t(str(old))
            w.setProperty(f"_vd_en_tab_{i}", out)
            if out != cur:
                w.setTabText(i, out)

    def _translate_table(self, w: QTableWidget):
        for c in range(w.columnCount()):
            item = w.horizontalHeaderItem(c)
            if item is not None and has_cjk(item.text()):
                item.setText(t(item.text()))
        for r in range(w.rowCount()):
            item = w.verticalHeaderItem(r)
            if item is not None and has_cjk(item.text()):
                item.setText(t(item.text()))

    def _translate_action(self, act):
        if not isinstance(act, QAction):
            return
        cur = act.text()
        if not cur:
            return
        old = act.property("_vd_zh_action")
        last = act.property("_vd_en_action")
        if old is None or (cur != old and cur != last):
            old = cur
            act.setProperty("_vd_zh_action", old)
        out = t(str(old))
        act.setProperty("_vd_en_action", out)
        if out != cur:
            act.setText(out)
        if act.menu():
            self.translate_widget(act.menu())

    def translate_message_box(self, box: QMessageBox):
        self._set_window_title(box)
        cur = box.text()
        if cur:
            out = t(cur)
            if out != cur:
                box.setText(out)
        cur = box.informativeText()
        if cur:
            out = t(cur)
            if out != cur:
                box.setInformativeText(out)

    def restore_zh(self):
        """Best-effort restore when the user switches back to Chinese live."""
        for w in self.app.allWidgets():
            try:
                if isinstance(w, QLabel):
                    old = w.property("_vd_zh_label")
                    if old is not None and w.text() == w.property("_vd_en_label"):
                        w.setText(str(old))
                elif isinstance(w, QAbstractButton):
                    old = w.property("_vd_zh_button")
                    if old is not None and w.text() == w.property("_vd_en_button"):
                        w.setText(str(old))
                elif isinstance(w, QComboBox):
                    for i in range(w.count()):
                        old = w.itemData(i, Qt.UserRole + 101)
                        if old is not None:
                            w.setItemText(i, str(old))
                elif isinstance(w, QTabWidget):
                    for i in range(w.count()):
                        old = w.property(f"_vd_zh_tab_{i}")
                        if old is not None:
                            w.setTabText(i, str(old))
                if isinstance(w, QMainWindow) or w.windowTitle():
                    old = w.property("_vd_zh_title")
                    if old is not None:
                        w.setWindowTitle(str(old))
            except Exception:
                pass


manager: LanguageManager | None = None


def install(app: QApplication) -> LanguageManager:
    global manager
    manager = LanguageManager(app)
    manager.start()
    return manager

