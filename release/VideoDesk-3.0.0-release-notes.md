# 映格 VideoDesk Studio 3.0.0

桌面整合版：把「映格 VideoDesk 2.9.9」网页工作台与「AI 画质工作台 3.2.0」合并为一个 Windows 原生程序。双击 `映格画质工作室.exe` 启动，不打开系统浏览器；画质、剪辑、视频工作台、英文转中文都在同一个窗口内完成。

## 本版重点

- **画质增强**：Real-ESRGAN / Real-CUGAN / waifu2x / SRMD / RealSR / Anime4K / waifu2x-converter / waifu2x-caffe 图片与视频超分；RIFE / IFRNet / CAIN / DAIN 插帧；批量队列、10 档画风、原片/成片对比。
- **修复 Real-ESRGAN 2x/3x 拼贴网格**：部分机器上 `-s 2/3` 会把输出拼成 4×5 网格的问题已修复；修复版 21 秒竖屏视频已抽帧验收为正常单画面；`realesr-animevideov3`、`x4plus` 2x/3x 均已回归。
- **原生三轨剪辑**：主视频/贴纸文字/音频三轨，分割、裁切、调色、文字贴图、音量淡入淡出、工程保存、撤销重做、MP4 导出。
- **自定义快捷键**：剪辑页逐项改键并持久化，冲突提示。
- **白天/黑夜主题**：外壳和画质页同时换肤。
- **VideoDesk 既有能力**：直播录播/回放、手机伴侣、英文转中文、视频抽帧、AI 看懂视频、素材库、字幕区域截图等。

## 模型显示名说明

画质页的 6 个插帧模型统一显示为 **Video Model 1–6**，方便产品内区分；内部模型 ID、上游文件名和算法没有改变。对照如下，完整归属与许可证见 `THIRD_PARTY_NOTICES.md`：

| 界面显示 | 实际引擎/模型 |
| --- | --- |
| Video Model 1 | RIFE `rife-v4.6` |
| Video Model 2 | RIFE Anime `rife-anime` |
| Video Model 3 | IFRNet `IFRNet_Vimeo90K` |
| Video Model 4 | IFRNet `IFRNet_GoPro` |
| Video Model 5 | CAIN `cain` |
| Video Model 6 | DAIN `best` |

`Video Model` 只是显示别名，不表示这些模型由本项目开发，也不改变任何上游版权/许可证。公开包只包含公开获取的开源引擎和权重；不包含 Waifu2x-Extension-GUI 的程序、Premium 资源、付费模型或授权文件。

## 致谢

特别感谢 **Aaron Feng** 与 [Waifu2x-Extension-GUI](https://github.com/AaronFeng753/Waifu2x-Extension-GUI)。其在图片/视频超分、插帧、批处理和桌面交互上的公开工作，为本项目的功能分类与工作流设计提供了重要参考。本项目与它是独立分发；其免费版仅限个人使用，商业使用需向作者获取 Premium 授权（[Patreon](https://www.patreon.com/aaronfeng)）。

也感谢：waifu2x（nagadomi）、waifu2x-caffe（lltcggie）、waifu2x-converter-cpp（DeadSix27）、Real-ESRGAN（xinntao）、Real-CUGAN（bilibili/ailab）、SRMD（cszn）、RealSR（jixiaozhong）、Anime4K（bloc97）、RIFE（hzwer）、IFRNet（ltysde）、CAIN（myungsub）、DAIN（baowenbo）、ncnn Vulkan 移植版与运行时（nihui、Tencent/ncnn），以及 FFmpeg、dsh-video-storyboard、yt-dlp、MediaCrawler、RapidOCR、ONNX Runtime、sherpa-onnx、SenseVoice 等既有依赖。

## 下载与安装

- 便携版：解压后双击 `启动映格.bat` 或 `映格画质工作室.exe`；首次启动 30–60 秒，引擎、FFmpeg 和运行时都在包内。
- 需要 Windows 10/11 64 位；不需要另装 Python、Node.js 或 FFmpeg。
- 未签名程序，SmartScreen 可能提示；请把整个文件夹加入信任，不要只单独信任 exe。
- 不要放在 `C:\Program Files` 等需要管理员权限的目录。

## 验收摘要

- `pytest tests`：315 passed，36 subtests passed。
- 修复版视频：21.041667 秒，1440×2560，24fps，H.264 + AAC；抽帧为正常单画面。
- MCP 图片/视频任务：4 秒视频 44 秒完成，1440×2560 / 24fps / AAC；抽帧正常。
- 桌面版：主窗口标题「映格 VideoDesk Studio 3.0.0」，12 个画质引擎可用；CLI headless 出图成功。

## 附带组件

- `VideoDesk-MCP-Skill-v1.0.0.zip`：VideoDesk MCP 服务 + Skill 一键安装包；本机安装说明见包内 README。它与桌面主程序分开安装，不启动也不会影响主程序。
- 源码：GitHub 自动提供 `Source code (zip/tar.gz)`。源码仓库不包含 `engines/` 二进制、模型权重和成品运行时。

## 已知限制

- 画质引擎是本地 Vulkan/CUDA 实现，显卡驱动/显存不足会回退或失败；失败项会记录原因。
- 视频插帧对复杂运动、遮挡和动漫线条可能有重影/果冻感；可按素材换 Video Model。
- 桌面版未做代码签名，Windows 可能弹 SmartScreen。
- 本版不包含关键帧、曲线变速、转场模板、多机位、自动字幕识别。

---

版本：3.0.0  
项目：https://github.com/2165734441/VideoDesk  
许可：原创代码 Apache-2.0；第三方组件保留各自许可证。
