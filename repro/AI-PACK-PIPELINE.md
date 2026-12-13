# 三视频图文分析包复现链路

1. 启动服务：`.\start.cmd`，访问 `http://127.0.0.1:18966`。
2. 从 `/api/state` 取 token；受保护接口带 `X-App-Token`。
3. 用下载中心按精确 `aid/cid` 下载视频，内容至少 `video=true`、`audio=true`、`cover=true`；不要只选音频。
4. 生成/准备带时间戳 SRT：`make_ai_visual_srt.py`（本包 `repro/`）。
5. 调 `/api/analysis`：`input` 用本地 MP4，`transcript_file` 用 SRT，`ai_package.enabled=true`、`screen_text=true`、`scan_seconds=2/3`、`max_visuals=100/120/180`、`max_cells_per_sheet=9`。
6. 任务完成后读取 `AI包/一起上传给AI` 与 `AI包/无需上传`；不要假设图片数量，按实际文件核对。
7. 用 `build_ai_visual_final.py` 生成上传友好版（全 9 宫格 + 24 帧重点细节 6 宫格）与完整核验版；它会写 `04_画面时间轴.csv`、`06_来源与完整性.json`、两个 ZIP。
8. 关键脚本：`run_ai_visual_jobs.py`（下载+分析+轮询）、`build_ai_visual_final.py`（整理/打包）、`write_ai_pack.py`（旧版仅音频脚本，保留作为反例）。

注意：脚本里有本机绝对路径与端口 18966；换机器需改路径/端口。不要修改软件原包 `AI包/一起上传给AI` 的内容。
