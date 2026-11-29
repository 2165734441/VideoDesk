# 映格 VideoDesk Studio 3.0.0

「映格 VideoDesk 2.9.9」与「AI 画质工作台 3.2.0」合并后的桌面整合版。不是网站：双击 `映格画质工作室.exe` 启动，所有页面都在本机窗口内运行，不打开系统浏览器。

## 启动

- 双击 `映格画质工作室.exe`。
- 第一次启动会创建数据目录并探测引擎；首次加载约 30–60 秒（要扫描 12 套引擎和已有素材），之后启动更快。
- 引擎随包放在 `engines`，无需另装。
- 默认沿用本机已安装 VideoDesk 的数据（`%LOCALAPPDATA%\VideoDesk\data`），素材库、输出目录、登录资料都在；如果同时开着旧版服务，会自动改用本包 `local-data`，避免冲突。
- 桌面快捷方式：安装包根目录的 `创建桌面快捷方式.bat` 会在桌面生成「映格 VideoDesk Studio」。

## 工作区与右上角入口

1. **画质增强**：原生 Qt 页面，直接复用 AI 画质工作台的引擎与队列，不经过浏览器。
2. **视频工作台**：内嵌本机服务的完整 VideoDesk 页面，含导入/采集、视频抽帧、AI 看懂视频、字幕区域截图、素材库、设置。
3. **剪辑工作台**：原生三轨剪辑页，素材库 + 节目监视器 + 时间线 + 参数面板；不依赖剪映、不启动网页。
4. **英文转中文**：进入现成的双语字幕与中文配音页，支持本地/云端、自定义字幕字体和导入音色。
5. **白天 / 黑夜模式**：右上角一键切换，外壳和原生画质页同时换肤，并记住选择；默认黑夜，避免白底浅字看不清。
6. **说明 / 预览 / 字幕字体 / 设置**：都在右上角；设置在最右侧。

左下角「在浏览器打开」用于需要完整 Chrome 能力的场景；桌面窗口本身已支持网页录屏。

## 剪辑工作台

- **素材库**：导入视频 / 图片 / 音频，自动生成视频缩略图；也可以直接拖文件到时间线或页面。
- **三轨时间线**：主视频轨（拼接/排序）、贴纸·文字轨、音频轨；播放头、时间滑条、音量滑条、横向滚动、缩放、0.25 秒吸附。
- **剪辑操作**：在播放头分割（S）、左右拖拽裁边、四点裁切（C）、旋转 90/180/270、缩放、X/Y 位置、不透明度、调色（亮度/对比度/饱和度 + 原片/暖色/冷色/黑白/高对比预设）、速度、音量、淡入/淡出、文字/图片叠加、复制/粘贴/副本、右键菜单、拖放导入。
- **时间属性**：可设片段起点和时长；视频轨时长变化会自动顺排，贴纸/文字/音频保留独立起点。
- **工程**：保存/打开 `.vdesk-edit.json`，撤销/重做，打开后可继续编辑；不修改原始素材。
- **预览**：节目监视器、播放/暂停、逐帧、到开头/结尾、时间进度、音量、循环播放；预览不叠加贴纸/文字，导出时才烧录，界面已标注。
- **导出**：MP4，跟随工程画布或选 1080p / 720p / 竖屏 / 方形，帧率 24–60；独立进度条、百分比、已用/剩余时间、取消按钮；导出完成后可直接打开输出目录。
- **快捷键**：空格播放/暂停、S 分割、C 裁切、Delete 删除、Ctrl+Z/Y 撤销/重做、Ctrl+C/V 复制/粘贴、Ctrl+D 副本、Ctrl+S 保存、Ctrl+O 打开、Ctrl+E 导出、Left/Right 逐帧、Shift+Left/Right 1 秒、Home/End 首尾、J/K/L 步进/暂停/步进、+/- 缩放、M 静音。
- **自定义快捷键**：剪辑页工具栏「⌨ 快捷键」打开设置，逐项改键、清除或恢复默认；单键和 Ctrl/Shift/Alt 组合键都支持，冲突会提示；保存到 `%LOCALAPPDATA%\VideoDesk\data\editor-shortcuts.json`，重开软件仍生效。
- **边界说明**：当前不做关键帧、曲线变速、转场模板、多机位、自动字幕识别；音频轨用真实混音，时间线上的波形是占位示意，不冒充真实波形。

## 画质功能

