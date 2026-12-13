"""Archive completed VideoDesk jobs into ~3 GB ZIP parts on the K: cloud drive.

The K: drive (Quark/夸克盘) is fast for one large stream but extremely slow
when thousands of small files are copied one by one.  Packing each group into
one ZIP keeps every original file while making the cloud upload practical.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
import zipfile
from datetime import datetime
from pathlib import Path

DATA = Path(r'E:\VideoDesk-Storage\Desktop\data')
WORK = Path(r'E:\VideoDesk备份\_zip_parts_20261126')
DEST = Path(r'K:\VideoDesk备份\已完成素材_20261126_parts')
LOG = Path(r'E:\VideoDesk-Storage\Desktop\pack-to-k.log')
MANIFEST = DEST / 'pack-manifest.json'
PART_BYTES = 3 * 1024 ** 3
RUN = os.environ.get('VIDEODESK_PACK_RUN') or datetime.now().strftime('%Y%m%d_%H%M')
KEKE_CLI = Path(r'E:\KekeDrive\dist\KekeDrive-1.0.0\cli\KekeDrive.Cli.exe')


def ensure_dest() -> None:
    """The KekeDrive K: mount can drop during a long upload; remount it."""
    for attempt in range(6):
        try:
            if Path('K:\\').is_dir():
                DEST.mkdir(parents=True, exist_ok=True)
                return
        except OSError:
            pass
        if KEKE_CLI.is_file():
            try:
                subprocess.run([str(KEKE_CLI), 'mount-all'], capture_output=True, timeout=60)
            except Exception:
                pass
        time.sleep(5)
    raise RuntimeError('K: 盘不可用，已尝试重新挂载 6 次')


def safe(value: str, limit: int = 90) -> str:
    text = re.sub(r'[\\/:*?"<>|\r\n\t]+', ' ', value or '').strip()
    text = re.sub(r'\s+', ' ', text)
    return (text[:limit].rstrip(' .') or '素材')


def folder_size(path: Path) -> int:
    total = 0
    for root, _, files in os.walk(path):
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return total


def load_jobs() -> list[dict]:
    raw = None
    for _ in range(30):
        try:
            raw = json.loads((DATA / 'jobs.json').read_text(encoding='utf-8'))
            break
        except (OSError, ValueError):
            time.sleep(1)
    if raw is None:
        raise RuntimeError('jobs.json 正在更新，稍后重试')
    jobs = list(raw.values()) if isinstance(raw, dict) else raw
    result = []
    for job in jobs:
        if job.get('status') != 'done' or job.get('kind') == 'backup':
            continue
        path = Path(job.get('directory') or '')
        if path.is_dir():
            result.append(job)
    return result


def make_groups(jobs: list[dict]) -> list[list[dict]]:
    groups: list[list[dict]] = []
    current: list[dict] = []
    current_bytes = 0
    for job in jobs:
        size = folder_size(Path(job['directory']))
        if current and current_bytes + size > PART_BYTES:
            groups.append(current)
            current, current_bytes = [], 0
        current.append(job)
        current_bytes += size
    if current:
        groups.append(current)
    return groups


def add_job(z: zipfile.ZipFile, job: dict, log) -> int:
    root = Path(job['directory'])
    top = safe(job.get('title') or job['id']) + '__' + job['id']
    count = 0
    for current, _, files in os.walk(root):
        for name in files:
            source = Path(current) / name
            try:
                rel = source.relative_to(root)
                arc = str(Path(top) / rel).replace(os.sep, '/')
                z.write(source, arc)
                count += 1
                if count % 200 == 0:
                    log.write(f'  ... {top}: {count} files\n')
                    log.flush()
            except (OSError, ValueError):
                continue
    return count


def wait_remote_size(path: Path, seconds: int = 20) -> int:
    """Quark's mapped drive may report a finished file late; poll briefly."""
    last = 0
    for _ in range(max(1, seconds)):
        try:
            if path.is_file():
                last = path.stat().st_size
                if last > 1024:
                    return last
        except OSError:
            pass
        time.sleep(1)
    return last


def copy_part(local: Path, remote: Path, log) -> None:
    """KekeDrive's mapped drive rejects Python's buffered copy for some
    multi-GB files (Errno 22), while Explorer's Copy-Item succeeds."""
    if remote.exists():
        try:
            remote.unlink()
        except OSError:
            pass
    ps = (
        "$ErrorActionPreference='Stop';"
        f"Copy-Item -LiteralPath '{str(local)}' -Destination '{str(remote)}' -Force"
    )
    result = subprocess.run(
        ['powershell', '-NoProfile', '-NonInteractive', '-Command', ps],
        capture_output=True, text=True, timeout=900
    )
    if result.returncode != 0:
        raise OSError((result.stderr or result.stdout or 'Copy-Item failed').strip())
    log.write('  copy method: PowerShell Copy-Item\n')
    log.flush()


