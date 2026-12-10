"""LumaDesk Studio · 桌面原生入口。

一个窗口里同时装两套能力：
- 「画质增强」：原生 Qt 页面，直接复用 AI 画质工作台 v3.2 的 TaskPanel，
  不经过浏览器；
- 「视频工作台」：内嵌本机服务页面，保留LumaDesk 2.9.9 的全部采集、抽帧、
  AI 资料包、字幕长图、素材库、直播录播等功能。

服务只监听 127.0.0.1 的随机端口，网页不暴露到局域网；关闭窗口时一起退出。
"""
from __future__ import annotations

import json
import os
import base64
import socket
import sys
import threading
import time
import traceback
import ctypes
import faulthandler
import subprocess
import tempfile
import shutil
from pathlib import Path

from integrations.runtime_support import configure_platform
configure_platform()

from desktop import maintenance, i18n, help_text

LOG_DIR = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "VideoDesk"
LOG_DIR.mkdir(parents=True, exist_ok=True)
LOG_FILE = LOG_DIR / "studio-desktop.log"


def log(msg: str):
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except Exception:
        pass


try:
    faulthandler.enable(open(LOG_FILE, "a", encoding="utf-8"), all_threads=True)
except Exception:
    pass

# 桌面版只加载本机 127.0.0.1 的页面；打包后 QtWebEngine 的沙箱助手
# 在部分 Windows 环境会启动失败并拖垮主进程，这里只对本机可信页面关闭沙箱。
os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")

if getattr(sys, "frozen", False):
    ROOT = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    EXTERNAL_ROOT = Path(sys.executable).resolve().parent
else:
    ROOT = Path(__file__).resolve().parents[1]
    EXTERNAL_ROOT = ROOT
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PySide6.QtCore import Qt, QTimer, QUrl, QSize, QLockFile, QStandardPaths, QThread, Signal
from PySide6.QtGui import QIcon, QAction, QDesktopServices, QFont, QPixmap, QMovie, QColor
try:
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
except Exception:
    QLocalServer = QLocalSocket = None
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QPushButton,
    QLabel, QStackedWidget, QFrame, QMessageBox, QSystemTrayIcon, QMenu,
    QDialog, QFormLayout, QLineEdit, QDialogButtonBox, QCheckBox, QComboBox,
    QFileDialog, QSizePolicy, QSlider, QTextBrowser, QScrollArea,
    QGroupBox, QSpinBox,
)

try:
    from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
    from PySide6.QtMultimediaWidgets import QVideoWidget
    MULTIMEDIA = True
except Exception:
    MULTIMEDIA = False


try:
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWebEngineCore import QWebEngineProfile, QWebEnginePage, QWebEngineScript, QWebEngineSettings
    WEBENGINE = True
except Exception as exc:  # 安装缺失时仍可用画质页
    WEBENGINE = False
    WEBENGINE_ERROR = str(exc)

APP_NAME = "LumaDesk Studio"
APP_VERSION = "3.4.0"
ORG = "LumaDesk"

SHELL_QSS = """
QMainWindow { background:#14161b; }
QToolTip { background:#1b2633; color:#e6edf5; border:1px solid #3a566a; padding:7px; font-size:12px; }
#RootCentral, #RightPane, #HelpPage { background:#14161b; color:#e6e9ee; }
#Rail { background:#101217; border-right:1px solid #262a33; }
#Brand { color:#ffffff; font-size:21px; font-weight:800; letter-spacing:1px; }
#Brand small { color:#5f6b7c; font-size:9px; font-weight:600; letter-spacing:2px; }
#RailSub { color:#6b7686; font-size:12px; }
#RailButton { text-align:left; padding:10px 12px; border:1px solid transparent; border-radius:8px;
              background:transparent; color:#a7b2c2; font-size:14px; }
#RailButton:hover { background:#1a1e26; color:#ffffff; }
#RailButton:checked { background:#1e2a3d; border-color:#2f4a70; color:#ffffff; font-weight:600; }
#RailStatus { color:#4ade80; font-size:12px; }
#RailNote { color:#697485; font-size:11px; }
#RailGhost { background:#1a1e26; border:1px solid #2a303a; border-radius:7px; padding:7px; color:#9fb3c8; }
#RailGhost:hover { border-color:#3b82f6; color:#ffffff; }
#TopBar { background:#181b21; border-bottom:1px solid #262a33; }
#PageTitle { font-size:18px; font-weight:700; color:#ffffff; }
#PageSub { color:#6f7b8b; font-size:12px; margin-left:10px; }
#TopBadge { color:#4ade80; font-size:11px; border:1px solid #24402e; background:#14251b;
            border-radius:10px; padding:3px 9px; }
#TopGhost { background:transparent; border:1px solid #2c323c; border-radius:6px; padding:5px 12px; color:#aab6c6; }
#TopGhost:hover { border-color:#3b82f6; color:#ffffff; }
#HelpPage QLabel { color:#cfd7e2; font-size:14px; }
"""

SHELL_QSS_LIGHT = """
QToolTip { background:#ffffff; color:#1f2937; border:1px solid #cbd5e1; padding:7px; font-size:12px; }
QMainWindow, #RootCentral, #RightPane, #HelpPage { background:#f4f6fa; color:#1f2937; }
#Rail { background:#ffffff; border-right:1px solid #d8dee8; }
#Brand { color:#111827; font-size:21px; font-weight:800; letter-spacing:1px; }
#Brand small { color:#64748b; font-size:9px; font-weight:600; letter-spacing:2px; }
#RailSub { color:#64748b; font-size:12px; }
#RailButton { text-align:left; padding:10px 12px; border:1px solid transparent; border-radius:8px;
              background:transparent; color:#475569; font-size:14px; }
#RailButton:hover { background:#eef4ff; color:#0f172a; }
#RailButton:checked { background:#e0ecff; border-color:#93b4f5; color:#123c7a; font-weight:600; }
#RailStatus { color:#15803d; font-size:12px; }
#RailNote { color:#64748b; font-size:11px; }
#RailGhost { background:#f8fafc; border:1px solid #cbd5e1; border-radius:7px; padding:7px; color:#475569; }
#RailGhost:hover { border-color:#2563eb; color:#0f172a; }
#TopBar { background:#ffffff; border-bottom:1px solid #d8dee8; }
#PageTitle { font-size:18px; font-weight:700; color:#111827; }
#PageSub { color:#64748b; font-size:12px; margin-left:10px; }
#TopBadge { color:#15803d; font-size:11px; border:1px solid #bbf7d0; background:#f0fdf4;
            border-radius:10px; padding:3px 9px; }
#TopGhost { background:transparent; border:1px solid #cbd5e1; border-radius:6px; padding:5px 12px; color:#475569; }
#TopGhost:hover { border-color:#2563eb; color:#0f172a; }
#HelpPage QLabel { color:#334155; font-size:14px; }
"""


_SINGLE_INSTANCE_HANDLE = None
_RESTORE_SERVER = None


def _restore_pipe_name() -> str:
    user = "".join(ch for ch in os.environ.get("USERNAME", "user") if ch.isalnum() or ch in "-_")
    return f"LumaDeskStudio3-restore-{user or 'user'}"


def _notify_existing_instance() -> bool:
    """第二次启动时叫醒已在托盘里的窗口，而不是再开一个进程。"""
    if QLocalSocket is None:
        return False
    try:
        sock = QLocalSocket()
        sock.connectToServer(_restore_pipe_name())
        if not sock.waitForConnected(800):
            return False
        sock.write(b"show\n")
        sock.flush()
        sock.waitForBytesWritten(500)
        sock.disconnectFromServer()
        return True
    except Exception:
        return False


def _start_restore_server(win) -> bool:
    global _RESTORE_SERVER
    if QLocalServer is None:
        return False
    try:
        name = _restore_pipe_name()
        # 上一个进程崩溃后可能留下同名管道；单实例互斥体已经确认现在没有活着的实例。
        QLocalServer.removeServer(name)
        server = QLocalServer()
        if not server.listen(name):
            log(f"restore pipe listen failed: {server.errorString()}")
            return False

        def _on_new_connection():
            while server.hasPendingConnections():
                sock = server.nextPendingConnection()
                try:
                    sock.waitForReadyRead(300)
                    msg = bytes(sock.readAll()).decode("utf-8", "ignore").strip()
                    if msg == "show":
                        win.restore_from_tray()
                finally:
                    sock.disconnectFromServer()
                    sock.deleteLater()

        server.newConnection.connect(_on_new_connection)
        _RESTORE_SERVER = server
        log(f"restore pipe listening: {name}")
        return True
    except Exception as exc:
        log(f"restore pipe failed: {exc}")
        return False


def _acquire_single_instance() -> bool:
    """用 Windows 命名互斥体做单实例；进程退出/崩溃时由系统自动释放，不会留死锁。"""
    global _SINGLE_INSTANCE_HANDLE
    if os.name == "nt":
        try:
            kernel32 = ctypes.windll.kernel32
            kernel32.SetLastError(0)
            mutex_name = os.environ.get("VIDEO_DESK_MUTEX", "Local\\VideoDeskStudio3")
            handle = kernel32.CreateMutexW(None, False, mutex_name)
            if not handle:
                return True
            if kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
                kernel32.CloseHandle(handle)
                return False
            _SINGLE_INSTANCE_HANDLE = handle
            return True
        except Exception as exc:
            log(f"single instance mutex failed: {exc}")
            return True
    return True


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        code = ctypes.c_ulong()
        kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel32.CloseHandle(handle)
        return code.value == 259  # STILL_ACTIVE
    except Exception:
        try:
            os.kill(pid, 0)
            return True
        except Exception:
            return False


def choose_data_dir(root: Path) -> tuple[Path, str]:
    """优先沿用已安装LumaDesk的素材/任务库；服务占用时退回独立桌面数据。"""
    env = os.environ.get("VIDEO_DESK_DATA")
    if env:
        return Path(env), "环境变量"
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    installed = local / "VideoDesk" / "data"
    if (installed / "settings.json").exists():
        pid = 0
        try:
            info = json.loads((installed / "server.json").read_text(encoding="utf-8"))
            pid = int(info.get("pid") or 0)
        except Exception:
            pid = 0
        if not _pid_alive(pid):
            return installed, "沿用已安装LumaDesk的素材与任务库"
    fallback = root / ".local" / "desktop-data"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback, "独立桌面数据目录（已安装版正在运行或尚未安装）"


def free_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _desktop_dir() -> Path:
    """桌面目录优先走 Windows Shell，兼容 OneDrive 重定向。"""
    try:
        path = QStandardPaths.writableLocation(QStandardPaths.DesktopLocation)
        if path:
            return Path(path)
    except Exception:
        pass
    return Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Desktop"


def _shortcut_target(link: Path) -> str:
    """读取 .lnk 的目标；读不到返回空串。只用于判断是否还是当前版本。"""
    script = (
        "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
        "$ws = New-Object -ComObject WScript.Shell; "
        "$lnk = $ws.CreateShortcut($env:VD_LINK); "
        "Write-Output $lnk.TargetPath"
    )
    encoded = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    env = os.environ.copy()
    env["VD_LINK"] = str(link)
    try:
        completed = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
             "-EncodedCommand", encoded],
            env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
            timeout=20,
        )
    except Exception:
        return ""
    if completed.returncode != 0:
        return ""
    for line in (completed.stdout or "").splitlines():
        value = line.strip()
        if value:
            return value
    return ""


