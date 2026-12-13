#!/usr/bin/env python3
"""LumaDesk Studio 的本地 MCP 服务端（Streamable HTTP / JSON-RPC 2.0）。

只依赖 Python 标准库，默认监听 127.0.0.1:3939，协议版本 2025-06-18。
工具全部是只读查询，通过主程序的 HTTP API 读取同一份任务状态，不另建业务状态。
"""
from __future__ import annotations

import argparse
import hmac
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib import error as urlerror
from urllib import request as urlrequest
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("VIDEO_DESK_DATA") or (ROOT / ".local"))
PROTOCOL_VERSION = "2025-06-18"
SERVER_NAME = "lumadesk-studio-mcp"
SERVER_VERSION = "1.0.0"
MAX_BODY = 1024 * 1024
TOOL_TIMEOUT = 30
MAX_CONCURRENCY = 8
SESSION_TTL = 24 * 3600
TOKEN_MIN_BYTES = 32
HOST = "127.0.0.1"

SESSIONS: dict[str, float] = {}
SESSIONS_LOCK = threading.RLock()
TOOL_SEM = threading.BoundedSemaphore(MAX_CONCURRENCY)
EXECUTOR = ThreadPoolExecutor(max_workers=MAX_CONCURRENCY, thread_name_prefix="mcp-tool")
ORIGIN_RE = re.compile(r"^http://(127\.0\.0\.1|localhost)(:\d+)?$")
JOB_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class ToolArgumentError(Exception):
    """参数不符合工具 schema。"""


class ToolBusinessError(Exception):
    """业务层明确失败，例如任务不存在、主程序未运行。"""


class AppUnavailable(ToolBusinessError):
    pass


def _now() -> float:
    return time.time()


def _mask(token: str) -> str:
    if not token:
        return "<empty>"
    return token[:4] + "…" + token[-4:]


def _log(message: str) -> None:
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        sys.stderr.write(f"[{stamp}] {message}\n")
        sys.stderr.flush()
    except Exception:
        pass


def _harden_acl(path: Path) -> None:
    """Windows 下尽量把 token 文件权限收紧到当前用户；失败不影响启动。"""
    if os.name != "nt":
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return
    try:
        user = os.environ.get("USERNAME") or ""
        if not user:
            return
        subprocess.run(
            ["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:R,W"],
            capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            timeout=10,
        )
    except Exception:
        pass


def token_path() -> Path:
    raw = os.environ.get("MCP_TOKEN_FILE") or (DATA / "mcp-token.txt")
    return Path(raw).expanduser()


def load_token() -> str:
    env_token = (os.environ.get("MCP_TOKEN") or "").strip()
    if env_token:
        if len(env_token) < TOKEN_MIN_BYTES:
            raise SystemExit("MCP_TOKEN 至少需要 32 字节随机值")
        return env_token
    path = token_path()
    try:
        if path.is_file():
            saved = path.read_text("utf-8").strip()
            if len(saved) >= TOKEN_MIN_BYTES:
                return saved
    except OSError:
        pass
    token = secrets.token_hex(32)  # 64 个十六进制字符 = 32 字节随机
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(token + "\n", encoding="utf-8")
    _harden_acl(path)
    _log(f"已生成 MCP token：{_mask(token)}，文件 {path}")
    return token


def _read_endpoint() -> tuple[str, str]:
    env_url = (os.environ.get("VIDEODESK_URL") or "").strip()
    env_token = (os.environ.get("VIDEODESK_TOKEN") or "").strip()
    if env_url and env_token:
        return env_url.rstrip("/"), env_token
    path = DATA / "mcp-endpoint.json"
    try:
        data = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        raise AppUnavailable(
            "LumaDesk 主程序未运行：找不到 .local/mcp-endpoint.json。"
            "请先启动 LumaDesk Studio，再调用这个工具。"
        ) from None
    base = str(data.get("base_url") or "").strip().rstrip("/")
    token = str(data.get("token") or "").strip()
    if not base or not token:
        raise AppUnavailable("LumaDesk 主程序端点文件不完整，请重启软件。")
    return base, token