- 超分引擎：Real-ESRGAN、Real-CUGAN、waifu2x-ncnn、SRMD、RealSR、Anime4K、waifu2x-converter、waifu2x-caffe。
- 插帧引擎：RIFE、IFRNet、CAIN、DAIN，支持 2× / 4×、目标帧率、GIF/视频。界面中这 6 个插帧模型统一显示为 `Video Model 1–6`，实际引擎、作者和许可证见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
- 画风：10 档一键预设（自动、真人写实、2D 动漫、动漫视频、3D 游戏 CG、老照片、风景建筑、文字截图、低清视频、慢速精修），映射到现有离线模型。
- 输入：图片（PNG/JPG/WEBP/BMP/TIFF/AVIF/HEIC/PSD 合并图）、GIF、APNG、WebP 动图、视频。
- 预览：顶栏“▶ 预览”支持图片、视频、音频；原生画质页可预览源文件或原片/成片对比。
- 字幕字体：翻译页可换字幕字体；顶栏“字 字幕”可把外挂 SRT/ASS 用指定字体烧录进视频，原视频不改。
- 输出：图片多格式、GIF/APNG/动态 WebP、MP4/MKV/MOV/WEBM；视频可保留/重编码音轨、字幕、章节。
- 图片选项：透明通道、Alpha 锐化、ICC 保留/转 sRGB、EXIF 旋转、超大图预降采样、小于阈值跳过。
- 视频选项：H.264/H.265/AV1/VP9/ProRes，NVENC/AMF/QSV/软件编码，CRF/码率、10-bit、GOP、B 帧、去隔行、减帧率、分段、硬件解码、音频降噪。
- 队列：拖入文件/文件夹、逐项进度、失败重试、失败继续、覆盖/替换/删除源、完成后打开目录/关机/提示音、启动恢复队列、重新处理。
- 辅助：画面分析（清晰度/噪点/亮度/对比度/GIF 重复帧/视频抽帧/推荐预设）、原片/成片对比、引擎自检、兼容性检查、导入导出预设。

## 英文转中文 / 配音

- 链路：英文语音识别 → 英中翻译 → 中文配音 → 双语字幕压制；原视频保留。
- 本地离线模型已装时不需要联网；也可配置兼容 OpenAI 格式的云服务。
- 字幕字号、距底部位置、字体可调；支持常见中文字体，也支持自己的 `.ttf/.otf/.ttc`。
- 配音可选内置中文女声，或导入 sherpa-onnx VITS 音色文件夹（至少含 `.onnx` 模型、`tokens.txt`、`lexicon.txt`）。音色只保存在本机，不上传。
- 音色模型来源可参考 GitHub `k2-fsa/sherpa-onnx` 的 `tts-models` 发布页：`https://github.com/k2-fsa/sherpa-onnx/releases/tag/tts-models`。导入的是模型目录，不是普通录音。

## 性能

- 启动时只加载原生画质页，内嵌浏览器第一次切到“视频工作台/英文转中文”才创建。
- 切走网页后调用 `QWebEnginePage` 的 Frozen 生命周期，暂停网页定时器和渲染。
- 原生画质页的“持续读取”只在当前标签可见时扫描，隐藏标签自动暂停。
- 预览、字幕、配音都是按需打开，不预先占用资源。

## 与 Waifu2x-Extension-GUI v3.51 的对照

| 能力 | 本整合版 | 说明 |
| --- | --- | --- |
| 图片超分 | 有 | 8 套引擎，含两套旧引擎 |
| 视频超分 | 有 | 帧序列 + ffmpeg 编码 |
| 视频插帧 | 有 | RIFE / IFRNet / CAIN / DAIN |
| 动画/写实模型 | 有 | 引擎与模型下拉可选 |
| 批量队列/失败继续 | 有 | 另有任务持久化与恢复 |
| 透明通道/ICC/HEIC/PSD | 有 | 比原 AI 画质工作台更完整 |
| 视频编码/音轨/字幕/章节 | 有 | 平台+编码格式自动匹配 |
| 画面分析/推荐参数 | 有 | 原 AI 画质工作台没有 |
| 网页录屏/采集/抽帧/字幕长图 | 有 | 来自 VideoDesk，且桌面内录屏已修通 |
| RTX VSR | 无 | 需要 NVIDIA Maxine 的 `nvCVImage` DLL；本机 D 版 Waifu2x 同样缺，无法启用 |
| RAM 磁盘缓存 | 无 | Waifu2x 用 ImDisk 虚拟盘；本版用系统临时目录与分段处理 |
| 界面多语言 | 无 | 当前中文界面；引擎与输出不受影响 |

## 本轮修复的 bug

- 打包 EXE 约 15 秒退出：QtWebEngine 沙箱在部分机器上崩溃；启动时设置 `QTWEBENGINE_DISABLE_SANDBOX=1`。
- 原生画质页白底浅字看不清：默认改为深色皮肤，并在右上角加入「白天 / 黑夜」切换，外壳与画质页同步换肤。
- 网页工作台一启动就吃内存：改为首次打开才创建 WebView，切回原生页后冻结网页；原生“持续读取”隐藏时暂停。
- 关闭时偶发 `cannot schedule new futures after interpreter shutdown`：登录浏览器关闭路径增加线程池已关闭的兜底。
- 崩溃后残留单实例锁：改用 Windows 命名互斥体，进程退出/崩溃由系统自动释放，不再留死锁。
- 桌面窗口内 `getDisplayMedia` 报 `AbortError: Invalid state`：补开 `ScreenCaptureEnabled`，并放行 `DesktopVideoCapture` / `DesktopAudioVideoCapture` 权限；实测共享主屏 2560×1440@30，录屏 3 秒生成 `recording.mp4` + `audio.m4a`。
- 打包后 `/api/state` 500：`yt-dlp` 的 JS 运行时探测在冻结环境失败会拖垮首页；已捕获并降级为“YouTube 运行时未就绪”，首页与画质页照常可用。
- 桌面窗口不能播 H.264：视频预览改走 `/api/quality/webm` 转码代理。
- 冻结版没有独立 Python：增加 `映格画质工作室-cli.exe` 作为无界面画质进程，stdout 管道稳定。
- 旧配置不兼容：首次启动自动迁移 `AIQualityStudio/config.json`。
- 高缩放屏幕右侧“设置 / 说明 / 关于”被裁：窗口改为按可用宽度铺开，顶栏压缩为“主题 / 预览 / 字幕 / 说明 / 设置”，原生页重复的设置入口隐藏；右侧参数栏收窄为 390，避免 150% 缩放下溢出。
- 剪辑裁切对话框预览绘制缺少 `QPointF` 导入，打开裁切时 `paintEvent` 报 NameError；已补齐导入并增加“裁切预览实际渲染”回归测试。
- 改名后原生页还引用旧 `btn_set` 变量导致“画质页加载失败”：已改为 `self.head_set_btn`，并在合并版隐藏原生页头重复按钮。

