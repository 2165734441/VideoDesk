"""Copy completed VideoDesk job folders to K:, without moving originals.

The desktop app is allowed to keep recording while this runs: the copy only
reads finished job directories, one at a time.  A manifest records what was
copied so a later run can resume.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

DATA = Path(r'E:\VideoDesk-Storage\Desktop\data')
DEST = Path(r'K:\VideoDesk备份\已完成素材_20261126')
LOG = Path(r'E:\VideoDesk-Storage\Desktop\backup-to-k.log')
STATE = DEST / 'backup-manifest.json'


def safe(value: str, limit: int = 80) -> str:
    text = re.sub(r'[\\/:*?"<>|\r\n\t]+', ' ', value or '').strip()
    text = re.sub(r'\s+', ' ', text)
    return (text[:limit].rstrip(' .') or '素材')


def main():
    rows = json.loads((DATA / 'jobs.json').read_text(encoding='utf-8'))
    if isinstance(rows, dict):
        rows = list(rows.values())
    done = [job for job in rows
            if job.get('status') == 'done' and job.get('kind') != 'backup'
            and Path(job.get('directory', '')).is_dir()]
    DEST.mkdir(parents=True, exist_ok=True)
    old = {}
    if STATE.is_file():
        try:
            old = json.loads(STATE.read_text(encoding='utf-8'))
        except Exception:
            old = {}
    copied = list(old.get('copied', [])) if isinstance(old, dict) else []
    failed = []
    total = len(done)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open('a', encoding='utf-8') as log:
        log.write(f'\n[{datetime.now():%Y-%m-%d %H:%M:%S}] start {total} jobs -> {DEST}\n')
        log.flush()
        for index, job in enumerate(done, 1):
            src = Path(job['directory'])
            dest = DEST / (safe(job.get('title') or job['id']) + '__' + job['id'])
            if str(job['id']) in copied and dest.is_dir():
                continue
            log.write(f'[{index}/{total}] {job.get("title")} -> {dest.name}\n')
            log.flush()
            # robocopy exit codes 0..7 are success; 8+ is a real failure.
            result = subprocess.run(
                ['robocopy', str(src), str(dest), '/E', '/MT:8', '/R:1', '/W:1',
                 '/NFL', '/NDL', '/NJH', '/NJS', '/NP'],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            if result.returncode >= 8:
                failed.append({'id': job['id'], 'title': job.get('title'),
                               'code': result.returncode})
                log.write(f'  FAILED code={result.returncode}\n')
            else:
                if job['id'] not in copied:
                    copied.append(job['id'])
            STATE.write_text(json.dumps({'copied': copied, 'failed': failed,
                                         'updated': time.time(),
                                         'destination': str(DEST)},
                                        ensure_ascii=False, indent=2), encoding='utf-8')
        log.write(f'[{datetime.now():%Y-%m-%d %H:%M:%S}] finish copied={len(copied)} failed={len(failed)}\n')


if __name__ == '__main__':
    main()