def app_request(method: str, path: str, payload: dict | None = None) -> dict:
    base, token = _read_endpoint()
    body = None
    headers = {"x-app-token": token, "Accept": "application/json"}
    if payload is not None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urlrequest.Request(base + path, data=body, headers=headers, method=method)
    try:
        with urlrequest.urlopen(request, timeout=60) as response:
            raw = response.read(2 * 1024 * 1024)
    except urlerror.HTTPError as exc:
        raw = exc.read(4096) or b""
        try:
            detail = json.loads(raw.decode("utf-8")).get("detail")
        except (UnicodeDecodeError, ValueError, AttributeError):
            detail = ""
        if exc.code in (401, 403):
            raise AppUnavailable("LumaDesk 拒绝了 MCP 的本地令牌，请重启软件后再试。") from None
        if exc.code == 404:
            raise ToolBusinessError("主程序里找不到这个任务或接口。") from None
        raise ToolBusinessError(f"主程序返回 HTTP {exc.code}：{detail or '请求失败'}") from None
    except (urlerror.URLError, TimeoutError, OSError) as exc:
        raise AppUnavailable(f"连不上 LumaDesk 主程序：{exc}") from None
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError:
        raise ToolBusinessError("主程序返回的不是 JSON") from None
    if not isinstance(data, dict):
        raise ToolBusinessError("主程序返回格式不正确")
    if data.get("detail") and method != "GET":
        raise ToolBusinessError(str(data["detail"])[:500])
    return data


def app_get(path: str) -> dict:
    return app_request("GET", path)


def _text(value) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, indent=2)


def _tool_ok(value) -> dict:
    text = _text(value)
    if len(text) > 90_000:
        text = text[:90_000] + "\n…（结果过长，已截断）"
    return {"content": [{"type": "text", "text": text}], "isError": False}


def _tool_error(message: str) -> dict:
    return {"content": [{"type": "text", "text": message}], "isError": True}


def _job_summary(job: dict) -> dict:
    keys = ("id", "kind", "title", "status", "message", "progress", "created",
            "updated", "directory", "source", "error", "eta")
    out = {key: job.get(key) for key in keys if key in job}
    detail = job.get("progress_detail")
    if isinstance(detail, dict):
        out["stage"] = detail.get("stage")
        out["files"] = detail.get("files")
    files = job.get("files")
    if isinstance(files, list):
        out["files"] = [item.get("name") or item.get("path") for item in files if isinstance(item, dict)]
    return out


def _count_by(items: list[dict], key: str) -> dict:
    counts: dict[str, int] = {}
    for item in items:
        value = str(item.get(key) or "unknown")
        counts[value] = counts.get(value, 0) + 1
    return counts


def tool_ping(args: dict):
    if args:
        raise ToolArgumentError("ping 不接受参数")
    return "pong"


def tool_get_status(args: dict):
    if args:
        raise ToolArgumentError("lumadesk_get_status 不接受参数")
    state = app_get("/api/state")
    state.pop("token", None)  # 绝不能把主程序会话令牌透给外部客户端
    jobs = [job for job in (state.get("jobs") or []) if isinstance(job, dict)]
    running = [job for job in jobs if job.get("status") in ("running", "queued", "waiting_source")]
    runtime = state.get("runtime") or {}
    queue = {}
    download_workers = None
    try:
        queue = app_get("/api/download-center/state")
        download_workers = queue.get("download_workers")
    except ToolBusinessError:
        pass
    summary = {
        "application": state.get("application"),
        "version": state.get("version"),
        "mode": runtime.get("mode"),
        "degraded": runtime.get("degraded"),
        "output": (state.get("settings") or {}).get("output"),
        "jobs_total": len(jobs),
        "jobs_by_status": _count_by(jobs, "status"),
        "active_jobs": [_job_summary(job) for job in running[:10]],
        "download_workers": download_workers,
        "download_jobs_by_status": _count_by(
            [job for job in (queue.get("jobs") or []) if isinstance(job, dict)], "status"),
        "ffmpeg": bool(state.get("ffmpeg")),
        "engines": state.get("engines") or {},
    }
    return summary


