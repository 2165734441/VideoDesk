import sys
sys.path.insert(0, r"E:\VideoDesk-Storage\Desktop\versions\2.9.5-2362bcf295-repair-d65f6c\app")
from yt_dlp import YoutubeDL
from integrations import video_sources
for p in (13,14,15,16):
    url=f"https://www.bilibili.com/video/BV1vryoz2ENo?p={p}"
    with YoutubeDL(video_sources.ydl_options(r"E:\VideoDesk-Storage\Desktop\data")) as y:
        info=y.extract_info(url,download=False)
    print("p",p,"title",info.get("title","")[-45:])
    for f in info.get("formats") or []:
        if f.get("vcodec")!="none": print(" ",f.get("format_id"),f.get("height"),f.get("vcodec"),f.get("filesize"),f.get("format_note"))
