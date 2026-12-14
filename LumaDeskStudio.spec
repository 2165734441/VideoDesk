# -*- mode: python ; coding: utf-8 -*-
import os
import sys
from pathlib import Path

# PyInstaller injects SPECPATH (the directory holding this spec). Resolve every
# build input against it so the package builds from any drive or folder, not
# only from E:\VideoDesk (issue 42).
_SPEC_ROOT = Path(SPECPATH).resolve()

# This build host's Python is patched to load a local CA rejection list when
# an SSLContext is created.  Freeze that file next to the bundled ssl module,
# otherwise requests / yt-dlp / Bilibili metadata all fail with FileNotFoundError.
# The file is optional: point LUMADESK_CODEX_CA at it, or drop a copy into
# runtime-tools/.
_extra_datas = []
_codex_ca = Path(os.environ.get('LUMADESK_CODEX_CA') or (_SPEC_ROOT / 'runtime-tools' / 'codex-rejected-cas.pem'))
if _codex_ca.is_file():
    _extra_datas.append((str(_codex_ca), '.'))

from PyInstaller.utils.hooks import collect_all, collect_submodules

# PyInstaller executes this spec with an arbitrary working directory; without
# the project root on sys.path collect_submodules('integrations') silently
# returns nothing and worker-only modules (OCR/ASR/TTS/manual gate) are lost.
if str(_SPEC_ROOT) not in sys.path:
    sys.path.insert(0, str(_SPEC_ROOT))

hiddenimports = ['app', 'desktop.quality.studio_app', 'desktop.editor', 'desktop.editor_page', 'fontTools.ttLib']
hiddenimports += collect_submodules('fontTools')
hiddenimports += collect_submodules('integrations')
# Worker scripts are started by path/`-c` from the app, never imported by the
# entry graph; list them explicitly so packaging never drops them.
hiddenimports += [
    'integrations.asr_worker', 'integrations.ocr_worker',
    'integrations.translation_worker', 'integrations.runtime_probe',
    'integrations.ocr_cache', 'integrations.manual_gate',
    'integrations.mediacrawler_bridge',
]

# These are imported lazily inside worker subprocesses, so modulegraph cannot
# see them from the entry script.  They were present in the 3.2.4 portable
# build (OCR, ASR/TTS, tables, crawler) and must stay in the package.
collected_datas = []
collected_binaries = []
for _package in ('cv2', 'onnxruntime', 'pandas', 'shapely', 'sherpa_onnx',
                 'pyclipper', 'pytz', 'sqlalchemy', 'asyncmy', 'markupsafe'):
    _datas, _binaries, _modules = collect_all(_package)
    collected_datas += _datas
    collected_binaries += _binaries
    hiddenimports += _modules


a = Analysis(
    [str(_SPEC_ROOT / 'desktop' / 'entry.py')],
    pathex=[str(_SPEC_ROOT)],
    binaries=collected_binaries,
    datas=[(str(_SPEC_ROOT / 'app.py'), '.'), (str(_SPEC_ROOT / 'version.json'), '.'), (str(_SPEC_ROOT / 'static'), 'static'), (str(_SPEC_ROOT / 'third_party'), 'third_party'), (str(_SPEC_ROOT / 'bin'), 'bin'), (str(_SPEC_ROOT / 'runtime-tools'), 'runtime-tools'), (str(_SPEC_ROOT / 'mobile'), 'mobile'), (str(_SPEC_ROOT / 'integrations' / 'storyboard_bridge.mjs'), 'integrations'), (str(_SPEC_ROOT / 'integrations' / 'desk_client.mjs'), 'integrations'), (str(_SPEC_ROOT / 'desktop' / 'quality' / 'app.ico'), 'desktop/quality'), (str(_SPEC_ROOT / 'desktop' / 'i18n_data.json'), 'desktop')] + _extra_datas + collected_datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[str(_SPEC_ROOT / 'desktop' / 'pyi_rth_disable_wmi.py')],
    excludes=['pytest', 'matplotlib', 'tkinter', 'PyQt5'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

# 图形界面进程：双击启动，不弹黑色控制台。
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='LumaDeskStudio',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=[str(_SPEC_ROOT / 'desktop' / 'quality' / 'app.ico')],
    version=str(_SPEC_ROOT / 'desktop' / 'version_info.txt'),
)

# 无界面画质工作进程：带控制台子系统，stdout 管道稳定，
# 由桌面壳以 CREATE_NO_WINDOW 启动，用户看不到窗口。
exe_cli = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='LumaDeskStudio-cli',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=[str(_SPEC_ROOT / 'desktop' / 'quality' / 'app.ico')],
    version=str(_SPEC_ROOT / 'desktop' / 'version_info.txt'),
)

coll = COLLECT(
    exe,
    exe_cli,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='LumaDeskStudio',
)