def _limit_arg(args: dict, default: int = 10) -> int:
    raw = args.get("limit", default)
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ToolArgumentError("limit 必须是 1-50 的整数")
    if not 1 <= raw <= 50:
        raise ToolArgumentError("limit 必须在 1-50 之间")
    return raw


def tool_list_jobs(args: dict):
    allowed = {"limit", "kind"}
    extra = set(args) - allowed
    if extra:
        raise ToolArgumentError("不支持的参数：" + "、".join(sorted(extra)))
    limit = _limit_arg(args)
    kind = args.get("kind", "all")
    if kind not in ("all", "download", "analysis", "subtitle", "library", "quality"):
        raise ToolArgumentError("kind 只能是 all/download/analysis/subtitle/library/quality")
    state = app_get("/api/state")
    state.pop("token", None)
    jobs = [job for job in (state.get("jobs") or []) if isinstance(job, dict)]
    if kind != "all":
        jobs = [job for job in jobs if job.get("kind") == kind]
    jobs.sort(key=lambda job: float(job.get("created") or 0), reverse=True)
    return {
        "total": len(jobs),
        "returned": min(limit, len(jobs)),
        "jobs": [_job_summary(job) for job in jobs[:limit]],
    }


def tool_get_job(args: dict):
    allowed = {"job_id"}
    extra = set(args) - allowed
    if extra:
        raise ToolArgumentError("不支持的参数：" + "、".join(sorted(extra)))
    job_id = args.get("job_id")
    if not isinstance(job_id, str) or not JOB_ID_RE.match(job_id):
        raise ToolArgumentError("job_id 必须是 1-64 位字母、数字、下划线或短横线")
    job = app_get(f"/api/jobs/{job_id}/status")
    if isinstance(job, dict):
        job.pop("token", None)
    return _job_summary(job) if isinstance(job, dict) else job


def tool_get_download_queue(args: dict):
    if args:
        raise ToolArgumentError("lumadesk_get_download_queue 不接受参数")
    data = app_get("/api/download-center/state")
    jobs = [job for job in (data.get("jobs") or []) if isinstance(job, dict)]
    jobs.sort(key=lambda job: float(job.get("created") or 0), reverse=True)
    return {
        "download_workers": data.get("download_workers"),
        "jobs_by_status": _count_by(jobs, "status"),
        "jobs": [_job_summary(job) for job in jobs[:20]],
    }


def _urls_arg(args: dict) -> list[str]:
    raw = args.get("urls")
    if not isinstance(raw, list) or not raw:
        raise ToolArgumentError("urls 必须是非空数组")
    if len(raw) > 10:
        raise ToolArgumentError("一次最多 10 条链接")
    urls = []
    for value in raw:
        if not isinstance(value, str) or not 8 <= len(value.strip()) <= 2048:
            raise ToolArgumentError("urls 里只能是 8-2048 字符的链接")
        value = value.strip()
        parsed = urlparse(value)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ToolArgumentError("只支持 http/https 视频链接")
        urls.append(value)
    return urls


def _int_arg(args: dict, key: str, default: int, low: int, high: int) -> int:
    raw = args.get(key, default)
    if isinstance(raw, bool) or not isinstance(raw, int) or not low <= raw <= high:
        raise ToolArgumentError(f"{key} 必须是 {low}-{high} 的整数")
    return raw


