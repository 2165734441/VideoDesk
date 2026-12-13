import sys, json, time
sys.path.insert(0, r"E:\VideoDesk")
from yt_dlp import YoutubeDL
url=r"https://www.bilibili.com/video/BV1vryoz2ENo/"
t=time.time()
with YoutubeDL({"quiet":True,"no_warnings":True,"noplaylist":False,"extract_flat":False,"skip_download":True,"socket_timeout":30,"extractor_retries":2}) as y:
    info=y.extract_info(url,download=False)
print("elapsed",round(time.time()-t,1),"type",info.get("_type"),"entries",len(info.get("entries") or []))
for i,e in enumerate((info.get("entries") or [])[:5],1):
    print(i,e.get("id"),e.get("title"),e.get("webpage_url"),e.get("duration"))
print("total",sum(e.get("duration") or 0 for e in (info.get("entries") or [])))