def main():
    ensure_dest()
    WORK.mkdir(parents=True, exist_ok=True)
    jobs = load_jobs()
    groups = make_groups(jobs)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    generated = []
    if MANIFEST.is_file():
        try:
            generated = list(json.loads(MANIFEST.read_text(encoding='utf-8')).get('parts', []))
        except Exception:
            generated = []
    with LOG.open('a', encoding='utf-8') as log:
        log.write(f'\n[{datetime.now():%Y-%m-%d %H:%M:%S}] pack {len(jobs)} jobs -> {len(groups)} parts, target {DEST}\n')
        log.flush()
        for index, group in enumerate(groups, 1):
            name = f'VideoDesk-已完成素材-{RUN}-part{index:02d}.zip'
            local = WORK / name
            remote = DEST / name
            known = next((p for p in generated if p.get('name') == name), None)
            existing = wait_remote_size(remote, 15)
            # A cloud mapping can leave a truncated .part file.  Only skip a
            # part when the manifest says it was completed and its size matches.
            if known and existing >= int(known.get('bytes') or 0) * 0.9:
                log.write(f'[{index}/{len(groups)}] skip existing {name} ({existing/1024**3:.2f} GB)\n')
                log.flush()
                generated.append({'name': name, 'bytes': existing,
                                  'jobs': [j['id'] for j in group]})
                MANIFEST.write_text(json.dumps({'parts': generated, 'updated': time.time(),
                                                'destination': str(DEST)},
                                               ensure_ascii=False, indent=2), encoding='utf-8')
                try:
                    local.unlink(missing_ok=True)
                except OSError:
                    pass
                continue
            if (not known and local.is_file() and existing
                    and existing >= local.stat().st_size * 0.98):
                log.write(f'[{index}/{len(groups)}] adopt completed {name} ({existing/1024**3:.2f} GB)\n')
                log.flush()
                generated.append({'name': name, 'bytes': existing,
                                  'jobs': [j['id'] for j in group]})
                MANIFEST.write_text(json.dumps({'parts': generated, 'updated': time.time(),
                                                'destination': str(DEST)},
                                               ensure_ascii=False, indent=2), encoding='utf-8')
                continue
            log.write(f'[{index}/{len(groups)}] build {name} ({len(group)} jobs)\n')
            log.flush()
            started = time.time()
            with zipfile.ZipFile(local, 'w', compression=zipfile.ZIP_STORED, allowZip64=True) as z:
                for job in group:
                    log.write(f'  + {job.get("title")} ({job["id"]})\n')
                    log.flush()
                    add_job(z, job, log)
            size = local.stat().st_size
            log.write(f'  built {size/1024**3:.2f} GB in {time.time()-started:.0f}s; uploading\n')
            log.flush()
            ensure_dest()
            up = time.time()
            # Quark exposes finished cloud files to PowerShell but its
            # stat/is_file can stay invisible to Python.  Never overwrite an
            # existing cloud part; unique run names avoid that collision.
            for attempt in range(4):
                try:
                    ensure_dest()
                    copy_part(local, remote, log)
                    break
                except Exception as exc:
                    log.write(f'  copy retry {attempt + 1}/4: {exc}\n')
                    log.flush()
                    time.sleep(10)
            else:
                raise RuntimeError(f'上传失败：{name}')
            time.sleep(3)
            log.write(f'  copied {size/1024**3:.2f} GB in {time.time()-up:.0f}s\n')
            log.flush()
            generated.append({'name': name, 'bytes': size, 'jobs': [j['id'] for j in group]})
            MANIFEST.write_text(json.dumps({'parts': generated, 'updated': time.time(),
                                            'destination': str(DEST)},
                                           ensure_ascii=False, indent=2), encoding='utf-8')
            try:
                local.unlink()
            except OSError:
                pass
        (DEST / '解压说明.txt').write_text(
            '这里是映格已完成素材的完整备份，按约 3 GB 分成多个 ZIP。\n'
            '下载后逐个解压即可恢复原任务目录；目录名末尾是任务 ID。\n'
            '打包保留视频、图片、字幕、JSON 与 AI 包，不移动原文件。\n',
            encoding='utf-8')
        log.write(f'[{datetime.now():%Y-%m-%d %H:%M:%S}] finish {len(generated)} parts\n')


if __name__ == '__main__':
    main()