def _write_shortcut(exe: Path, workdir: Path, desktop_dir: Path | None = None,
                    name: str = "LumaDesk Studio.lnk", force: bool = False) -> tuple[bool, str]:
    """用系统自带的 WScript.Shell 创建 .lnk，避免依赖 pywin32。"""
    exe = Path(exe)
    workdir = Path(workdir)
    desktop = Path(desktop_dir) if desktop_dir else _desktop_dir()
    if not exe.exists():
        return False, f"程序不存在：{exe}"
    if not desktop.is_dir():
        try:
            desktop.mkdir(parents=True, exist_ok=True)
        except Exception as exc:
            return False, f"无法创建桌面目录：{exc}"
    link = desktop / name
    if link.exists() and not force:
        current = _shortcut_target(link)
        try:
            current_path = Path(current).resolve() if current else None
        except Exception:
            current_path = None
        if current_path and current_path == exe.resolve():
            return True, f"快捷方式已存在：{link}"
        # 旧版的快捷方式仍指向 3.2.4 等旧目录，必须自动改正，否则用户从
        # 桌面图标启动看到的永远是旧版本。
        force = True

    # 用 EncodedCommand 传路径，避免中文/空格/单引号在命令行里转义出错。
    script = (
        "$ws = New-Object -ComObject WScript.Shell; "
        "$lnk = $ws.CreateShortcut([System.IO.Path]::Combine($env:VD_DESKTOP, $env:VD_NAME)); "
        "$lnk.TargetPath = $env:VD_TARGET; "
        "$lnk.WorkingDirectory = $env:VD_WORKDIR; "
        "$lnk.IconLocation = $env:VD_TARGET + ',0'; "
        f"$lnk.Description = 'LumaDesk Studio {APP_VERSION}'; "
        "$lnk.Save()"
    )
    encoded = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    env = os.environ.copy()
    env.update({
        "VD_DESKTOP": str(desktop),
        "VD_TARGET": str(exe),
        "VD_WORKDIR": str(workdir),
        "VD_NAME": name,
    })
    try:
        completed = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
             "-EncodedCommand", encoded],
            env=env, capture_output=True, text=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
            timeout=20,
        )
    except Exception as exc:
        return False, f"创建快捷方式失败：{exc}"
    if completed.returncode != 0:
        raw = completed.stderr or completed.stdout or b""
        try:
            detail = raw.decode("utf-8", errors="ignore").strip()
        except Exception:
            detail = ""
        return False, f"创建快捷方式失败（退出码 {completed.returncode}）" + (f"：{detail[:240]}" if detail else "")
    if not link.exists():
        return False, "PowerShell 返回成功，但没有找到快捷方式文件。"
    return True, f"已创建快捷方式：{link}"


def create_desktop_shortcut(force: bool = False,
                            desktop_dir: Path | None = None) -> tuple[bool, str]:
    """仅打包版创建指向当前 exe 的快捷方式；源码模式不乱建。"""
    if not getattr(sys, "frozen", False):
        return False, "源码/开发模式不自动创建快捷方式，打包版首次启动会自动创建。"
    return _write_shortcut(
        Path(sys.executable), EXTERNAL_ROOT,
        desktop_dir=desktop_dir, force=force,
    )


def _cleanup_keep_days(cfg: dict) -> float:
    """保留天数允许 0；不要用 or 把 0 误判成默认 7。"""
    raw = cfg.get("cleanup_keep_days", 7)
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return 7.0
    return max(0.0, min(60.0, value))


def _maybe_auto_clean(win, phase: str) -> None:
    """启动/退出时清理用户勾选的固定缓存目标，失败只写日志，不阻塞退出。"""
    try:
        if not bool(win.cfg.get("auto_clean", True)):
            return
        when = str(win.cfg.get("cleanup_when") or "startup")
        if when == "manual":
            return
        if phase == "startup" and when not in ("startup", "both"):
            return
        if phase == "exit" and when not in ("exit", "both"):
            return
        keys = maintenance.normalize_keys(win.cfg.get("cleanup_targets"))
        if not keys:
            return
        targets = maintenance.build_targets(win.data_dir, LOG_DIR, Path(tempfile.gettempdir()))
        results = maintenance.clean_targets(targets, keys, _cleanup_keep_days(win.cfg))
        log(f"auto clean {phase}: " + maintenance.summarize_results(results))
    except Exception as exc:
        log(f"auto clean {phase} failed: {exc}")


class ServerThread(threading.Thread):
    def __init__(self, app_obj, port: int):
        super().__init__(name="video-desk-server", daemon=True)
        self.app_obj = app_obj
        self.port = port
        self.server = None

    def run(self):
        import uvicorn
        config = uvicorn.Config(
            self.app_obj, host="127.0.0.1", port=self.port,
            log_level="warning", access_log=False,
            ws_max_size=1024 * 1024 + 32, ws_max_queue=2, ws_per_message_deflate=False,
        )
        self.server = uvicorn.Server(config)
        try:
            self.server.run()
        except Exception:
            traceback.print_exc()

    def stop(self):
        if self.server is not None:
            self.server.should_exit = True


def wait_server(port: int, thread=None, timeout: float = 60.0) -> bool:
    # 首选 uvicorn 自己的 started 标志：不依赖 HTTP 探测，也不会被
    # 冷启动时 /api/state 的可选组件初始化拖慢。
    if thread is not None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                if thread.server is not None and getattr(thread.server, "started", False):
                    return True
            except Exception:
                pass
            time.sleep(0.2)
        return False
    import urllib.request
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            # 回退探测：只打最轻的 runtime-status。
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/runtime-status", timeout=2) as r:
                if r.status == 200:
                    return True
        except Exception:
            time.sleep(0.3)
    return False


