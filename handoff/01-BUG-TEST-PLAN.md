# 01 · Bug 测试矩阵

执行规则：

- 按编号顺序跑；每个用例记录 `通过 / 失败 / 阻塞`，失败必须能复现。
- 标 `★` 的是本次重点（3.4.0 新增下载中心），标 `未验证` 的是历史版本从未真机验证过的分支。
- 证据形式：接口 JSON 片段、产物文件的路径+字节数+时长（`ffprobe`）、界面截图、服务日志。
- 每条用例都要写"实际结果"，不要只写"正常"。

## A. 解析（`POST /api/download-center/resolve`）

请求体：`{"urls":[...],"login":true,"cookie_id":"","max_items":500}`；响应 `results[]`、`disk_free`、`download_workers`。

| ID | 用例 | 步骤 | 预期 |
| --- | --- | --- | --- |
| A1 ★ | B 站单视频 | `https://www.bilibili.com/video/BV1GJ411x7h7` | `ok=true`、`platform=bilibili`、`kind=single`、标题/UP/时长正确、`qualities` 含 1080P 及以下、`best_height>=1080`、`login_note` 提示登录可得更高画质 |
| A2 ★ | 多 P / 合集 | 任选一个多 P 视频与一个 `ugc_season` 合集 | `episodes` 数量与页面一致、顺序从 1 开始、`selected=true`、`kind=season` |
| A3 未验证 | 空间合集页 | `space.bilibili.com/<mid>/channel/collectiondetail?sid=<sid>` | 解析出合集标题与分集；失败要给出可读错误而不是 500 |
| A4 未验证 | `b23.tv` 短链 | 任取一条短链 | 跟随跳转后按普通视频解析 |
| A5 ★ | 非 B 站站点 | 一条 YouTube 或其它 yt-dlp 支持的链接 | `platform` 为站点域名、`episodes` 至少 1 条；无网络/被墙时给出可读错误 |
| A6 ★ | 直链文件 | 任意可公开访问的 `.mp4` 直链 | `platform=direct`、`kind=single`、`qualities` 只有 `Original file`、`size` 等于 `Content-Length` |
| A7 ★ | 非法/失效链接 | `https://example.com/nothing`、不存在的 BV 号 | HTTP 400 + 中文错误信息；服务不崩、不产生任务 |
| A8 ★ | 数量上限 | 31 条链接一次提交；`max_items=501` | 分别被 422 拒绝（`max_length=30`、`max_items<=500`） |
| A9 | 混合批量 | 3 条 B 站 + 1 条直链 + 1 条坏链 | 好链正常返回，坏链单独标记失败，不整体 500 |

## B. 下载执行（`POST /api/download-center/start`）

请求体关键字段：`items[]`、`output`、`max_height`、`connections`（1–16）、`content{video,audio,mute,danmaku,comments,cover,subtitles,audio_format,comments_limit}`、`batch_title`。

| ID | 用例 | 步骤 | 预期 |
| --- | --- | --- | --- |
| B1 ★ | 仅音乐 | `content={video:false,audio:true,subtitles:'off'}`，`audio_format=m4a` | 输出 `.m4a`；时长与源一致（±2s）；`metadata.json`/`manifest.json` 存在 |
| B2 ★ | 视频+音频 | `content={video:true,audio:true}`，`max_height=360` | 输出可播放 `.mp4`（含音轨）+ 独立 `.m4a`；mp4 时长与源一致 |
| B3 ★ | 去音轨 | `content={video:true,mute:true}` | `.mp4` 无音轨（`ffprobe` 只有 video stream） |
| B4 ★ | 附加内容 | `danmaku/comments/cover=true`、`subtitles=original` | `danmaku.xml` 非空且是合法 XML；`comments.json`+`comments.csv` 条数一致；`cover.jpg` 可打开；有字幕轨时产出 `.srt` |
| B5 未验证 | 双语字幕 | 找一条同时有中文与英文字幕轨的视频，`subtitles=bilingual` | 产出 `bilingual.srt`，时间轴对齐、中英成对；无字幕轨时必须给警告且不产假文件 |
| B6 ★ | 多连接一致性 | 同一文件分别用 `connections=1` 与 `16` 下载 | 两次字节数完全一致（建议比 SHA256）；16 连接不报错 |
| B7 ★ | Range 不支持回落 | 找一个不返回 206 的直链（或本地简易 HTTP 服务禁用 Range） | 自动单连接流式下载成功，日志说明回落 |
| B8 ★ | 并发 | 一次提交 3 个任务 | `download_workers>=3`；3 个任务状态同时推进，不互相排队 |
| B9 ★ | 取消 | 下载中途取消单个任务；再测整批取消 | 任务在数秒内变为取消态；`.fastdl` 临时目录被清理；无残留 `.part` |
| B10 ★ | 文件名清洗 | 标题含 `/ \ : * ? " < > |` 与 200+ 字符 | 落盘文件名合法、不超长、可再次打开 |
| B11 ★ | 磁盘不足 | 输出目录指向空间不足的分区 | 启动前或下载中给出明确错误，不留半个文件当成品 |
| B12 | 输出目录 | 相对路径、含中文与空格的绝对路径 | 目录被创建，产物落在其中 |
| B13 未验证 | 断点续传 | 下载中断后重启服务再继续 | 当前实现不承诺续传；记录实际行为（是否重下/是否残留），不要伪造"支持" |

