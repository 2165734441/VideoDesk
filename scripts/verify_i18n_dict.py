"""Verify that /static/i18n-dict.js is generated from desktop/i18n_data.json."""
import json
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault('VIDEO_DESK_DATA', tempfile.mkdtemp(prefix='lumadesk-i18n-'))
os.environ.setdefault('VIDEO_DESK_APP_ROOT', str(ROOT))
os.environ.setdefault('VIDEO_DESK_FFMPEG', sys.executable)
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402
import app as app_module  # noqa: E402

PREFIX = 'window.__VD_I18N_DICT__ = '


def main():
    source = json.loads((ROOT / 'desktop' / 'i18n_data.json').read_text('utf-8'))
    client = TestClient(app_module.app)
    response = client.get('/static/i18n-dict.js')
    assert response.status_code == 200, response.status_code
    text = response.text
    assert text.startswith(PREFIX), text[:40]
    served = json.loads(text[len(PREFIX):].rstrip(';'))
    assert set(served) == set(source), 'dictionary keys drifted from JSON'
    assert served == source, 'dictionary values drifted from JSON'
    print(f'i18n route ok: {len(served)} keys, {len(text.encode("utf-8"))} bytes')


if __name__ == '__main__':
    main()
