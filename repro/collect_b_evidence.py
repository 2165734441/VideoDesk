import hashlib, json, subprocess, xml.etree.ElementTree as ET
from pathlib import Path
from PIL import Image

ROOT = Path(r'E:\VideoDesk\output\bugfix-3.4.0')
FFPROBE = r'E:\VideoDesk\runtime-tools\ffprobe.exe'


def probe(path):
    p = subprocess.run([FFPROBE, '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(path)],
                       capture_output=True, text=True, encoding='utf-8')
    d = json.loads(p.stdout or '{}')
    return {
        'bytes': path.stat().st_size,
        'duration': float((d.get('format') or {}).get('duration') or 0),
        'streams': [(s.get('codec_type'), s.get('codec_name'), s.get('height')) for s in d.get('streams', [])],
    }


def files_under(d):
    return sorted((str(p.relative_to(ROOT)), p.stat().st_size) for p in d.rglob('*') if p.is_file())


out = {}
# B1
b1 = next((ROOT / 'B1').rglob('*.m4a'))
out['B1'] = {'file': str(b1.relative_to(ROOT)), **probe(b1),
             'metadata': (b1.parent / 'metadata.json').is_file(), 'manifest': (b1.parent / 'manifest.json').is_file()}
# B2
b2dir = next((ROOT / 'B2').iterdir())
out['B2'] = {p.name: probe(p) for p in b2dir.glob('*') if p.suffix.lower() in ('.mp4', '.m4a')}
# B3
b3 = next((ROOT / 'B3').rglob('*.mp4'))
out['B3'] = {'file': str(b3.relative_to(ROOT)), **probe(b3)}
# B4R2
b4dir = next((ROOT / 'B4R2').iterdir())
xml = b4dir / 'danmaku.xml'
try:
    root = ET.parse(xml).getroot()
    xml_ok, xml_items = True, len(list(root.iter('item'))) if root.tag != 'item' else 1
except Exception as exc:
    xml_ok, xml_items = False, str(exc)
comments = json.loads((b4dir / 'comments.json').read_text(encoding='utf-8'))
csv_lines = sum(1 for _ in (b4dir / 'comments.csv').open(encoding='utf-8')) - 1
cover = b4dir / 'cover.jpg'
with Image.open(cover) as im:
    cover_ok, cover_size = True, im.size
out['B4R2'] = {
    'files': files_under(b4dir),
    'video': probe(next(b4dir.glob('*.mp4'))),
    'comments_json': len(comments.get('replies') or comments.get('comments') or comments) if isinstance(comments, dict) else len(comments),
    'comments_csv_rows': csv_lines,
    'danmaku_xml_valid': xml_ok, 'danmaku_items': xml_items,
    'cover_ok': cover_ok, 'cover_size': cover_size,
}
# B6 hashes
def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()
b6 = {}
for sub in ('B6r1', 'B6r16'):
    f = next((ROOT / sub).rglob('*.mp4'))
    b6[sub] = {'bytes': f.stat().st_size, 'sha256': sha(f), 'duration': probe(f)['duration']}
out['B6'] = b6
# B7
b7 = next((ROOT / 'B7r').rglob('*.mp4'))
out['B7'] = {'bytes': b7.stat().st_size, **probe(b7)}
# B8 / C6 counts
out['B8'] = {'dirs': len([d for d in (ROOT / 'B8').iterdir() if d.is_dir()])}
out['C6'] = {'dirs': len([d for d in (ROOT / 'C6').iterdir() if d.is_dir()])}
# B9 residue
for sub in ('B9a3', 'B9b3'):
    p = ROOT / sub
    out[sub] = {'exists': p.exists(), 'files': files_under(p) if p.exists() else []}
# B10
p = next((ROOT / 'B10').rglob('*.mp4'))
out['B10'] = {'name': p.name, 'name_len': len(p.name), 'parent_len': len(str(p.parent)), 'bytes': p.stat().st_size}
# B13
for sub in ('B13', 'B13ui'):
    p = ROOT / sub
    out[sub] = {'files': files_under(p), 'fastdl_dirs': [str(x.relative_to(ROOT)) for x in p.rglob('*.fastdl') if x.is_dir()],
                'parts': [str(x.relative_to(ROOT)) for x in p.rglob('*.part')]}
Path(r'C:\Users\21657\Doubao\chats\2026-12-12\new-chat-9\evidence\B-evidence.json').write_text(
    json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')
print(json.dumps(out, ensure_ascii=False, indent=2))
