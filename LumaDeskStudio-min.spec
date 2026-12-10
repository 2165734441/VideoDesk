# -*- mode: python ; coding: utf-8 -*-
"""Small PyInstaller build for the 3.4 overlay.

The full 3.3 portable already ships the heavy runtimes (Qt, OpenCV,
ONNX Runtime, pandas, sherpa). This spec deliberately does not import those
packages at build time: importing onnxruntime hangs on this machine, and all
of them are already present in the 3.3 `_internal` folder. The resulting EXE
and PYZ are overlaid onto a copy of that folder.
"""
import sys
from pathlib import Path

_extra_datas = []
_codex_ca = Path(r'C:\Users\21657\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\Lib\codex-rejected-cas.pem')
if _codex_ca.is_file():
    _extra_datas.append((str(_codex_ca), '.'))

if r'E:\VideoDesk' not in sys.path:
    sys.path.insert(0, r'E:\VideoDesk')

hiddenimports = ['app', 'desktop.quality.studio_app', 'desktop.editor', 'desktop.editor_page', 'fontTools.ttLib']
hiddenimports += [
    'integrations.__init__', 'integrations.ai_models', 'integrations.ai_package',
    'integrations.asr_worker', 'integrations.audio_library', 'integrations.batch_pipeline',
    'integrations.collect', 'integrations.discovery', 'integrations.download_center',
    'integrations.editor', 'integrations.fast_download', 'integrations.following',
    'integrations.followup', 'integrations.hardware', 'integrations.image_dedup',
    'integrations.job_recovery', 'integrations.library_index', 'integrations.live',
    'integrations.live_browser', 'integrations.local_sources', 'integrations.login_browser',
    'integrations.manual_gate', 'integrations.material_history', 'integrations.material_packages',
    'integrations.media_probe', 'integrations.media_relay', 'integrations.mediacrawler_bridge',
    'integrations.mobile', 'integrations.ocr_cache', 'integrations.ocr_session',
    'integrations.ocr_worker', 'integrations.performance', 'integrations.phone_import',
    'integrations.playlist_collections', 'integrations.quality', 'integrations.quicktools',
    'integrations.recycle', 'integrations.runtime_probe', 'integrations.runtime_support',
    'integrations.storage', 'integrations.storyboard', 'integrations.translation',
    'integrations.translation_components', 'integrations.translation_worker',
    'integrations.verify_window', 'integrations.video_sources', 'integrations.workbench_extra',
    'integrations.workflow_settings',
]

a = Analysis(
    ['E:/VideoDesk/desktop/entry.py'],
    pathex=['E:/VideoDesk'],
    binaries=[],
    datas=[('app.py', '.'), ('version.json', '.'), ('static', 'static'), ('.build-assets/third_party', 'third_party'), ('bin', 'bin'), ('runtime-tools', 'runtime-tools'), ('mobile', 'mobile'), ('integrations/storyboard_bridge.mjs', 'integrations'), ('integrations/desk_client.mjs', 'integrations'), ('desktop/quality/app.ico', 'desktop/quality'), ('desktop/quality/app.png', 'desktop/quality'), ('desktop/i18n_data.json', 'desktop')] + _extra_datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=['E:/VideoDesk/desktop/pyi_rth_disable_wmi.py'],
    excludes=['pytest', 'matplotlib', 'tkinter', 'PyQt5',
              'cv2', 'onnxruntime', 'pandas', 'shapely', 'sherpa_onnx',
              'pyclipper', 'pytz', 'sqlalchemy', 'asyncmy', 'markupsafe'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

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
    icon=['E:/VideoDesk/desktop/quality/app.ico'],
    version='E:/VideoDesk/desktop/version_info.txt',
)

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
    icon=['E:/VideoDesk/desktop/quality/app.ico'],
    version='E:/VideoDesk/desktop/version_info.txt',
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
