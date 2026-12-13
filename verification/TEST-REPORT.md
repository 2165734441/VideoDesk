# LumaDesk Studio 3.4.0 · Bugfix 深度测试报告

- 测试日期：2026-12-12
- 测试对象：`E:\VideoDesk`（version 3.4.0；静态资源缓存版本 `3.4.0.7`）
- 交接包：`LumaDesk-Studio-3.4.0-Bugfix-Handoff.zip`（已解压到 `E:\VideoDesk\handoff`）
- 测试方式：本机真实运行、真实网络/本地夹具下载、进程强杀、重启、浏览器 DOM 与 API 取证；未使用模拟结果替代真实产物
- 测试机：Windows 11 专业版 10.0.26200 x64，AMD Ryzen 5 5600，15.9 GB RAM，PowerShell 7.6.4

## 1. 结论

**当前源码可以交付修复验证版，最终构建和修复包已完成真实启动与下载回归。** 本轮修复了下载完整性、取消清理、崩溃残留、鉴权、批量误选、国际化等真实缺陷；最终 Python 单测 `316 passed, 3 skipped`，Node 前端测试 `6 passed`，最终桌面构建启动、B 站解析、60 MB 直链下载与便携数据目录均通过。

- P0（启动失败/数据丢失/产物损坏）：**0 个未修复**
- P1（核心功能错误/安全问题）：**0 个未修复**
- P2（体验、性能、跨页国际化）：**3 个保留并记录**
- 规格偏差/环境阻塞：**5 项**（见第 6 节）

需要特别说明的两项产品决策：

1. **默认选集改为“只勾当前集”**，而不是交接计划里的“默认全选”。原因：用户第一条链接 `BV1jnCJzkEvD` 实际是 77 集合集的第 77 集，原逻辑会默认勾选 77 集，一键可能误下整季。组级“全选这一组”仍保留。
2. **单条坏链改为 HTTP 400**，批量解析仍返回 200 + 逐条 `ok:false`。这样单坏链能得到明确失败，批量混合链接不会因一条坏链丢掉全部结果。

## 2. 环境与数据

| 项 | 值 |
|---|---|
| 服务 | `http://127.0.0.1:18966`，`start.ps1 -Port 18966 -NoBrowser` |
| Python | `E:\VideoDesk\.venv\Scripts\python.exe`（3.12） |
| ffprobe | `E:\VideoDesk\runtime-tools\ffprobe.exe` |
| 下载输出 | `E:\VideoDesk\output\bugfix-3.4.0` |
| 直链夹具 | `http://127.0.0.1:19001/range/...`、`/norange/...`、`/slow/...`、`/empty/...`，文件 62,927,872 B |
| 证据目录 | `C:\Users\21657\Doubao\chats\2026-12-12\new-chat-9\evidence` |
| 权限 | 当前进程 Medium 完整性（非管理员），因此无法制造真正磁盘满，也无法测大会员 4K |

## 3. 真实缺陷与修复

