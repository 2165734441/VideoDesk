# LumaDesk Studio 3.4.0 · AI 交接文档

> 交接对象：接手继续开发的下一个 AI / 工程师。
> 写作时间：2026-12-10。所有结论都来自本机实测，未验证的地方会明确标"未验证"，不会写成已完成。

---

## 1. 这是什么

LumaDesk Studio（旧名 VideoDesk / 映格 VideoDesk）是一个 **Windows 本地视频工作台**：
本地 FastAPI 服务 + 浏览器/内嵌 WebView 前端 + PySide6 桌面壳 + 一堆本地引擎（FFmpeg、Real-ESRGAN、waifu2x、CAIN、Anime4K、SenseVoice ASR、PaddleOCR、yt-dlp、MediaCrawler）。

3.4.0 的主线改动是新增 **下载中心（Download Center）**，把它设成默认首页：解析 B 站视频/合集/整季、选清晰度和要下载的内容、并发下载、显示进度与占用，并重做了这套页面的视觉。

- 仓库：`https://github.com/2165734441/VideoDesk`（分支 `main`，交接时 HEAD = `bbc335b feat: add Bilibili download center, multi-connection engine, and 3.4 UI`）
- 许可证：**Apache-2.0**（`LICENSE`）。第三方组件许可见 `NOTICE`、`THIRD_PARTY_NOTICES.md`，**不要**把 GPL 代码并进来。
- 当前版本号只在 `version.json` 维护（`{"version": "3.4.0"}`）；`app.py`、`desktop/entry.py`、`desktop/main.py`、`desktop/quality/studio_app.py`、`desktop/version_info.txt` 都引用或复制了这个值，改版本要一起改。

---

## 2. 目录结构（只列关键）

```
E:\VideoDesk\
├─ app.py                      # FastAPI 主服务：任务、文件、设置、下载中心路由
├─ version.json                # 唯一版本号来源
├─ desktop\
│  ├─ entry.py                 # PyInstaller 入口（GUI / --headless / --version）
│  ├─ main.py                  # PySide6 主窗口 + 内嵌服务线程 + 托盘
│  ├─ quality\studio_app.py    # 画质增强（无界面工作进程 run_headless）
│  ├─ pyi_rth_disable_wmi.py   # 打包运行时钩子：禁用 platform._wmi
│  └─ version_info.txt         # Windows 版本资源
├─ integrations\
│  ├─ download_center.py       # ★ 3.4 新增：解析 + 下载编排（约 1050 行）
│  ├─ fast_download.py         # ★ 3.4 新增：HTTP Range 多连接下载器
│  ├─ video_sources.py         # yt-dlp 选项、格式选择、直链判定
│  ├─ runtime_support.py       # 组件开关 / require()
│  ├─ login_browser.py         # 登录态浏览器（Playwright）
│  └─ ...（ocr_worker / asr_worker / translation_worker / quality / storage ...）
├─ static\
│  ├─ index.html               # page-center 是默认页
│  ├─ app.js                   # 路由 goto()、api()、toast()、window.vdApi 暴露
│  ├─ download-center.js       # ★ 3.4 新增：下载中心交互（约 41 KB）
│  ├─ download-center.css      # ★ 3.4 新增：暖白/橙色视觉
│  ├─ i18n.js / i18n-dict.js   # 中英切换（walk + data-vd-no-i18n 保护）
│  └─ workflow.js / workflows25.js
├─ LumaDeskStudio.spec         # 完整 PyInstaller 构建（会 collect_all 重包）
├─ LumaDeskStudio-min.spec     # ★ 快速构建：只出 EXE+PYZ，覆盖到旧运行时上
├─ docs\BUILD.md               # 从源码运行/构建/测试
├─ docs\RELEASE-3.4.0.md       # 3.4.0 发布说明
└─ docs\HANDOFF-3.4.0.md       # 本文件
```

---

## 3. 怎么把它跑起来（源码模式）

前置：Windows 10/11 x64、Python 3.12、Git、Node.js 22、Edge/Chrome。