def tool_download_urls(args: dict):
    allowed = {"urls", "max_height", "codec", "connections", "all_episodes", "audio_only"}
    extra = set(args) - allowed
    if extra:
        raise ToolArgumentError("不支持的参数：" + "、".join(sorted(extra)))
    urls = _urls_arg(args)
    max_height = _int_arg(args, "max_height", 0, 0, 4320)
    connections = _int_arg(args, "connections", 8, 1, 16)
    codec = args.get("codec", "")
    if codec not in ("", "H.264", "H.265", "AV1"):
        raise ToolArgumentError("codec 只能是空字符串、H.264、H.265 或 AV1")
    all_episodes = args.get("all_episodes", False)
    audio_only = args.get("audio_only", False)
    if not isinstance(all_episodes, bool) or not isinstance(audio_only, bool):
        raise ToolArgumentError("all_episodes 和 audio_only 必须是布尔值")

    resolved = app_request("POST", "/api/download-center/resolve",
                           {"urls": urls, "login": True, "cookie_id": "", "max_items": 500})
    results = [item for item in (resolved.get("results") or []) if isinstance(item, dict)]
    items = []
    warnings = []
    titles = []
    for result in results:
        if not result.get("ok"):
            warnings.append(f"{result.get('url') or '链接'}：{result.get('error') or '解析失败'}")
            continue
        episodes = [ep for ep in (result.get("episodes") or []) if isinstance(ep, dict) and ep.get("url")]
        if not episodes:
            warnings.append(f"{result.get('title') or result.get('url')}：没有可用分集")
            continue
        if not all_episodes:
            episodes = episodes[:1]
        titles.append(result.get("title") or "视频")
        for episode in episodes:
            items.append({
                "url": str(episode.get("url")),
                "title": str(episode.get("title") or result.get("title") or "视频"),
                "platform": str(result.get("platform") or ""),
                "bvid": str(episode.get("bvid") or ""),
                "aid": int(episode.get("aid") or 0),
                "cid": int(episode.get("cid") or 0),
                "index": int(episode.get("index") or 0),
                "duration": float(episode.get("duration") or 0),
                "size": int(episode.get("size") or 0),
                "thumbnail": str(result.get("thumbnail") or ""),
            })
    if not items:
        raise ToolBusinessError("没有解析到可下载的视频。" + ("；".join(warnings) if warnings else ""))
    if len(items) > 50:
        raise ToolBusinessError(f"一次解析出 {len(items)} 个视频，超过 50 个；请关闭 all_episodes 或分批处理。")

    started = app_request("POST", "/api/download-center/start", {
        "items": items,
        "output": "",
        "login": True,
        "cookie_id": "",
        "max_height": max_height,
        "codec": codec,
        "connections": connections,
        "content": {
            "video": not audio_only, "audio": bool(audio_only), "mute": False,
            "danmaku": False, "comments": False, "cover": False,
            "subtitles": "off", "audio_format": "m4a", "comments_limit": 100,
        },
        "batch_title": titles[0] if titles else "",
    })
    return {
        "batch_id": started.get("batch_id"),
        "count": started.get("count") or len(started.get("ids") or []),
        "ids": started.get("ids") or [],
        "titles": titles,
        "items": [{"title": item["title"], "url": item["url"]} for item in items[:20]],
        "warnings": warnings,
        "note": "任务已加入下载队列，可用 lumadesk_list_jobs 或 lumadesk_get_download_queue 查看进度。",
    }


def tool_cancel_job(args: dict):
    allowed = {"job_id"}
    extra = set(args) - allowed
    if extra:
        raise ToolArgumentError("不支持的参数：" + "、".join(sorted(extra)))
    job_id = args.get("job_id")
    if not isinstance(job_id, str) or not JOB_ID_RE.match(job_id):
        raise ToolArgumentError("job_id 必须是 1-64 位字母、数字、下划线或短横线")
    result = app_request("POST", f"/api/jobs/{job_id}/cancel", {})
    return {"job_id": job_id, "result": result, "note": "取消是异步的，稍后用 lumadesk_get_job 确认最终状态。"}


