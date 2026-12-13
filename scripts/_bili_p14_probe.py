import sys, json, traceback
sys.path.insert(0, r"E:\VideoDesk-Storage\Desktop\versions\2.9.5-2362bcf295-repair-d65f6c\app")
from yt_dlp import YoutubeDL
from integrations import video_sources
for p in (14,15):
    url=f"https://www.bilibili.com/video/BV1vryoz2ENo?p={p}"
    print("URL",url)
    try:
        with YoutubeDL(video_sources.ydl_options(r"E:\VideoDesk-Storage\Desktop\data")) as y:
            info=y.extract_info(url,download=False)
        print("id",info.get("id"),"title",info.get("title")[:80],"formats",len(info.get("formats") or []))
        for f in (info.get("formats") or [])[:10]: print(f.get("format_id"),f.get("height"),f.get("ext"),f.get("vcodec"),f.get("acodec"),f.get("filesize"))
    except Exception as e:
        print("ERROR",type(e).__name__,str(e)[:1000])
