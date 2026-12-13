# AI 成品包位置（本包不复制）

这些是本机绝对路径。交接包故意不包含这些大文件/成品包，避免重复几百 MB。

## 三视频图文分析包（本轮制作）

- 文件夹：`C:\Users\21657\Doubao\chats\2026-12-12\new-chat-9\AI视频图文分析包-3个B站视频`
- 给AI上传版：`C:\Users\21657\Doubao\chats\2026-12-12\new-chat-9\AI视频图文分析包-3个B站视频\01-土豆姐7条提示词\给AI上传版`、`C:\Users\21657\Doubao\chats\2026-12-12\new-chat-9\AI视频图文分析包-3个B站视频\02-DSH会议桌\给AI上传版`、`C:\Users\21657\Doubao\chats\2026-12-12\new-chat-9\AI视频图文分析包-3个B站视频\03-ClawsGO科研自动化\给AI上传版`
- 给AI上传版 ZIP：`C:\Users\21657\Doubao\chats\2026-12-12\new-chat-9\AI视频图文分析包-给AI上传版.zip`（74,458,407 B，SHA256 `8A52D1D8E697BBFF9E0B517F28A3F2AA47D4878A89B7A18A8EFA8A33AF901981`）
- 完整核验版 ZIP：`C:\Users\21657\Doubao\chats\2026-12-12\new-chat-9\AI视频图文分析包-完整核验版.zip`（443,859,854 B，SHA256 `D4C0A99EFE4FB399B3402889DE1060DBC54F3C31EFA75507699EC66402BB9B4A`）
- 完整核验版：`C:\Users\21657\Doubao\chats\2026-12-12\new-chat-9\AI视频图文分析包-3个B站视频\01-土豆姐7条提示词\完整核验版`、`C:\Users\21657\Doubao\chats\2026-12-12\new-chat-9\AI视频图文分析包-3个B站视频\02-DSH会议桌\完整核验版`、`C:\Users\21657\Doubao\chats\2026-12-12\new-chat-9\AI视频图文分析包-3个B站视频\03-ClawsGO科研自动化\完整核验版`

关键数字：400 个采样帧（01=120、02=180、03=100）；46 张 9 宫格；400 张原尺寸细节图；上传版 58 张图、约 71 MB；完整版约 423 MB。02 只分析 P1，P2 是旧版重复内容。

## 旧语音版（不完整，仅作历史）

- 文件夹：`C:\Users\21657\Doubao\chats\2026-12-12\new-chat-9\AI视频分析包-3个B站视频`
- ZIP：`C:\Users\21657\Doubao\chats\2026-12-12\new-chat-9\AI视频分析包-3个B站视频.zip`
- 问题：只有口述/音频，没有图片；不是完整的视频图文包。

## 生成过程与中间产物

- 根目录：`E:\VideoDesk\output\ai-visual-2026-12-13`
- 下载视频：`E:\VideoDesk\output\ai-visual-2026-12-13\downloads`
- 转写 SRT：`E:\VideoDesk\output\ai-visual-2026-12-13\transcripts`
- 分析任务：`E:\VideoDesk\output\ai-visual-2026-12-13\analysis`
- 最终整理：`E:\VideoDesk\output\ai-visual-2026-12-13\final\AI视频图文分析包-3个B站视频`
- 运行日志：`E:\VideoDesk\output\ai-visual-2026-12-13\run.log`、`E:\VideoDesk\output\ai-visual-2026-12-13\final-result.json`

## 其他大产物（不随包复制）

- 修复版程序核心包：`E:\VideoDesk\release\LumaDesk-Studio-3.4.0-bugfix-final-core.zip`（本机实测 503,185,920 B，SHA256 `8E4C78BFC4F568B7F81CE1A2F4398DA42AC14A37D853E46D90AB7359314377C8`）
- 测试证据 ZIP：`C:\Users\21657\Doubao\chats\2026-12-12\new-chat-9\evidence.zip`
- 项目 release 目录：`E:\VideoDesk\release`（约 27 GB，含多个历史版本与构建产物）
- 项目 output 目录：`E:\VideoDesk\output`（含下载、分析、成品包）
- 画质模型：`E:\VideoDesk\engines`（约 2.2 GB，未随包复制）
- ffprobe：`E:\VideoDesk\runtime-tools\ffprobe.exe`（约 100 MB，`install.cmd` 会下载固定版，未随包复制）
- MediaCrawler：`E:\VideoDesk\third_party\MediaCrawler`（约 25 MB，`install.cmd` 会拉取 pinned 提交，未随包复制）
- 构建缓存：`E:\VideoDesk\build`（约 2.5 GB）
- 虚拟环境：`E:\VideoDesk\.venv`（约 1.3 GB）

> 如果交接给另一台电脑，以上绝对路径不可用；需要单独拷贝对应目录或 ZIP，并在新机器上重建路径。