def tool_get_quality(args: dict):
    if args:
        raise ToolArgumentError("lumadesk_get_quality 不接受参数")
    status = app_get("/api/quality/status")
    try:
        jobs = app_get("/api/quality/jobs")
    except ToolBusinessError:
        jobs = []
    if isinstance(jobs, dict):
        jobs = jobs.get("jobs") or []
    if not isinstance(jobs, list):
        jobs = []
    return {
        "status": status,
        "jobs_total": len(jobs),
        "recent_jobs": [_job_summary(job) for job in jobs[:10] if isinstance(job, dict)],
    }


TOOLS = [
    {
        "name": "ping",
        "description": "健康检查。无参数，返回 pong。",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "lumadesk_get_status",
        "description": (
            "读取 LumaDesk Studio 的整体状态：版本、运行模式、默认输出目录、"
            "任务总数与状态分布、正在运行的任务、下载并发数。只读，无副作用。"
        ),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "lumadesk_list_jobs",
        "description": (
            "列出最近的任务（下载、分析、字幕、素材库等），按创建时间倒序。"
            "用于回答“现在有哪些任务/刚才那条下载好了吗”。只读，无副作用。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "minimum": 1, "maximum": 50,
                          "description": "最多返回多少条，默认 10"},
                "kind": {"type": "string",
                         "enum": ["all", "download", "analysis", "subtitle", "library", "quality"],
                         "description": "按任务类型筛选，默认 all"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "lumadesk_get_job",
        "description": (
            "按任务 ID 读取单个任务的详细状态、进度、输出目录和错误信息。"
            "任务 ID 可先用 lumadesk_list_jobs 获取。只读，无副作用。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "job_id": {"type": "string", "minLength": 1, "maxLength": 64,
                           "description": "任务 ID，例如 caf7bf558518"},
            },
            "required": ["job_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "lumadesk_get_download_queue",
        "description": (
            "读取下载中心队列：下载并发数、各状态数量、最近 20 条下载任务。"
            "只读，无副作用。"
        ),
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "lumadesk_download_urls",
        "description": (
            "解析并下载一个或多个 http/https 视频链接，加入下载中心队列。"
            "默认只下载每条链接的第一个视频，all_episodes=true 时下载全部分集。"
            "会创建真实下载任务，只有用户明确要求下载时才调用。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "urls": {"type": "array", "minItems": 1, "maxItems": 10,
                         "items": {"type": "string", "minLength": 8, "maxLength": 2048},
                         "description": "视频链接，支持 B 站、YouTube、抖音等 yt-dlp 可解析地址"},
                "max_height": {"type": "integer", "minimum": 0, "maximum": 4320, "default": 0,
                               "description": "清晰度上限，0 为最高可用；常用 720/1080/2160"},
                "codec": {"type": "string", "enum": ["", "H.264", "H.265", "AV1"], "default": "",
                          "description": "编码偏好，空字符串为自动"},
                "connections": {"type": "integer", "minimum": 1, "maximum": 16, "default": 8,
                                "description": "单任务下载连接数"},
                "all_episodes": {"type": "boolean", "default": False,
                                 "description": "是否下载合集/分 P 的全部分集"},
                "audio_only": {"type": "boolean", "default": False,
                               "description": "只保存音频"},
            },
            "required": ["urls"],
            "additionalProperties": False,
        },
    },
    {
        "name": "lumadesk_cancel_job",
        "description": "取消指定任务。会改变任务状态，只有用户明确要求取消时才调用。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "job_id": {"type": "string", "minLength": 1, "maxLength": 64,
                           "description": "任务 ID，可先用 lumadesk_list_jobs 获取"},
            },
            "required": ["job_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "lumadesk_get_quality",
        "description": "读取画质增强组件的状态、配置摘要和最近任务。只读，无副作用。",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]

