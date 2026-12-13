# 00 · 先读：这份交接包要你做什么

## 你的任务

1. 在 Windows 上把项目跑起来。
2. 按 `01-BUG-TEST-PLAN.md` 逐项测试，记录每个用例的通过 / 失败。
3. 修复失败的用例，每修一项都要给复现步骤和验证证据。
4. 按 `03-BUG-REPORT-TEMPLATE.md` 交付测试报告与修复清单。
5. 不要修改版本号、不要改产品名、不要动 `LICENSE` / `NOTICE` / `THIRD_PARTY_NOTICES.md`。

测试重点：3.4.0 新增的「下载中心」（B 站解析、可选内容、多连接下载、并发队列、进度与占用）。

## 30 分钟上手

环境：Windows 10/11 x64、Python 3.12、Git、Node.js 22、Edge 或 Chrome，需要联网。

```powershell
# 1. 安装依赖（建 .venv、装 requirements-lock、下载固定版 ffprobe、拉取 pinned MediaCrawler）
.\install.cmd

# 2. 启动
.\start.cmd
# 打开 http://127.0.0.1:18966

# 3. 取 API token（所有 /api/* 都要带请求头 x-app-token）
curl http://127.0.0.1:18966/api/state
```

`install.cmd` 会联网：pip 依赖、FFmpeg 工具、MediaCrawler（固定提交 `8f58399`）。`third_party/MediaCrawler` 不在本包内，由安装脚本拉取，这是刻意为之——避免夹带上游 Git 历史。

换端口：

```powershell
powershell -ExecutionPolicy Bypass -File .\start.ps1 -Port 18967
```

关闭：`.\stop.cmd`。

## 包里有什么

```
app.py                      FastAPI 主服务（任务、文件、设置、下载中心路由）
integrations/               业务实现；下载中心在 download_center.py + fast_download.py
static/                     前端；下载中心在 download-center.js / .css，默认首页 page-center
desktop/                    PySide6 桌面壳与 PyInstaller 入口
tests/                      Python 与 Node 测试
scripts/                    安装、构建、打包脚本
third_party/                dsh-video-storyboard（内置分镜组件，含 bin/color-scan.exe 依赖）
bin/                        CLI 与 color-scan.exe
docs/BUILD.md               构建与验证
docs/RELEASE-3.4.0.md       3.4.0 变更与限制
01-BUG-TEST-PLAN.md         测试矩阵
02-KNOWN-LIMITS.md          已知限制与不得声称完成的事项
03-BUG-REPORT-TEMPLATE.md   报告与修复交付格式
```

包里**不含**：`engines/`（约 2.2 GB 画质模型）、`runtime-tools/*.exe`（安装时下载）、`release/`、`.git`、`.local/`、`output/`、虚拟环境、MediaCrawler 上游克隆、历史 AI 过程记录与规划草稿。

## 版本与来源

- 版本 `3.4.0`，唯一来源 `version.json`；`app.py` 与 `desktop/*` 引用它。
- 仓库 `https://github.com/2165734441/VideoDesk`，分支 `main`。
- 许可证 Apache-2.0。参考项目 `MoyerZhang-Claude/link-downloader` 为 GPL-3.0，**未复制其代码**；继续开发不得引入 GPL 代码。

## 验收口径

- 每个用例要么有通过证据（截图 / 接口响应 / 产物文件与大小），要么标记失败并给出复现步骤。
- 未真机验证的能力不得写成"已修复"或"已支持"。允许写"代码就绪，缺样本"。
- 修完必须跑：`python -m py_compile` 涉及的 .py、`node --check` 涉及的 .js、`python -m unittest discover -s tests -p "test_*.py"`，并在报告里贴结果。

## 打包注意（只在需要出 EXE 时看）

- `LumaDeskStudio-min.spec` 是覆盖式构建：产出 EXE + `_internal`，覆盖到已有运行时目录上。基线树可从 `release/LumaDesk-Studio-3.3.0-Windows-x64-Portable.zip` 解压得到，本包不含。
- 本机 CPython 的 `platform.machine()` 会因 WMI 挂起，构建前需 `PYTHONPATH=<项目>\.local`（该目录含 `platform_nowmi.py` 与 `sitecustomize.py`），用 `.local\pyi_wrapper.py` 调用 PyInstaller；否则停在 `INFO: Python environment`。
- 本机 CPython 的 `ssl.py` 会加载 `codex-rejected-cas.pem`；冻结包缺该文件会导致所有 HTTPS 请求 `FileNotFoundError`。两个 spec 已把该文件条件性打入 `_internal`。换机构建时该逻辑自动跳过。
- `collect_all('onnxruntime')` 在本机会挂起，完整 spec 不可用；用 `-min.spec` 覆盖构建，或改成不 import 包的 `collect_data_files`。
