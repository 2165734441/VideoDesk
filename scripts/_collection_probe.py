import json, sys
sys.path.insert(0, r'E:\VideoDesk')
from yt_dlp import YoutubeDL
url = r'https://www.bilibili.com/video/BV1vryoz2ENo/?p=14&spm_id_from=333.1007.top_right_bar_window_history.content.click'
opts = {'quiet': True, 'no_warnings': True, 'noplaylist': False, 'extract_flat': 'in_playlist', 'skip_download': True, 'socket_timeout': 30, 'extractor_retries': 2}
with YoutubeDL(opts) as ydl:
    info = ydl.extract_info(url, download=False)
print('type', info.get('_type'), 'id', info.get('id'), 'title', info.get('title'))
entries = info.get('entries') or []
print('entries', len(entries))
for i, e in enumerate(entries[:20], 1):
    print(i, e.get('id'), e.get('title'), e.get('url'), e.get('webpage_url'), e.get('playlist_index'), e.get('duration'))
print('keys', sorted(info.keys()))