class WebView(QWebEngineView):
    """Web view that also accepts a file dropped anywhere on this window.

    QtWebEngine swallows drag events for file drops by default, so a video
    dropped on any page inside the shell would otherwise do nothing. The
    native path is forwarded to the quick tool, which can open a local file
    without uploading a copy.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.on_drop = None
        self.setAcceptDrops(True)

    def _paths(self, event):
        try:
            return [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        except Exception:
            return []

    def dragEnterEvent(self, event):
        if self.on_drop and self._paths(event):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if self.on_drop and self._paths(event):
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):
        paths = self._paths(event)
        if self.on_drop and paths:
            event.acceptProposedAction()
            self.on_drop(paths)
        else:
            super().dropEvent(event)

    def createWindow(self, _type):
        return self


class AboutDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"关于 {APP_NAME}")
        self.resize(560, 380)
        lay = QVBoxLayout(self)
        title = QLabel(APP_NAME)
        title.setStyleSheet("font-size:20px;font-weight:700;")
        lay.addWidget(title)
        body = QLabel(
            f"<p>版本 {APP_VERSION}　·　LumaDesk 与 AI 画质工作台合并版</p>"
            "<p><b>画质增强</b>：Real-ESRGAN / Real-CUGAN / waifu2x / SRMD / RealSR / Anime4K / "
            "waifu2x-converter / waifu2x-caffe<br>"
            "<b>插帧</b>：RIFE / IFRNet / CAIN / DAIN<br><b>视频</b>：FFmpeg</p>"
            "<p>全部在本机运行，不上传、无会员限制。原有两个项目的版权、许可与免责说明继续适用。</p>"
            "<p>桌面入口不打开外部浏览器；服务只监听 127.0.0.1，退出窗口即停止。</p>"
        )
        body.setWordWrap(True)
        lay.addWidget(body)
        btns = QDialogButtonBox(QDialogButtonBox.Ok)
        btns.accepted.connect(self.accept)
        lay.addWidget(btns)


class MaintenanceDialog(QDialog):
    """缓存与垃圾清理：逐项显示位置和占用，用户自己勾选。"""

    def __init__(self, win, parent=None):
        super().__init__(parent)
        self.win = win
        self.setWindowTitle("缓存与垃圾清理")
        self.resize(760, 680)
        self.targets = maintenance.build_targets(
            win.data_dir, LOG_DIR, Path(tempfile.gettempdir())
        )
        self.checks: dict[str, QCheckBox] = {}
        self.size_labels: dict[str, QLabel] = {}

        lay = QVBoxLayout(self)
        title = QLabel("缓存与垃圾清理")
        title.setStyleSheet("font-size:18px;font-weight:700;")
        lay.addWidget(title)
        intro = QLabel(
            "只处理下面勾选的、可再生的缓存/临时残留/旧日志；"
            "不会删除素材、输出文件、工程、设置、任务库、登录资料或 Cookie。"
        )
        intro.setWordWrap(True)
        intro.setStyleSheet("color:#8b98a8;")
        lay.addWidget(intro)

        box = QGroupBox("可清理位置")
        box_lay = QVBoxLayout(box)
        chosen = set(maintenance.normalize_keys(win.cfg.get("cleanup_targets")))
        for target in self.targets:
            row = QHBoxLayout()
            cb = QCheckBox(target.label)
            cb.setChecked(target.key in chosen)
            cb.setToolTip(target.description)
            self.checks[target.key] = cb
            row.addWidget(cb, 1)
            size = QLabel("—")
            size.setMinimumWidth(84)
            size.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            size.setStyleSheet("color:#8b98a8;")
            self.size_labels[target.key] = size
            row.addWidget(size)
            box_lay.addLayout(row)
            path = QLabel(maintenance.target_path_text(target))
            path.setWordWrap(True)
            path.setStyleSheet("color:#65758a;font-size:11px;padding-left:22px;")
            box_lay.addWidget(path)
        lay.addWidget(box)

        auto_box = QGroupBox("自动清理")
        auto_lay = QFormLayout(auto_box)
        self.auto_cb = QCheckBox("启用自动清理（只清理上面勾选的位置）")
        self.auto_cb.setChecked(bool(win.cfg.get("auto_clean", True)))
        auto_lay.addRow("", self.auto_cb)
        self.when_combo = QComboBox()
        self.when_combo.addItem("启动时", "startup")
        self.when_combo.addItem("退出时", "exit")
        self.when_combo.addItem("启动和退出", "both")
        self.when_combo.addItem("仅手动", "manual")
        current_when = str(win.cfg.get("cleanup_when") or "startup")
        idx = max(0, self.when_combo.findData(current_when))
        self.when_combo.setCurrentIndex(idx)
        auto_lay.addRow("触发时机", self.when_combo)
        self.keep_spin = QSpinBox()
        self.keep_spin.setRange(0, 60)
        self.keep_spin.setSuffix(" 天")
        try:
            self.keep_spin.setValue(max(0, min(60, int(win.cfg.get("cleanup_keep_days", 7)))))
        except Exception:
            self.keep_spin.setValue(7)
        auto_lay.addRow("临时残留至少保留", self.keep_spin)
        auto_note = QLabel("“至少保留”只对临时残留和旧日志生效；网页、剪辑、预览缓存可随时清理。")
        auto_note.setWordWrap(True)
        auto_note.setStyleSheet("color:#8b98a8;")
        auto_lay.addRow("", auto_note)
        lay.addWidget(auto_box)

        self.status = QLabel("正在统计占用…")
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color:#8b98a8;")
        lay.addWidget(self.status)

        actions = QHBoxLayout()
        self.rescan_btn = QPushButton("重新统计")
        self.rescan_btn.clicked.connect(self._scan)
        self.clean_btn = QPushButton("清理选中项")
        self.clean_btn.clicked.connect(self._clean_now)
        self.open_btn = QPushButton("打开数据目录")
        self.open_btn.clicked.connect(self._open_data)
        actions.addWidget(self.rescan_btn)
        actions.addWidget(self.clean_btn)
        actions.addWidget(self.open_btn)
        actions.addStretch()
        lay.addLayout(actions)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._save_and_close)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self._scan()

    def _selected_keys(self) -> list[str]:
        return [key for key, cb in self.checks.items() if cb.isChecked()]

    def _scan(self):
        self.status.setText("正在统计占用…")
        rows = maintenance.scan_targets(self.targets)
        for row in rows:
            label = self.size_labels.get(row["key"])
            if label is None:
                continue
            label.setText(row["bytes_text"] if row["exists"] else "不存在")
        total = sum(int(row["bytes"]) for row in rows)
        self.status.setText(
            f"当前扫描到 {maintenance.human_bytes(total)} 可清理内容。"
            " 勾选后点「清理选中项」，或保存为自动清理规则。"
        )

    def _clean_now(self):
        keys = self._selected_keys()
        if not keys:
            QMessageBox.information(self, "没有选择", "请至少勾选一个要清理的位置。")
            return
        if QMessageBox.question(
            self, "确认清理",
            "将删除选中位置的缓存/临时残留。\n"
            "不会删除素材、输出文件、工程、设置、任务库或登录资料。\n\n继续？",
        ) != QMessageBox.Yes:
            return
        results = maintenance.clean_targets(self.targets, keys, float(self.keep_spin.value()))
        summary = maintenance.summarize_results(results)
        log("manual cleanup: " + summary)
        errors = [e for r in results for e in (r.get("errors") or [])]
        if errors:
            summary += "\n\n未能删除：\n" + "\n".join(errors[:6])
        QMessageBox.information(self, "清理完成", summary)
        self._scan()

    def _open_data(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.win.data_dir)))

    def _save_and_close(self):
        self.win.cfg["auto_clean"] = self.auto_cb.isChecked()
        self.win.cfg["cleanup_when"] = self.when_combo.currentData()
        self.win.cfg["cleanup_targets"] = self._selected_keys()
        self.win.cfg["cleanup_keep_days"] = int(self.keep_spin.value())
        self.win.save_cfg()
        self.accept()


class AppSettingsDialog(QDialog):
    def __init__(self, win, parent=None):
        super().__init__(parent)
        self.win = win
        self.setWindowTitle("桌面版设置")
        self.resize(700, 500)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self.data_label = QLineEdit(str(win.data_dir))
        self.data_label.setReadOnly(True)
        self.engine_label = QLineEdit(str(win.engines))
        self.engine_label.setReadOnly(True)
        self.port_label = QLineEdit(str(win.port))
        self.port_label.setReadOnly(True)
        form.addRow("数据目录", self.data_label)
        form.addRow("引擎目录", self.engine_label)
        form.addRow("本机服务端口", self.port_label)
        self.lang_combo = QComboBox()
        self.lang_combo.addItem("English", "en")
        self.lang_combo.addItem("简体中文", "zh")
        self.lang_combo.setCurrentIndex(0 if getattr(win, "lang", "en") == "en" else 1)
        form.addRow("界面语言 / Language", self.lang_combo)
        self.start_quality = QCheckBox("启动时显示画质增强")
        self.start_quality.setChecked(bool(win.cfg.get("start_quality", True)))
        self.close_tray = QCheckBox("关闭窗口时转入后台待机（不跑任务，双击托盘恢复）")
        self.close_tray.setChecked(bool(win.cfg.get("background", win.cfg.get("close_tray", True))))
        self.close_tray.setToolTip("点击窗口右上角 X 只会隐藏窗口并释放预览/暂停任务，不占用显卡和 CPU；要彻底退出，右键托盘图标选「退出并关闭全部」。")
        self.remember = QCheckBox("记住窗口大小")
        self.remember.setChecked(bool(win.cfg.get("remember_size", True)))
        self.auto_shortcut = QCheckBox("首次启动自动创建桌面快捷方式（LumaDesk Studio）")
        self.auto_shortcut.setChecked(bool(win.cfg.get("auto_shortcut", True)))
        self.auto_shortcut.setToolTip("只在打包版创建，指向当前 exe；已有快捷方式不会重复覆盖。")
        form.addRow("", self.start_quality)
        form.addRow("", self.close_tray)
        form.addRow("", self.remember)
        form.addRow("", self.auto_shortcut)
        self.shortcut_btn = QPushButton("立即创建 / 修复桌面快捷方式")
        self.shortcut_btn.clicked.connect(self._make_shortcut)
        self.shortcut_status = QLabel("")
        self.shortcut_status.setStyleSheet("color:#8b98a8;")
        shortcut_row = QHBoxLayout()
        shortcut_row.addWidget(self.shortcut_btn)
        shortcut_row.addWidget(self.shortcut_status, 1)
        form.addRow("", shortcut_row)
        self.cleanup_btn = QPushButton("缓存与垃圾清理…")
        self.cleanup_btn.clicked.connect(self._open_cleanup)
        form.addRow("启动与维护", self.cleanup_btn)
        lay.addLayout(form)
        tip = QLabel("画质增强的引擎参数、输出目录、主题等，请在「画质增强」页右上角“设置”里调整，和独立版完全一致。清理只动缓存、临时残留和旧日志，不动素材、工程、任务库和登录资料。")
        tip.setWordWrap(True)
        tip.setStyleSheet("color:#8b98a8;")
        lay.addWidget(tip)
        btns = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        btns.accepted.connect(self._save)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def _make_shortcut(self):
        ok, msg = self.win.ensure_shortcut(force=True)
        self.shortcut_status.setText(msg)
        QMessageBox.information(self, "桌面快捷方式", msg)

    def _open_cleanup(self):
        MaintenanceDialog(self.win, self).exec()

    def _save(self):
        self.win.cfg["start_quality"] = self.start_quality.isChecked()
        self.win.cfg["background"] = self.close_tray.isChecked()
        self.win.cfg["close_tray"] = self.close_tray.isChecked()
        self.win.cfg["remember_size"] = self.remember.isChecked()
        self.win.cfg["auto_shortcut"] = self.auto_shortcut.isChecked()
        self.win.save_cfg()
        self.win.set_language(self.lang_combo.currentData() or "en")
        self.accept()


class MediaPreviewDialog(QDialog):
    """图片 / 视频 / 音频统一预览；不依赖浏览器，也不修改原文件。"""
    IMAGE = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff", ".avif", ".heic"}
    VIDEO = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".wmv", ".flv", ".m4v", ".mpg", ".mpeg", ".ts", ".3gp"}
    AUDIO = {".wav", ".mp3", ".flac", ".aac", ".m4a", ".ogg", ".opus", ".wma"}

    def __init__(self, path: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("媒体预览")
        self.resize(1080, 720)
        self._path = ""
        self._pix = None
        self._movie = None
        self._player = None
        self._audio = None
        lay = QVBoxLayout(self)

        bar = QHBoxLayout()
        self.path_label = QLineEdit()
        self.path_label.setReadOnly(True)
        self.path_label.setPlaceholderText("选择一个图片、视频或音频文件")
        bar.addWidget(self.path_label, 1)
        choose = QPushButton("选择文件")
        choose.clicked.connect(self._choose)
        bar.addWidget(choose)
        external = QPushButton("用系统播放器")
        external.clicked.connect(self._external)
        bar.addWidget(external)
        lay.addLayout(bar)

        self.stack = QStackedWidget()
        self.image_label = QLabel("选择文件后在这里预览")
        self.image_label.setAlignment(Qt.AlignCenter)
        self.image_label.setStyleSheet("background:#080a0f;color:#aeb8c8;")
        self.stack.addWidget(self.image_label)

        if MULTIMEDIA:
            self.video_widget = QVideoWidget()
            self.video_widget.setStyleSheet("background:#000;")
            self.stack.addWidget(self.video_widget)
            self.audio_label = QLabel("音频文件")
            self.audio_label.setAlignment(Qt.AlignCenter)
            self.audio_label.setStyleSheet("background:#0d1118;color:#dbe3ee;font-size:18px;")
            self.stack.addWidget(self.audio_label)
            self._player = QMediaPlayer(self)
            self._audio = QAudioOutput(self)
            self._audio.setVolume(0.9)
            self._player.setAudioOutput(self._audio)
            self._player.positionChanged.connect(self._position)
            self._player.durationChanged.connect(self._duration)
            self._player.playbackStateChanged.connect(self._state)
        else:
            self.stack.addWidget(QLabel("当前环境缺少 Qt 多媒体组件，可点“用系统播放器”。"))
        lay.addWidget(self.stack, 1)

        controls = QHBoxLayout()
        self.play_btn = QPushButton("▶ 播放")
        self.play_btn.setEnabled(False)
        self.play_btn.clicked.connect(self._toggle)
        controls.addWidget(self.play_btn)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setEnabled(False)
        self.slider.sliderMoved.connect(lambda value: self._player and self._player.setPosition(value))
        controls.addWidget(self.slider, 1)
        self.time_label = QLabel("00:00 / 00:00")
        controls.addWidget(self.time_label)
        lay.addLayout(controls)

        close = QPushButton("关闭")
        close.clicked.connect(self.accept)
        bottom = QHBoxLayout()
        bottom.addStretch()
        bottom.addWidget(close)
        lay.addLayout(bottom)
        self._set_shell()
        if path:
            self.set_path(path)

    def _set_shell(self):
        self.setStyleSheet(
            "QDialog{background:#14161b;color:#e6e9ee;}"
            "QLineEdit{background:#0f1116;color:#cfd8e3;border:1px solid #2b3240;border-radius:6px;padding:6px;}"
            "QPushButton{background:#202633;color:#e6e9ee;border:1px solid #333c4d;border-radius:6px;padding:6px 12px;}"
            "QPushButton:hover{background:#2a3342;}"
            "QSlider::groove:horizontal{height:4px;background:#2b3240;border-radius:2px;}"
            "QSlider::handle:horizontal{width:12px;margin:-4px 0;border-radius:6px;background:#e0a84a;}"
        )

    def _choose(self):
        path, _ = QFileDialog.getOpenFileName(
            self, i18n.t("选择要预览的媒体"), "",
            i18n.t("媒体文件 (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.tif *.tiff *.avif *.heic "
            "*.mp4 *.mov *.mkv *.avi *.webm *.wmv *.flv *.m4v *.mpg *.mpeg *.ts *.3gp "
            "*.wav *.mp3 *.flac *.aac *.m4a *.ogg *.opus *.wma);;所有文件 (*)"))
        if path:
            self.set_path(path)

    def _external(self):
        if self._path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self._path))

    def set_path(self, path: str):
        self._path = str(path)
        self.path_label.setText(self._path)
        if self._movie:
            self._movie.stop()
            self._movie = None
        if self._player:
            self._player.stop()
            self._player.setSource(QUrl())
        self._pix = None
        suffix = Path(path).suffix.lower()
        if suffix in self.IMAGE:
            self.stack.setCurrentIndex(0)
            self.play_btn.setEnabled(False)
            self.slider.setEnabled(False)
            self.slider.setValue(0)
            if suffix == ".gif":
                self._movie = QMovie(path)
                self._movie.frameChanged.connect(self._movie_frame)
                self.image_label.setMovie(self._movie)
                self._movie.start()
            else:
                self._pix = QPixmap(path)
                if self._pix.isNull():
                    self.image_label.setText("无法读取这张图片")
                else:
                    self._scale_image()
            self.time_label.setText("图片")
            return
        if suffix in self.AUDIO or suffix in self.VIDEO:
            if not MULTIMEDIA:
                self.stack.setCurrentIndex(0)
                self.image_label.setText("当前环境缺少 Qt 多媒体组件，请用下面的“用系统播放器”打开。")
                self.play_btn.setEnabled(False)
                self.slider.setEnabled(False)
                self.time_label.setText("外部播放")
                return
        if suffix in self.AUDIO:
            self.stack.setCurrentIndex(2)
            self.audio_label.setText(Path(path).name)
            self.play_btn.setEnabled(bool(self._player))
            self.slider.setEnabled(bool(self._player))
            if self._player:
                self._player.setSource(QUrl.fromLocalFile(path))
            return
        if suffix in self.VIDEO:
            self.stack.setCurrentIndex(1)
            self.play_btn.setEnabled(bool(self._player))
            self.slider.setEnabled(bool(self._player))
            if self._player:
                self._player.setVideoOutput(self.video_widget)
                self._player.setSource(QUrl.fromLocalFile(path))
            return
        self.stack.setCurrentIndex(0)
        self.image_label.setText("不支持预览这个扩展名，请用系统播放器。")
        self.play_btn.setEnabled(False)
        self.slider.setEnabled(False)

    def _movie_frame(self):
        if self._movie:
            self.image_label.setPixmap(self._movie.currentPixmap().scaled(
                self.image_label.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _scale_image(self):
        if self._pix and not self._pix.isNull():
            self.image_label.setPixmap(self._pix.scaled(
                self.image_label.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._scale_image()

    def _toggle(self):
        if not self._player:
            return
        if self._player.playbackState() == QMediaPlayer.PlayingState:
            self._player.pause()
        else:
            self._player.play()

    def _position(self, value):
        if not self.slider.isSliderDown():
            self.slider.setValue(value)
        self._time_text()

    def _duration(self, value):
        self.slider.setRange(0, max(0, value))
        self._time_text()

    def _state(self, state):
        self.play_btn.setText("⏸ 暂停" if state == QMediaPlayer.PlayingState else "▶ 播放")

    def _time_text(self):
        if not self._player:
            return
        def fmt(ms):
            s = max(0, int(ms / 1000)); return f"{s // 60:02d}:{s % 60:02d}"
        self.time_label.setText(f"{fmt(self._player.position())} / {fmt(self._player.duration())}")


class SubtitleBurnWorker(QThread):
    done = Signal(str, bool, str)
    log = Signal(str)

    def __init__(self, ffmpeg: Path, video: str, subtitle: str, font: str, size: int, margin: int, output: str):
        super().__init__()
        self.ffmpeg = ffmpeg; self.video = video; self.subtitle = subtitle; self.font = font
        self.size = size; self.margin = margin; self.output = output

    def run(self):
        tmp = Path(tempfile.mkdtemp(prefix="vdsub-"))
        try:
            fontdir = tmp / "fonts"; fontdir.mkdir()
            family = Path(self.font).stem
            if self.font:
                shutil.copy2(self.font, fontdir / ("sub" + Path(self.font).suffix.lower()))
                try:
                    from fontTools.ttLib import TTFont, TTCollection
                    f = TTCollection(self.font).fonts[0] if Path(self.font).suffix.lower() == ".ttc" else TTFont(self.font, lazy=True)
                    for rec in f["name"].names:
                        if rec.nameID == 1:
                            family = rec.toUnicode().strip() or family
                            break
                except Exception:
                    pass
            def esc(value):
                return str(value).replace("\\", "/").replace(":", "\\:").replace("'", "'\\''").replace("[", "\\[").replace("]", "\\]")
            style = f"FontName={family.replace(',', ' ')},FontSize={self.size},MarginV={self.margin}"
            vf = f"subtitles=filename='{esc(self.subtitle)}':force_style='{style}'"
            if self.font:
                vf += f":fontsdir='{esc(fontdir)}'"
            vf += ",pad=ceil(iw/2)*2:ceil(ih/2)*2"
            cmd = [str(self.ffmpeg), "-hide_banner", "-loglevel", "error", "-y", "-i", self.video,
                   "-vf", vf, "-c:v", "libx264", "-crf", "18", "-preset", "medium",
                   "-c:a", "copy", "-movflags", "+faststart", self.output]
            self.log.emit("开始渲染字幕字体…")
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if proc.returncode:
                self.done.emit(self.output, False, (proc.stderr or "FFmpeg 渲染失败")[-1200:])
            else:
                self.done.emit(self.output, True, "字幕字体已烧录完成")
        except Exception as exc:
            self.done.emit(self.output, False, str(exc))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class SubtitleFontDialog(QDialog):
    """把外挂 SRT/ASS 的字体换成用户选择的字体并烧录；不擦除画面里原有文字。"""
    def __init__(self, engines: Path, parent=None):
        super().__init__(parent)
        self.engines = engines
        self.worker = None
        self.setWindowTitle("字幕字体替换")
        self.resize(760, 480)
        lay = QVBoxLayout(self)
        tip = QLabel("把外挂字幕（.srt / .ass）用指定字体烧录进视频。\n"
                     "注意：只能换“字幕轨”的字体；已经烧进画面的英文文字不会被擦掉，那种情况需要先 OCR/擦除。")
        tip.setWordWrap(True); tip.setStyleSheet("color:#c8d3e0;")
        lay.addWidget(tip)
        form = QFormLayout()
        self.video = QLineEdit(); self.subtitle = QLineEdit(); self.font = QLineEdit()
        self.output = QLineEdit(); self.size = QLineEdit("28"); self.margin = QLineEdit("40")
        for label, edit, filt in (
            ("视频", self.video, "视频 (*.mp4 *.mkv *.mov *.webm *.avi *.flv *.m4v *.ts)"),
            ("字幕文件", self.subtitle, "字幕 (*.srt *.ass *.vtt)"),
            ("字体文件", self.font, "字体 (*.ttf *.otf *.ttc)"),
        ):
            row = QHBoxLayout(); row.addWidget(edit, 1)
            b = QPushButton("选择"); row.addWidget(b)
            b.clicked.connect(lambda _=False, e=edit, f=filt: self._pick(e, f))
            form.addRow(label, row)
        outrow = QHBoxLayout(); outrow.addWidget(self.output, 1)
        b = QPushButton("另存为"); outrow.addWidget(b); b.clicked.connect(self._pick_out)
        form.addRow("输出视频", outrow)
        form.addRow("字号", self.size); form.addRow("距底部", self.margin)
        for row in range(form.rowCount()):
            item = form.itemAt(row, QFormLayout.LabelRole)
            if item and item.widget():
                item.widget().setStyleSheet("color:#e6e9ee;background:transparent;")
        lay.addLayout(form)
        self.status = QLabel("等待开始")
        self.status.setWordWrap(True); self.status.setStyleSheet("color:#9fb0c4;")
        lay.addWidget(self.status)
        row = QHBoxLayout(); row.addStretch()
        self.start = QPushButton("开始烧录")
        self.start.clicked.connect(self._start)
        row.addWidget(self.start)
        close = QPushButton("关闭"); close.clicked.connect(self.reject); row.addWidget(close)
        lay.addLayout(row)
        self.setStyleSheet(
            "QDialog{background:#14161b;color:#e6e9ee;}"
            "QLabel{color:#e6e9ee;}"
            "QLineEdit{background:#0f1116;color:#dfe6ef;border:1px solid #2b3240;border-radius:6px;padding:6px;}"
            "QPushButton{background:#202633;color:#e6e9ee;border:1px solid #333c4d;border-radius:6px;padding:6px 12px;}"
            "QPushButton:hover{background:#2a3342;}"
        )

    def _pick(self, edit, filt):
        path, _ = QFileDialog.getOpenFileName(self, "选择文件", "", filt)
        if path:
            edit.setText(path)
            if edit is self.video and not self.output.text():
                self.output.setText(str(Path(path).with_name(Path(path).stem + "_字幕字体.mp4")))

    def _pick_out(self):
        path, _ = QFileDialog.getSaveFileName(self, "保存输出视频", self.output.text() or "", "视频 (*.mp4)")
        if path: self.output.setText(path)

    def _start(self):
        if not all(p.is_file() for p in (Path(self.video.text()), Path(self.subtitle.text()), Path(self.font.text()))):
            QMessageBox.warning(self, "缺少文件", "请选择视频、字幕和字体文件。"); return
        if not self.output.text().strip():
            QMessageBox.warning(self, "缺少输出", "请指定输出视频路径。"); return
        self.start.setEnabled(False); self.status.setText("渲染中…")
        self.worker = SubtitleBurnWorker(self.engines / "ffmpeg" / "ffmpeg.exe", self.video.text(),
                                         self.subtitle.text(), self.font.text(),
                                         int(self.size.text() or 28), int(self.margin.text() or 40),
                                         self.output.text())
        self.worker.log.connect(self.status.setText)
        self.worker.done.connect(self._done)
        self.worker.start()

    def _done(self, path, ok, message):
        self.start.setEnabled(True); self.status.setText(("完成：" if ok else "失败：") + message)
        if ok:
            QMessageBox.information(self, "完成", f"已生成：\n{path}")
        else:
            QMessageBox.warning(self, "失败", message)

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            if QMessageBox.question(self, "仍在渲染", "字幕还在渲染，确定关闭吗？") != QMessageBox.Yes:
                event.ignore(); return
        super().closeEvent(event)


class FeatureGuideDialog(QDialog):
    """右上角“说明”：让第一次打开的人知道每块能干什么。"""
    def __init__(self, win=None):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("LumaDesk Studio · 功能说明")
        self.resize(880, 680)
        lay = QVBoxLayout(self)
        title = QLabel("这个软件能做什么")
        title.setStyleSheet("font-size:22px;font-weight:800;color:#f0b95a;")
        lay.addWidget(title)
        text = QTextBrowser()
        text.setOpenExternalLinks(True)
        source = help_text.FEATURE_GUIDE_EN if i18n.LANG == "en" else i18n.html("""
        <style>
        body{background:#14161b;color:#dfe6ef;font-family:'Microsoft YaHei';font-size:13px;line-height:1.7;}
        h3{color:#f0b95a;margin:14px 0 4px;} li{margin:3px 0;} .muted{color:#9fb0c4;}
        </style>
        <h3>一、画质增强（原生离线）</h3>
        <ul>
        <li>图片、动图 GIF、视频超分，以及 RIFE 视频插帧；12 套超分/插帧引擎全部在本机运行。</li>
        <li>10 种画风：真人写实、2D 动漫、动漫视频、3D 游戏 CG、老照片、风景建筑、文字截图、低清视频、慢速精修等。</li>
        <li>批量队列、拖拽导入、原图/原视频对比、画面分析推荐参数、透明通道、ICC→sRGB、输出格式与编码器设置。</li>
        <li>“持续读取”只在当前标签页可见时扫描文件夹，切走自动暂停，不空转占 CPU。</li>
        </ul>
        <h3>二、视频工作台（内嵌本机服务）</h3>
        <ul>
        <li>导入/采集视频、批量抽帧、AI 看懂视频、字幕区域截图、素材库与历史任务。</li>
        <li>直播录播、主播监控、手机伴侣、回放与提问复盘；页面与原生窗口共用同一套本机数据。</li>
        </ul>
        <h3>三、剪辑工作台（原生三轨）</h3>
        <ul>
        <li>素材库导入视频/图片/音频；主视频轨拼接、贴纸·文字轨、音频轨三条时间线。</li>
        <li>分割（S）、左右拖拽裁边、四点裁切（C）、旋转、缩放、位置、透明度、调色预设、速度、音量、淡入淡出。</li>
        <li>文字/图片叠加、工程保存/打开、撤销/重做、剪切/复制/粘贴、循环预览、时间线缩放/吸附/横向滚动。</li>
        <li>工具栏「⌨ 快捷键」可逐项改键、清除或恢复默认，冲突会提示；设置持久化，重开软件仍生效。</li>
        <li>快捷键：空格播放、S 分割、C 裁切、Delete 删除、Ctrl+Z/Y 撤销重做、Ctrl+C/V 复制粘贴、Ctrl+E 导出。</li>
        <li>导出 MP4 时有独立进度条、百分比、已用/剩余时间，可随时取消；导出先分段标准化，再拼接、叠加文字/贴纸、混音。</li>
        </ul>
        <h3>四、外挂字幕换字体</h3>
        <ul>
        <li>右上角“字幕”打开字幕字体替换：选视频、SRT/ASS 字幕和字体文件，直接烧录成新视频。</li>
        <li>只替换外挂字幕轨的字体，不改原视频，也不会擦掉画面里已经烧进去的英文文字。</li>
        <li>需要英文字幕转中文视频，请使用外部“英文转中文”工作台；本程序内不再提供该内置页。</li>
        </ul>
        <h3>五、预览与外观</h3>
        <ul>
        <li>顶栏“预览”支持图片、视频、音频，不修改原文件；“用系统播放器”可直接交给本机播放器。</li>
        <li>右上角“白天 / 黑夜”切换外壳和原生画质页，默认黑夜；设置会记住。</li>
        <li>右上角“⚙ 设置”集中设置启动页、后台运行、窗口记忆；画质参数在画质页的“⚙ 设置”里。</li>
        </ul>
        <h3>六、目前仍受外部条件限制</h3>
        <ul class="muted">
        <li>RTX VSR 需要 NVIDIA Maxine SDK；本机未安装时不会假装可用。</li>
        <li>RAM 磁盘缓存、多语言界面尚未实现。</li>
        <li>“字幕字体替换”只作用于外挂字幕轨，不处理画面里已经烧死的英文文字；后者需要先做 OCR/擦除。</li>
        <li>英文转中文已不再内置，请使用外部工作台；本程序不提供音色导入入口。</li>
        <li>剪辑暂不含关键帧、曲线变速、转场模板和多机位；这些已列入后续扩展，不会在界面里假装已有。</li>
        </ul>
        """)
        text.setHtml(source)
        lay.addWidget(text, 1)
        row = QHBoxLayout()
        if win is not None:
            full = QPushButton("打开完整帮助页")
            full.clicked.connect(lambda: (self.accept(), win.show_help()))
            row.addWidget(full)
        row.addStretch()
        close = QPushButton("知道了")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        lay.addLayout(row)
        self.setStyleSheet(
            "QDialog{background:#14161b;color:#e6e9ee;}"
            "QTextBrowser{background:#14161b;color:#dfe6ef;border:0;}"
            "QPushButton{background:#202633;color:#e6e9ee;border:1px solid #333c4d;border-radius:6px;padding:7px 14px;}"
        )


class GlossaryDialog(QDialog):
    """把界面里的专业词翻译成日常说法，降低第一次上手门槛。"""
    def __init__(self, win=None):
        super().__init__(win)
        self.setWindowTitle("名词解释 · 用日常说法看懂参数")
        self.resize(820, 640)
        lay = QVBoxLayout(self)
        head = QLabel("这些专业词是什么意思？")
        head.setStyleSheet("font-size:20px;font-weight:800;color:#f0b95a;")
        lay.addWidget(head)
        tip = QLabel("先看这一页；具体参数旁的感叹号「!」还可以悬停或点击查看单项说明。")
        tip.setWordWrap(True)
        tip.setStyleSheet("color:#9fb0c4;font-size:12px;padding-bottom:6px;")
        lay.addWidget(tip)
        text = QTextBrowser()
        text.setOpenExternalLinks(True)
        source = help_text.GLOSSARY_EN if i18n.LANG == "en" else i18n.html("""
        <style>
        body{background:#14161b;color:#dfe6ef;font-family:'Microsoft YaHei';font-size:13px;line-height:1.85;}
        h3{color:#f0b95a;margin:16px 0 6px;border-bottom:1px solid #2a2f38;padding-bottom:5px;}
        b{color:#8ee6c8;} .en{color:#7f8b9c;font-size:11px;}
        li{margin:4px 0;} .grid{margin:0 0 10px 18px;}
        </style>
        <p>不需要记英文缩写，按下面的“它解决什么问题”来理解即可。</p>
        <h3>画质增强</h3>
        <ul>
        <li><b>超分</b><span class="en">（Upscale）</span>：把低分辨率图片/视频放大，同时补出细节，不是简单拉大变糊。</li>
        <li><b>插帧</b><span class="en">（Frame Interpolation）</span>：在相邻画面之间补出新画面，让运动更顺、帧率更高。</li>
        <li><b>降噪</b><span class="en">（Denoise）</span>：去掉画面里的噪点、颗粒和压缩杂色；等级越高越干净，但太高会丢细节。</li>
        <li><b>锐化</b><span class="en">（Sharpen）</span>：增强边缘对比，让画面看起来更清晰；过度会显得生硬。</li>
        <li><b>TTA 模式</b>：从多个方向反复推断再合成，细节更稳，但处理速度会慢数倍；赶时间时关掉。</li>
        <li><b>模型</b><span class="en">（Model）</span>：决定画风和处理细节的算法文件；不同模型适合真人、动漫、老照片等不同素材。</li>
        <li><b>超分引擎</b>：真正执行放大的离线程序（如 Real-ESRGAN、Real-CUGAN）；模型是引擎里的一套参数，换引擎通常也会换可用模型。</li>
        <li><b>画风</b>：按素材类型一键套用模型和参数，例如真人写实、2D 动漫、老照片修复。不是在线滤镜，不会上传。</li>
        <li><b>采样 / 抽帧</b>：从视频里按间隔取几帧来分析或生成预览，不是导出整段视频。</li>
        <li><b>输出格式 / 封装</b>：MP4 兼容性最好；MKV 能装多轨字幕；GIF/APNG/WebP 是动图；MOV 常见于剪辑中间文件。</li>
        <li><b>CRF</b>：视频画质与体积的平衡值。数值越小越清晰、文件越大；常用 18–26。</li>
        <li><b>码率</b><span class="en">（Bitrate）</span>：每秒写入多少数据。越高越清晰、文件越大；平台限制时用固定码率。</li>
        <li><b>硬件编码</b><span class="en">（NVENC / AMF / QSV）</span>：用显卡专门电路压缩视频，速度快、CPU 占用低；兼容性不如软件编码。</li>
        <li><b>像素格式 / 色彩空间</b>：决定颜色怎样记录。4:2:0 兼容性最好；10bit/HDR 适合高动态范围素材，普通平台可能不支持。</li>
        <li><b>GOP / B 帧</b>：视频压缩的分组和帧间预测方式。GOP 越大、B 帧越多通常体积更小，但剪辑和随机播放的精度会下降。</li>
        </ul>
        <h3>剪辑工作台</h3>
        <ul>
        <li><b>时间线 / 轨道</b>：横向排布素材的地方；视频轨、贴纸文字轨、音频轨各管一层，上层会盖住下层。</li>
        <li><b>播放头</b>：时间线上竖着的当前位置线；预览和分割都从播放头所在位置开始。</li>
        <li><b>裁切</b>：裁掉画面边缘，画面不会整体缩小；和“缩放”不是一回事。</li>
        <li><b>缩放</b>：把整个画面按比例放大或缩小，可能露出画布空白。</li>
        <li><b>位置 X / Y</b>：X 是左右移动，Y 是上下移动；单位是像素。</li>
        <li><b>不透明度</b>：画面透明程度。100% 完全不透明，0% 完全看不见。</li>
        <li><b>亮度 / 对比度 / 饱和度</b>：分别控制明暗、明暗反差、颜色浓淡；数值越大效果越强。</li>
        <li><b>淡入 / 淡出</b>：开头声音由小变大 / 结尾声音由大变小，避免突然出现或切断。</li>
        <li><b>画布</b>：最终成片的尺寸，例如 1920×1080 横屏、1080×1920 竖屏。</li>
        <li><b>帧率</b><span class="en">（fps）</span>：每秒播放多少张画面。30fps 常用，60fps 更顺但文件更大。</li>
        <li><b>吸附</b>：拖动素材时自动贴齐播放头、片段边缘，方便对齐；不需要精确对齐时可关闭。</li>
        </ul>
        <h3>AI 分析 / 字幕术语</h3>
        <ul>
        <li><b>ASR</b>：语音识别，把英文语音转成英文字幕。</li>
        <li><b>OCR</b>：画面文字识别，把视频里出现的文字读出来。</li>
        <li><b>TTS</b>：文字转语音，把翻译好的中文生成配音。</li>
        <li><b>硬字幕</b>：已经烧进画面的文字，不能像外挂字幕那样直接改字体；需要先擦除或重新生成。</li>
        <li><b>外挂字幕</b>：独立的 SRT/ASS 文件，可以和视频分离、换字体后再烧录。</li>
        </ul>
        <p style="color:#7f8b9c">看到不认识的词，可以先按“它解决什么问题”来理解；具体选项旁的「!」有更细的单项说明。</p>
        """)
        text.setHtml(source)
        lay.addWidget(text, 1)
        row = QHBoxLayout()
        row.addStretch()
        close = QPushButton("知道了")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        lay.addLayout(row)
        self.setStyleSheet(
            "QDialog{background:#14161b;color:#e6e9ee;}"
            "QTextBrowser{background:#14161b;color:#dfe6ef;border:0;}"
            "QPushButton{background:#202633;color:#e6e9ee;border:1px solid #333c4d;border-radius:6px;padding:7px 16px;}"
            "QPushButton:hover{background:#2a3342;}"
        )


class MainWindow(QMainWindow):
    def __init__(self, port: int, data_dir: Path, engines: Path, note: str):
        super().__init__()
        self.port = port
        self.data_dir = data_dir
        self.engines = engines
        self.note = note
        self.cfg = self.load_cfg()
        self.theme = "light" if self.cfg.get("theme") == "light" else "dark"
        self.lang = "en" if str(self.cfg.get("lang", "en")).lower().startswith("en") else "zh"
        self.server_thread = None
        self.tray = None
        self.quality = None
        self._pending_web_action = None
        self._pending_drop = None
        self._web_ready = False
        self._web_failures = 0
        self._tray_idle = False
        self._exit_cleanup_done = False
        self.setAcceptDrops(True)
        self.setWindowTitle(f"{APP_NAME} {APP_VERSION}")
        self.setMinimumSize(1100, 720)
        screen = QApplication.primaryScreen().availableGeometry()
        # 高 DPI 屏幕上 Qt 的 availableGeometry 仍可能按物理像素返回；
        # 直接拿它当逻辑宽度会把窗口撑到屏幕外，Windows 再裁掉右侧按钮和参数栏。
        # 这里统一换算成 Qt 逻辑像素，保证 125%/150% 缩放下顶部按钮和右栏都完整可见。
        screen_dpr = max(1.0, float(QApplication.primaryScreen().devicePixelRatio()))
        logical_w = max(1, int(screen.width() / screen_dpr))
        logical_h = max(1, int(screen.height() / screen_dpr))
        w = max(1100, logical_w - 24)
        h = min(1000, max(720, logical_h - 48))
        self.resize(w, h)

        icon_path = ROOT / "desktop" / "quality" / "app.ico"
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))

        central = QWidget()
        central.setObjectName("RootCentral")
        central.setAttribute(Qt.WA_StyledBackground, True)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._build_rail())
        right = QWidget()
        right.setObjectName("RightPane")
        right.setAttribute(Qt.WA_StyledBackground, True)
        rlay = QVBoxLayout(right)
        rlay.setContentsMargins(0, 0, 0, 0)
        rlay.setSpacing(0)
        rlay.addWidget(self._build_topbar())
        self.stack = QStackedWidget()
        rlay.addWidget(self.stack, 1)
        root.addWidget(right, 1)
        self.setCentralWidget(central)

        self._build_pages()
        for seq, slot in (("Ctrl+1", self.show_quality), ("Ctrl+2", self.show_web),
                          ("Ctrl+4", self.show_editor),
                          ("Ctrl+R", self._refresh_web)):
            act = QAction(self)
            act.setShortcut(seq)
            act.triggered.connect(slot)
            self.addAction(act)
        self._build_tray()
        self._sync_theme_ui()
        i18n.set_language(self.lang)
        if getattr(i18n, "manager", None) is not None:
            if self.lang == "en":
                i18n.manager.refresh()
            else:
                i18n.manager.restore_zh()
        if self.cfg.get("start_quality", True):
            self.show_quality()
        else:
            self.show_web()

    def fit_to_screen(self):
        """窗口显示后按真实窗口 DPI 再校正一次尺寸。

        PyInstaller 打包后 Windows 可能把窗口按 125% 缩放，但 Qt 的
        QScreen.devicePixelRatio 偶尔仍报 1.0；用 GetDpiForWindow 读窗口
        实际 DPI，再把物理屏幕宽度换算成 Qt 逻辑宽度，避免右侧按钮/参数栏
        被裁掉。
        """
        try:
            import ctypes
            user32 = ctypes.windll.user32
            dpi = int(user32.GetDpiForWindow(int(self.winId()))) or 96
            phys_w = int(user32.GetSystemMetrics(0))
            phys_h = int(user32.GetSystemMetrics(1))
        except Exception:
            dpi, phys_w, phys_h = 96, 0, 0
        scale = max(1.0, dpi / 96.0)
        if phys_w <= 0 or phys_h <= 0:
            geo = QApplication.primaryScreen().availableGeometry()
            phys_w, phys_h = geo.width(), geo.height()
        logical_w = max(1, int(phys_w / scale))
        logical_h = max(1, int(phys_h / scale))
        w = max(1100, logical_w - 24)
        h = min(1000, max(720, logical_h - 48))
        if (self.width(), self.height()) != (w, h):
            self.resize(w, h)
        # 高 DPI 下 Qt 的“逻辑宽度”和 Windows 的真实窗口宽度可能不一致，
        # 初始居中位置会按错误的宽度计算，把右半截窗口推到屏幕外。
        # 这里统一贴到主屏左上角，保证右侧按钮和参数栏始终在屏幕内。
        try:
            geo = QApplication.primaryScreen().availableGeometry()
            self.move(geo.x() + 12, geo.y() + 36)
        except Exception:
            pass
        log(f"fit_to_screen dpi={dpi} scale={scale:.2f} screen={phys_w}x{phys_h} size={w}x{h}")

    # ---------------------------------------------------------------- 配置
    def cfg_path(self) -> Path:
        return self.data_dir / "desktop-ui.json"

    def load_cfg(self) -> dict:
        try:
            cfg = json.loads(self.cfg_path().read_text(encoding="utf-8"))
            # 旧版本默认 close_tray=False；新增“允许后台运行”后默认开启，
            # 已有配置没有 background 字段时也按开启处理，任务不会因点关闭而中断。
            cfg.setdefault("background", True)
            cfg.setdefault("close_tray", bool(cfg.get("background", True)))
            cfg.setdefault("auto_shortcut", True)
            cfg.setdefault("lang", "en")
            cfg.setdefault("auto_clean", True)
            cfg.setdefault("cleanup_when", "startup")
            cfg.setdefault("cleanup_targets", list(maintenance.DEFAULT_TARGET_KEYS))
            cfg.setdefault("cleanup_keep_days", 7)
            return cfg
        except Exception:
            return {"start_quality": True, "close_tray": True, "background": True,
                    "remember_size": True, "win_w": 1440, "win_h": 900, "theme": "dark",
                    "lang": "en", "auto_shortcut": True, "auto_clean": True, "cleanup_when": "startup",
                    "cleanup_targets": list(maintenance.DEFAULT_TARGET_KEYS),
                    "cleanup_keep_days": 7}

    def save_cfg(self):
        try:
            self.cfg_path().parent.mkdir(parents=True, exist_ok=True)
            self.cfg_path().write_text(json.dumps(self.cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    # ---------------------------------------------------------------- 主题
    def _native_theme(self):
        """把画质工作台自己的浅/深色皮肤同步到内嵌页。"""
        if getattr(self, "quality", None) is None:
            return
        cfg = getattr(self.quality, "cfg", None)
        if cfg is not None:
            cfg["theme"] = self.theme
            try:
                self.studio_app.save_cfg(cfg)
            except Exception:
                pass
        try:
            self.quality_host.setStyleSheet(
                self.studio_app.LIGHT_STYLE if self.theme == "light" else self.studio_app.STYLE
            )
        except Exception:
            pass

    def _sync_theme_ui(self):
        self.setStyleSheet(SHELL_QSS_LIGHT if self.theme == "light" else SHELL_QSS)
        if getattr(self, "theme_btn", None) is not None:
            self.theme_btn.setText("🌙 黑夜" if self.theme == "light" else "☀ 白天")
        if getattr(self, "editor", None) is not None:
            self.editor.set_theme(self.theme)
        self._native_theme()
        self._sync_web_theme()

    def _sync_web_theme(self):
        """把外壳的黑/白主题同步给内嵌网页。网页首次加载时也通过 URL 带上主题，
        避免先闪一帧白色再被 JS 改回来。"""
        if not getattr(self, "view", None):
            return
        try:
            theme = "light" if self.theme == "light" else "dark"
            self.view.page().runJavaScript(
                "document.documentElement.dataset.vdTheme=" + json.dumps(theme) + ";"
            )
        except Exception as exc:
            log(f"web theme sync failed: {exc}")

    def toggle_theme(self):
        self.theme = "light" if self.theme == "dark" else "dark"
        self.cfg["theme"] = self.theme
        self.save_cfg()
        self._sync_theme_ui()
        log(f"theme switched: {self.theme}")

    # ---------------------------------------------------------------- 语言
    def _sync_web_language(self):
        if not getattr(self, "view", None):
            return
        try:
            self.view.page().runJavaScript(
                "window.VD_I18N && window.VD_I18N.setLang(" + json.dumps(self.lang) + ");"
            )
        except Exception as exc:
            log(f"web language sync failed: {exc}")

    def set_language(self, lang: str):
        """Switch the whole shell live; no restart and no task interruption."""
        lang = "en" if str(lang).lower().startswith("en") else "zh"
        if lang == self.lang and getattr(i18n, "manager", None) is not None:
            i18n.set_language(lang)
            return
        self.lang = lang
        self.cfg["lang"] = lang
        self.save_cfg()
        i18n.set_language(lang)
        manager = getattr(i18n, "manager", None)
        if manager is not None:
            if lang == "en":
                manager.refresh()
            else:
                manager.restore_zh()
        label = getattr(self, "help_text_label", None)
        if label is not None:
            label.setText(getattr(self, "_help_en" if lang == "en" else "_help_zh", ""))
        self.setWindowTitle(f"{APP_NAME} {APP_VERSION}")
        self._sync_web_language()
        log(f"language switched: {lang}")

    # ---------------------------------------------------------------- 左侧栏
    def _build_rail(self) -> QWidget:
        rail = QWidget()
        rail.setObjectName("Rail")
        rail.setAttribute(Qt.WA_StyledBackground, True)
        rail.setFixedWidth(196)
        lay = QVBoxLayout(rail)
        lay.setContentsMargins(14, 18, 14, 14)
        lay.setSpacing(8)
        brand = QLabel(
            "<span style='font-size:22px;font-weight:800;letter-spacing:1px'>LumaDesk</span><br>"
            "<span style='font-size:9px;font-weight:600;letter-spacing:2px;color:#5f6b7c'>LUMADESK STUDIO</span>"
        )
        brand.setObjectName("Brand")
        brand.setTextFormat(Qt.RichText)
        lay.addWidget(brand)
        sub = QLabel("采集 · 画质 · 素材\n一个窗口完成")
        sub.setObjectName("RailSub")
        lay.addWidget(sub)
        lay.addSpacing(16)

        self.nav_quality = QPushButton("◈  画质增强")
        self.nav_web = QPushButton("▤  视频工作台")
        self.nav_editor = QPushButton("✂  剪辑工作台")
        self.nav_help = QPushButton("?  使用说明")
        for b in (self.nav_quality, self.nav_web, self.nav_editor, self.nav_help):
            b.setObjectName("RailButton")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setMinimumHeight(40)
            lay.addWidget(b)
        self.nav_quality.clicked.connect(self.show_quality)
        self.nav_web.clicked.connect(self.show_web)
        self.nav_editor.clicked.connect(self.show_editor)
        self.nav_help.clicked.connect(self.show_help)
        lay.addStretch()

        self.status_dot = QLabel("● 本机服务")
        self.status_dot.setObjectName("RailStatus")
        lay.addWidget(self.status_dot)
        self.status_text = QLabel("")
        self.status_text.setObjectName("RailNote")
        self.status_text.setWordWrap(True)
        self.status_text.setText(f"127.0.0.1:{self.port}\n{self.note}")
        lay.addWidget(self.status_text)
        lay.addSpacing(8)
        btn_browser = QPushButton("在浏览器打开")
        btn_browser.setObjectName("RailGhost")
        btn_browser.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(f"http://127.0.0.1:{self.port}/")))
        lay.addWidget(btn_browser)
        return rail

    # ---------------------------------------------------------------- 顶栏
    def _build_topbar(self) -> QWidget:
        bar = QWidget()
        bar.setObjectName("TopBar")
        bar.setAttribute(Qt.WA_StyledBackground, True)
        bar.setFixedHeight(54)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(18, 8, 16, 8)
        self.title = QLabel("画质增强")
        self.title.setObjectName("PageTitle")
        self.subtitle = QLabel("图片 / 动图 / 视频 · 超分 · 插帧")
        self.subtitle.setObjectName("PageSub")
        self.subtitle.setMinimumWidth(0)
        self.subtitle.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        lay.addWidget(self.title)
        lay.addWidget(self.subtitle)
        lay.addStretch()
        self.badge = QLabel("● 桌面原生")
        self.badge.setObjectName("TopBadge")
        lay.addWidget(self.badge)
        self.theme_btn = QPushButton("☀ 白天")
        self.theme_btn.setObjectName("TopGhost")
        self.theme_btn.setCursor(Qt.PointingHandCursor)
        self.theme_btn.setToolTip("切换白天 / 黑夜模式")
        self.theme_btn.clicked.connect(self.toggle_theme)
        lay.addWidget(self.theme_btn)
        self.preview_btn = QPushButton("▶ 预览")
        self.preview_btn.setObjectName("TopGhost")
        self.preview_btn.setToolTip("预览图片、视频、音频；不改原文件")
        self.preview_btn.clicked.connect(lambda: self._preview_media("", self))
        lay.addWidget(self.preview_btn)
        self.subtitle_btn = QPushButton("字幕")
        self.subtitle_btn.setObjectName("TopGhost")
        self.subtitle_btn.setToolTip("把外挂字幕换成指定字体并烧录进视频")
        self.subtitle_btn.clicked.connect(lambda: SubtitleFontDialog(self.engines, self).exec())
        lay.addWidget(self.subtitle_btn)
        self.help_btn = QPushButton("说明")
        self.help_btn.setObjectName("TopGhost")
        self.help_btn.setToolTip("看这个软件有哪些功能、怎么用")
        self.help_btn.clicked.connect(lambda: FeatureGuideDialog(self).exec())
        lay.addWidget(self.help_btn)
        self.glossary_btn = QPushButton("名词")
        self.glossary_btn.setObjectName("TopGhost")
        self.glossary_btn.setToolTip("把超分、插帧、CRF、时间线等专业词翻译成日常说法")
        self.glossary_btn.clicked.connect(lambda: GlossaryDialog(self).exec())
        lay.addWidget(self.glossary_btn)
        btn_set = QPushButton("⚙ 设置")
        btn_set.setObjectName("TopGhost")
        btn_set.clicked.connect(self.open_settings)
        lay.addWidget(btn_set)
        return bar

    # ---------------------------------------------------------------- 页面
    def _build_pages(self):
        # 1) 原生画质页：直接嵌入 AI 画质工作台主界面
        self.quality_host = QWidget()
        qlay = QVBoxLayout(self.quality_host)
        qlay.setContentsMargins(0, 0, 0, 0)
        try:
            from desktop.quality import studio_app
            self.studio_app = studio_app
            studio_app.PREVIEW_FN = self._preview_media
            studio_app.ENGINES = self.engines
            studio_app.FFMPEG = self.engines / "ffmpeg" / "ffmpeg.exe"
            studio_app.CFG_DIR = self.data_dir / "quality-studio"
            studio_app.CFG_FILE = studio_app.CFG_DIR / "config.json"
            studio_app.ACTIVE_JOB_FILE = studio_app.CFG_DIR / "active_jobs.json"
            studio_app.CFG_DIR.mkdir(parents=True, exist_ok=True)
            studio_app._migrate_legacy_cfg()

            def _themed(cfg):
                self.theme = "light" if cfg.get("theme") == "light" else "dark"
                self.cfg["theme"] = self.theme
                self.save_cfg()
                self.setStyleSheet(SHELL_QSS_LIGHT if self.theme == "light" else SHELL_QSS)
                self.quality_host.setStyleSheet(
                    studio_app.LIGHT_STYLE if self.theme == "light" else studio_app.STYLE
                )
                if getattr(self, "theme_btn", None) is not None:
                    self.theme_btn.setText("🌙 黑夜" if self.theme == "light" else "☀ 白天")
            studio_app.apply_theme = _themed
            # 合并后的默认输出：素材库/画质增强，素材页能直接看到结果
            try:
                cfg0 = studio_app.load_cfg()
                settings_path = self.data_dir / "settings.json"
                base = ""
                if settings_path.exists():
                    base = str(json.loads(settings_path.read_text(encoding="utf-8")).get("output") or "")
                base_path = Path(base or os.environ.get("VIDEO_DESK_DEFAULT_OUTPUT") or (EXTERNAL_ROOT / "output"))
                if "_internal" in base_path.parts:
                    base_path = EXTERNAL_ROOT / "output"
                target = str(base_path / "画质增强")
                if not cfg0.get("outdir") or str(cfg0.get("outdir")) == str(Path.home() / "AI画质输出"):
                    cfg0["outdir"] = target
                    studio_app.save_cfg(cfg0)
            except Exception:
                pass
            self.quality = studio_app.MainWindow()
            self.quality.setWindowFlags(Qt.Widget)
            self.quality.setParent(self.quality_host)
            # 合并版顶部已有“设置 / 说明”，原生页头不再重复一排入口。
            for attr in ("head_set_btn", "head_about_btn"):
                btn = getattr(self.quality, attr, None)
                if btn is not None:
                    btn.hide()
            self.quality.setMinimumSize(1100, 700)
            qlay.addWidget(self.quality, 1)
            if getattr(self.quality, "tray", None) is not None:
                self.quality.tray.hide()
                self.quality.tray = None
        except Exception as exc:
            box = QLabel(f"画质页加载失败：{exc}\n\n请检查 PySide6 与引擎目录：{self.engines}")
            box.setWordWrap(True)
            box.setAlignment(Qt.AlignCenter)
            box.setStyleSheet("font-size:14px;color:#f87171;padding:40px;")
            qlay.addWidget(box)
            self.quality = None

        # 2) 内嵌网页工作台：首次切到这一页才创建 WebView，避免一启动就吃内存
        self.web_host = QWidget()
        self.web_layout = QVBoxLayout(self.web_host)
        self.web_layout.setContentsMargins(0, 0, 0, 0)
        self.view = None
        self.web_placeholder = QLabel(
            "视频工作台会在第一次打开时加载。\n\n"
            "首次加载约需几秒；加载完成前会保持这个深色占位，不会先闪白屏。"
        )
        self.web_placeholder.setAlignment(Qt.AlignCenter)
        self.web_placeholder.setWordWrap(True)
        self.web_placeholder.setAttribute(Qt.WA_StyledBackground, True)
        self.web_placeholder.setStyleSheet(
            "background:#0f141b;color:#9fb0c4;font-size:14px;padding:48px;"
            "border:1px solid #243244;border-radius:10px;"
        )
        self.web_layout.addWidget(self.web_placeholder, 1)
        if not WEBENGINE:
            self.web_placeholder.setText(
                "内嵌浏览器组件不可用，视频工作台无法在窗口内显示。\n"
                f"原因：{WEBENGINE_ERROR}\n\n"
                "仍可使用左侧「画质增强」，或点顶部「预览」看本地媒体。"
            )
            btn = QPushButton("在系统浏览器打开")
            btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(f"http://127.0.0.1:{self.port}/?vd_lang={self.lang}")))
            self.web_layout.addWidget(btn, 0, Qt.AlignCenter)

        # 3) 内置剪辑：独立原生工作区。首次点开才创建，避免启动时加载
        #    三轨时间线/预览器拖慢画质页。
        self.editor_host = QWidget()
        elay = QVBoxLayout(self.editor_host)
        elay.setContentsMargins(0, 0, 0, 0)
        self.editor = None
        self.editor_placeholder = QLabel(
            "剪辑工作台首次打开需要几秒。\n\n"
            "素材库、三轨时间线、参数面板会在这个深色区域里加载，不会先闪白屏。"
        )
        self.editor_placeholder.setAlignment(Qt.AlignCenter)
        self.editor_placeholder.setWordWrap(True)
        self.editor_placeholder.setAttribute(Qt.WA_StyledBackground, True)
        self.editor_placeholder.setStyleSheet(
            "background:#0f141b;color:#9fb0c4;font-size:14px;padding:48px;"
            "border:1px solid #243244;border-radius:10px;"
        )
        elay.addWidget(self.editor_placeholder, 1)

        # 4) 使用说明
        self.help_host = QWidget()
        self.help_host.setObjectName("HelpPage")
        self.help_host.setAttribute(Qt.WA_StyledBackground, True)
        hlay = QVBoxLayout(self.help_host)
        hlay.setContentsMargins(28, 22, 28, 22)
        help_zh = (
            "<h2>LumaDesk Studio 使用说明</h2>"
            "<p><b>第一次使用：</b>先在上面“保存位置”选一个素材文件夹，再按需登录抖音、B 站或 YouTube。"
            "处理时原视频不会被修改，结果会另存。</p>"
            "<p><b>视频工作台</b>：左侧有“采集与发现、视频抽帧、AI 视频分析、字幕截图、已有素材、音频与自动化、账号与模型”七页。"
            "第一次打开某一页时才加载，切到别的页面不会丢进度。</p>"
            "<p><b>采集与发现</b>：链接采集、平台采集、网页录制、直播采集、搜索与标签、追更与关注都在这一页。"
            "粘贴链接后先选“是否抽帧、是否不保存视频”，再点底部按钮；绿色开关表示已开启。</p>"
            "<p><b>AI 视频分析</b>：只从“本机素材”或“已有素材”选视频，不再粘贴视频链接；"
            "需要链接视频时，先在采集与发现里下载或抽帧。带 <b>!</b> 的小圆点可以点开看每个选项是什么意思。</p>"
            "<p><b>字幕截图</b>：按字幕颜色自动找位置，也可以在首帧上左键单击直接画框；"
            "它只截取画面里已经存在的字幕，不会把字幕擦掉，也不是完整的 SRT 转写。</p>"
            "<p><b>已有素材</b>：任务完成后，点“查看素材”；素材缩略图直接左键单击就会打开大图预览，"
            "不用先跳去别的窗口。视频可点“用此视频抽帧”或“快速修改”。</p>"
            "<p><b>直播采集</b>：主播与录制、关注与设备、手机采集、提问与复盘、回放五个分页。"
            "电脑负责检测开播，选“手机录制”时由手机录；手机没响应会自动改回电脑。手机采集里有录播教学和安装页。</p>"
            "<p><b>字幕字体 / 外挂字幕</b>：右上角“字幕”把外挂 SRT/ASS 换成指定字体后烧录；"
            "左边是字段名，右边选文件。外挂字幕是独立文件，能换字体；已经烧进画面的硬字幕不能直接改。</p>"
            "<p><b>英文转中文</b>：这个内置页已经移除，请使用外部英文转中文工作台；"
            "本软件只负责视频采集、抽帧、分析和剪辑。</p>"
            "<p><b>剪辑工作台</b>：素材库、三轨时间线、分割、裁边、调色、文字贴纸、音频、撤销重做、工程保存和导出在一个窗口。"
            "快捷键可在工具栏「⌨ 快捷键」里改。</p>"
            "<p><b>退出与后台</b>：点右上角 X 默认转后台待机；双击托盘图标恢复。"
            "要彻底关闭，右键托盘图标选“退出并关闭全部”。</p>"
            "<p style='color:#8b98a8'>快捷键：Ctrl+1 画质增强 · Ctrl+2 视频工作台 · Ctrl+4 剪辑工作台 · Ctrl+R 刷新网页</p>"
        )
        help_en = (
            "<h2>LumaDesk Studio Help</h2>"
            "<p><b>First run:</b> choose a media folder in the “Output Folder” bar above, then sign in to Douyin, Bilibili or YouTube when needed. "
            "Original videos are never modified; results are saved separately.</p>"
            "<p><b>Video Workbench</b>: seven pages — Collect &amp; Discover, Frame Extraction, AI Video Analysis, Subtitle Capture, Library, Audio &amp; Automation, Accounts &amp; Models. "
            "A page loads only the first time you open it, and switching pages never loses progress.</p>"
            "<p><b>Collect &amp; Discover</b>: link capture, platform capture, web recording, live capture, search and tags, and follow/watch all live here. "
            "Paste a link, choose whether to extract frames or keep the original video, then press the button at the bottom. A green switch means the option is on.</p>"
            "<p><b>AI Video Analysis</b>: choose a video from Local Files or Library; pasting a video link is no longer part of this page. "
            "If the source is a link, download or extract it in Collect &amp; Discover first. Click the small <b>!</b> dots to read what each option does.</p>"
            "<p><b>Subtitle Capture</b>: finds subtitles by colour automatically, or you can drag a box on the first frame. "
            "It captures subtitles that are already on screen; it does not erase them and is not a full SRT transcription.</p>"
            "<p><b>Library</b>: after a task finishes, choose “View media”. Left-click a thumbnail to open the large preview immediately. "
            "For videos you can also choose “Extract frames from this video” or “Quick edit”.</p>"
            "<p><b>Live Capture</b>: five tabs — Anchors &amp; recording, Follow &amp; devices, Phone capture, Q&amp;A and review, and Playback. "
            "The PC detects when a stream starts; Phone Capture records on the phone and falls back to the PC if the phone does not respond.</p>"
            "<p><b>Subtitle font / external subtitles</b>: the “Subtitles” button at the top right burns an external SRT/ASS file with the font you choose. "
            "Field names are on the left and file pickers on the right. External subtitles are separate files and can change font; hard-burned subtitles cannot be edited directly.</p>"
            "<p><b>Editor</b>: media library, three-track timeline, split, crop, colour, text stickers, audio, undo/redo, project save and export in one window. "
            "Shortcuts can be changed under “⌨ Shortcuts” in the toolbar.</p>"
            "<p><b>Exit and background</b>: clicking X sends the app to the tray. Double-click the tray icon to restore it. "
            "To quit completely, right-click the tray icon and choose “Quit and close everything”.</p>"
            "<p style='color:#8b98a8'>Shortcuts: Ctrl+1 Enhance · Ctrl+2 Video Workbench · Ctrl+4 Editor · Ctrl+R reload the web page</p>"
        )
        text = QLabel(help_en if getattr(self, "lang", "en") == "en" else help_zh)
        self.help_text_label = text
        self._help_zh = help_zh
        self._help_en = help_en
        text.setWordWrap(True)
        text.setTextFormat(Qt.RichText)
        text.setStyleSheet("font-size:14px;line-height:160%;")
        hlay.addWidget(text, 0, Qt.AlignTop)
        hlay.addStretch()

        self.stack.addWidget(self.quality_host)
        self.stack.addWidget(self.web_host)
        self.stack.addWidget(self.editor_host)
        self.stack.addWidget(self.help_host)

    def _create_webview(self):
        if not WEBENGINE or self.view is not None:
            return
        self.view = WebView()
        self.view.on_drop = self._quick_drop
        profile = QWebEngineProfile.defaultProfile()
        profile.setPersistentStoragePath(str(self.data_dir / "webview-profile"))
        profile.setCachePath(str(self.data_dir / "webview-cache"))
        profile.setPersistentCookiesPolicy(QWebEngineProfile.ForcePersistentCookies)
        self.view.setPage(QWebEnginePage(profile, self.view))
        # 默认 ScreenCaptureEnabled=False 时 getDisplayMedia 直接 AbortError，
        # 摄像头/麦克风的权限由网页自身处理；这里单独放开桌面共享能力。
        self.view.settings().setAttribute(
            QWebEngineSettings.WebAttribute.ScreenCaptureEnabled, True)
        self.view.page().desktopMediaRequested.connect(self._desktop_media)
        self.view.page().featurePermissionRequested.connect(self._feature_permission)
        self.view.setContextMenuPolicy(Qt.NoContextMenu)
        self.view.setStyleSheet("background:#0f141b;")
        try:
            # 网页内容出现前，QWebEngine 默认会涂白；改成和外壳一致的深色。
            self.view.page().setBackgroundColor(QColor("#0f141b"))
        except Exception:
            pass
        marker = QWebEngineScript()
        marker.setName("vdDesktop")
        marker.setInjectionPoint(QWebEngineScript.DocumentCreation)
        marker.setWorldId(QWebEngineScript.MainWorld)
        marker.setRunsOnSubFrames(True)
        marker.setSourceCode("window.__VD_DESKTOP__=true;")
        self.view.page().scripts().insert(marker)
        self.view.loadFinished.connect(self._web_loaded)
        # 加载完成前先保留深色占位，不把空白 WebView 露给用户；
        # 否则第一次打开或刷新时会有一段白屏等待。
        self.view.setVisible(False)
        self.web_layout.addWidget(self.view, 1)
        theme = "light" if self.theme == "light" else "dark"
        self.view.setUrl(QUrl(f"http://127.0.0.1:{self.port}/?vd_theme={theme}&vd_lang={self.lang}"))
        log(f"webview created on demand theme={theme} lang={self.lang}")

    def _web_state(self, active: bool):
        if not self.view:
            return
        # 切到画质/剪辑页时保留网页任务，不让采集/下载中断；
        # 真正收进托盘时由 _enter_tray_idle() 统一冻结网页，避免后台耗 CPU。
        if not active and self.cfg.get("background", True) and not getattr(self, "_tray_idle", False):
            return
        try:
            state = QWebEnginePage.LifecycleState.Active if active else QWebEnginePage.LifecycleState.Frozen
            self.view.page().setLifecycleState(state)
        except Exception as exc:
            log(f"web lifecycle failed: {exc}")

    def _feature_permission(self, origin, feature):
        """放行桌面采集权限；其余敏感权限（摄像头/麦克风）保持询问默认拒绝。"""
        try:
            page = self.view.page()
            if feature in (
                QWebEnginePage.Feature.DesktopVideoCapture,
                QWebEnginePage.Feature.DesktopAudioVideoCapture,
            ):
                page.setFeaturePermission(
                    origin, feature, QWebEnginePage.PermissionPolicy.PermissionGrantedByUser)
                log(f"featurePermission: granted desktop capture ({feature})")
            else:
                page.setFeaturePermission(
                    origin, feature, QWebEnginePage.PermissionPolicy.PermissionDeniedByUser)
        except Exception as exc:
            log(f"featurePermission failed: {exc}")

    def _desktop_media(self, request):
        """网页录制使用 getDisplayMedia 时，默认共享主屏幕。

        QtWebEngine 不像 Chrome 那样自带选择器；不处理这个请求会直接取消，
        视频采集页就无法录屏。这里选择第一块屏幕，保证录制可用。
        """
        try:
            model = request.screensModel()
            if model is not None and model.rowCount() > 0:
                request.selectScreen(model.index(0, 0))
                log("desktopMedia: shared primary screen")
                return
            log("desktopMedia: no screen source")
            request.cancel()
        except Exception as exc:
            log(f"desktopMedia failed: {exc}")
            try:
                request.cancel()
            except Exception:
                pass

    def _web_loaded(self, ok: bool):
        log(f"web_loaded ok={ok}")
        self._web_ready = bool(ok)
        if not getattr(self, "view", None):
            return
        if not ok:
            self._web_failures += 1
            # 本机服务偶尔会比 WebView 晚一两秒起来；先自动重试一次，
            # 期间继续显示深色加载提示，不把浏览器错误页/白屏露出来。
            if self._web_failures <= 1:
                self.badge.setText("● 正在连接本机服务")
                self.view.setVisible(False)
                self.web_placeholder.setText(
                    "正在连接本机服务并加载视频工作台…\n\n"
                    "服务刚启动时可能需要几秒，完成后会自动进入。"
                )
                self.web_placeholder.setVisible(True)
                QTimer.singleShot(1500, self._retry_web_load)
                return
            self.badge.setText("● 网页加载失败")
            self.view.setVisible(False)
            self.web_placeholder.setText(
                "视频工作台没有加载成功。\n\n"
                "本机服务可能还在启动，或端口被占用。\n"
                "可以点左侧「视频工作台」重试，或点「在浏览器打开」查看错误信息。"
            )
            self.web_placeholder.setVisible(True)
        else:
            self._web_failures = 0
            self.badge.setText("● 本机服务已连接")
            self.web_placeholder.setVisible(False)
            self.view.setVisible(True)
            self._sync_web_theme()
            self._deliver_drop()
            if self._pending_web_action:
                action, self._pending_web_action = self._pending_web_action, None
                QTimer.singleShot(300, lambda: self._run_web_action(action))

    def _retry_web_load(self):
        if not getattr(self, "view", None) or self._web_ready:
            return
        self.view.reload()

    def _run_web_action(self, action: str):
        if not self.view or not self._web_ready:
            self._pending_web_action = action
            return
        # Internal translation was removed; the external studio owns that workflow now.

    # ---------------------------------------------------------------- 切换
    def _set_nav(self, which: str):
        for b, key in ((self.nav_quality, "quality"), (self.nav_web, "web"),
                       (self.nav_editor, "editor"), (self.nav_help, "help")):
            b.setChecked(key == which)

    def _leave_editor(self):
        if getattr(self, "editor", None) is not None:
            self.editor.deactivate()

    def show_quality(self, *_):
        self._leave_editor()
        self.stack.setCurrentIndex(0)
        self._set_nav("quality")
        self.title.setText("画质增强")
        self.subtitle.setText("图片 / 动图 / 视频 · 超分 · 插帧 · 全离线")
        self._web_state(False)

    def _quick_drop(self, paths):
        """Open a video/image dropped on any page in the quick tool."""
        if not paths:
            return
        self._pending_drop = paths[0]
        self.show_web()
        self._deliver_drop()

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):
        paths = [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
        if paths:
            event.acceptProposedAction()
            self._quick_drop(paths)
        else:
            super().dropEvent(event)

    def _deliver_drop(self):
        path = getattr(self, '_pending_drop', None)
        if not path or not self.view or not self._web_ready:
            return
        self._pending_drop = None
        script = "window.VDQuickDrop && window.VDQuickDrop(%s)" % json.dumps(path)
        self.view.page().runJavaScript(script)

    def show_web(self, *_):
        self._leave_editor()
        self.stack.setCurrentIndex(1)
        self._set_nav("web")
        self.title.setText("视频工作台")
        self.subtitle.setText("采集 · 抽帧 · AI 资料包 · 字幕长图 · 素材库 · 直播录播")
        self._pending_web_action = None
        self._create_webview()
        self._web_state(True)

    def _create_editor_page(self):
        if self.editor is not None or not hasattr(self, "editor_host"):
            return
        self.editor_placeholder.setText(
            "正在打开剪辑工作台…\n\n首次加载要几秒；加载完成前会一直显示这个深色占位。"
        )
        self.editor_placeholder.setVisible(True)
        QApplication.processEvents()
        try:
            from desktop.editor_page import EditorPage
            ffmpeg = self.engines / "ffmpeg" / "ffmpeg.exe"
            ffprobe = self.engines / "ffmpeg" / "ffprobe.exe"
            self.editor = EditorPage(ffmpeg, ffprobe, self.data_dir, self.editor_host)
            self.editor_host.layout().addWidget(self.editor, 1)
            self.editor_placeholder.setVisible(False)
            log("editor page created on demand")
        except Exception as exc:
            log(f"editor page failed: {exc}")
            self.editor = None
            self.editor_placeholder.setText(
                f"剪辑页加载失败：{exc}\n\n请检查 ffmpeg 目录：{self.engines / 'ffmpeg'}"
            )

    def show_editor(self, *_):
        self._web_state(False)
        self.stack.setCurrentIndex(2)
        self._set_nav("editor")
        self.title.setText("剪辑工作台")
        self.subtitle.setText("分割 · 裁切 · 三轨时间线 · 快捷键 · ffmpeg 导出")
        self._create_editor_page()
        if getattr(self, "editor", None) is not None:
            self.editor.activate()

    def show_help(self, *_):
        self._leave_editor()
        self.stack.setCurrentIndex(3)
        self._set_nav("help")
        self.title.setText("使用说明")
        self.subtitle.setText("一个窗口里的两套能力")
        self._web_state(False)

    def _preview_media(self, path: str = "", parent=None):
        dlg = MediaPreviewDialog(path, self)
        dlg.exec()

    def _refresh_web(self):
        self._web_failures = 0
        if self.view:
            self._web_ready = False
            self.view.setVisible(False)
            self.web_placeholder.setText("正在重新加载视频工作台…\n\n加载完成后会自动进入，不用反复点击。")
            self.web_placeholder.setVisible(True)
            self.view.reload()

    def open_settings(self):
        AppSettingsDialog(self, self).exec()

    def ensure_shortcut(self, force: bool = False) -> tuple[bool, str]:
        ok, msg = create_desktop_shortcut(force=force)
        log(f"desktop shortcut ok={ok} force={force}: {msg}")
        return ok, msg

    def open_maintenance(self):
        MaintenanceDialog(self, self).exec()

    # ---------------------------------------------------------------- 托盘
    def _build_tray(self):
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        icon = QIcon(str(ROOT / "desktop" / "quality" / "app.ico"))
        self.tray = QSystemTrayIcon(icon, self)
        menu = QMenu()
        act_show = menu.addAction("显示主窗口")
        act_show.triggered.connect(self.restore_from_tray)
        act_q = menu.addAction("画质增强")
        act_q.triggered.connect(lambda: (self.restore_from_tray(), self.show_quality()))
        act_w = menu.addAction("视频工作台")
        act_w.triggered.connect(lambda: (self.restore_from_tray(), self.show_web()))
        act_e = menu.addAction("剪辑工作台")
        act_e.triggered.connect(lambda: (self.restore_from_tray(), self.show_editor()))
        menu.addSeparator()
        act_quit = menu.addAction("退出并关闭全部")
        act_quit.triggered.connect(self.quit_app)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_click)
        self.tray.show()

    def _tray_click(self, reason):
        if reason == QSystemTrayIcon.DoubleClick:
            self.restore_from_tray()

    def restore_from_tray(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self._resume_from_tray()

    def _enter_tray_idle(self):
        """关闭窗口后只留一个托盘图标：停预览、停持续读取、把网页冻结。
        不杀死正在跑的任务，但会暂停队列；恢复窗口时自动继续，避免后台偷偷吃 CPU/显卡。
        """
        self._tray_idle = True
        try:
            if getattr(self, "view", None) is not None:
                self.view.page().setLifecycleState(QWebEnginePage.LifecycleState.Frozen)
        except Exception:
            pass
        if getattr(self, "quality", None) is not None:
            try:
                self.quality.suspend_for_background()
            except Exception:
                pass
        if getattr(self, "editor", None) is not None:
            try:
                self.editor.deactivate()
            except Exception:
                pass

    def _resume_from_tray(self):
        self._tray_idle = False
        try:
            if getattr(self, "view", None) is not None:
                self.view.page().setLifecycleState(QWebEnginePage.LifecycleState.Active)
        except Exception:
            pass
        if getattr(self, "quality", None) is not None:
            try:
                self.quality.resume_from_background()
            except Exception:
                pass
        if getattr(self, "editor", None) is not None and self.stack.currentIndex() == 2:
            try:
                self.editor.activate()
            except Exception:
                pass

    # ---------------------------------------------------------------- 生命周期
    def attach_server(self, thread: ServerThread):
        self.server_thread = thread

    def quit_app(self):
        log("quit_app called")
        if not self._exit_cleanup_done:
            self._exit_cleanup_done = True
            _maybe_auto_clean(self, "exit")
        if getattr(self, "editor", None) is not None:
            try:
                self.editor.shutdown()
            except Exception:
                pass
        if self.quality is not None:
            try:
                if getattr(self.quality.cfg, "get", None) and self.quality.cfg.get("remember_size"):
                    self.quality.cfg["win_w"] = self.quality.width()
                    self.quality.cfg["win_h"] = self.quality.height()
                self.quality._save_queue()
                self.quality.shutdown()
                self.studio_app.save_cfg(self.quality.cfg)
            except Exception:
                pass
        if self.server_thread is not None:
            self.server_thread.stop()
        if self.tray is not None:
            self.tray.hide()
        QApplication.quit()

    def closeEvent(self, e):
        log(f"closeEvent visible={self.isVisible()} tray={self.tray is not None}")
        if self.cfg.get("remember_size", True):
            self.cfg["win_w"] = self.width()
            self.cfg["win_h"] = self.height()
        self.save_cfg()
        if (self.cfg.get("background", True) or self.cfg.get("close_tray")) and self.tray is not None:
            e.ignore()
            self._enter_tray_idle()
            self.hide()
            self.tray.showMessage(
                APP_NAME,
                "已转入后台待机：预览已暂停，不占用显卡/CPU；双击托盘恢复。\n"
                "要彻底关闭，右键托盘图标选「退出并关闭全部」。",
            )
            return
        self.quit_app()
        e.accept()


def main():
    log(f"start frozen={getattr(sys, 'frozen', False)} root={ROOT} external={EXTERNAL_ROOT}")
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.aboutToQuit.connect(lambda: log("aboutToQuit"))
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(ORG)
    app.setApplicationVersion(APP_VERSION)
    icon = ROOT / "desktop" / "quality" / "app.ico"
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))
    app.setStyleSheet(SHELL_QSS)
    i18n.install(app)

    # 单实例：同一台机器只允许一个桌面版，避免两个服务抢 jobs.json。
    # 用命名互斥体而不是锁文件：崩溃/断电后不会留下带旧 PID 的死锁。
    if not _acquire_single_instance():
        if not _notify_existing_instance():
            QMessageBox.information(None, APP_NAME, "桌面版已经在运行，请在任务栏或托盘里切换窗口。")
        return 0

    data_dir, note = choose_data_dir(EXTERNAL_ROOT)
    os.environ["VIDEO_DESK_DATA"] = str(data_dir)
    os.environ.setdefault("VIDEO_DESK_APP_ROOT", str(ROOT))
    # 打包后 ROOT 是 _internal；默认输出必须指向 exe 旁边的 output/。
    os.environ.setdefault("VIDEO_DESK_EXTERNAL_ROOT", str(EXTERNAL_ROOT))
    os.environ.setdefault("VIDEO_DESK_DEFAULT_OUTPUT", str(EXTERNAL_ROOT / "output"))
    os.environ.setdefault("QUALITY_ENGINES", str(EXTERNAL_ROOT / "engines"))
    os.environ.setdefault("QUALITY_CFG_DIR", str(data_dir / "quality-studio"))

    port = free_port()
    # 先把原生窗口和画质页显示出来，再去加载/启动本机服务。
    # 打包版冷启动时导入 app.py 可能要几秒，不能让用户先对着一张空白等。
    win = MainWindow(port, data_dir, EXTERNAL_ROOT / "engines", note)
    if bool(win.cfg.get("auto_shortcut", True)):
        ok, msg = win.ensure_shortcut(False)
        log(f"auto shortcut: {msg}")
    _start_restore_server(win)
    win.show()
    win.fit_to_screen()
    QApplication.processEvents()
    # 自动清理放在窗口显示后，避免旧缓存很大时让用户对着空白等。
    QTimer.singleShot(500, lambda: _maybe_auto_clean(win, "startup"))

    thread = None
    try:
        import app as server_app
        thread = ServerThread(server_app.app, port)
        thread.start()
        win.attach_server(thread)
    except Exception as exc:
        log(f"server start failed: {exc}")
        msg = str(exc)
        QTimer.singleShot(
            0, lambda m=msg: QMessageBox.critical(None, APP_NAME, f"后台服务加载失败：\n{m}")
        )

    code = app.exec()
    try:
        if thread is not None:
            thread.stop()
            thread.join(timeout=6)
    except Exception:
        pass
    return code


if __name__ == "__main__":
    sys.exit(main())