```powershell
# 安装依赖（会建 .local/mediacrawler-venv 与下载固定版本工具）
.\install.cmd

# 启动（默认 http://127.0.0.1:18966）
.\start.cmd

# 换端口
powershell -ExecutionPolicy Bypass -File .\start.ps1 -Port 18967
```

本机已验证可用的解释器路径（**只在这台机器上有效**，换机请按 `install.cmd` 重建）：

```
E:\VideoDesk\.local\mediacrawler-venv\Scripts\python.exe
```

所有 `/api/*` 都需要请求头 `x-app-token`，值取自 `GET /api/state` 返回的 `token`。前端 `app.js` 的 `api()` 已自动带。

---

## 4. 3.4.0 已完成的内容（含实测数据）

### 4.1 下载中心后端

`integrations/download_center.py` 负责解析与编排：

| 能力 | 实现方式 |
| --- | --- |
| B 站普通视频 / 多 P | `x/web-interface/view` |
| B 站合集 `ugc_season` | view 里的 `ugc_season` + `seasons_archives_list` |
| UP 主空间合集 | `x/polymer/web-space/seasons_archives_list?mid=&season_id=` |
| 收藏夹页 `collectiondetail?sid=` | 已写分支，**未用真实链接验证** |
| `b23.tv` 短链 | 跟随重定向取最终 URL |
| 画质列表 | `x/player/playurl`（`fnval=4048&fourk=1`），按 height/fps/codec 生成 8K/4K/2K/1080P/720P… |
| 登录态 / 大会员 | `x/web-interface/nav`，用于提示 4K/8K 是否可见 |
| 字幕轨道 | `x/player/v2`，中文/英文轨道按时间重叠合并成 `bilingual.srt` |
| 弹幕 | `comment.bilibili.com/<cid>.xml` |
| 评论 | `x/v2/reply`，写 `comments.json` + `comments.csv` |
| 封面 / 元数据 | `cover.jpg`、`metadata.json`、`manifest.json` |
| 非 B 站站点 | yt-dlp（`YoutubeDL.extract_info`，不下载） |
| 直链文件 | 识别 `.mp4/.mkv/.webm/.mov/.m4v/.avi/.flv/.ts`，Range 探测后直接多连接下载 |

实测（未登录，样本 `BV1GJ411x7h7`，aid `80433022`，cid `137649199`）：

- 标题 `【官方 MV】Never Gonna Give You Up - Rick Astley`，时长 3:33
- 可选画质 1080P(69.8 MB) / 720P(46.5 MB) / 480P(20.9 MB) / 360P(9.3 MB)
- 仅音乐任务：输出 `.m4a` 5,408,198 字节
- 视频+音频任务：`.mp4` 9,617,090 + `.m4a` 5,401,147
- 合集样本 `BV1uPCvzzEGC`：season `9765160`，mid `438256074`，解析出 6 集

### 4.2 多连接下载器

`integrations/fast_download.py`：

1. `Range: bytes=0-0` 探测 `Content-Range`，拿到总大小并确认服务器返回 `206`；
2. 按连接数切段，`ThreadPoolExecutor` 并发写临时分段文件，带重试 / 取消检查 / 进度回调；
3. 全部完成后按顺序合并，校验总字节数；
4. 服务器不支持 Range、文件 < 2 MB、或连接数为 1 时，**自动退回单连接流式下载**。

它只做"服务器允许的字节范围并发"，**不绕过任何访问控制、付费墙、DRM 或会员限速**。

### 4.3 并发池与状态接口

`app.py`：

```python
DOWNLOAD_WORKERS = max(1, min(6, int(os.environ.get('VIDEO_DESK_DOWNLOAD_WORKERS') or 3)))
DOWNLOADERS = ThreadPoolExecutor(max_workers=DOWNLOAD_WORKERS, thread_name_prefix='download')
# 原通用 WORKERS 仍为 1，服务分析/抽帧/AI
```

- `POST /api/download-center/resolve` → 只解析，返回 `results / disk_free / default_max_height / download_workers`
- `POST /api/download-center/start` → 按选中条目建多个 job，共用 `batch_id`，提交 `DOWNLOADERS`
- `GET /api/download-center/state` → **只**返回 `kind=download` 的 job，避免队列每 4 秒拉全量 `/api/state`

