"""LumaDesk 内置 AI 助手：OpenAI 兼容模型 + 本地 MCP 工具。

模型密钥只保存在本机 .local/agent-config.json，接口只返回 has_key。
工具调用走本机 MCP 服务（与外部客户端使用同一套 JSON-RPC），
因此软件内对话和外部 MCP 客户端看到的是同一份状态。
"""
from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from .storage import atomic_json

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("VIDEO_DESK_DATA") or (ROOT / ".local"))
CONFIG_PATH = DATA / "agent-config.json"
MCP_TOKEN_PATH = DATA / "mcp-token.txt"
MCP_PORT_PATH = DATA / "mcp-port.txt"

DEFAULTS = {
    "provider": "openai",
    "base_url": "https://api.openai.com/v1",
    "model": "gpt-4o-mini",
    "api_key": "",
    "temperature": 0.2,
    "max_steps": 6,
}
WRITE_TOOLS = {"lumadesk_download_urls", "lumadesk_cancel_job"}
MAX_HISTORY = 30
MAX_TOOL_RESULT = 12000


class AgentError(RuntimeError):
    pass


class AgentConfigError(AgentError):
    pass


class AgentModelError(AgentError):
    pass


class AgentMcpError(AgentError):
    pass


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=20000)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=40)
    allow_actions: bool = False


class ConfigRequest(BaseModel):
    provider: str | None = Field(default=None, max_length=32)
    base_url: str | None = Field(default=None, max_length=500)
    model: str | None = Field(default=None, max_length=200)
    api_key: str | None = Field(default=None, max_length=500)
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_steps: int | None = Field(default=None, ge=1, le=8)
    clear_key: bool = False


def _harden_acl(path: Path) -> None:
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


def load_config() -> dict[str, Any]:
    raw: dict[str, Any] = {}
    try:
        loaded = json.loads(CONFIG_PATH.read_text("utf-8"))
        if isinstance(loaded, dict):
            raw = loaded
    except (OSError, ValueError):
        pass
    cfg = dict(DEFAULTS)
    cfg.update({key: raw[key] for key in DEFAULTS if key in raw})
    if cfg["provider"] != "openai":
        cfg["provider"] = "openai"
    base = str(cfg.get("base_url") or DEFAULTS["base_url"]).strip()
    parsed = urllib.parse.urlparse(base)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        base = DEFAULTS["base_url"]
    cfg["base_url"] = base.rstrip("/")
    cfg["model"] = str(cfg.get("model") or DEFAULTS["model"]).strip()[:200]
    cfg["api_key"] = str(cfg.get("api_key") or "").strip()[:500]
    try:
        cfg["temperature"] = max(0.0, min(2.0, float(cfg.get("temperature", 0.2))))
    except (TypeError, ValueError):
        cfg["temperature"] = 0.2
    try:
        cfg["max_steps"] = max(1, min(8, int(cfg.get("max_steps", 6))))
    except (TypeError, ValueError):
        cfg["max_steps"] = 6
    return cfg


def _config_for_public(cfg: dict[str, Any]) -> dict[str, Any]:
    return {
        "provider": cfg["provider"],
        "base_url": cfg["base_url"],
        "model": cfg["model"],
        "has_key": bool(cfg["api_key"]),
        "temperature": cfg["temperature"],
        "max_steps": cfg["max_steps"],
        **mcp_status(),
    }


def public_config() -> dict[str, Any]:
    return _config_for_public(load_config())


def save_config(values: dict[str, Any]) -> dict[str, Any]:
    cfg = load_config()
    if values.get("clear_key"):
        cfg["api_key"] = ""
    if values.get("provider") is not None:
        provider = str(values["provider"]).strip()
        if provider not in ("openai",):
            raise AgentConfigError("目前支持 OpenAI 兼容接口（DeepSeek、Qwen、Kimi、智谱、本地 Ollama 等）")
        cfg["provider"] = provider
    if values.get("base_url") is not None:
        base = str(values["base_url"]).strip().rstrip("/")
        parsed = urllib.parse.urlparse(base)
        if parsed.scheme not in ("http", "https") or not parsed.netloc or parsed.username or parsed.password:
            raise AgentConfigError("Base URL 必须是 http/https 地址，且不能带用户名密码")
        cfg["base_url"] = base[:500]
    if values.get("model") is not None:
        model = str(values["model"]).strip()
        if not model:
            raise AgentConfigError("模型名称不能为空")
        cfg["model"] = model[:200]
    if values.get("api_key") is not None and str(values["api_key"]).strip():
        cfg["api_key"] = str(values["api_key"]).strip()[:500]
    if values.get("temperature") is not None:
        try:
            cfg["temperature"] = max(0.0, min(2.0, float(values["temperature"])))
        except (TypeError, ValueError):
            raise AgentConfigError("temperature 必须是 0-2 的数字") from None
    if values.get("max_steps") is not None:
        try:
            cfg["max_steps"] = max(1, min(8, int(values["max_steps"])))
        except (TypeError, ValueError):
            raise AgentConfigError("max_steps 必须是 1-8 的整数") from None
    atomic_json(CONFIG_PATH, cfg)
    _harden_acl(CONFIG_PATH)
    return _config_for_public(cfg)


