import sys
sys.path.insert(0, r"E:\VideoDesk-Storage\Desktop\versions\2.9.5-2362bcf295-repair-d65f6c\app")
from yt_dlp import YoutubeDL
from integrations import video_sources
import imageio_ffmpeg
url="https://www.bilibili.com/video/BV1vryoz2ENo?p=14"
out=r"E:\VideoDesk\reports\_p14test"
opts=video_sources.ydl_options(r"E:\VideoDesk-Storage\Desktop\data")
opts.update(outtmpl=out+".%(ext)s",format=video_sources.format_selector(720),merge_output_format="mp4",ffmpeg_location=imageio_ffmpeg.get_ffmpeg_exe(),quiet=True)
try:
    with YoutubeDL(opts) as y: y.download([url])
    print("SUCCESS",imageio_ffmpeg.get_ffmpeg_exe())
except Exception as e: print("ERROR",type(e).__name__,str(e)[:1500])
