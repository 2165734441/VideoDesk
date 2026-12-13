import sys
sys.path.insert(0, r"E:\VideoDesk-Storage\Desktop\versions\2.9.5-2362bcf295-repair-d65f6c\app")
from integrations import playlist_collections as pc
r=pc.resolve(r"https://www.bilibili.com/video/BV1vryoz2ENo/?p=14&spm_id_from=333.1007.top_right_bar_window_history.content.click", r"E:\VideoDesk-Storage\Desktop\data", max_items=200)
print(r['kind'],len(r['items']),r['title'],round(r['total_duration']))
for x in r['items'][:3]: print(x)
print(r['items'][-1])
