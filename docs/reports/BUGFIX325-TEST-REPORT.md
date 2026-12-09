# 3.2.5 修复报告：抖音采集的人机验证窗口

## 问题

用户在抖音关键词采集中看到「平台弹出了验证码……请在映格登录浏览器里手动完成验证后，再读取一次」，但界面上没有可用的验证入口：验证页不在前台，点「切到验证窗口」也超时失败。MediaCrawler 路径还会把裸 403/412 误判成必须人工验证。

## 根因

1. `collect.scan` 只有 90 秒等待，等待期间任务状态不更新；超时文案让用户点一个当时不存在的按钮。
2. `/api/collect/verify` 依赖单线程 browser worker；scan 等待验证时 worker 被占用，请求排队 20 秒后超时。
3. `bring_page_to_front` 只按页面标题匹配原生窗口；标题为空就不拉起，`SetForegroundWindow` 被拒绝时没有兜底。
4. 收藏夹 / 主页简介 / B 站收藏夹遇到验证直接 `raise ValueError`，不拉窗口。
5. `manual_gate` 把裸 `403`/`412` 当验证码，且不检查网页端是否真的有 challenge，也不会自动检测验证页消失。

## 修改

- 新增 `integrations/verify_window.py`：按浏览器 `--user-data-dir` 反查 msedge/chrome PID，枚举可见顶层窗口，`ShowWindow` + `AttachThreadInput` + `SetForegroundWindow`，失败时 HWND_TOPMOST 兜底；离屏窗口移回主屏；PID 查询带短缓存。
- `login_browser.py`：`focus()` 在 worker 忙时直接按 profile/标题拉窗口并立即返回，不再排队；`bring_page_to_front` 委托 `raise_window`；记录最后页面标题。
- `collect.py`：`STATE` 增加验证码容器/iframe 可见性检测；`_wait_for_manual_verification` 统一负责拉窗口、更新任务状态、等待 `.resume` 或页面恢复；批量任务等待 300 秒；收藏夹/主页/B 站收藏夹命中验证时保留页面并提示；`_browser_result` 超时覆盖等待时间；新增 `POST /api/collect/resume`。
- `app.py`：`crawl_platform` 发现等待文件时主动拉采集浏览器；新增 `POST /api/jobs/{id}/verify`；`/api/jobs/{id}/resume` 支持 collect 等待任务。
- `manual_gate.py`：去掉裸 403/412 误判；命中后先确认页面真的有 challenge，没有就把页面导航到目标/搜索/首页再判断；写 control 文件带 `challenge`；轮询 `.resume` 或 challenge 消失，900 秒上限；恢复后回首页并刷新 Cookie。
- 前端：等待中的 collect/crawler 任务卡增加「打开验证窗口」「我已完成验证，继续」；采集页提示改为自动切前台 + 自动继续。

## 验证

- `py_compile`：6 个改动 Python 文件通过；`node --check static/app.js` 通过。
- `pytest tests/test_manual_gate.py tests/test_collect1123.py tests/test_login_browser.py`：36 项通过。
- `pytest tests/test_workflows25.py tests/test_batch_pipeline.py tests/test_stability.py tests/test_runtime_compatibility.py`：44 项 + 5 subtests 通过。
- 真实 Edge 窗口：`raise_window` 按 profile、按标题均返回 True；`LoginBrowser.focus()` 正常与 worker 占用两种路径均成功，占用时 0.0 秒返回。
- 真实验证页（本地 `file://`，标题「验证码中间页」+ `#captcha_container`）：`_wait_for_manual_verification(page, 3)` 正确触发 `on_wait`、3.9 秒后返回 False，窗口被拉起，页面保留。
- 打包后 `映格画质工作室-cli.exe --headless smoke.json` 返回预期错误码 2，说明 PySide6/应用模块可加载。
- 打包 `_internal` 与 3.2.4 对照：补齐 `cv2`、`onnxruntime`、`pandas`、`shapely`、`sherpa_onnx`、`pyclipper`、`pytz`、`sqlalchemy`、`asyncmy`、`markupsafe`；`integrations` 41 个模块全部在包内（含新增 `verify_window`）。

## 已知限制

- 无法用脚本复现抖音真实滑块；最终验收需要用户在自己的账号上跑一次关键词批量。
- 3.2.4 便携包本来就没有 MediaCrawler 运行时，`crawler_available()` 为假；`manual_gate` 修复主要服务源码运行和未来打包。
- 不会自动识别、点击或破解验证码；验证始终由用户完成。

## 产物

- `release/映格VideoDesk-3.2.5-便携版/`
- `release/映格VideoDesk-3.2.5-便携版.zip`
- `release/映格VideoDesk-3.2.5-便携版-SHA256.txt`
