import sys
sys.path.insert(0, r"E:\VideoDesk-Storage\Desktop\versions\2.9.5-2362bcf295-repair-d65f6c\app")
from yt_dlp import YoutubeDL
from integrations import video_sources
import imageio_ffmpeg, os
for p in (14,16,17):
    url=f"https://www.bilibili.com/video/BV1vryoz2ENo?p={p}"
    out=rf"E:\VideoDesk\reports\_p{p}test0"
    opts=video_sources.ydl_options(r"E:\VideoDesk-Storage\Desktop\data")
    opts.update(outtmpl=out+".%(ext)s",format=video_sources.format_selector(0),merge_output_format="mp4",ffmpeg_location=imageio_ffmpeg.get_ffmpeg_exe(),quiet=True)
    print("p",p,flush=True)
    try:
        with YoutubeDL(opts) as y: y.download([url])
        print("SUCCESS",out,flush=True)
    except Exception as e: print("ERROR",type(e).__name__,str(e)[:1500],flush=True)
