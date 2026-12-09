import sys, traceback
sys.path.insert(0, r"E:\VideoDesk-Storage\Desktop\versions\2.9.5-2362bcf295-repair-d65f6c\app")
from yt_dlp import YoutubeDL
from integrations import video_sources
url="https://www.bilibili.com/video/BV1vryoz2ENo?p=14"
out=r"E:\VideoDesk\reports\_p14test"
opts=video_sources.ydl_options(r"E:\VideoDesk-Storage\Desktop\data")
opts.update(outtmpl=out+".%(ext)s",format=video_sources.format_selector(0),merge_output_format="mp4",quiet=False)
try:
    with YoutubeDL(opts) as y:
        y.download([url])
    print("SUCCESS")
except Exception as e:
    print("ERROR",type(e).__name__,str(e)[:2000])