### 4.4 前端

`static/download-center.js` / `.css` / `index.html`：

- 默认进入 `page-center`；旧"采集与发现"保留为 `page-collect`
- 一次可粘贴最多 30 条链接；解析后默认全选所有分集，可单集勾选、整组全选/取消
- 预设：仅音乐 / 完整视频 / 视频+音频 / 总包；`Save as default` 写 `localStorage.vd_dc_defaults`，`Reset` 删除
- 队列按 batch 分组：聚合进度、当前/总字节、每任务百分比、阶段、取消、打开目录、整批取消
- 页面可见且空闲时每 4 秒调一次 `/api/download-center/state`

实测界面（打包版，1280×960）：见 `E:\VideoDesk\.local\download-center-final.png`。

### 4.5 打包

本机构建有两个 spec：

- `LumaDeskStudio.spec`：完整构建。会对 `cv2/onnxruntime/pandas/shapely/sherpa_onnx/...` 做 `collect_all`，**在这台机器上会卡住**（见第 7 节）。
- `LumaDeskStudio-min.spec`：只打包 Python 代码与 `static`，把新 `LumaDeskStudio.exe` / `-cli.exe` / `_internal` **覆盖到旧版本的运行时目录**上。这是实际采用的方式，产物已实测可跑。
  - 覆盖基线已不在工作树里（清理时删掉了 `release\LumaDesk-Studio-3.3.0` 解压目录）。要重建基线，先解压 `release\LumaDesk-Studio-3.3.0-Windows-x64-Portable.zip` 到 `release\LumaDesk-Studio-3.3.0`，或直接用现成的 `release\LumaDesk-Studio-3.4.0` 反推。

构建命令（需先 `PYTHONPATH=E:\VideoDesk\.local`，见第 7 节）：

```powershell
$env:PYTHONPATH='E:\VideoDesk\.local'
& 'E:\VideoDesk\.local\mediacrawler-venv\Scripts\python.exe' `
  'E:\VideoDesk\.local\pyi_wrapper.py' 'E:\VideoDesk\LumaDeskStudio-min.spec' `
  --noconfirm --distpath 'E:\VideoDesk\release\pyi-min2' --workpath 'E:\VideoDesk\.local\pyi-build-min2'
```

产物验证（已通过）：`LumaDeskStudio-cli.exe --version` 输出 `3.4.0`；GUI 启动后 `/api/state` 返回 `version=3.4.0`；`/api/download-center/state` 返回 `workers=3`。

---

## 5. 明确没做的（别当成已完成）

| 需求 | 现状 | 说明 |
| --- | --- | --- |
| 网盘无会员加速 | **未实现** | 参考项目 PanDL 是 GPL 的 Go 引擎，涉及账号/转存/付费限速/许可。当前只支持"你有权访问的直链文件"多连接，不解析百度/夸克/123/Mega 分享页。 |
| 英文自动转中文 / 双语配音 | **未实现** | 当前"双语"只是合并站点已有的中英文字幕轨道，不翻译、不配音。要做需另接翻译 + TTS + 对齐链路。 |
| B 站 4K/8K/HDR/杜比 | **代码就绪，未真机验证** | 本机无大会员登录样本，实测上限 1080P。有登录时按 `fnval=4048` 请求，但真实 4K 是否返回未验证。 |
| 真实双语字幕样本 | **未验证** | 只做了 `_merge_srt` 单元测试；多个 B 站样本字幕接口返回 0 条。 |
| 收藏夹 / UP 主主页 / 稍后再看 URL | **分支已写，未验证** | 只有 `b23.tv` 与合集/多 P 走过真实链接。 |
| 普通网站多连接 | **仅直链扩展名生效** | 其它站点仍走 yt-dlp 单连接。 |
| 3.4.0 便携包上传 GitHub | **未完成** | `v3.4.0` Release 已创建，源码包 + 校验值已上传；1.97 GB 便携包上传两次超时中断，Release 页目前**没有**便携包资产。 |
| 卡顿彻底优化 | **部分完成** | 见第 6 节，仍可继续。 |