## 数据与输出

- 默认输出目录：沿用 VideoDesk 设置（本机当前为 `E:\新建文件夹 (2)`）；画质任务输出到其下 `画质增强`。
- 数据目录：`%LOCALAPPDATA%\VideoDesk\data`；日志 `%LOCALAPPDATA%\VideoDesk\studio-desktop-console.log`。
- 画质配置：`%LOCALAPPDATA%\VideoDesk\data\quality-config.json`。
- 卸载：删除本目录即可；不会删除素材库和输出文件。

## 致谢与第三方来源

本版特别感谢 **Aaron Feng** 与 [Waifu2x-Extension-GUI](https://github.com/AaronFeng753/Waifu2x-Extension-GUI)：其在图片/视频超分、插帧、批处理和桌面交互上的公开工作，为本项目的功能分类与工作流设计提供了参考。本项目与它是独立分发，**不包含**其程序、Premium 资源、付费模型或授权文件；其免费版仅限个人使用，商业使用需向作者获取 Premium 授权（[Patreon](https://www.patreon.com/aaronfeng)）。

也感谢以下开源项目/作者：waifu2x（nagadomi）、waifu2x-caffe（lltcggie）、waifu2x-converter-cpp（DeadSix27）、Real-ESRGAN（xinntao）、Real-CUGAN（bilibili/ailab）、SRMD（cszn）、RealSR（jixiaozhong）、Anime4K（bloc97）、RIFE（hzwer）、IFRNet（ltysde）、CAIN（myungsub）、DAIN（baowenbo）、ncnn Vulkan 移植版与运行时（nihui、Tencent/ncnn），以及 FFmpeg、dsh-video-storyboard、yt-dlp、MediaCrawler、RapidOCR、ONNX Runtime、sherpa-onnx、SenseVoice 等既有依赖。完整许可证和 `Video Model 1–6` 对照见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)；`NOTICE` 也保留了简要声明。

## 验证记录

- `pytest tests`：315 passed，36 subtests passed（新增 11 个剪辑模型/导出/界面/裁切渲染/快捷键持久化测试）。
- 剪辑导出：真实 20 秒视频切 6+14 秒、10% 四点裁切、文字烧录，输出 1920×1080 / 30 fps / 20.00 秒 MP4；另外验证 5 秒视频 + 音频轨混音输出成功。
- 剪辑界面：三轨时间线、播放头、分割、裁切、参数面板、工程保存/加载在真实 Windows 前台窗口截图验证；导出对话框实测进度 0→25→55→100% 并成功写文件。
- 自定义字体 + 自定义音色的真实翻译：2 秒测试片成功输出 `中文配音.mp4`（74,387 字节），`bilingual.ass` 使用 `Microsoft YaHei`，字体文件已复制到任务目录。
- 字幕换字体：`clip.mp4 + SRT + msyh.ttc` 成功输出 `subtitle-font-out.mp4`（114,499 字节），抽帧可见中文字幕。
- 音色导入：API 导入测试音色成功，列表可见；测试后已清理，不污染用户数据。
- 预览：图片 640×360、音频 2.27 秒、视频 2 秒均能识别和播放；视频实测屏幕可见。
- 界面：启动时 `view is None`（未创建 WebView），打开后为 `True`，切回画质页 `LifecycleState.Frozen`。
- 真实引擎：Real-ESRGAN 图片/视频、waifu2x-converter、waifu2x-caffe、RIFE 2×（48fps/96 帧）、GIF→动态 WebP 均出结果。
- 桌面录屏：网页采集页选择来源后录制 3 秒，任务状态 `done`，`recording.mp4` 350,309 字节，`audio.m4a` 24,518 字节。
- 最终 EXE：主窗口正常显示「映格 VideoDesk Studio 3.0.0」，`/api/state` 200，12 个画质引擎全部可用；包内 API 提交 Real-ESRGAN 图片任务成功出图；`映格画质工作室-cli.exe --headless` 在包内引擎路径下成功处理并输出 `app_2x.png`（219,432 字节）。
