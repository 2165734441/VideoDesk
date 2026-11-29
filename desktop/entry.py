"""PyInstaller 入口：桌面主窗口 + 无界面画质工作进程。"""
from __future__ import annotations

import multiprocessing
import os
import sys
from pathlib import Path

HEADLESS = "--headless" in sys.argv

if __name__ == "__main__":
    multiprocessing.freeze_support()
    if not getattr(sys, "frozen", False):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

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
            fh = open(log_dir / "studio-desktop-console.log", "a", encoding="utf-8", buffering=1)
            if sys.stdout is None:
                sys.stdout = fh
            if sys.stderr is None:
                sys.stderr = fh

    # 桌面包同时充当“无界面画质工作进程”：
    # 网页端调用 映格画质工作室.exe --headless job.json，就只跑批处理，不再开窗口。
    if HEADLESS:
        idx = sys.argv.index("--headless")
        payload = sys.argv[idx + 1] if len(sys.argv) > idx + 1 else ""
        from desktop.quality.studio_app import run_headless
        sys.exit(run_headless(payload))

    from desktop.main import main
    sys.exit(main())
