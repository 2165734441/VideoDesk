"""Build the bug-fix handoff ZIP: source only, no runtime data, no AI notes.

Run with the project interpreter:
    python scripts/package_bugfix_handoff.py
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PREFIX = 'LumaDesk-Studio-3.4.0-Bugfix-Handoff'
DEST = ROOT / 'release' / 'LumaDesk-Studio-3.4.0-Bugfix-Handoff.zip'

ROOT_FILES = [
    '.gitattributes', '.gitignore', 'app.py', 'LICENSE', 'NOTICE',
    'THIRD_PARTY_NOTICES.md', 'README.md', 'requirements.txt',
    'requirements-lock.txt', 'setup.ps1', 'install.cmd', 'start.ps1',
    'start.cmd', 'stop.ps1', 'stop.cmd', 'version.json',
    'LumaDeskStudio.spec', 'LumaDeskStudio-min.spec', '创建桌面快捷方式.bat',
]
DIRS = ['integrations', 'static', 'desktop', 'launcher', 'scripts', 'tests',
        'mcp', 'dsh-plugin', 'mobile', 'tools', 'bin', 'third_party']
DOCS = ['docs/BUILD.md', 'docs/RELEASE-3.4.0.md']
SKIP_DIR_NAMES = {'__pycache__', 'node_modules', '.git', '.pytest_cache'}
SKIP_SUFFIXES = {'.pyc', '.pyo', '.log', '.tmp', '.zip', '.exe.sha256'}
SKIP_PATHS = {'third_party/MediaCrawler'}


def digest(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def blocked(relative: str) -> bool:
    parts = Path(relative).parts
    if any(part in SKIP_DIR_NAMES for part in parts):
        return True
    if Path(relative).suffix.lower() in SKIP_SUFFIXES:
        return True
    for prefix in SKIP_PATHS:
        if relative == prefix or relative.startswith(prefix + '/'):
            return True
    return False


def collect() -> dict[str, Path]:
    items: dict[str, Path] = {}

    def add(relative: str, path: Path) -> None:
        if blocked(relative):
            return
        if path.name == '.env' or path.name.startswith('.env.'):
            return
        items[relative] = path

    for name in ROOT_FILES:
        path = ROOT / name
        if path.is_file():
            add(name, path)
    for folder in DIRS:
        base = ROOT / folder
        if not base.is_dir():
            continue
        for path in sorted(base.rglob('*')):
            if not path.is_file() or path.is_symlink():
                continue
            add(path.relative_to(ROOT).as_posix(), path)
    for name in DOCS:
        path = ROOT / name
        if path.is_file():
            add(name, path)
    handoff = ROOT / 'handoff'
    if handoff.is_dir():
        for path in sorted(handoff.glob('*.md')):
            items[path.name] = path
    return items


def main() -> None:
    items = collect()
    payload: dict[str, bytes] = {}
    manifest_files = {}
    for name, path in sorted(items.items()):
        data = path.read_bytes()
        payload[name] = data
        manifest_files[name] = {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
    created = datetime.now(timezone.utc).isoformat()
    manifest = {
        'package': PREFIX,
        'created_utc': created,
        'version': '3.4.0',
        'scope': 'source-only bug-fix handoff; runtime binaries, models, '
                 'git history, local test data and AI working notes excluded',
        'start_here': '00-START-HERE.md',
        'excluded': ['.git', '.local', '.build-assets', 'release', 'output',
                     'engines', 'runtime-tools/*.exe', 'third_party/MediaCrawler',
                     'virtualenvs', 'logs', 'screenshots', 'planning notes'],
        'files': manifest_files,
    }
    manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    sums = {name: meta['sha256'] for name, meta in manifest_files.items()}
    sums['PACKAGE-MANIFEST.json'] = hashlib.sha256(manifest_bytes).hexdigest()
    sums_bytes = ''.join(f'{checksum}  {name}\n' for name, checksum in sorted(sums.items())).encode('utf-8')

    DEST.parent.mkdir(parents=True, exist_ok=True)
    partial = DEST.with_suffix('.zip.partial')
    with zipfile.ZipFile(partial, 'w', zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as archive:
        for name in sorted(payload):
            archive.writestr(f'{PREFIX}/{name}', payload[name])
        archive.writestr(f'{PREFIX}/PACKAGE-MANIFEST.json', manifest_bytes)
        archive.writestr(f'{PREFIX}/SHA256SUMS.txt', sums_bytes)

    with zipfile.ZipFile(partial) as archive:
        names = archive.namelist()
        assert len(names) == len(set(names)), 'duplicate entries'
        assert archive.testzip() is None, 'CRC failure'
        for name, meta in manifest_files.items():
            data = archive.read(f'{PREFIX}/{name}')
            assert hashlib.sha256(data).hexdigest() == meta['sha256'], name
            assert len(data) == meta['bytes'], name
    partial.replace(DEST)
    result = {
        'file': DEST.name,
        'bytes': DEST.stat().st_size,
        'sha256': digest(DEST),
        'entries': len(payload) + 2,
        'verified_files': len(manifest_files),
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