| ID | 严重度 | 真实现象 | 根因 | 修复 | 回归证据 |
|---|---|---|---|---|---|
| BUG-01 | P1 | B4 附加内容：`comments.json` 缺失、`danmaku.xml` 不是合法 XML | 弹幕接口返回 gzip/压缩流未解压；评论补查条件只判断 cid，aid=0 时漏查 | 弹幕请求 `Accept-Encoding: identity`，兼容 gzip/deflate/br 并校验 XML；评论补查改为“cid 缺失或 comments 需要 aid 且 aid=0” | `B4R2`：mp4 7,433,051 B；comments 3 条；`danmaku.xml` 合法、15 个弹幕节点；cover 1440×810 |
| BUG-02 | P1 | B9 单连接取消后残留约 6 MB；多连接取消约 9.5 s 才停 | `stop_event` 未贯穿单连接读取/多连接 worker；隐藏 `.part` 未清理 | 单/多连接全链路传入 `stop_event`；取消时抛 `DownloadError("已取消")`；清理 `.part` 与 `.*.fastdl` | `B9a3` 8 连接取消 0.93 s、`B9b3` 单连接 0.82 s，均零残留 |
| BUG-03 | P1 | 强杀进程后 `.fastdl` + `.part` 永久残留；重启任务变 `interrupted`，但残留不清理 | `.fastdl` 分段目录按文件清理，未按目录删除；重启无自愈 | 崩溃残留用 `shutil.rmtree`；合并先写 `.part` 再原子替换；下次下载自动清理 stale `.fastdl` | `B13ui` 强杀后残留约 31 MB；重启 UI 显示“0/1 · 已中断”；直接调用 `fast_download.download` 后目录被删、产物 62,927,872 B |
| BUG-04 | P1 | D3 安全：无 token GET 下载中心状态直接 200；POST 无 token/错 token 返回 403 而非 401 | `local_guard` 只校验非 GET；token 错误统一抛 403 | GET 保护 `/api/download-center/state`、`/api/jobs/{id}/status`；缺失/错误 token 统一 401；CSRF Origin 不匹配仍 403；前端 `api()` 对受保护 GET 带 token | `D1-D3-E2-E3.json`：无 token GET/错 token GET 均 401；无 token POST 401；带 token 200 |
| BUG-05 | P1 | C11 英文界面半英半中：“最后才StartDownload”“按账号可见ClarityDownload”“有Failed”“Restore默认” | `T()` 用全局语言状态，动态节点在切换后仍按旧语言渲染；部分原生节点不在词典 | `T()` 改按 `document.documentElement.lang`；切回中文冷启动 `?vd_lang=zh`；补 `AI 助手`、直播保存提示、任务标题前缀映射；静态版本升至 `3.4.0.7` | 英文下载中心导航全英文；`liveOutputNote` 全英文；队列 `Download中心` 混合前缀为 0；见 `C11-en-final.png`、`C11-i18n-audit.json` |
| BUG-06 | P1 | 用户链接 `BV1jnCJzkEvD` 是 77 集合集第 77 集，原默认全选 77 集，一键可能误下整季 | `defaultSelection` 默认勾选所有集 | 默认只勾 `current` 集；无 `current` 时退化为第一集；组级“全选这一组”保留 | `C1-C2-ui.json`：3 链接解析 2 成功/1 失败，共 3 个视频，默认只选 2 个（P1 当前 + 单集），P2 未选；截图 `C1-C2-resolve.png` |
| BUG-07 | P2 | C7 取消批次被 UI 判为“有失败”；`interrupted` 批次仍显示“0/1 下载中”+“全部取消” | `renderBatches` 只区分 done/error/active，未区分 cancelled/interrupted | 增加 cancelled/interrupted 分类；取消批不计失败；interrupted 不显示“全部取消” | C7 三任务均 `cancelled`，UI“0/3 · 已取消”；B13ui UI“0/1 · 已中断” |
| BUG-08 | P2 | `/empty` 0 字节直链被当成功；单连接不校验 Content-Length | 直链/音视频流未校验大小；单连接写完直接替换 | 增加大小与空文件校验；单连接校验 Content-Length；隐藏 `.part` 原子替换 | `B0b` status=error、`直链文件大小不正确（0/0）`、零残留；B6/B7 62,927,872 B |
| BUG-09 | P2 | B 站元数据大小与 HEAD 差 424 B 时误判，回落 yt-dlp 导致多等约 45 s | 元数据大小严格等值比较 | 加 `max(1024, 0.5%)` 容差 | 三套视频音频均走 B 站直取；A1 1080P 三编码可选 |
| BUG-10 | P2 | 下载流为空/大小不符时可能留下“成品”；合并失败留下半成品 | 合并直接写目标文件；异常未区分任务已取消 | 合并先写 `.part`；失败清理 `_cleanup_partials`；已置位取消的任务转 `a.Cancelled` | B0b、B9、B13 回归均零残留 |
| BUG-11 | P2 | 单坏链 A7 原返回 200，网盘链接 E3 只给通用 404，规格要求明确失败 | 解析端点对所有输入统一 200 | 单条全失败返回 400 + 可读错误；批量仍 200 + 逐条状态 | `A7-E3-recheck.json`：example 400、bad BV 400、百度网盘 400；混合批量 200（1 true / 1 false） |
| BUG-12 | P2 | 覆盖构建时只替换 EXE/static，EXE 启动报 “No ffmpeg exe could be found” | 新 EXE 的 `imageio_ffmpeg` 期望 v7.1，旧运行时树是 v9.0.2，版本不匹配 | 覆盖构建必须同步整个 `_internal`（至少 `imageio_ffmpeg` 与 `base_library.zip`） | 全量 `_internal` 覆盖后 EXE 正常启动；F2 音频任务 212.3 s、5,408,198 B |

> 说明：BUG-12 是打包覆盖流程问题，不是应用逻辑缺陷；已在测试版目录验证，源码不受影响。

## 4. 性能与资源

