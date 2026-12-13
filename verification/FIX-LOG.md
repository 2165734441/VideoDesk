# LumaDesk Studio 3.4.0 · 修复清单（FIX-LOG）

- 日期：2026-12-12
- 基线：`E:\VideoDesk` version 3.4.0
- 最终静态资源版本：`3.4.0.7`（`static/index.html` 中 34 处引用）
- 代码变更统计（`git diff --numstat`）：

| 文件 | 新增 | 删除 |
|---|---:|---:|
| `app.py` | 91 | 7 |
| `integrations/download_center.py` | 146 | 34 |
| `integrations/fast_download.py` | 81 | 31 |
| `static/app.js` | 8 | 3 |
| `static/download-center.js` | 83 | 28 |
| `static/i18n.js` | 30 | 0 |
| `static/index.html` | 87 | 33（含 34 处版本号替换） |
| `tests/test_pipeline.py` | 2 | 1 |

> 说明：仓库工作区还存在本轮之外的未提交改动（如 `mcp/`、`integrations/agent_chat.py`、画质引擎与 spec、`release/` 词典删除等），它们属于交接前或并行工作留下的状态。本清单只列本轮实际修改并回归的文件；未回滚、未覆盖这些既有改动。

## 1. 后端与下载完整性

### `integrations/download_center.py`

- 弹幕：请求加 `Accept-Encoding: identity`；响应按 gzip/deflate/raw-deflate/br 解压；写盘前校验 XML 头，避免把压缩流/HTML 当 XML 保存。
- 评论：补查条件改为“cid 缺失，或 comments 需要 aid 且 aid=0”；修复 B4 `comments.json` 缺失。
- 直链/音视频流：增加大小校验与空文件校验；0 字节不再当成功。
- 取消/失败：清理隐藏 `.part`、`.fastdl` 目录；异常时若任务事件已置位，转 `a.Cancelled`，避免取消任务被标 error。
- B 站元数据：大小比较加 `max(1024, 0.5%)` 容差，避免 424 B 差异误判导致回落 yt-dlp。
- season：分集增加 `current` 标记，供前端默认只勾当前集。

### `integrations/fast_download.py`

- 单连接：校验 Content-Length；隐藏 `.part` 写完后原子替换目标文件。
- `stop_event`：贯穿单连接与多连接 worker/分段循环；取消后抛 `DownloadError("已取消")`。
- 多连接：取消时不再等所有分段自然结束；崩溃残留 `.fastdl` 用 `shutil.rmtree` 整目录删除。
- 合并：先写 `.part`，成功后再替换；失败清理半成品。

### `app.py`

- `local_guard`：缺失/错误 token 统一 401；CSRF Origin 不匹配仍 403。
- GET 保护：`/api/download-center/state`、`/api/jobs/{id}/status` 需 token；其余 GET 保持公开。
- `/api/download-center/resolve`：单条链接全部失败返回 400 + 可读错误；批量仍 200 + 逐条 `ok:false`，不丢整批结果。
- token 比较继续使用 `X-App-Token`。

## 2. 前端

### `static/download-center.js`

- `T()` 改按 `document.documentElement.lang` 判断语言，修复动态节点切换后仍渲染旧语言。
- `statusLabel` 增加 `interrupted`。
- `renderBatches` 区分 done/error/cancelled/interrupted/active；取消批不再算失败；interrupted 不显示“全部取消”。
- `defaultSelection` 默认只勾 `current` 集；无 `current` 时选第一集；组级“全选这一组”保留。

### `static/i18n.js`

- 切回中文使用 `location.replace(...?vd_lang=zh)` 冷启动，清除动态节点上的英文污染。
- 补精确映射：`AI 助手 → AI Assistant`、`双引擎已安装 → Both engines installed`。
- 补直播保存提示的完整英文句式（保留动态路径）。
- 补任务标题前缀：`下载中心 · ` / `Download中心 · ` → `Download center · `。

### `static/app.js`

- `api()` 对受保护 GET 附带 `X-App-Token`，避免刷新后 401。

### `static/index.html`

- 静态资源版本 `3.4.0.1 → 3.4.0.7`，强制刷新缓存（中间经过 .2/.3/.4/.5/.6）。

## 3. 测试口径变更

`tests/test_pipeline.py`：

