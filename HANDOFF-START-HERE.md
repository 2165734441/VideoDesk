# LumaDesk Studio 3.4.0 · 项目交接包

生成日期：2026-12-13（Asia/Shanghai）

这是给另一个 AI 继续开发/测试的项目交接包。它包含源码、测试、交接计划、真实测试报告与修复证据、AI 包生成复现脚本；**不包含生成的视频成品包、release、build、engines、.venv、.git、.local、output**。

## 先读顺序

1. `handoff/00-START-HERE.md`：项目怎么跑、任务是什么。
2. `handoff/05-CURRENT-STATE-2026-12-13.md`：本轮做了什么、修了什么、还剩下什么。
3. `handoff/04-AI-PACK-LOCATIONS.md`：AI 视频成品包放在宿主机的哪里（本包故意不复制）。
4. `verification/TEST-REPORT.md`、`verification/FIX-LOG.md`：真实测试与修复记录。
5. `repro/AI-PACK-PIPELINE.md`：三视频图文包的实际生成链路。

## 5 分钟运行

```powershell
.\install.cmd
.\start.cmd
# 打开 http://127.0.0.1:18966
```

`install.cmd` 会联网安装 Python 依赖、下载固定版 ffprobe、拉取 pinned MediaCrawler。`runtime-tools/*.exe` 与 `third_party/MediaCrawler` 不在包内，是刻意排除的，安装脚本会补齐。

## 重要边界

- AI 视频成品包（400 张原尺寸细节图、423 MB 完整版 ZIP）**不在本包内**，只写了绝对路径。换机器后这些路径不随包迁移。
- 成品包是静态采样，不是逐帧无损视频；OCR 有低置信帧。不要把它宣传成“100% 无漏”。
- 不要把 `release/LumaDesk-Studio-3.4.0-bugfix-final-core.zip` 当作源码基线；它是构建产物，源码以本包 `app.py` / `integrations` / `static` 为准。
- 仓库 HEAD 是 `d28a63e`，但工作区有未提交修改；源码快照已包含这些修改，`handoff/CHANGES.diff` 是源码 diff，`handoff/GIT-STATE.txt` 是完整状态。