def mcp_port() -> int:
    env = (os.environ.get("VIDEO_DESK_MCP_PORT") or "").strip()
    candidates = [env]
    try:
        candidates.append(MCP_PORT_PATH.read_text("ascii").strip())
    except OSError:
        pass
    for raw in candidates:
        try:
            port = int(raw)
        except (TypeError, ValueError):
            continue
        if 1 <= port <= 65535:
            return port
    return 0


def mcp_status() -> dict[str, Any]:
    port = mcp_port()
    url = f"http://127.0.0.1:{port}/mcp" if port else ""
    ready = False
    if port:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=1.5) as response:
                ready = response.status == 200
        except (OSError, urllib.error.URLError):
            ready = False
    return {"mcp_url": url, "mcp_ready": ready}


class McpClient:
    """Minimal Streamable HTTP MCP client, standard library only."""

    def __init__(self) -> None:
        port = mcp_port()
        if not port:
            raise AgentMcpError("MCP 端口未就绪，请重启 LumaDesk Studio 后再试。")
        try:
            token = MCP_TOKEN_PATH.read_text("utf-8").strip()
        except OSError:
            raise AgentMcpError("MCP token 文件不存在，请重启 LumaDesk Studio。") from None
        if len(token) < 32:
            raise AgentMcpError("MCP token 不完整，请重启 LumaDesk Studio。")
        self.url = f"http://127.0.0.1:{port}/mcp"
        self.token = token
        self.session = ""
        self._id = 0

    def _rpc(self, method: str, params: dict | None = None, notify: bool = False) -> dict | None:
        payload: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            payload["params"] = params
        if not notify:
            self._id += 1
            payload["id"] = self._id
        headers = {
            "Authorization": "Bearer " + self.token,
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self.session:
            headers["Mcp-Session-Id"] = self.session
        request = urllib.request.Request(
            self.url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers, method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=40) as response:
                raw = response.read(2 * 1024 * 1024)
                sid = response.headers.get("Mcp-Session-Id")
                if sid:
                    self.session = sid
                status = response.status
        except urllib.error.HTTPError as exc:
            raw = exc.read(4096)
            try:
                detail = json.loads(raw.decode("utf-8")).get("error", {}).get("message")
            except (UnicodeDecodeError, ValueError, AttributeError):
                detail = ""
            raise AgentMcpError(f"MCP 返回 HTTP {exc.code}：{detail or '请求失败'}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise AgentMcpError(f"连不上本机 MCP 服务：{exc}") from None
        if notify:
            if status not in (200, 202, 204):
                raise AgentMcpError(f"MCP 通知返回 HTTP {status}")
            return None
        if not raw:
            return None
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise AgentMcpError("MCP 返回的不是 JSON") from None
        if isinstance(data, dict) and data.get("error"):
            message = data["error"].get("message") or "MCP 调用失败"
            raise AgentMcpError(str(message))
        result = data.get("result") if isinstance(data, dict) else None
        return result if isinstance(result, dict) else {}

    def open(self) -> None:
        self._rpc("initialize", {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "lumadesk-in-app-agent", "version": "1.0.0"},
        })
        self._rpc("notifications/initialized", {}, notify=True)

    def list_tools(self) -> list[dict]:
        result = self._rpc("tools/list", {}) or {}
        tools = result.get("tools") or []
        return [tool for tool in tools if isinstance(tool, dict)]

    def call_tool(self, name: str, arguments: dict) -> dict:
        result = self._rpc("tools/call", {"name": name, "arguments": arguments}) or {}
        blocks = result.get("content") or []
        texts = []
        if isinstance(blocks, list):
            for block in blocks:
                if isinstance(block, dict) and block.get("type") == "text":
                    texts.append(str(block.get("text") or ""))
        return {"ok": not bool(result.get("isError")), "text": "\n".join(texts).strip()}

    def close(self) -> None:
        if not self.session:
            return
        try:
            request = urllib.request.Request(
                self.url, headers={
                    "Authorization": "Bearer " + self.token,
                    "Mcp-Session-Id": self.session,
                }, method="DELETE",
            )
            with urllib.request.urlopen(request, timeout=5):
                pass
        except Exception:
            pass


def tools_snapshot() -> dict[str, Any]:
    client = McpClient()
    try:
        client.open()
        tools = client.list_tools()
    finally:
        client.close()
    return {
        **mcp_status(),
        "tools": [
            {
                "name": tool.get("name"),
                "description": tool.get("description"),
                "input_schema": tool.get("inputSchema") or {},
                "write": tool.get("name") in WRITE_TOOLS,
            }
            for tool in tools
        ],
    }


def _chat_url(base_url: str) -> str:
    base = base_url.rstrip("/")
    if base.endswith("/chat/completions"):
        return base
    path = urllib.parse.urlparse(base).path.rstrip("/")
    if path.endswith("/v1"):
        return base + "/chat/completions"
    if not path:
        return base + "/v1/chat/completions"
    return base + "/chat/completions"


def _content_text(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") in ("text", "output_text"):
                parts.append(str(block.get("text") or ""))
            elif isinstance(block, str):
                parts.append(block)
        return "\n".join(part for part in parts if part)
    return "" if content is None else str(content)


def _call_model(cfg: dict[str, Any], messages: list[dict], tools: list[dict] | None = None,
                max_tokens: int = 2048) -> dict[str, Any]:
    if not cfg.get("api_key"):
        raise AgentConfigError("还没有配置模型 API Key。请在右侧“模型 API”里填写并保存。")
    payload: dict[str, Any] = {
        "model": cfg["model"],
        "messages": messages,
        "temperature": cfg["temperature"],
        "max_tokens": max_tokens,
        "stream": False,
    }
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    request = urllib.request.Request(
        _chat_url(cfg["base_url"]),
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": "Bearer " + cfg["api_key"],
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            raw = response.read(4 * 1024 * 1024)
    except urllib.error.HTTPError as exc:
        raw = exc.read(8192)
        detail = ""
        try:
            data = json.loads(raw.decode("utf-8"))
            detail = (data.get("error") or {}).get("message") or data.get("message") or ""
        except (UnicodeDecodeError, ValueError, AttributeError):
            detail = raw.decode("utf-8", errors="replace")[:500]
        raise AgentModelError(f"模型 API 返回 HTTP {exc.code}：{detail or '请求失败'}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise AgentModelError(f"连不上模型 API：{exc}") from None
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise AgentModelError("模型 API 返回的不是 JSON") from None
    choices = data.get("choices") if isinstance(data, dict) else None
    if not choices:
        message = data.get("error", {}).get("message") if isinstance(data, dict) else ""
        raise AgentModelError("模型没有返回 choices" + (f"：{message}" if message else ""))
    choice = choices[0] or {}
    message = choice.get("message") or {}
    content = _content_text(message.get("content"))
    tool_calls = []
    for index, call in enumerate(message.get("tool_calls") or []):
        if not isinstance(call, dict):
            continue
        function = call.get("function") or {}
        name = str(function.get("name") or "").strip()
        if not name:
            continue
        arguments = function.get("arguments")
        if isinstance(arguments, dict):
            arguments = json.dumps(arguments, ensure_ascii=False)
        elif arguments is None:
            arguments = "{}"
        else:
            arguments = str(arguments)
        tool_calls.append({
            "id": str(call.get("id") or f"call_{uuid.uuid4().hex[:8]}"),
            "name": name,
            "arguments": arguments,
        })
    # 少数兼容服务仍返回旧版 function_call。
    legacy = message.get("function_call")
    if not tool_calls and isinstance(legacy, dict) and legacy.get("name"):
        arguments = legacy.get("arguments") or "{}"
        if isinstance(arguments, dict):
            arguments = json.dumps(arguments, ensure_ascii=False)
        tool_calls.append({
            "id": f"call_{uuid.uuid4().hex[:8]}",
            "name": str(legacy["name"]),
            "arguments": str(arguments),
        })
    return {
        "content": content,
        "tool_calls": tool_calls,
        "finish_reason": choice.get("finish_reason"),
        "usage": data.get("usage") or {},
    }


def test_model() -> dict[str, Any]:
    cfg = load_config()
    result = _call_model(cfg, [
        {"role": "system", "content": "你是连通性测试，只回复 pong。"},
        {"role": "user", "content": "ping"},
    ], tools=None, max_tokens=32)
    return {"ok": True, "reply": result["content"] or "", "model": cfg["model"]}


SYSTEM_PROMPT = """你是 LumaDesk Studio 内置助手，直接和用户对话，并通过本机 MCP 工具读取或操作软件。

规则：
1. 需要软件事实（版本、任务、队列、画质状态）时先调用工具，不要猜任务 ID 或结果。
2. 下载和取消是写操作：只有用户明确要求时才调用 lumadesk_download_urls 或 lumadesk_cancel_job。
3. 如果用户要求写操作但当前没有开启“允许执行操作”，告诉用户在聊天框上方打开开关，不要假装已执行。
4. 下载链接必须来自用户原话，不要编造；一次最多 10 条，合集需用户明确要求 all_episodes。
5. 工具失败时如实说明原因，并给出下一步建议；不要声称任务已创建。
6. 用简洁中文回答，优先给出结论、任务 ID/数量、下一步。"""


def _openai_tools(tools: list[dict]) -> list[dict]:
    result = []
    for tool in tools:
        name = str(tool.get("name") or "")
        if not name:
            continue
        result.append({
            "type": "function",
            "function": {
                "name": name,
                "description": str(tool.get("description") or ""),
                "parameters": tool.get("inputSchema") or {"type": "object", "properties": {}},
            },
        })
    return result


def _sanitize_history(request: ChatRequest) -> list[dict]:
    history = []
    for item in request.messages[-MAX_HISTORY:]:
        content = item.content.strip()
        if content:
            history.append({"role": item.role, "content": content})
    if not history or history[-1]["role"] != "user":
        raise AgentConfigError("最后一条消息必须是用户消息")
    return history


def _parse_arguments(raw: str) -> tuple[dict | None, str]:
    try:
        value = json.loads(raw or "{}")
    except ValueError as exc:
        return None, f"工具参数不是合法 JSON：{exc}"
    if not isinstance(value, dict):
        return None, "工具参数必须是 JSON 对象"
    return value, ""


def chat(request: ChatRequest) -> dict[str, Any]:
    cfg = load_config()
    if not cfg.get("api_key"):
        raise AgentConfigError("还没有配置模型 API Key。请在右侧“模型 API”里填写并保存。")
    history = _sanitize_history(request)

    client = McpClient()
    try:
        client.open()
        tools = client.list_tools()
        visible = [tool for tool in tools if request.allow_actions or tool.get("name") not in WRITE_TOOLS]
        tool_names = {str(tool.get("name")) for tool in visible}
        if not visible:
            raise AgentMcpError("MCP 没有返回可用工具，请重启软件。")
        model_tools = _openai_tools(visible)
        messages = [{"role": "system", "content": SYSTEM_PROMPT}] + history
        steps: list[dict] = []
        usage_total: dict[str, int] = {}
        final_content = ""

        for _ in range(cfg["max_steps"]):
            result = _call_model(cfg, messages, model_tools)
            final_content = result["content"].strip()
            usage = result.get("usage") or {}
            for key, value in usage.items():
                if isinstance(value, int):
                    usage_total[key] = usage_total.get(key, 0) + value
            calls = result["tool_calls"]
            if not calls:
                return {
                    "reply": final_content or "（模型没有返回文字）",
                    "steps": steps,
                    "model": cfg["model"],
                    "usage": usage_total,
                    "mcp_url": client.url,
                    "actions_enabled": request.allow_actions,
                }

            calls = calls[:4]
            assistant_message: dict[str, Any] = {
                "role": "assistant",
                "content": result["content"] or None,
                "tool_calls": [{
                    "id": call["id"],
                    "type": "function",
                    "function": {"name": call["name"], "arguments": call["arguments"]},
                } for call in calls],
            }
            messages.append(assistant_message)

            for call in calls:
                name = call["name"]
                started = time.time()
                arguments, error = _parse_arguments(call["arguments"])
                if name not in tool_names:
                    if name in WRITE_TOOLS:
                        result_text = "当前对话没有开启‘允许执行操作’，这个写操作没有执行。请让用户在聊天框上方打开开关后重试。"
                    else:
                        result_text = f"未知工具：{name}"
                    ok = False
                elif error:
                    result_text = error
                    ok = False
                else:
                    try:
                        tool_result = client.call_tool(name, arguments or {})
                        ok = bool(tool_result.get("ok"))
                        result_text = tool_result.get("text") or ("（工具没有返回内容）")
                    except AgentMcpError:
                        raise
                    except Exception as exc:
                        ok = False
                        result_text = f"工具执行异常：{type(exc).__name__}: {exc}"
                result_text = result_text[:MAX_TOOL_RESULT]
                steps.append({
                    "tool": name,
                    "arguments": arguments if arguments is not None else {"_raw": call["arguments"][:500]},
                    "ok": ok,
                    "duration_ms": round((time.time() - started) * 1000),
                    "preview": result_text[:1500],
                })
                messages.append({
                    "role": "tool",
                    "tool_call_id": call["id"],
                    "content": result_text,
                })

        return {
            "reply": final_content or f"Agent 已达到最大工具轮数（{cfg['max_steps']}），请继续追问或查看上方工具记录。",
            "steps": steps,
            "model": cfg["model"],
            "usage": usage_total,
            "mcp_url": client.url,
            "actions_enabled": request.allow_actions,
        }
    finally:
        client.close()