HANDLERS = {
    "ping": tool_ping,
    "lumadesk_get_status": tool_get_status,
    "lumadesk_list_jobs": tool_list_jobs,
    "lumadesk_get_job": tool_get_job,
    "lumadesk_get_download_queue": tool_get_download_queue,
    "lumadesk_download_urls": tool_download_urls,
    "lumadesk_cancel_job": tool_cancel_job,
    "lumadesk_get_quality": tool_get_quality,
}


def call_tool(name: str, args: dict) -> dict:
    handler = HANDLERS.get(name)
    if handler is None:
        raise ToolArgumentError(f"未知工具：{name}")
    if not TOOL_SEM.acquire(blocking=False):
        return _tool_error("服务忙：已有 8 个工具在并发执行，请稍后重试。")
    try:
        future = EXECUTOR.submit(handler, args)
        try:
            return _tool_ok(future.result(timeout=TOOL_TIMEOUT))
        except FutureTimeout:
            return _tool_error(f"工具执行超过 {TOOL_TIMEOUT} 秒，已停止等待。请稍后重试。")
        except ToolArgumentError:
            raise
        except ToolBusinessError as exc:
            return _tool_error(str(exc))
        except Exception as exc:  # 业务失败一律 HTTP 200 + isError
            _log(f"tool {name} failed: {type(exc).__name__}: {exc}")
            return _tool_error(f"工具执行失败：{type(exc).__name__}: {exc}")
    finally:
        TOOL_SEM.release()


def _rpc_error(request_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": request_id,
            "error": {"code": code, "message": message}}


def _new_session() -> str:
    sid = str(uuid.uuid4())
    with SESSIONS_LOCK:
        SESSIONS[sid] = _now() + SESSION_TTL
    return sid


def _valid_session(sid: str | None) -> bool:
    if not sid:
        return False
    with SESSIONS_LOCK:
        expires = SESSIONS.get(sid)
        if not expires:
            return False
        if expires < _now():
            SESSIONS.pop(sid, None)
            return False
        return True


def _drop_session(sid: str | None) -> None:
    if not sid:
        return
    with SESSIONS_LOCK:
        SESSIONS.pop(sid, None)


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
            if not handle:
                return False
            try:
                code = wintypes.DWORD()
                if not ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                    return False
                return code.value == 259  # STILL_ACTIVE
            finally:
                ctypes.windll.kernel32.CloseHandle(handle)
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _watch_parent(pid: int, server: ThreadingHTTPServer) -> None:
    while True:
        time.sleep(2)
        if not _pid_alive(pid):
            _log(f"父进程 {pid} 已退出，MCP 服务关闭端口。")
            server.shutdown()
            return


