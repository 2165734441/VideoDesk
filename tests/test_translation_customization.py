import json
from pathlib import Path

import pytest

from integrations import translation


def _component_root(tmp_path):
    (tmp_path / 'translation-location.json').write_text(
        json.dumps({'path': str(tmp_path)}), encoding='utf-8')
    return tmp_path


class A:
    def __init__(self, data):
        self.DATA = data


def test_subtitle_files_custom_font(tmp_path):
    font = Path(r'C:\Windows\Fonts\msyh.ttc')
    if not font.is_file():
        pytest.skip('Microsoft YaHei is not installed')
    base = tmp_path / 'job'
    rows = [{'start': 0, 'end': 1, 'en': 'Hello', 'zh': '你好'}]
    fonts = translation.subtitle_files(
        base, rows, 30, 80, 'Microsoft YaHei', str(font))
    assert (base / 'bilingual.ass').is_file()
    assert (base / 'fonts' / 'subtitle.ttc').is_file()
    text = (base / 'bilingual.ass').read_text(encoding='utf-8-sig')
    assert 'Style: Default,' in text
    assert 'Microsoft YaHei' in text
    assert fonts == base / 'fonts'


def test_translate_request_rejects_bad_custom_font():
    with pytest.raises(ValueError, match='字体'):
        translation.TranslateRequest(paths=[r'C:\x.mp4'], font_file=r'C:\Windows\not-a-font.zip')


def test_translate_request_rejects_bad_voice(tmp_path):
    with pytest.raises(ValueError, match='音色'):
        translation.TranslateRequest(paths=[r'C:\x.mp4'], voice_model=str(tmp_path))


def test_import_voice_and_list(tmp_path):
    data = _component_root(tmp_path)
    source = tmp_path / 'my-voice'
    source.mkdir()
    for name in ('zh_TEST.onnx', 'tokens.txt', 'lexicon.txt'):
        (source / name).write_bytes(b'x')
    a = A(data)
    item = translation.import_voice(a, source, '测试音色')
    assert item['name'] == '测试音色'
    assert (data / 'custom-voices' / item['id'] / 'zh_TEST.onnx').is_file()
    voices = translation.list_voices(a)
    assert any(v['name'] == '内置中文女声' and v['builtin'] for v in voices)
    assert any(v['id'] == item['id'] for v in voices)
    with pytest.raises(ValueError, match='同名'):
        translation.import_voice(a, source, '测试音色')


def test_font_family_reads_real_name():
    font = Path(r'C:\Windows\Fonts\msyh.ttc')
    if not font.is_file():
        pytest.skip('Microsoft YaHei is not installed')
    assert translation.font_family(font).strip()
