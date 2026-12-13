import sys, json
sys.path.insert(0, r"E:\VideoDesk")
from yt_dlp import YoutubeDL
for url in [r"https://www.bilibili.com/video/BV1vryoz2ENo/", r"https://www.bilibili.com/video/BV1vryoz2ENo/?p=1"]:
    opts={"quiet":True,"no_warnings":True,"noplaylist":False,"extract_flat":"in_playlist","skip_download":True,"socket_timeout":30}
    with YoutubeDL(opts) as y:
        info=y.extract_info(url,download=False)
    print("URL",url)
    print("type",info.get("_type"),"id",info.get("id"),"title",info.get("title"),"playlist",info.get("playlist"),"playlist_id",info.get("playlist_id"),"n",info.get("n_entries"),"entries",len(info.get("entries") or []))
    for i,e in enumerate((info.get("entries") or [])[:10],1):print(i,e.get("id"),e.get("title"),e.get("webpage_url"))