---

## 6. 卡顿排查结论

不是单一 bug，是四件事叠加：

1. 旧通用任务池 `WORKERS=1`，下载/分析/抽帧互相排队 → 已给下载独立 3 并发池。
2. `/api/state` 每 2.5 秒返回全量 `jobs/files`（约 22 KB、116 ms），页面反复重绘 → 已加专用 `/api/download-center/state` + 页面隐藏时退避。
3. 页面约 2,444 个 DOM 节点、18 个 `<script>`，长列表与历史任务拖慢渲染 → 已把结果区限制在 280px 内滚动。
4. 便携包 1.95 GB（`engines` 约 1.72 GB），杀软实时扫描 + 从压缩包内运行 + 机械盘会明显拖慢启动 → 已在 README/Release Notes 写明放 SSD、加杀软排除、不要压缩包内运行。

**下一步可做的**：把 `/api/state` 拆成轻量摘要 + 按需拉全量；给任务列表做虚拟滚动；把 `static` 的 18 个脚本合并/延迟加载；启动时延后加载 `playwright`/`yt_dlp` 等重模块。

---

## 7. 已知坑（踩过的，别重复踩）

1. **`platform.machine()` 会挂起**。本机 CPython 的可选 WMI 后端不返回，导致 `platform.machine()` 卡死。
   - 运行时：`desktop/pyi_rth_disable_wmi.py` 已在打包时禁用。
   - 构建时：PyInstaller 进程本身也会中招。需要 `PYTHONPATH=E:\VideoDesk\.local`，因为该目录有 `platform_nowmi.py` 和 `sitecustomize.py`；`pyi_wrapper.py` 会先 patch 再调 `PyInstaller.run()`。**不加这个环境变量，构建会停在 `INFO: Python environment` 不动。**
2. **`ssl.py` 依赖本机专属 CA 文件**。本机 Codex 运行时的 `ssl.py` 在 `SSLContext.__new__` 里会 `load_verify_locations(.../codex-rejected-cas.pem)`。冻结后该文件不在包里，导致 `requests` / `yt-dlp` / B 站接口全部 `FileNotFoundError: [Errno 2]`。
   - 解决：两个 spec 都已条件性把 `codex-rejected-cas.pem` 打进 `_internal`。换构建机若没有这个 patch，这段逻辑会自动跳过，不影响别的机器。
3. **完整 spec 卡在 `collect_all`**。`collect_all('onnxruntime')` 在本机会卡住（连 `import onnxruntime` 都可能几分钟不返回）。要么用 `LumaDeskStudio-min.spec` 覆盖式打包，要么改成 `collect_data_files` + `collect_dynamic_libs`（不 import 包）。
4. **前端 i18n 重建会重复绑定**。`download-center.js` 的 `bind()` 用 `root.__dcBound` 防重；否则切一次语言，点一次示例 chip 会填两条相同链接。
5. **`tab.evaluate` 在隔离 world 里看不到页面全局**。用内置浏览器验证时，`window.vdApi` 在 `evaluate` 里读不到是正常的，不代表前端没加载；要看 DOM 或发请求验证。
6. **PowerShell 里 `$PID` 是只读变量**。写脚本别用 `$pid` 存进程号，会报 `Cannot overwrite variable PID`。
7. **here-string 写 JS/CSS**。用双引号 here-string 写 `i18n-dict.js` 曾把 `\n` 原样写进文件，导致 `Invalid or unexpected token`；用单引号 here-string（`@' ... '@`）写代码文本，写完 `node --check`。
8. **PyInstaller 版本**：本机用 6.22.3。升级前先验证 `hook-PySide6` 与 `hook-yt_dlp` 是否仍兼容。
9. **`omni_device_use` / UIA 的坑**：`listApps/getApp` 可能长时间超时；checkable 按钮在 UIA 里暴露成 CheckBox，不要用 TogglePattern 判断点击。本机偏好是前台操控、不建虚拟桌面。

---

## 8. 验证怎么跑

