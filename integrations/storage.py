"""Atomic metadata replacement with bounded retry for Windows sharing locks."""
import contextlib
import json
import errno
import os
from pathlib import Path
import shutil
import threading
import time
import uuid


@contextlib.contextmanager
def file_lock(path, timeout=5.0):
    """Cross-process advisory lock next to a shared metadata file.

    Both the web bridge and the native quality window write config.json; an
    atomic replace keeps the file whole, the lock keeps two writers from
    overwriting each other's read-modify-write (issue 28). Yields True when the
    lock was taken, False when the timeout expired (the caller still writes,
    because losing a preference is better than losing the save).
    """
    lock_path = Path(str(path) + '.lock')
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    stream = open(lock_path, 'a+b')
    acquired = False
    deadline = time.time() + max(0.0, timeout)
    try:
        while True:
            try:
                if os.name == 'nt':
                    import msvcrt
                    stream.seek(0)
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
                break
            except OSError:
                if time.time() >= deadline:
                    break
                time.sleep(.02)
        yield acquired
    finally:
        if acquired:
            try:
                if os.name == 'nt':
                    import msvcrt
                    stream.seek(0)
                    msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        try:
            stream.close()
        except OSError:
            pass


def prune_cache(directory, max_bytes=None, max_age_days=None):
    """Keep a plain-file cache bounded: drop aged files, then the oldest ones.

    OCR results and WebM previews were written once and never removed, so the
    data folder only grew (issue 34). Deletes only regular files directly in
    ``directory``; returns how many entries went away.
    """
    directory = Path(directory)
    if not directory.is_dir():
        return 0
    entries = []
    total = 0
    try:
        items = list(directory.iterdir())
    except OSError:
        return 0
    for item in items:
        try:
            if not item.is_file():
                continue
            stat = item.stat()
        except OSError:
            continue
        entries.append((stat.st_mtime, stat.st_size, item))
        total += stat.st_size
    removed = 0
    if max_age_days:
        cutoff = time.time() - max_age_days * 86400
        for entry in list(entries):
            mtime, size, item = entry
            if mtime >= cutoff:
                continue
            try:
                item.unlink()
            except OSError:
                continue
            entries.remove(entry)
            total -= size
            removed += 1
    if max_bytes:
        for mtime, size, item in sorted(entries):
            if total <= max_bytes:
                break
            try:
                item.unlink()
            except OSError:
                continue
            total -= size
            removed += 1
    return removed


def quarantine(path):
    """Move an unreadable metadata file aside instead of silently dropping it."""
    path = Path(path)
    if not path.is_file():
        return None
    target = path.with_name(f'{path.name}.corrupt-{time.strftime("%Y%m%d-%H%M%S")}')
    try:
        os.replace(path, target)
        return target
    except OSError:
        return None


def relocate_file(source,target):
    """Publish a generated file across drives without exposing a partial copy."""
    source,target=Path(source),Path(target)
    try:
        os.replace(source,target)
        return
    except OSError as exc:
        if exc.errno!=errno.EXDEV and getattr(exc,'winerror',None)!=17:raise
    temp=target.with_name('.'+target.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        shutil.copy2(source,temp)
        os.replace(temp,target)
        source.unlink()
    finally:
        temp.unlink(missing_ok=True)


def atomic_json(path, value, backup=False):
    path=Path(path)
    temp=path.with_name('.'+path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        with temp.open('w',encoding='utf-8') as stream:
            stream.write(json.dumps(value,ensure_ascii=False,indent=2))
            stream.flush()
            os.fsync(stream.fileno())
        if backup and path.is_file():
            try:
                previous=json.loads(path.read_text('utf-8'))
            except (OSError,ValueError):
                previous=None
            if previous is not None:
                atomic_json(path.with_suffix(path.suffix+'.bak'),previous)
        for attempt in range(8):
            try:
                os.replace(temp,path)
                return
            except PermissionError:
                if attempt==7:raise
                time.sleep(min(.01*2**attempt,.2))
    finally:
        try:temp.unlink(missing_ok=True)
        except OSError:pass

def atomic_text(path, text, backup_from=None):
    """Write already-serialized text atomically.

    ``backup_from`` copies the previous file instead of re-serializing it: the
    jobs file grows to hundreds of kilobytes, and a second full write could
    double the stall on a slow disk.
    """
    path=Path(path)
    temp=path.with_name('.'+path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        with temp.open('w',encoding='utf-8') as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        if backup_from and path.is_file():
            try: shutil.copy2(path,backup_from)
            except OSError: pass
        for attempt in range(8):
            try:
                os.replace(temp,path)
                return
            except PermissionError:
                if attempt==7:raise
                time.sleep(min(.01*2**attempt,.2))
    finally:
        try:temp.unlink(missing_ok=True)
        except OSError:pass

_DEFER_LOCK = threading.Lock()
_DEFER_ITEMS = {}
_DEFER_EVENT = threading.Event()
_DEFER_THREAD = None


def _defer_loop():
    while True:
        if not _DEFER_EVENT.wait(1.0): continue
        _DEFER_EVENT.clear()
        time.sleep(.25)
        with _DEFER_LOCK:
            items=list(_DEFER_ITEMS.items()); _DEFER_ITEMS.clear()
        for path,text in items:
            try: atomic_text(path,text)
            except Exception: pass


def defer_text(path, text):
    """Queue a metadata write so the caller never waits on fsync.

    A stalled disk must not freeze a thread that holds a data lock; the newest
    payload for a path wins, so bursts collapse into one write.
    """
    global _DEFER_THREAD
    with _DEFER_LOCK:
        _DEFER_ITEMS[Path(path)]=text
        if _DEFER_THREAD is None or not _DEFER_THREAD.is_alive():
            _DEFER_THREAD=threading.Thread(target=_defer_loop,name='deferred-writer',daemon=True)
            _DEFER_THREAD.start()
    _DEFER_EVENT.set()


def flush_deferred():
    with _DEFER_LOCK:
        items=list(_DEFER_ITEMS.items()); _DEFER_ITEMS.clear()
    for path,text in items:
        try: atomic_text(path,text)
        except Exception: pass