## C. 前端（`http://127.0.0.1:18966`，默认页即下载中心）

| ID | 用例 | 步骤 | 预期 |
| --- | --- | --- | --- |
| C1 ★ | 粘贴与解析 | 一次粘贴 3 条链接（含一条坏链）后点解析 | 按行拆分，最多 30 条；坏链单独提示；结果卡片显示封面/标题/UP/时长/最高清晰度/估算大小 |
| C2 ★ | 选集交互 | 多 P 结果 | 默认全选；取消单集后计数同步；整组全选/取消生效；`data-dc-count` 与实际一致 |
| C3 ★ | 示例 chip | 切换语言到 English 再切回中文，点一次示例 chip | 输入框只出现一条链接（历史 bug：曾填两条） |
| C4 ★ | 预设 | 依次点"仅音乐 / 完整视频 / 视频+音频 / 总包" | 设置侧栏与请求体一致；"仅音乐"会关闭视频与封面、字幕置 off |
| C5 ★ | 默认值 | 改设置 → 存为默认 → 刷新页面 → 恢复默认 | 刷新后保留；恢复后回到内置默认 |
| C6 ★ | 队列 | 启动 3 个任务 | 按批次分组；显示聚合进度、当前/总字节、单任务百分比、阶段；完成后出现打开目录按钮 |
| C7 ★ | 整批取消按钮 | 批次内任务全部结束后 | "全部取消"按钮消失（历史 bug：一直显示） |
| C8 ★ | 轮询 | 切到其它页面/最小化窗口 30s 再回来 | 后台不持续请求 `/api/download-center/state`；回到页面后恢复刷新且进度不丢 |
| C9 | 主题 | 亮色/暗色各看一遍 | 无白底黑字/黑底黑字、无对比度不足 |
| C10 | 响应式 | 窗口宽 1100px、700px | 侧栏折叠、卡片单列、无横向滚动 |
| C11 | 国际化 | 中英切换后所有按钮/表头/提示 | 无残留中文或英文占位；用户输入的视频标题与文件名不被翻译 |
| C12 | 空态与错误 | 未解析直接点开始；解析失败后点开始 | 按钮禁用或给出提示，不发空请求 |

## D. 接口与稳定性

| ID | 用例 | 步骤 | 预期 |
| --- | --- | --- | --- |
| D1 ★ | 状态接口体积 | 10 个下载任务时请求 `/api/download-center/state` | 只含 `kind=download` 且有 `options.center` 的任务；响应 < 50 KB、< 200 ms（本机） |
| D2 ★ | 全量状态 | 同上请求 `/api/state` | 仍可用；不得因新增接口丢字段 |
| D3 | token 鉴权 | 不带 `x-app-token` 请求三条下载中心接口 | 401；带错误 token 同样 401 |
| D4 | 长跑 | 连续下载 10 个文件 | 内存无持续增长；服务不退出；任务库可正常列出 |
| D5 | 重启 | 下载完成后重启服务 | 历史任务仍在，状态一致 |

## E. 已知高风险（必须真机验证，缺样本就标阻塞）

| ID | 用例 | 前置 | 预期 |
| --- | --- | --- | --- |
| E1 未验证 | 4K/8K/HDR/杜比 | 大会员登录态（`login=true` + 有效 cookie） | 画质列表出现 4K/8K/HDR 标记；选中后能下到对应流；`fnval=4048&fourk=1` 生效 |
| E2 未验证 | 大会员提示 | 未登录 | `login_note` 明确说明登录可得更高画质，不虚构 4K 可选 |
| E3 未验证 | 网盘分享页 | 任意百度/夸克分享链接 | 预期不支持：必须给出可读的"不支持该站点"错误，不得假装解析 |

## F. 打包与桌面

| ID | 用例 | 步骤 | 预期 |
| --- | --- | --- | --- |
| F1 | 源码启动 | `install.cmd` + `start.cmd` | 服务在 18966 起来，首页是下载中心 |
| F2 | 覆盖构建 | 用 `LumaDeskStudio-min.spec` 覆盖到 3.3.0 运行时树 | EXE 启动；`/api/state` 的 `version` 为 `3.4.0`；B 站解析与仅音乐可跑 |
| F3 | CLI | `LumaDeskStudio-cli.exe --version` | 输出 `3.4.0` |
| F4 | 首次运行数据目录 | 双击 `Start LumaDesk.bat` | 在 `.local/desktop-data` 建库，不写系统目录 |

## 通过标准

- A/B/C/D/F 全部有结论；E 类允许"阻塞（缺账号/缺样本）"，但不得写"通过"。
- 任何 P0（启动失败、数据丢失、下载产物损坏）必须修复并回归。
- 修复后重跑相关用例，并在报告里贴前后对比。
