"""PyInstaller 入口：桌面主窗口 + 无界面画质工作进程。"""
from __future__ import annotations

import json
import multiprocessing
import os
import sys
from pathlib import Path

# Must run before any import that touches platform.machine(): some Windows
# configurations block indefinitely in CPython's optional WMI backend.
try:
    if os.name == "nt":
        import platform as _platform

        class _DisabledWmi:
            @staticmethod
            def exec_query(*args, **kwargs):
                raise OSError("WMI disabled")

        _platform._wmi = _DisabledWmi()
except Exception:
    pass

HEADLESS = "--headless" in sys.argv


def _app_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parents[1]


def _version() -> str:
    try:
        return str(json.loads((_app_root() / "version.json").read_text("utf-8"))["version"])
    except Exception:
        return "3.4.0"


def _usage() -> str:
    return (
        f"LumaDesk Studio {_version()}\n"
        "\n"
        "Usage:\n"
        "  LumaDeskStudio.exe                    Open the desktop workbench\n"
        "  LumaDeskStudio.exe --help             Show this help\n"
        "  LumaDeskStudio.exe --version          Show the version\n"
        "  LumaDeskStudio-cli.exe --headless <job.json>\n"
        "                                        Run a headless quality job (called internally)\n"
    )


def _fail(message: str) -> int:
    print(message, file=sys.stderr, flush=True)
    return 2


if __name__ == "__main__":
    multiprocessing.freeze_support()
    if not getattr(sys, "frozen", False):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

    # 打包后的 CLI 是 console=True，sys.stdout 存在时不会走原来的 fdopen 分支，
    # 于是中文会按 Windows 控制台代码页（GBK）输出，父进程按 UTF-8 读就乱码。
    # 这里在打印任何事件之前统一改成 UTF-8。
    for _name in ("stdout", "stderr"):
        stream = getattr(sys, _name, None)
        if stream is None:
            continue
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    if getattr(sys, "frozen", False) and (sys.stdout is None or sys.stderr is None):
        if HEADLESS:
            # headless 由网页端用 stdout=PIPE 启动，必须把真实的管道接回来；
            # PyInstaller 的 windowed 模式默认把 sys.stdout 置空。
            for fd, name in ((1, "stdout"), (2, "stderr")):
                try:
                    setattr(sys, name, os.fdopen(fd, "w", encoding="utf-8", buffering=1, closefd=False))
                except Exception:
                    pass
        if sys.stdout is None or sys.stderr is None:
            log_dir = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "VideoDesk"
            log_dir.mkdir(parents=True, exist_ok=True)
            log_path = log_dir / "studio-desktop-console.log"
            # Keep one previous file: append-only logs grow for the life of the
            # install and nobody prunes them (issue 36). Rotation happens before
            # the handle is opened so the current file is never truncated.
            try:
                if log_path.is_file() and log_path.stat().st_size > 20 * 1024 * 1024:
                    os.replace(log_path, log_dir / "studio-desktop-console.log.1")
            except OSError:
                pass
            fh = open(log_path, "a", encoding="utf-8", buffering=1)
            if sys.stdout is None:
                sys.stdout = fh
            if sys.stderr is None:
                sys.stderr = fh

    # 帮助/版本必须在 GUI 分支之前处理；否则 windowed 主程序会把 --help
    # 当成普通启动，用户看起来就是“没有任何帮助文本”。
    args = sys.argv[1:]
    if args and args[0] in ("--help", "-h", "/?"):
        print(_usage(), flush=True)
        sys.exit(0)
    if args and args[0] in ("--version", "-V", "-v"):
        print(_version(), flush=True)
        sys.exit(0)

    # 桌面包同时充当“无界面画质工作进程”：
    # 网页端调用 LumaDeskStudio.exe --headless job.json，就只跑批处理，不再开窗口。
    if HEADLESS:
        idx = sys.argv.index("--headless")
        payload = sys.argv[idx + 1] if len(sys.argv) > idx + 1 else ""
        if not payload:
            sys.exit(_fail("--headless requires a job.json path\n\n" + _usage()))
        path = Path(payload)
        if not path.is_file():
            sys.exit(_fail(f"--headless job file not found: {path}"))
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            sys.exit(_fail(f"--headless job file is not valid JSON: {path}\n{exc}"))
        if not isinstance(data, dict):
            sys.exit(_fail(f"--headless job file must have a JSON object at the top level: {path}"))
        from desktop.quality.studio_app import run_headless
        try:
            sys.exit(run_headless(str(path)))
        except Exception as exc:  # 不让 PyInstaller 裸 traceback 暴露给网页端
            sys.exit(_fail(f"Quality job failed: {exc}"))

    if args and args[0].startswith("-") and args[0] != "--headless":
        sys.exit(_fail(f"Unknown argument: {args[0]}\n\n" + _usage()))

    from desktop.main import main
    sys.exit(main())

