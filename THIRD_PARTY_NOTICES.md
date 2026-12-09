# 第三方来源、致谢与许可证

## 2.6 新增组件

- 直播页面数据结构参考 [DouyinLiveRecorder](https://github.com/ihmily/DouyinLiveRecorder)（MIT）；本项目自行实现浏览器响应观察、调度与录制，未打包其 CLI、固定 Cookie、签名实现或关闭证书校验的请求代码。
- [faster-whisper](https://github.com/SYSTRAN/faster-whisper)、[Whisper small.en](https://huggingface.co/Systran/faster-whisper-small.en)、[CTranslate2](https://github.com/OpenNMT/CTranslate2)：MIT；许可证在 `third_party/*-LICENSE.txt`。Whisper 与翻译模型按需下载。
- [OPUS-MT en-zh](https://huggingface.co/Helsinki-NLP/opus-mt-en-zh)：Apache-2.0，固定模型提交及各文件校验见 `integrations/translation-catalog.json`，保留模型卡。
- [MeloTTS 中文模型](https://huggingface.co/myshell-ai/MeloTTS-Chinese) 及其 [sherpa-onnx 转换](https://k2-fsa.github.io/sherpa/onnx/tts/pretrained_models/vits.html)：MIT，模型包保留 LICENSE、README 和字典。
- [Demucs](https://github.com/adefossez/demucs)：MIT；使用作者 HTDemucs safetensors 权重，固定提交、SHA256 和模型卡保留。音频分离不保证完全移除原声或保留全部环境声。
- 可选隔离运行环境使用 Python 3.11、PyTorch、Transformers、SentencePiece 等，第三方许可证随各包的 dist-info 保留；CUDA 运行库随官方 PyTorch CUDA wheel 提供，遵守其所含第三方条款。

映格 / VideoDesk 的原创代码采用 [Apache-2.0](LICENSE)。第三方代码、模型和外部工具保留各自版权与许可证；根目录许可证不覆盖第三方的限制。

## 画质与视频引擎（3.0 版新增）

3.0 桌面版把画质增强和视频插帧做成本地工作台。下面这些项目和作者提供了算法、模型或实现思路；本项目感谢他们的公开工作。**界面里的 `Video Model 1–6` 只是产品化显示别名，不改变内部模型 ID、上游文件名、作者归属或许可证。**

| 界面显示 | 实际上游引擎 / 模型 | 作者与项目 | 许可与说明 |
| --- | --- | --- | --- |
| Video Model 1 | RIFE `rife-v4.6` | [hzwer/ECCV2022-RIFE](https://github.com/hzwer/ECCV2022-RIFE)、[nihui/rife-ncnn-vulkan](https://github.com/nihui/rife-ncnn-vulkan) | 上游代码 MIT；本包使用 ncnn Vulkan 移植版 |
| Video Model 2 | RIFE Anime `rife-anime` | 同上 | 动漫向 RIFE 权重，按上游说明使用 |
| Video Model 3 | IFRNet `IFRNet_Vimeo90K` | [ltysde/IFRNet](https://github.com/ltysde/IFRNet)、[nihui/ifrnet-ncnn-vulkan](https://github.com/nihui/ifrnet-ncnn-vulkan) | 上游代码 MIT；本包使用 ncnn Vulkan 移植版 |
| Video Model 4 | IFRNet `IFRNet_GoPro` | 同上 | 运动场景权重，按上游说明使用 |
| Video Model 5 | CAIN `cain` | [myungsub/CAIN](https://github.com/myungsub/CAIN)、[nihui/cain-ncnn-vulkan](https://github.com/nihui/cain-ncnn-vulkan) | 上游代码 MIT；本包使用 ncnn Vulkan 移植版 |
| Video Model 6 | DAIN `best` | [baowenbo/DAIN](https://github.com/baowenbo/DAIN)、[nihui/dain-ncnn-vulkan](https://github.com/nihui/dain-ncnn-vulkan) | 上游代码 MIT；本包使用 ncnn Vulkan 移植版 |

图像超分侧同样使用开源实现：Real-ESRGAN（[xinntao/Real-ESRGAN](https://github.com/xinntao/Real-ESRGAN)，BSD-3-Clause；本包使用 [nihui/realesrgan-ncnn-vulkan](https://github.com/nihui/realesrgan-ncnn-vulkan) 移植版）、Real-CUGAN（[bilibili/ailab](https://github.com/bilibili/ailab)，按上游模型说明；本包使用 [nihui/realcugan-ncnn-vulkan](https://github.com/nihui/realcugan-ncnn-vulkan)）、SRMD（[cszn/SRMD](https://github.com/cszn/SRMD)，本包使用 [nihui/srmd-ncnn-vulkan](https://github.com/nihui/srmd-ncnn-vulkan)）、RealSR（[jixiaozhong/RealSR](https://github.com/jixiaozhong/RealSR)，本包使用 [nihui/realsr-ncnn-vulkan](https://github.com/nihui/realsr-ncnn-vulkan)）、Anime4K（[bloc97/Anime4K](https://github.com/bloc97/Anime4K)，MIT）、waifu2x（[nagadomi/waifu2x](https://github.com/nagadomi/waifu2x)，MIT；本包使用 [nihui/waifu2x-ncnn-vulkan](https://github.com/nihui/waifu2x-ncnn-vulkan)）、waifu2x-caffe（[lltcggie/waifu2x-caffe](https://github.com/lltcggie/waifu2x-caffe)，MIT）、waifu2x-converter-cpp（[DeadSix27/waifu2x-converter-cpp](https://github.com/DeadSix27/waifu2x-converter-cpp)，按上游许可）。上述 ncnn 移植版和 Vulkan 推理运行时依赖 [Tencent/ncnn](https://github.com/Tencent/ncnn)（BSD-3-Clause）。

**特别感谢 [Aaron Feng](https://github.com/AaronFeng753) 与 [Waifu2x-Extension-GUI](https://github.com/AaronFeng753/Waifu2x-Extension-GUI)。** 该项目在图片/视频超分、插帧、批处理和桌面交互上的公开工作，为本项目的功能分类与工作流设计提供了重要参考。本仓库和发布包**不包含** Waifu2x-Extension-GUI 的程序、Premium 资源、付费模型或授权文件；本项目与它是独立分发。Waifu2x-Extension-GUI 的免费版仅限个人使用，商业使用需要其作者的 Patreon Premium 授权（[说明](https://www.patreon.com/aaronfeng)）；如需使用该项目本身，请直接遵守其许可并向作者获取相应授权。

**关于模型名称的边界**：本项目只打包公开获取的开源引擎/权重，不把任何上游付费或专有模型改名为自有模型，也不据此声称拥有其版权。`Video Model 1–6` 是界面别名；真实模型名、作者、许可证和下载来源保留在本表、`NOTICE` 和各引擎目录的 `LICENSE`/`README` 中。公开源码包不包含模型权重或引擎二进制，成品包按各上游许可分发。

## DLSS 5 外部实验入口（不随映格分发）

`DLSS 5 实验` 页只保存用户本机路径并启动外部程序，**不复制、不打包**下列项目的代码、模型、DLL 或 NVIDIA 运行时；这些项目也不是 NVIDIA 官方集成。

- [Likely7/Veyra-NRVideo](https://github.com/Likely7/Veyra-NRVideo)：Windows 实时视频/采集/串流增强工具，代码采用 GPL-3.0；其发布包内含各自的第三方运行库，使用和再分发须同时遵守上游及 NVIDIA 运行时的条款。
- [perseval-BLR/NeuralScreen](https://github.com/perseval-BLR/NeuralScreen)：Windows 桌面/窗口 DLSS 5 神经渲染覆盖层；项目从 1.13.0 起采用 PolyForm Strict 1.0.0，仅允许非商业使用，未经作者许可不得再分发或修改。项目说明中明确其 NVIDIA 运行时仅用于研究/教育，使用者需自行判断授权与风险。

映格只提供启动入口，不因该入口改变上述项目的许可证，也不对第三方程序的稳定性、画质、反作弊兼容或账号风险作保证。用户应从上述 GitHub Releases 获取程序，并自行核对发布者、校验值和许可条款。

## 作者与项目来源

「AI 看懂视频」功能（检测镜头、挑选代表画面、生成编号分镜图与时间索引，降低大模型额度消耗）**搬运自 B 站 UP 主 [苍穹晓雷（UID：109659565）](https://space.bilibili.com/109659565) 的代码与思路**，感谢其公开分享。

VideoDesk 的整合与后续开发：**[沙雕狗_（UID：454711645）](https://space.bilibili.com/454711645)**。

分镜相关源码来自 [SAOS-3624/dsh-video-storyboard](https://github.com/SAOS-3624/dsh-video-storyboard)，版本 0.6.0，固定提交 `e124ae6fcfb31f3572ea24aad093a86897b556a3`，采用 Apache-2.0。本仓库保留其 [LICENSE](third_party/dsh-video-storyboard/LICENSE)、[NOTICE](third_party/dsh-video-storyboard/NOTICE) 和 [CREDITS.md](third_party/dsh-video-storyboard/CREDITS.md)。本项目的适配修改列于 [STORYBOARD-PATCHES.md](third_party/STORYBOARD-PATCHES.md)。上游文档中的“不分发第三方组件”等表述指上游项目，本项目的分发范围以本文件为准。

本仓库不分发上游文档中的真实视频示例图片、赞赏二维码及私人测试视频。原始说明可在上游仓库查看。致谢不表示上游作者为本项目背书。

## 依赖与分发范围

| 组件 | 用途 | 来源与许可证 |
| --- | --- | --- |
| dsh-video-storyboard | 镜头检测、选帧、分镜拼图和时间索引 | Apache-2.0；含本地适配的源码与原始声明 |
| yt-dlp / yt-dlp-ejs | 视频链接解析、下载与站点支持 | [yt-dlp](https://github.com/yt-dlp/yt-dlp)、[ejs](https://github.com/yt-dlp/ejs)；按安装包保留的 Unlicense / MIT / ISC 等声明使用；见 [ejs 许可](third_party/yt-dlp-ejs-LICENSE.txt) |
| MediaCrawler | 可选的平台内容采集 | [NanmiCoder/MediaCrawler](https://github.com/NanmiCoder/MediaCrawler)，固定提交 `8f583999006d5b692272c608440e193ca282e73b`；**非商业学习使用许可证 1.1**，Copyright (c) 2024 relakkes@gmail.com；见 [完整许可证](third_party/MediaCrawler-LICENSE.txt) |
| FFmpeg / ffprobe | 视频检查、解码、裁剪、音轨和视频片段导出 | [FFmpeg](https://ffmpeg.org/)、[Gyan 构建](https://github.com/GyanD/codexffmpeg)及 [imageio-ffmpeg](https://github.com/imageio/imageio-ffmpeg)；以实际构建的 GPL / LGPL 及附带声明为准，见 [工具许可](runtime-tools/LICENSE)与 [构建来源](runtime-tools/media-tools.json) |
| ImageHash | 图片重复与相似度比较 | [JohannesBuchner/imagehash](https://github.com/JohannesBuchner/imagehash)，BSD-2-Clause；[完整许可证](third_party/ImageHash-LICENSE.txt) |
| RapidOCR / ONNX Runtime | 本地画面文字识别与模型推理 | [RapidOCR](https://github.com/RapidAI/RapidOCR)、[ONNX Runtime](https://github.com/microsoft/onnxruntime)；使用所安装发行包及模型附带的许可证 |
| sherpa-onnx / SenseVoice | 本地语音转写 | [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx)、[SenseVoice](https://github.com/FunAudioLLM/SenseVoice)；模型开发者为 Alibaba FunAudioLLM 团队；保留 SenseVoice 名称，见 [模型目录](integrations/model-catalog.json)与 [所选项目许可](third_party/SenseVoice-LICENSE.txt)，模型权重另行获取并遵循其随附协议 |
| Python / Node.js / Playwright 及其他 Python 包 | 本地服务、界面、浏览器和命令行运行环境 | 源码仓库通过依赖文件引用；安装版本及其许可证以 [锁定文件](requirements-lock.txt) 和发行包中的声明为准 |

**MediaCrawler 不是无用途限制的开源许可。** 它只授权非商业学习和研究，禁止大规模采集及干扰平台运营；未经作者书面同意不得商用。VideoDesk 的 Apache-2.0 许可不改变这些条件。本仓库只保留其许可证和适配代码，安装脚本按固定提交获取上游源码。

公开源码包不包含 FFmpeg/ffprobe 可执行文件、Python/Node 运行时、浏览器、OCR/ASR 模型权重或 MediaCrawler 源码。安装脚本从对应发布者获取所需组件；重新分发包含这些组件的成品时，应同时满足这些组件的分发要求。