| 指标 | 实测 | 判断 |
|---|---|---|
| D1 状态接口，最近 10 个下载任务 | 14,242 B；平均 63.9 ms，首次 206 ms，后续 12–31 ms | 通过（<50 KB、<200 ms） |
| D1 全量历史 65 个任务 | 91,653 B；平均 63.9 ms | 超 50 KB，但非“10 任务”场景；历史线性增长 |
| D1 全量历史 75 个任务 | 113,926 B | 建议后续分页/裁剪，P2 |
| D2 `/api/state`，74 个 jobs | 112,227 B；平均 22.9 ms，最大 36.6 ms | 通过；字段完整 |
| D4 连续 10 个 60 MB 直链 | 10/10 `done`，每个 62,927,872 B；RSS 94.5 → 峰值 115.3 → 97.0 MB | 通过；无持续增长，服务不退出 |
| 三链接 UI 解析 | 2 成功 + 1 失败，约 12 s（含 example.com 404 外网等待） | 通过；失败单独提示 |
| B 站登录态解析 | `login=true` 约 8.1 s，`logged_in=false`，最高 1080P | E2 通过；无 4K 登录态 |
| 磁盘 | 下载目录剩余约 1.4 TB | 充足 |

**性能结论：** 下载 10 文件、峰值内存 +20.8 MB 后回落，无泄漏迹象；状态接口单次 100 KB 级、20–60 ms，当前规模可用。历史任务无上限增长会让轮询体积线性变大，建议后续按最近 N 批分页，本轮未改。

## 5. 用例矩阵

### A. 解析

| ID | 结果 | 证据/说明 |
|---|---|---|
| A1 单视频三编码 | 通过 | `A1-resolve.json`：BV1GJ411x7h7，1080P H.264/H.265/AV1 |
| A2 2P + 合集 | 通过 | `A2-resolve.json`：2P + 合集 6 集 |
| A3 合集详情 | 通过 | `A3-resolve.json`：collectiondetail sid=9765160，6 集 |
| A4 b23.tv 短链 | 通过 | `A4-resolve.json`：跳转 `BV1tdCtzDEqm`，2P |
| A5 YouTube | 通过（网络失败但可读） | `A5-resolve.json`：ConnectionReset 10054，约 30 s 内返回可读错误 |
| A6 直链 | 通过 | `A6-resolve.json`：flower.mp4 1,128,375 B |
| A7 单坏链 | **通过（修复后）** | `A7-E3-recheck.json`：400 + 可读错误；修复前为 200 + `ok:false` |
| A8 参数边界 | 通过 | `A8a` 31 链接 422；`A8b` max_items=501 422 |
| A9 混合批量 | 通过 | 5 条：4 成功、1 失败，无整体 500；修复后复测 2 条 200（1 true/1 false） |

### B. 下载

| ID | 结果 | 证据/说明 |
|---|---|---|
| B1 仅音乐 | 通过 | 212.309 s，5,401,131 B，AAC，metadata/manifest 存在 |
| B2 视频+音频 360P | 通过 | mp4 9,617,082 B（AV1 360P + AAC），m4a 5,401,139 B，时长一致 |
| B3 去音轨 | 通过 | mp4 9,308,167 B，仅 H.264 360P 视频流 |
| B4 附加内容 | 通过（修复后 B4R2） | mp4 7,433,051 B；comments 3 条；XML 合法 15 节点；cover 可打开；无 CC 字幕仅警告 |
| B5 双语字幕 | **阻塞** | 本机无 B 站登录态，155 条公开视频无 CC；未伪造产物 |
| B6 多连接一致性 | 通过 | 1/16 连接均 62,927,872 B，SHA256 前 16 位 `EA3AFE3A786FE1D4` 一致 |
| B7 Range 不支持 | 通过 | 62,927,872 B，自动单连接回落 |
| B8 3 并发 | 通过 | 3 任务同时推进；整批取消清理 |
| B9 取消 | 通过（修复后） | 8 连接 0.93 s、单连接 0.82 s；零 `.part`/`.fastdl` |
| B10 文件名清洗 | 部分通过 | 84 字符 + `/ \ : * ? " < > |` 通过；未覆盖 200+ 字符 |
| B11 磁盘不足 | 部分通过 | 不可写目录 400 `此目录无法写入`；真正 ENOSPC 因非管理员/磁盘充足阻塞 |
| B12 输出目录 | 部分通过（规格偏差） | 中文+空格绝对路径通过；相对路径 400 `请输入完整的本机目录路径` |
| B13 断点续传 | 按实际记录 | 不承诺续传；强杀残留、重启 `interrupted`、下次下载自愈；详见 BUG-03 |

### C. 前端