```python
# 缺少会话 token 属于“未认证”，返回 401；带合法 token 但 Origin 不匹配才返回 403。
self.assertEqual(caught.exception.code, 401)
```

原断言为 403，对应旧实现；D3 规格要求 401。此变更不是降低安全门槛，CSRF Origin 校验仍然保留并返回 403。

## 4. 依赖与构建

- **未新增运行时依赖**，`requirements.txt` / `requirements-lock.txt` 未改。
- 为跑全量测试，临时在 `.venv` 安装：`pytest`、`httpx2`、`PySide6`、`psutil`；为回归打包安装 `pyinstaller`。这些只用于测试/构建，未写入运行依赖清单。
- PyInstaller 最小 spec 构建成功；CLI 输出 `3.4.0`。
- 便携版覆盖必须同步整个 `_internal`：只替换 EXE/static 会因 `imageio_ffmpeg` v7.1/v9.0.2 版本不匹配报 “No ffmpeg exe could be found”。

## 5. 回归结果

| 用例 | 结果 |
|---|---|
| B4R2 附加内容 | 通过：mp4 7,433,051 B；comments 3；XML 合法 15 节点；cover 1440×810 |
| B6r1/B6r16 | 通过：均 62,927,872 B，SHA256 前 16 位 `EA3AFE3A786FE1D4` |
| B7r | 通过：62,927,872 B |
| B9a3/B9b3 | 通过：0.93 s / 0.82 s，零残留 |
| B0b | 通过：0 B 任务 error，零残留 |
| D3 | 通过：无/错 token 401；带 token 200 |
| B13ui | 通过：强杀残留 → 重启 `interrupted` → UI“0/1 · 已中断”；stale `.fastdl` 下次下载自愈 |
| C7 | 通过：`0/3 · 已取消` |
| C11 | 下载中心通过；跨页动态文案仍有 P2 残留 |
| A7/E3 | 通过：单坏链/网盘 400 + 可读错误；混合批量 200 |
| F1 源码启动 | 通过：`start.ps1` 18966，下载中心可访问 |
| F5 最终桌面构建 | 通过：`/api/state` 3.4.0 / packaged / portable / ffmpeg；静态 3.4.0.7；B 站解析成功；60 MB 直链 62,927,872 B |
| F4 最终核心包 | 通过：`Start LumaDesk.bat` 创建 `.local/desktop-data`，`library-index.sqlite` 49152 B |
| Python 单测 | `316 passed, 3 skipped` |
| Node 测试 | `6 passed` |

## 7. 最终交付构建

- 最终 PyInstaller 输出：`E:\VideoDesk\build\bugfix-final-dist\LumaDeskStudio`
- `LumaDeskStudio.exe` 22,299,928 B；`LumaDeskStudio-cli.exe` 22,305,048 B
- `LumaDeskStudio-cli.exe --version` → `3.4.0`，exit 0
- 静态资源版本 `3.4.0.7`；内置 `ffmpeg-win-x86_64-v7.1.exe` 87,638,016 B
- 最终桌面 EXE 启动后：`version=3.4.0`、`packaged=true`、`mode=portable`、`ffmpeg=true`；B 站解析成功；60 MB 直链 `done`、62,927,872 B
- 修复包：`LumaDesk-Studio-3.4.0-bugfix-final-core.zip` 503,185,920 B
  - SHA256 `8E4C78BFC4F568B7F81CE1A2F4398DA42AC14A37D853E46D90AB7359314377C8`
  - 含 EXE、`_internal`、启动脚本、协议与说明；不含 `engines/` AI 模型
- 覆盖安装必须同步整个 `_internal`，只替换 EXE/static 会触发 `imageio_ffmpeg` v7.1/v9.0.2 不匹配。

## 8. 保留决策

- **C2 默认只勾当前集**：测试计划原写“默认全选”；为避免 77 集合集误下 77 集，改为 current-only，组级全选仍可用。需产品确认。
- **B12 相对路径拒绝**：保持绝对路径设计，返回 400。
- **B13 不承诺续传**：只保证强杀后状态可恢复、残留可清理；不伪造“支持断点续传”。
- **D1 历史增长**：10 任务达标；未改分页，避免本轮扩大接口契约。
- **C3 已有链接时 chip 追加**：清空后符合“一条”；已有链接时去重追加，未改。