class Handler(BaseHTTPRequestHandler):
    server_version = "LumaDeskMCP/1.0"
    protocol_version = "HTTP/1.1"

    # ------------------------------------------------------------ helpers
    def _origin_allowed(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            return True
        return bool(ORIGIN_RE.match(origin.strip()))

    def _cors_headers(self) -> dict[str, str]:
        origin = self.headers.get("Origin")
        if origin and ORIGIN_RE.match(origin.strip()):
            return {"Access-Control-Allow-Origin": origin,
                    "Access-Control-Allow-Methods": "POST, GET, DELETE, OPTIONS",
                    "Access-Control-Allow-Headers": "Authorization, Content-Type, Accept, Mcp-Session-Id, MCP-Protocol-Version",
                    "Access-Control-Expose-Headers": "Mcp-Session-Id",
                    "Vary": "Origin"}
        return {}

    def _send_json(self, status: int, payload: dict, extra: dict[str, str] | None = None) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for key, value in self._cors_headers().items():
            self.send_header(key, value)
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _send_empty(self, status: int, extra: dict[str, str] | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Length", "0")
        for key, value in self._cors_headers().items():
            self.send_header(key, value)
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()

    def _auth_ok(self) -> bool:
        header = self.headers.get("Authorization") or ""
        if not header.lower().startswith("bearer "):
            return False
        return hmac.compare_digest(header[7:].strip(), self.server.token)  # type: ignore[attr-defined]

    def _check_auth_origin(self) -> bool:
        if not self._origin_allowed():
            self.close_connection = True
            self._send_json(403, _rpc_error(None, -32600, "Origin 不被允许"))
            return False
        if not self._auth_ok():
            self.close_connection = True
            self._send_json(401, _rpc_error(None, -32600, "缺少或错误的 Bearer token"),
                            {"WWW-Authenticate": "Bearer"})
            return False
        return True

    def _require_common(self) -> bool:
        if not self._check_auth_origin():
            return False
        content_type = (self.headers.get("Content-Type") or "").lower()
        if not content_type.startswith("application/json"):
            self.close_connection = True
            self._send_json(415, _rpc_error(None, -32600, "Content-Type 必须是 application/json"))
            return False
        accept = (self.headers.get("Accept") or "*/*").lower()
        if "application/json" not in accept and "*/*" not in accept:
            self.close_connection = True
            self._send_json(406, _rpc_error(None, -32600, "Accept 必须接受 application/json"))
            return False
        return True

    def _read_payload(self):
        raw_length = self.headers.get("Content-Length")
        try:
            length = int(raw_length or "0")
        except ValueError:
            self.close_connection = True
            self._send_json(400, _rpc_error(None, -32700, "Content-Length 不合法"))
            return None
        if length <= 0:
            self.close_connection = True
            self._send_json(400, _rpc_error(None, -32700, "请求体为空"))
            return None
        if length > MAX_BODY:
            # 不能只回 413 就继续复用连接：请求体还没读，会污染下一个请求行。
            self.close_connection = True
            self._send_json(413, _rpc_error(None, -32600, "请求体超过 1MB"))
            return None
        body = self.rfile.read(length)
        try:
            return json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            self._send_json(400, _rpc_error(None, -32700, "JSON 解析失败"))
            return None

    # ------------------------------------------------------------ HTTP
    def do_OPTIONS(self) -> None:
        if not self._origin_allowed():
            self._send_json(403, _rpc_error(None, -32600, "Origin 不被允许"))
            return
        self._send_empty(204)

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/healthz":
            self._send_json(200, {"ok": True, "server": SERVER_NAME, "version": SERVER_VERSION})
            return
        if path == "/mcp":
            self._send_json(405, _rpc_error(None, -32601, "GET /mcp 不支持服务端推送，请用 POST"),
                            {"Allow": "POST, DELETE, OPTIONS"})
            return
        self._send_json(404, _rpc_error(None, -32601, "Not found"))

    def do_DELETE(self) -> None:
        path = urlparse(self.path).path
        if path != "/mcp":
            self._send_json(404, _rpc_error(None, -32601, "Not found"))
            return
        # DELETE 通常没有请求体，也没有 Content-Type，只校验 Origin 和 Bearer。
        if not self._check_auth_origin():
            return
        _drop_session(self.headers.get("Mcp-Session-Id"))
        self._send_empty(204)
    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if path != "/mcp":
            self.close_connection = True
            self._send_json(404, _rpc_error(None, -32601, "Not found"))
            return
        if not self._require_common():
            return
        payload = self._read_payload()
        if payload is None:
            return
        if isinstance(payload, list):
            self._send_json(200, _rpc_error(None, -32600, "不支持 JSON-RPC 批量请求"))
            return
        if not isinstance(payload, dict):
            self._send_json(200, _rpc_error(None, -32600, "请求必须是 JSON-RPC 对象"))
            return
        if payload.get("jsonrpc") != "2.0" or not isinstance(payload.get("method"), str):
            self._send_json(200, _rpc_error(payload.get("id"), -32600, "不是合法的 JSON-RPC 2.0 请求"))
            return

        method = payload["method"]
        request_id = payload.get("id")
        has_id = "id" in payload
        params = payload.get("params")
        if params is None:
            params = {}
        if not isinstance(params, dict):
            self._send_json(200, _rpc_error(request_id, -32602, "params 必须是对象"))
            return

        if method == "initialize":
            sid = _new_session()
            result = {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            }
            self._send_json(200, {"jsonrpc": "2.0", "id": request_id, "result": result},
                            {"Mcp-Session-Id": sid})
            _log(f"initialize client={((params.get('clientInfo') or {}).get('name') or '?')} session={sid[:8]}…")
            return

        sid = self.headers.get("Mcp-Session-Id")
        if not _valid_session(sid):
            if has_id:
                self._send_json(404, _rpc_error(request_id, -32001, "Session not found"))
            else:
                self._send_empty(404)
            return

        if not has_id:
            # 通知（notifications/initialized 等）一律 202 空 body。
            self._send_empty(202)
            return

        if method == "tools/list":
            self._send_json(200, {"jsonrpc": "2.0", "id": request_id,
                                  "result": {"tools": TOOLS}})
            return

        if method == "tools/call":
            name = params.get("name")
            args = params.get("arguments", {})
            if not isinstance(name, str) or not name:
                self._send_json(200, _rpc_error(request_id, -32602, "tools/call 缺少工具名"))
                return
            if not isinstance(args, dict):
                self._send_json(200, _rpc_error(request_id, -32602, "arguments 必须是对象"))
                return
            if name not in HANDLERS:
                self._send_json(200, _rpc_error(request_id, -32602, f"未知工具：{name}"))
                return
            started = time.time()
            try:
                result = call_tool(name, args)
            except ToolArgumentError as exc:
                self._send_json(200, _rpc_error(request_id, -32602, str(exc)))
                return
            _log(f"tools/call {name} {round((time.time()-started)*1000)}ms error={result.get('isError')}")
            self._send_json(200, {"jsonrpc": "2.0", "id": request_id, "result": result})
            return

        self._send_json(200, _rpc_error(request_id, -32601, f"未知方法：{method}"))

    def handle_one_request(self) -> None:
        try:
            super().handle_one_request()
        except (ConnectionResetError, BrokenPipeError):
            # 客户端提前断开（浏览器预检、超时重试）不该在日志里刷堆栈。
            self.close_connection = True

    def log_message(self, fmt: str, *args) -> None:
        # 默认访问日志会带完整 URL；这里只保留方法/路径/状态，且写 stderr。
        _log(f"{self.address_string()} {fmt % args}")


class McpServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, handler, token: str):
        super().__init__(address, handler)
        self.token = token


def main() -> int:
    parser = argparse.ArgumentParser(description="LumaDesk Studio local MCP server")
    parser.add_argument("--port", type=int, default=int(os.environ.get("MCP_PORT", "0")),
                        help="0 = 从 3939 起自动找空闲端口")
    parser.add_argument("--parent-pid", type=int, default=0)
    parser.add_argument("--token-file", default="")
    args = parser.parse_args()

    if args.token_file:
        os.environ["MCP_TOKEN_FILE"] = args.token_file
    token = load_token()

    ports = [args.port] if args.port else list(range(3939, 3960))
    server = None
    last_error = None
    for port in ports:
        try:
            server = McpServer((HOST, port), Handler, token)
            break
        except OSError as exc:
            last_error = exc
            continue
    if server is None:
        _log(f"无法监听 {HOST}:{ports[0]}-{ports[-1]}：{last_error}")
        return 2

    actual_port = server.server_address[1]
    try:
        (DATA / "mcp-port.txt").write_text(str(actual_port) + "\n", encoding="ascii")
    except OSError:
        pass
    _log(f"MCP 已启动 http://{HOST}:{actual_port}/mcp token={_mask(token)} pid={os.getpid()}")
    if args.parent_pid:
        threading.Thread(target=_watch_parent, args=(args.parent_pid, server), daemon=True).start()
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        _log("MCP 已停止")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