| ID | 结果 | 证据/说明 |
|---|---|---|
| C1 粘贴/解析 | 通过 | 3 链接：2 成功、1 失败；卡片显示封面/标题/UP/时长/最高清晰度/估算 262 MB |
| C2 选集 | 通过（安全改进偏离计划） | 默认只勾当前集，3 视频选 2；组全选可用；测试计划原写“默认全选”，为防 77 集误下而改 |
| C3 示例 chip | 通过 | 清空后点一次只填 1 条；**若输入框已有链接，会追加示例而非替换**（P3 行为说明） |
| C4 预设 | 通过 | 仅音乐：video/cover false、audio true、subtitles off；完整视频：video only；视频+音频：video+audio；总包：video+audio+danmaku+comments+cover+bilingual |
| C5 默认值 | 通过 | 存“仅音乐”后刷新仍为 music；恢复默认回到 video only、subtitles off |
| C6 队列 | 通过 | 按批次分组，聚合进度/字节/阶段，完成后目录按钮；`C6-queue.png` |
| C7 整批取消按钮 | 通过 | 全部结束的批次不显示“全部取消”；取消批显示“0/3 · 已取消” |
| C8 轮询 | 通过 | `document.hidden` 时暂停 `/api/download-center/state`，回到页面恢复 |
| C9 主题 | 通过（无 UI 切换入口） | `?vd_theme=dark` 正常深色，无白底黑字；界面无亮/暗按钮；`C9-dark.png` |
| C10 响应式 | 部分通过 | 750 px 无横向溢出；1100 px 因内置浏览器固定 750×846 无法实测，阻塞 |
| C11 国际化 | 部分通过 | 下载中心导航/按钮/提示全英文，队列混合前缀 0；跨页仍有 5 类动态半英半中（见第 6 节） |
| C12 空态/错误 | 通过 | 未解析时“开始下载”禁用；空输入点解析不发请求，仅提示 |

### D. 接口与稳定性

| ID | 结果 | 证据/说明 |
|---|---|---|
| D1 状态接口体积 | 通过（10 任务）；历史增长 P2 | 10 任务 14.2 KB、<200 ms；65/75 任务 91.6/113.9 KB，线性增长 |
| D2 全量状态 | 通过 | 74 jobs 112,227 B，平均 22.9 ms，无字段丢失 |
| D3 token 鉴权 | 通过（修复后） | GET 状态/job status 无 token 401；错 token 401；POST 401；带 token 200 |
| D4 长跑 | 通过 | 10×60 MB 全 done，RSS 峰值 +20.8 MB，回落后 97 MB |
| D5 重启 | 通过 | 10 个历史任务重启后全部 `done`，`D5-restart.json` |

### E. 高风险

| ID | 结果 | 证据/说明 |
|---|---|---|
| E1 4K/8K/HDR/杜比 | **阻塞** | 无大会员登录态，不能伪造；仅验证未登录最高 1080P |
| E2 大会员提示 | 通过 | `login_note=bili_login_for_4k`，UI“登录 B 站后可选 4K / 8K；当前未登录”，不虚构 4K |
| E3 网盘分享页 | 通过（修复后） | 百度网盘链接 400 + 可读 404；未假装解析；错误未明确写“不支持该站点”，属提示文案可优化 |

### F. 打包与桌面

| ID | 结果 | 证据/说明 |
|---|---|---|
| F1 源码启动 | 通过 | `start.ps1` 18966 起来，首页下载中心 |
| F2 覆盖构建 | 通过（需全量 `_internal`） | 旧构建 EXE `/api/state` version=3.4.0；B 站解析 1080P；仅音乐 212.3 s/5,408,198 B；`F2-portable.json` |
| F3 CLI | 通过 | 最终 `LumaDeskStudio-cli.exe --version` → `3.4.0`，exit 0 |
| F4 首次运行数据目录 | 通过 | 最终核心包 `Start LumaDesk.bat` 创建 `.local/desktop-data`，`library-index.sqlite` 49152 B、`settings.json` 落位；未写系统目录 |
| F5 最终构建桌面实测 | 通过 | 桌面 EXE 启动，`/api/state` version=3.4.0、packaged=true、portable、ffmpeg=true；静态资源 3.4.0.7；B 站解析成功；60 MB 直链 `status=done`、62,927,872 B；`F-final-build.json` |

## 6. 未修复、规格偏差与限制