```powershell
# 单元 / 集成测试
python -m unittest discover -s tests -p "test_*.py"
node --test tests/test_dedup_ui.mjs tests/test_progress_ui.mjs tests/test_sheet_limit.mjs

# 只校验语法
python -m py_compile app.py integrations\download_center.py integrations\fast_download.py
node --check static\download-center.js   # static 下所有 js 都该过

# 下载中心最小回归（需服务在跑，token 从 /api/state 取）
POST /api/download-center/resolve  {"urls":["https://www.bilibili.com/video/BV1GJ411x7h7"],"login":true,"max_items":10}
POST /api/download-center/start    {"items":[...],"output":"...","max_height":360,
                                    "connections":8,
                                    "content":{"video":true,"audio":false,"danmaku":true,
                                               "comments":true,"cover":true,"subtitles":"off",
                                               "audio_format":"m4a","comments_limit":100}}
GET  /api/download-center/state
```

`tests/test_dsh_adapter.mjs` 需要显式设置 `VIDEO_DESK_URL` / `VIDEO_DESK_TEST_VIDEO` / `VIDEO_DESK_TEST_OUTPUT`，否则自动跳过。

---

## 9. 许可与合规红线

- 本项目 **Apache-2.0**。参考项目 `MoyerZhang-Claude/link-downloader` 是 **GPL-3.0**，**没有复制它的任何代码**；实现依据是公开 B 站接口、yt-dlp 公共 API 和自写的 Range 下载器。继续开发时不要贴 GPL 代码进来。
- 不做：绕过会员限速、破解 DRM、解析需要转存/登录的网盘分享页、批量抓取受版权保护内容用于分发。
- `NOTICE` 里已记录 MediaCrawler（非商业学习）、Veyra-NVVideo（GPL）、NeuralScreen（PolyForm）、Waifu2x（个人/商业限制）等第三方约束；分发便携包时必须随包保留这些许可文本。

---

## 10. 交付物与校验

| 文件 | 大小 | SHA256 |
| --- | --- | --- |
| `LumaDesk-Studio-3.4.0-AI-Handoff.zip` | 见 `SHA256SUMS-HANDOFF.txt` | 见同文件 |
| `LumaDesk-Studio-3.4.0-Source.zip` | 33,472,326 | `c9d39edfd31bd0fcd00903eba388e1fa305f683b2d9c7d3087b5725342991b3f` |
| `LumaDesk-Studio-3.4.0-Windows-x64-Portable.zip` | 1,968,506,102 | `1680bb5837457722fb06ec5ba37a3e37a4e1811cb9460cb610cfabcaaf5415f5` |

**AI 交接包不含**：`engines/`（约 2 GB 画质引擎与模型）、`runtime-tools/`（FFmpeg/ffprobe）、`bin/`、`mobile/`、`.build-assets/`、`.local/`（虚拟环境与测试数据）、`output/`、`.git/`（本地历史 1.2 GB）。

需要这些二进制时：要么用同目录的便携包（已含完整运行时），要么在目标机跑 `install.cmd` / `scripts/prepare_merge.py` 重新拉取固定版本。**只靠交接包无法直接双击出成品**，这是刻意的体积取舍。

---

## 11. 建议的接手顺序

1. 读 `docs/RELEASE-3.4.0.md` 了解用户可见变化，再读本文件第 5 节确认边界。
2. 跑 `install.cmd` + `start.cmd`，打开 `http://127.0.0.1:18966`，确认下载中心能解析 `BV1GJ411x7h7`。
3. 优先补三件用户明确提过、但当前不完整的事：
   - 用真实大会员账号验证 4K/8K/HDR/杜比，修 `quality_options` 的排序与提示；
   - 找有中英双字幕轨的真实样本，验证 `_merge_srt` 与 `bilingual.srt` 产物；
   - 把 1.97 GB 便携包分卷（或用 release 的 asset 分片/外部网盘）传上 GitHub Release。
4. 再做性能第二轮：`/api/state` 拆轻量摘要、任务列表虚拟滚动、静态脚本延迟加载。
5. 每次改 `static/*.js` 后跑 `node --check`；改后端后跑 `py_compile` 和第 8 节最小回归。
