"""由主程序托管的 MCP 子进程生命周期。

- 主程序启动时，如果 3939 没被占用，就拉起 `mcp/server.py`；
- 主程序退出时终止自己拉起的子进程，端口随之关闭；
- 如果外部已经先启动了 MCP（例如 start-mcp.cmd），这里不重复拉起。
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("VIDEO_DESK_DATA") or (ROOT / ".local"))
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_LOCK = threading.RLock()
_proc: subprocess.Popen | None = None
_log_handle = None
_wrote_endpoint = False


def _enabled() -> bool:
    return os.environ.get("VIDEO_DESK_DISABLE_MCP", "") not in ("1", "true", "yes")


def _port_open(port: int, timeout: float = 0.35) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


def _pick_port(preferred: int) -> int | None:
    for port in [preferred] + [p for p in range(preferred + 1, preferred + 20)]:
        if not _port_open(port):
            return port
    return None


def _write_endpoint(base_url: str, token: str, mcp_port: int) -> Path:
    path = DATA / "mcp-endpoint.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps({
        "base_url": base_url,
        "token": token,
        "mcp_port": mcp_port,
        "pid": os.getpid(),
        "updated": __import__("time").time(),
    }, ensure_ascii=False), encoding="utf-8")
    os.replace(temp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    if os.name == "nt":
        try:
            user = os.environ.get("USERNAME") or ""
            if user:
                subprocess.run(
                    ["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:R,W"],
                    capture_output=True, creationflags=CREATE_NO_WINDOW, timeout=10,
                )
        except Exception:
            pass
    return path


def start(app_token: str, app_port: int) -> None:
    """尽力启动 MCP；失败只写日志，绝不影响主程序。"""
    global _proc, _log_handle, _wrote_endpoint
    if not _enabled():
        return
    with _LOCK:
        if _proc is not None and _proc.poll() is None:
            return
        port = int(os.environ.get("MCP_PORT", "3939"))
        if _port_open(port):
            picked = _pick_port(port)
            if picked is None:
                return
            port = picked
        base_url = f"http://127.0.0.1:{app_port}"
        _write_endpoint(base_url, app_token, port)
        _wrote_endpoint = True
        if getattr(sys, "frozen", False):
            return  # 打包版没有可直接执行的 .py；由外部 start-mcp 或后续内置入口负责
        script = ROOT / "mcp" / "server.py"
        if not script.is_file():
            return
        env = os.environ.copy()
        env["VIDEODESK_URL"] = base_url
        env["VIDEODESK_TOKEN"] = app_token
        env["VIDEO_DESK_DATA"] = str(DATA)
        env["MCP_PORT"] = str(port)
        DATA.mkdir(parents=True, exist_ok=True)
        # 测试会用临时 VIDEO_DESK_DATA；若把子进程日志写进临时目录，Windows 上
        # 子进程退出前会占住文件，导致 TemporaryDirectory 清理失败。正常运行时
        # 仍写到 .local/mcp-server.log，临时数据目录下直接丢弃日志。
        try:
            persistent_data = DATA.resolve() == (ROOT / ".local").resolve()
        except OSError:
            persistent_data = False
        if persistent_data:
            _log_handle = (DATA / "mcp-server.log").open("ab", buffering=0)
            child_stdout = _log_handle
        else:
            _log_handle = None
            child_stdout = subprocess.DEVNULL
        _proc = subprocess.Popen(
            [sys.executable, str(script), "--port", str(port), "--parent-pid", str(os.getpid())],
            cwd=str(ROOT), env=env, stdin=subprocess.DEVNULL,
            stdout=child_stdout, stderr=child_stdout,
            creationflags=CREATE_NO_WINDOW,
        )


def stop() -> None:
    """关闭主程序拉起的 MCP 子进程；不动外部启动的实例。"""
    global _proc, _log_handle, _wrote_endpoint
    with _LOCK:
        proc, _proc = _proc, None
        wrote_endpoint, _wrote_endpoint = _wrote_endpoint, False
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        if _log_handle is not None:
            try:
                _log_handle.close()
            except Exception:
                pass
            _log_handle = None
        # 只清理自己写的端点文件；外部 MCP 仍可用自己的环境变量。
        if wrote_endpoint:
            try:
                (DATA / "mcp-endpoint.json").unlink(missing_ok=True)
            except OSError:
                pass