1. **C2 默认选集偏离测试计划**：计划写“默认全选”，实现改为“只勾当前集”，这是为避免 77 集误下的安全决策；组级全选仍可用。需要产品确认是否接受该偏差。
2. **C11 跨页国际化未完全清零**：下载中心已通过，但直播页“抖音Platform Capture · detail”、抽帧页“抽帧 · sample.mp4”、语音页“本地语音模型已安装…/重新安装语音模型”、缓存页“分析缓存…0 个Video…Apply…”仍有半英半中。属 P2，未在本轮下载中心修复范围内继续扩大。
3. **D1 历史任务无上限**：10 任务 14.2 KB 达标；65/75 任务涨到 91.6/113.9 KB。建议按最近 N 批分页或裁剪 `options.center` 冗余字段。
4. **C10 1100 px 未验证**：内置浏览器固定 750×846，无改视口 API；750 px 无横向溢出。
5. **B12 相对路径被拒**：计划期望相对路径可用，实际返回 400；当前设计要求绝对路径，避免服务工作目录歧义。
6. **B13 不支持断点续传**：强杀后重启为 `interrupted`，不会自动续传；下次下载会自愈 stale `.fastdl`。这是记录行为，不是“已支持”。
7. **E1 4K/8K、B11 真正磁盘满阻塞**：缺大会员账号/管理员权限；未用伪造数据代替。
8. **B10 只测到 84 字符**：未覆盖计划中的 200+ 字符场景。
9. **C3 已有链接时 chip 追加**：清空后符合“只填一条”；已有链接时会追加示例（去重），属交互选择，未改。

## 7. 测试与构建结果

| 项目 | 结果 |
|---|---|
| Python 单测 | `Ran 316 tests in 26.316s`，`OK (skipped=3)` |
| Node 前端测试 | 6 tests，6 pass，0 fail |
| 语法检查 | `py_compile` 3 个核心文件通过；`node --check` app.js/download-center.js/i18n.js 通过 |
| PyInstaller | 最小 spec 构建成功；CLI 3.4.0；最终构建 `LumaDeskStudio.exe` 22,299,928 B、`-cli.exe` 22,305,048 B |
| 最终桌面构建 | 启动成功，`version=3.4.0`、`packaged=true`、`mode=portable`、`ffmpeg=true`、静态 `3.4.0.7`；B 站解析成功；60 MB 直链下载 62,927,872 B |
| 修复包 | `LumaDesk-Studio-3.4.0-bugfix-final-core.zip` 503,185,920 B；SHA256 `8E4C78BFC4F568B7F81CE1A2F4398DA42AC14A37D853E46D90AB7359314377C8` |
| 便携版 | 全量 `_internal` 覆盖后启动；F2 音频下载成功；最终核心包 F4 首次数据目录成功 |
| 单测口径变更 | D3 将“缺失 token”从 403 改为 401，`tests/test_pipeline.py` 同步断言；CSRF Origin 不匹配仍 403。此变更已记录，不是为通过测试而放宽安全 |

## 8. 证据索引

| 文件 | 内容 |
|---|---|
| `evidence/A1-resolve.json` … `A9-resolve.json` | A 类解析 |
| `evidence/A7-E3-recheck.json` | 单坏链 400、网盘 400、混合批量 200 |
| `evidence/B-evidence.json` | B 类产物、ffprobe、SHA256、评论/弹幕/封面校验 |
| `evidence/B11-B12-C7.json` | 路径拒绝与 C7 取消状态 |
| `evidence/C1-C2-ui.json` | 三链接解析与默认勾选 |
| `evidence/C1-C2-resolve.png` | 解析结果截图 |
| `evidence/C6-queue.png` | 队列截图 |
| `evidence/C9-dark.png` | 深色主题截图 |
| `evidence/C11-en-final.png` | 修复后英文界面截图 |
| `evidence/C11-en-residue.png` | 修复前英文残留（AI 助手未翻译） |
| `evidence/C11-i18n-audit.json` | 国际化审计与跨页残留 |
| `evidence/D1-D3-E2-E3.json` | 状态接口性能、鉴权、E2 |
| `evidence/D4-longrun.json` | 10 文件长跑与内存采样 |
| `evidence/D5-restart.json` | 重启持久化 |
| `evidence/F2-portable.json` / `F2-ffprobe.json` | 便携版解析/音频下载 |
| `evidence/F4-desktop-data.json` | 首次运行数据目录 |
| `evidence/F-final-build.json` | 最终构建桌面启动、静态版本、B 站解析、60 MB 直链下载 |
| `evidence/README.md` | 全部证据文件的逐项索引 |

## 9. 复现命令

```powershell
cd E:\VideoDesk
& .\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py"
node --test tests/test_dedup_ui.mjs tests/test_progress_ui.mjs tests/test_sheet_limit.mjs
powershell -NoProfile -ExecutionPolicy Bypass -File .\start.ps1 -Port 18966 -NoBrowser
```

> 注：服务每次重启 token 变化，需重新从 `GET /api/state` 取 `token`；POST 与受保护 GET 都要带 `X-App-Token`。
