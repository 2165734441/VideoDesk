"""Multi-connection HTTP downloader used by the download center.

This is deliberately a small, dependency-free downloader for ordinary HTTP
and HTTPS file URLs.  It never tries to bypass a server's access control: if
the server does not advertise byte ranges, or refuses a ranged request, the
caller falls back to the normal single-connection engine.

The downloader is intentionally separate from the rest of the application so
that the quality/AI tasks keep their existing, conservative worker pool.
"""
from __future__ import annotations

import math
import os
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path


class DownloadError(RuntimeError):
    pass


def _open(url: str, headers: dict[str, str], range_value: str = "", timeout: int = 40):
    req = urllib.request.Request(url, headers=dict(headers or {}))
    req.add_header("User-Agent", req.headers.get("User-agent") or "Mozilla/5.0 (Windows NT 10.0; Win64; x64)")
    if range_value:
        req.add_header("Range", range_value)
    return urllib.request.urlopen(req, timeout=timeout)


def probe(url: str, headers: dict[str, str] | None = None, timeout: int = 30) -> tuple[int, bool]:
    """Return ``(total_bytes, ranges_supported)`` without downloading the body."""
    headers = dict(headers or {})
    try:
        response = _open(url, headers, "bytes=0-0", timeout=timeout)
        status = getattr(response, "status", 200)
        content_range = response.headers.get("Content-Range", "") or ""
        length = response.headers.get("Content-Length", "") or ""
        response.close()
        if status == 206 and "/" in content_range:
            total = int(content_range.rsplit("/", 1)[-1])
            return total, True
        if length.isdigit():
            return int(length), status == 206
    except (OSError, ValueError, urllib.error.URLError):
        pass
    # Some CDNs reject HEAD/Range preflight but still expose a useful length
    # on an ordinary GET.  Do not probe that eagerly here: the caller will
    # simply use the single-connection fallback.
    return 0, False


def _copy_stream(response, target: Path, progress, check, offset: int = 0) -> int:
    written = 0
    with target.open("wb") as stream:
        while True:
            if check:
                check()
            block = response.read(1024 * 1024)
            if not block:
                break
            stream.write(block)
            written += len(block)
            if progress:
                progress(offset + written, 0)
    return written


def _download_single(url: str, target: Path, headers: dict[str, str], progress, check, timeout: int = 40) -> int:
    response = _open(url, headers, timeout=timeout)
    try:
        total = int(response.headers.get("Content-Length", "0") or 0)
        written = 0
        started = time.monotonic()
        with target.open("wb") as stream:
            while True:
                if check:
                    check()
                block = response.read(1024 * 2048)
                if not block:
                    break
                stream.write(block)
                written += len(block)
                if progress:
                    elapsed = max(0.05, time.monotonic() - started)
                    speed = written / elapsed
                    eta = (total - written) / speed if total and speed else 0
                    progress(written, total, speed, eta)
        return written
    finally:
        response.close()


def download(
    url: str,
    target: str | Path,
    headers: dict[str, str] | None = None,
    connections: int = 8,
    progress=None,
    check=None,
) -> int:
    """Download a direct HTTP(S) URL, splitting the body when ranges work.

    ``progress(downloaded, total, speed, eta)`` is called from worker threads
    under a lock and may be throttled by the caller.
    """
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    headers = dict(headers or {})
    total, ranged = probe(url, headers)
    workers = max(1, min(int(connections or 1), 16))
    if not ranged or total <= 0 or workers == 1 or total < 2 * 1024 * 1024:
        return _download_single(url, target, headers, progress, check)

    # One request per part.  A little more than four parts per connection keeps
    # a slow tail from monopolising a connection while still keeping the
    # request count modest for Bilibili/ordinary CDN links.
    parts = max(workers * 2, min(24, math.ceil(total / (4 * 1024 * 1024))))
    workers = min(workers, parts)
    chunk = max(1, total // parts)
    ranges = []
    start = 0
    for index in range(parts):
        end = total - 1 if index == parts - 1 else min(total - 1, start + chunk - 1)
        ranges.append((index, start, end))
        start = end + 1

    temp = target.with_name("." + target.name + ".fastdl")
    try:
        if temp.exists():
            temp.unlink()
        temp.mkdir(parents=True)
        done = [0]
        lock = threading.Lock()
        stop = threading.Event()
        errors: list[BaseException] = []
        started = time.monotonic()
        last_report = [0.0]

        def report(extra: int = 0):
            now = time.monotonic()
            with lock:
                value = done[0] + extra
                if progress:
                    elapsed = max(0.05, now - started)
                    speed = value / elapsed
                    eta = (total - value) / speed if speed else 0
                    if now - last_report[0] >= 0.25:
                        last_report[0] = now
                        progress(value, total, speed, eta)

        def one_part(index: int, first: int, last: int):
            part_path = temp / f"{index:04d}.part"
            for attempt in range(3):
                if stop.is_set():
                    return
                if check:
                    check()
                written = 0
                try:
                    response = _open(url, headers, f"bytes={first}-{last}")
                    try:
                        if getattr(response, "status", 200) != 206:
                            raise DownloadError("服务器没有返回分段响应")
                        with part_path.open("wb") as stream:
                            while written < last - first + 1:
                                if stop.is_set():
                                    return
                                if check:
                                    check()
                                block = response.read(min(1024 * 1024, last - first + 1 - written))
                                if not block:
                                    break
                                stream.write(block)
                                written += len(block)
                                with lock:
                                    done[0] += len(block)
                                report()
                    finally:
                        response.close()
                    if written < last - first + 1:
                        raise DownloadError("分段未下载完整")
                    return
                except BaseException as exc:
                    if attempt >= 2:
                        errors.append(exc)
                        stop.set()
                        return
                    time.sleep(0.4 * (attempt + 1))

        threads = [
            threading.Thread(target=one_part, args=(index, first, last), daemon=True)
            for index, first, last in ranges
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        if check:
            check()
        if stop.is_set() or errors:
            raise errors[0] if errors else DownloadError("分段下载已停止")

        with target.open("wb") as output:
            for index, _, _ in ranges:
                part = temp / f"{index:04d}.part"
                if not part.is_file():
                    raise DownloadError("缺少分段文件")
                with part.open("rb") as source:
                    while True:
                        block = source.read(1024 * 1024)
                        if not block:
                            break
                        output.write(block)
                part.unlink(missing_ok=True)
        if target.stat().st_size != total:
            raise DownloadError("合并后的文件大小不正确")
        if progress:
            progress(total, total, 0, 0)
        return total
    finally:
        try:
            if temp.is_dir():
                for child in temp.iterdir():
                    child.unlink(missing_ok=True)
                temp.rmdir()
        except OSError:
            pass
