import sys, json
sys.path.insert(0, r"E:\VideoDesk")
from yt_dlp import YoutubeDL
url=r"https://www.bilibili.com/video/BV1vryoz2ENo/"
with YoutubeDL({"quiet":True,"no_warnings":True,"noplaylist":False,"extract_flat":"in_playlist","skip_download":True}) as y:
    info=y.extract_info(url,download=False)
for i,e in enumerate((info.get("entries") or [])[:3],1):
    print(i, json.dumps(e, ensure_ascii=False, default=str)[:2000])
print("playlist keys", {k:info.get(k) for k in ("id","title","webpage_url","original_url","entries") if k!="entries"})
