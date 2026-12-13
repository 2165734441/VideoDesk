# LumaDesk Studio · 本地 MCP 服务端 + 内置 Agent

把 LumaDesk Studio 的任务、下载队列和画质状态以 MCP（Streamable HTTP / JSON-RPC 2.0）暴露给外部客户端；软件内的 **AI 助手** 也通过同一个 MCP 端点调用工具，所以不需要离开软件。

工具默认只读，额外提供两个需要用户明确开启的写工具：解析并下载链接、取消任务。MCP 本身不执行任意命令、不删除文件、不覆盖素材。

## 启动方式

### 方式 A：跟随软件自动启动（推荐）

启动 LumaDesk Studio 后，主程序会：

1. 从 `3939` 开始找第一个空闲端口（本机 `3939`、`3940` 已被其他 MCP 占用，实际会落在 `3941`）；
2. 拉起 `mcp/server.py` 子进程；
3. 把实际端口写到 `.local/mcp-port.txt`，把主程序端点和临时令牌写到 `.local/mcp-endpoint.json`；
4. 关闭软件时自动终止子进程，MCP 端口随之关闭。

每次启动的实际端口以 `.local/mcp-port.txt` 为准。

### 方式 B：手动启动

```powershell
cd E:\VideoDesk
.\.local\mediacrawler-venv\Scripts\python.exe .\mcp\server.py
```

`server.py` 会从 `3939` 起自动找空闲端口，并把端口写到 `.local/mcp-port.txt`。手动启动的实例不会随软件退出而关闭；不需要时按 `Ctrl+C` 结束。

## 鉴权

- Token 文件：`.local/mcp-token.txt`（64 个十六进制字符 = 32 字节随机）。
- 可用环境变量 `MCP_TOKEN` 覆盖；日志只打印前 4 位和后 4 位。
- 请求头：`Authorization: Bearer <token>`。

## 客户端配置

把 `.local/mcp-client-config.json` 的内容合并到客户端配置即可。端口和 token 以本机文件为准：

```json
{
  "mcpServers": {
    "lumadesk-studio": {
      "type": "http",
      "url": "http://127.0.0.1:3941/mcp",
      "headers": {
        "Authorization": "Bearer <见 .local/mcp-token.txt>"
      }
    }
  }
}
```

如果客户端只支持 stdio，用一个 20 行左右的桥接进程把 stdin/stdout 的 JSON 转发到上面的 HTTP 端点；不要改 HTTP 服务端。

## 工具

| 名称 | 说明 |
|---|---|
| `ping` | 健康检查，返回 `pong` |
| `lumadesk_get_status` | 版本、模式、输出目录、任务统计、活动任务、下载并发 |
| `lumadesk_list_jobs` | 最近任务列表，可按 `kind` 过滤、`limit` 限制条数 |
| `lumadesk_get_job` | 单个任务的进度、目录、错误信息 |
| `lumadesk_get_download_queue` | 下载中心队列与各状态数量 |
| `lumadesk_download_urls` | 解析 1–10 条 http/https 链接并创建真实下载任务（写） |
| `lumadesk_cancel_job` | 取消指定任务（写） |
| `lumadesk_get_quality` | 画质增强组件状态、配置摘要、最近任务 |

查询类 handler 通过主程序 `127.0.0.1:8877` 的现有 HTTP API 读取同一份状态；写工具也调用主程序现有接口，没有第二套数据库。

## 软件内 AI 助手

打开左侧 **AI 助手**：

1. 右侧填写 OpenAI 兼容接口的 Base URL、模型名、API Key（支持 OpenAI、DeepSeek、Qwen、Kimi、智谱、Ollama、LM Studio 等），保存；
2. “测试连接”确认模型可用；
3. 直接在左侧对话框提问。Agent 会调用同目录 MCP 服务，工具记录显示在回答下方；
4. 需要下载或取消任务时，打开“允许执行下载 / 取消”开关。默认关闭，Agent 不能创建或取消任务。

模型 Key 保存在 `.local/agent-config.json`，只返回 `has_key`，不会通过 `/api/agent/config` 回传明文。接口配置页：`/api/agent/config`；对话：`/api/agent/chat`；工具清单：`/api/agent/tools`。

## 自检

```powershell
$token = (Get-Content .local\mcp-token.txt -Raw).Trim()
node E:\_mcp_pkg\mcp-selftest.mjs --url http://127.0.0.1:3941/mcp --token $token
```

验收脚本不随本目录修改，保持原样。

## 安全边界

- 只监听 `127.0.0.1`，不监听 `0.0.0.0`。
- Bearer token 使用常量时间比较；请求体上限 1 MB；工具并发上限 8；单工具超时 30 秒。
- `Origin` 只允许 `http://127.0.0.1:*` 和 `http://localhost:*`；无 Origin 的本地客户端放行。
- 业务失败返回 HTTP 200 + `result.isError: true`，不把 500 当业务错误。
- 主程序退出时关闭 MCP 子进程；MCP 崩溃不会影响主程序。

## 回滚

MCP 是独立目录 `mcp/` 加 `app.py` 中两处生命周期调用。回滚：

1. 删除 `mcp/` 目录；
2. 移除 `app.py` 里的 `from mcp import bridge as mcp_bridge`、`mcp_bridge.start(...)`、`mcp_bridge.stop()`；
3. 或直接 `git checkout -- app.py && rm -rf mcp`（会同时撤销本轮其他 app.py 修复，建议按文件回滚）。

源码快照：`E:\VideoDesk-backups\LumaDesk-3.4.0-source-f12094c-20261210-1805.zip`。
