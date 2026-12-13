import json, os, collections
p=r"E:\VideoDesk-Storage\Desktop\data\jobs.json"
data=json.load(open(p,encoding="utf-8"))
print(type(data), len(data) if isinstance(data,list) else data.keys())
jobs=data if isinstance(data,list) else data.get("jobs",[])
for j in jobs[-8:]:
    print({k:j.get(k) for k in ("id","kind","status","title","created","updated","directory")})
from collections import Counter
print(Counter(j.get("status") for j in jobs))
print(Counter(j.get("kind") for j in jobs))
