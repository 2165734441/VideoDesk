import json, urllib.request
url="https://api.bilibili.com/x/player/pagelist?bvid=BV1vryoz2ENo"
req=urllib.request.Request(url,headers={"User-Agent":"Mozilla/5.0","Referer":"https://www.bilibili.com/"})
with urllib.request.urlopen(req,timeout=20) as r:
    data=json.load(r)
print("code",data.get("code"),"message",data.get("message"),"pages",len((data.get("data") or [])))
for p in (data.get("data") or []):
    print(p.get("page"),p.get("cid"),p.get("part"),p.get("duration"))
