"""Local audio library and plain-text batch voice-over.

Two engines are intentionally supported:

* ``sapi``  - Windows' built-in speech synthesis.  No model download, works
  offline, and is the sensible default for quick drafts.
* ``sherpa`` - the existing sherpa-onnx Chinese voice used by subtitle dubbing.
  It sounds better but needs the local voice component installed.

The batch job runs in the existing worker pool so closing the workbench does
not leave a second heavy process unattached to a task.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
import wave
from pathlib import Path

from . import translation, translation_components, storage

_LOCK = threading.RLock()
_SAPI_CACHE = {'at': 0.0, 'voices': []}

_SAPI_SCRIPT = r'''param([string]$InputFile)
$ErrorActionPreference = 'Stop'
$data = Get-Content -LiteralPath $InputFile -Raw -Encoding UTF8 | ConvertFrom-Json
Add-Type -AssemblyName System.Speech
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
  if ($data.voice) { $synth.SelectVoice([string]$data.voice) }
  $synth.Rate = [int]$data.rate
  $synth.Volume = [int]$data.volume
  $out = [string]$data.output
  New-Item -ItemType Directory -Force -Path $out | Out-Null
  $index = 0
  foreach ($text in $data.texts) {
    $file = Join-Path $out ([string]::Format('voice-{0:D5}.wav', $index))
    $synth.SetOutputToWaveFile($file)
    $synth.Speak([string]$text)
    $synth.SetOutputToNull()
    $index++
  }
} finally {
  $synth.Dispose()
}
'''

_RATE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
MAX_TEXTS = 200
MAX_TEXT_CHARS = 2000
MAX_TAGS = 8
MAX_TAG_CHARS = 20


def _clean_tags(value, *, max_tags=MAX_TAGS, max_chars=MAX_TAG_CHARS):
    """标签统一入口：字符串按一个标签处理，超长直接报错，不静默截断。"""
    if isinstance(value, str):
        value = [value]
    if value is None:
        value = []
    if not isinstance(value, (list, tuple)):
        raise ValueError('标签必须是字符串数组')
    tags = []
    for item in value:
        text = str(item or '').strip().lstrip('#').replace('，', ',').replace('、', ',')
        for part in text.split(','):
            part = part.strip()
            if not part:
                continue
            if len(part) > max_chars:
                raise ValueError(f'单个标签最多 {max_chars} 个字：{part[:12]}…')
            if part not in tags:
                tags.append(part)
    if len(tags) > max_tags:
        raise ValueError(f'一次最多 {max_tags} 个标签')
    return tags


def _prepare_texts(body):
    """归一化 texts；字符串按行处理，超限明确报错，绝不静默截断。"""
    value = body.get('texts')
    if isinstance(value, str):
        value = value.splitlines()
    elif value is None:
        value = str(body.get('text') or '').splitlines()
    if not isinstance(value, (list, tuple)):
        raise ValueError('texts 必须是字符串数组，或使用 text 传多行文字')
    texts = [str(item).strip() for item in value if str(item).strip()]
    if not texts:
        raise ValueError('请先输入要配音的文字，一行一条')
    if len(texts) > MAX_TEXTS:
        raise ValueError(f'一次最多 {MAX_TEXTS} 条，当前 {len(texts)} 条；请分批生成')
    for index, item in enumerate(texts, 1):
        if len(item) > MAX_TEXT_CHARS:
            raise ValueError(f'第 {index} 条超过 {MAX_TEXT_CHARS} 字符，请拆成更短的句子')
    return texts


def _speed_value(value):
    if value in (None, ''):
        return 1.0
    try:
        speed = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError('语速必须是 0.5 到 2.0 之间的数字') from exc
    if not 0.5 <= speed <= 2.0:
        raise ValueError('语速必须在 0.5 到 2.0 之间')
    return speed


def _voice_info(a, voice_id, strict=False):
    voice_id = str(voice_id or '').strip()
    available = voices(a)['voices']
    if voice_id:
        for item in available:
            if item['id'] == voice_id:
                return item
        if strict:
            raise ValueError('所选音色不存在，请刷新音色列表后重选')
    for item in available:
        if item['engine'] == 'sapi':
            return item
    if available:
        return available[0]
    raise ValueError('没有可用的中文音色。请在“账号与模型”安装中文配音组件，或使用带中文语音的 Windows。')


def _batch_engine(engine, voice):
    engine = str(engine or 'auto').strip()
    if engine not in ('auto', 'sapi', 'sherpa'):
        raise ValueError('配音引擎只能是 auto、sapi 或 sherpa')
    if engine == 'auto':
        return 'sherpa' if voice.get('engine') == 'sherpa' else 'sapi'
    if engine == 'sherpa' and voice.get('engine') != 'sherpa':
        raise ValueError('所选音色不是本地 sherpa 音色，请切换引擎或选择“内置中文女声”')
    if engine == 'sapi' and voice.get('engine') != 'sapi':
        raise ValueError('所选音色不是 Windows 系统音色，请切换引擎或选择系统音色')
    return engine


def _prepare_batch(a, body):
    """在创建任务之前完成全部校验；返回可直接交给 worker 的参数。"""
    texts = _prepare_texts(body)
    voice = _voice_info(a, body.get('voice'), strict=bool(body.get('voice')))
    engine = _batch_engine(body.get('engine'), voice)
    speed = _speed_value(body.get('speed'))
    tags = _clean_tags(body.get('tags'))
    prefix = _safe(body.get('prefix') or '配音_' + time.strftime('%Y%m%d-%H%M%S'), '配音')
    return {'texts': texts, 'voice': voice, 'engine': engine, 'speed': speed,
            'tags': tags, 'prefix': prefix}


def root(a):
    path = Path(a.DATA) / 'audio-library'
    path.mkdir(parents=True, exist_ok=True)
    return path


def _index_path(a):
    return root(a) / 'index.json'


def _load(a):
    try:
        data = json.loads(_index_path(a).read_text('utf-8'))
        return data if isinstance(data, list) else []
    except (OSError, ValueError, TypeError):
        return []


def _save(a, rows):
    storage.atomic_json(_index_path(a), rows[-2000:])


def _safe(name, fallback='配音'):
    value = _RATE.sub('_', str(name or '')).strip().strip('.')
    return (value or fallback)[:80]


def _wav_duration(path):
    try:
        with wave.open(str(path), 'rb') as handle:
            return round(handle.getnframes() / max(1, handle.getframerate()), 2)
    except (OSError, wave.Error):
        return 0


def _sapi_voices():
    now = time.monotonic()
    if _SAPI_CACHE['voices'] and now - _SAPI_CACHE['at'] < 600:
        return list(_SAPI_CACHE['voices'])
    shell = shutil.which('powershell.exe') or shutil.which('powershell')
    if not shell:
        return []
    command = ("[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
               "Add-Type -AssemblyName System.Speech; "
               "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer; "
               "@($s.GetInstalledVoices() | ForEach-Object { [pscustomobject]@{ "
               "Name=$_.VoiceInfo.Name; Culture=$_.VoiceInfo.Culture.Name; "
               "Gender=$_.VoiceInfo.Gender.ToString() } }) | ConvertTo-Json -Compress; $s.Dispose()")
    try:
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        raw = subprocess.run([shell, '-NoProfile', '-NonInteractive', '-Command', command],
                             capture_output=True, text=True, encoding='utf-8', timeout=20,
                             creationflags=flags).stdout.strip()
        value = json.loads(raw) if raw else []
        if isinstance(value, dict):
            value = [value]
        _SAPI_CACHE['voices'] = value
        _SAPI_CACHE['at'] = now
        return value
    except Exception:
        return []


def voices(a):
    rows = []
    for item in _sapi_voices():
        name = str(item.get('Name') or '')
        culture = item.get('Culture')
        if isinstance(culture, dict):
            culture = culture.get('Name') or culture.get('IetfLanguageTag') or ''
        culture = str(culture or '')
        if not name or not (culture.lower().startswith('zh') or culture.lower() == 'chinese'):
            continue
        rows.append({'id': 'sapi:' + name, 'name': name.replace('Microsoft ', '') + '（系统）',
                     'engine': 'sapi', 'path': '', 'culture': culture,
                     'gender': item.get('Gender') or ''})
    local = []
    try:
        ready = {item['id']: item.get('ready') for item in translation_components.state(a.DATA)['models']}
    except Exception:
        ready = {}
    if ready.get('chinese-voice'):
        try:
            for item in translation.list_voices(a):
                local.append({'id': 'sherpa:' + str(item.get('id') or ''), 'name': str(item.get('name') or '内置中文女声'),
                              'engine': 'sherpa', 'path': str(item.get('path') or ''),
                              'builtin': bool(item.get('builtin'))})
        except Exception:
            pass
    return {'voices': rows + local, 'sapi_ready': bool(rows),
            'sherpa_ready': bool(ready.get('chinese-voice'))}


def _run_sapi(a, jid, texts, voice, output, speed):
    # 临时脚本和请求文件都放进本批次目录，删除该批音频时可一起清掉；
    # 旧版写在音频库根目录的固定名脚本顺手清理。
    output.mkdir(parents=True, exist_ok=True)
    (root(a) / '.tts-sapi.ps1').unlink(missing_ok=True)
    script = output / '.tts-sapi.ps1'
    script.write_text(_SAPI_SCRIPT, encoding='utf-8')
    request = output / '.tts-request.json'
    speed = _speed_value(speed)
    rate = int(round((speed - 1.0) * 10))
    request.write_text(json.dumps({'texts': texts, 'voice': (voice.get('id') or '').split('sapi:', 1)[-1],
                                   'rate': max(-10, min(10, rate)), 'volume': 100,
                                   'output': str(output)}, ensure_ascii=False), encoding='utf-8')
    shell = shutil.which('powershell.exe') or shutil.which('powershell')
    if not shell:
        raise ValueError('找不到 Windows PowerShell，无法使用系统配音')
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    proc = subprocess.run([shell, '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                           '-File', str(script), str(request)],
                          capture_output=True, timeout=1800,
                          creationflags=flags)
    if proc.returncode:
        detail = proc.stderr or proc.stdout or b''
        try:
            detail = detail.decode('utf-8')
        except UnicodeDecodeError:
            detail = detail.decode('gbk', 'replace')
        raise ValueError((detail or '系统配音失败')[-500:])
    files = sorted(output.glob('voice-*.wav'))
    if len(files) < len(texts):
        raise ValueError('系统配音只生成了 %d/%d 个文件' % (len(files), len(texts)))
    return files[:len(texts)]


def _run_sherpa(a, jid, texts, voice, output, speed):
    worker = None
    try:
        worker = translation.Worker(a, jid, 'cpu')
        result = worker.call('tts_batch', texts=texts, output=str(output),
                             voice_model=voice.get('path') or '', speed=float(speed or 1.0))
        files = [Path(item['path']) for item in (result.get('data') or {}).get('items', [])]
        if len(files) < len(texts):
            raise ValueError('本地配音只生成了 %d/%d 个文件' % (len(files), len(texts)))
        return files[:len(texts)]
    finally:
        if worker is not None:
            worker.close()


def _make_entry(path, text, voice, engine, prefix, tags):
    stat = path.stat()
    return {'id': uuid.uuid4().hex[:12], 'name': path.stem, 'file': path.name,
            'text': text, 'voice': voice.get('name') or voice.get('id') or '',
            'engine': engine, 'tags': list(tags or []), 'duration': _wav_duration(path),
            'bytes': stat.st_size, 'created': time.time(), 'prefix': prefix}


def run_batch(a, jid, body):
    prepared = _prepare_batch(a, body)
    texts = prepared['texts']
    engine = prepared['engine']
    voice = prepared['voice']
    speed = prepared['speed']
    prefix = prepared['prefix']
    tags = prepared['tags']
    destination = root(a) / (prefix + '_' + jid)
    destination.mkdir(parents=True, exist_ok=True)
    a.change(jid, message='正在用%s生成 %d 条配音' % ('系统语音' if engine == 'sapi' else '本地中文音色', len(texts)))
    if engine == 'sapi':
        files = _run_sapi(a, jid, texts, voice, destination, speed)
    else:
        files = _run_sherpa(a, jid, texts, voice, destination, speed)
    rows = _load(a)
    made = []
    for index, (text, path) in enumerate(zip(texts, files)):
        item = _make_entry(path, text, voice, engine, prefix, tags)
        item['file'] = str(path.relative_to(root(a)))
        item['name'] = '%s_%03d' % (prefix, index + 1)
        item['batch'] = jid
        rows.append(item)
        made.append(item)
    _save(a, rows)
    manifest = {'created': time.time(), 'engine': engine, 'voice': voice,
                'items': made, 'texts': texts}
    storage.atomic_json(destination / '配音清单.json', manifest)
    return '批量配音完成：%d 条，已放入音频库「%s」。' % (len(made), prefix)


def install(app, a):
    from fastapi import HTTPException
    from fastapi.responses import FileResponse

    @app.get('/api/audio/library')
    def audio_library(tag: str = '', q: str = ''):
        rows = _load(a)
        tag = str(tag or '').strip().lstrip('#')
        q = str(q or '').strip().casefold()
        if tag:
            rows = [row for row in rows if tag.casefold() in {str(t).casefold() for t in row.get('tags') or []}]
        if q:
            rows = [row for row in rows if q in (str(row.get('name') or '') + ' ' + str(row.get('text') or '')).casefold()]
        rows = sorted(rows, key=lambda item: item.get('created') or 0, reverse=True)
        return {'items': rows, 'tags': sorted({tag for row in _load(a) for tag in row.get('tags') or []}),
                'directory': str(root(a)), 'total': len(rows)}

    @app.get('/api/audio/voices')
    def audio_voices():
        return voices(a)

    @app.post('/api/audio/batch')
    def audio_batch(req: dict):
        try:
            prepared = _prepare_batch(a, req)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        body = dict(req)
        body['texts'] = prepared['texts']
        body['engine'] = prepared['engine']
        body['speed'] = prepared['speed']
        body['tags'] = prepared['tags']
        body['prefix'] = prepared['prefix']
        body['voice'] = prepared['voice'].get('id') or str(req.get('voice') or '')
        job = a.new_job('audio-batch', '批量配音 · %d 条' % len(prepared['texts']),
                        options={'request': body})
        # 让任务卡的“打开目录”指向真正写入 WAV 的批次目录，而不是 new_job
        # 先按默认输出建出来的空目录。
        destination = root(a) / (prepared['prefix'] + '_' + job['id'])
        destination.mkdir(parents=True, exist_ok=True)
        old = Path(job.get('directory') or '')
        a.change(job['id'], directory=str(destination))
        try:
            if old and old != destination:
                old.rmdir()
        except OSError:
            pass
        a.WORKERS.submit(a.guarded, job['id'], lambda: run_batch(a, job['id'], body))
        return {'id': job['id'], 'title': job['title'], 'directory': str(destination)}

    @app.get('/api/audio/media/{audio_id}')
    def audio_media(audio_id: str):
        row = next((item for item in _load(a) if item.get('id') == audio_id), None)
        if not row:
            raise HTTPException(404, '音频不存在')
        path = root(a) / str(row['file'])
        if not path.is_file():
            raise HTTPException(404, '音频文件已不存在')
        return FileResponse(path, media_type='audio/wav', filename=path.name)

    @app.post('/api/audio/update')
    def audio_update(req: dict):
        audio_id = str(req.get('id') or '')
        rows = _load(a)
        row = next((item for item in rows if item.get('id') == audio_id), None)
        if not row:
            raise HTTPException(404, '音频不存在')
        if 'name' in req:
            name = _safe(req.get('name'), row.get('name') or '配音')
            suffix = Path(str(row.get('file') or '')).suffix
            if suffix and name.casefold().endswith(suffix.casefold()):
                name = name[:-len(suffix)].rstrip(' .')
            name = _safe(name, row.get('name') or '配音')
            old = root(a) / str(row['file'])
            target = old.with_name(name + old.suffix)
            if target != old and target.exists():
                raise HTTPException(409, '同名音频已存在')
            if target != old:
                old.replace(target)
                row['file'] = str(target.relative_to(root(a)))
            row['name'] = name
        if 'tags' in req:
            try:
                row['tags'] = _clean_tags(req.get('tags'))
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
        _save(a, rows)
        return row

    @app.post('/api/audio/delete')
    def audio_delete(req: dict):
        audio_id = str(req.get('id') or '')
        rows = _load(a)
        row = next((item for item in rows if item.get('id') == audio_id), None)
        if not row:
            raise HTTPException(404, '音频不存在')
        path = root(a) / str(row['file'])
        batch_dir = path.parent
        try:
            if path.is_file():
                path.unlink()
        except OSError as exc:
            raise HTTPException(400, '删除失败：%s' % exc) from exc
        rows = [item for item in rows if item.get('id') != audio_id]
        _save(a, rows)
        # 同批次音频全部删完后，文案清单、临时请求和空目录也一并清掉；
        # 否则用户删了“敏感口播”，配音清单.json 里还留着全文。
        batch = row.get('batch')
        if batch:
            remaining = [item for item in rows if item.get('batch') == batch]
            if not remaining:
                # 旧版把 PowerShell 脚本写在音频库根目录；删除整批时一并清掉。
                try:
                    (root(a) / '.tts-sapi.ps1').unlink(missing_ok=True)
                except OSError:
                    pass
                for name in ('配音清单.json', '.tts-request.json', '.tts-sapi.ps1'):
                    try:
                        (batch_dir / name).unlink(missing_ok=True)
                    except OSError:
                        pass
                try:
                    batch_dir.rmdir()
                except OSError:
                    pass
        return {'deleted': audio_id}

    @app.post('/api/audio/open-folder')
    def audio_open_folder():
        path = root(a)
        try:
            if os.name == 'nt':
                os.startfile(str(path))
            else:
                subprocess.Popen(['open' if sys.platform == 'darwin' else 'xdg-open', str(path)])
        except Exception as exc:
            raise HTTPException(500, '无法打开音频库目录：%s' % exc) from exc
        return {'directory': str(path)}

    return {'run_batch': run_batch, 'voices': voices}
