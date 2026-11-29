# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_submodules

hiddenimports = ['app', 'desktop.quality.studio_app', 'desktop.editor', 'desktop.editor_page', 'fontTools.ttLib']
hiddenimports += collect_submodules('fontTools')
hiddenimports += collect_submodules('integrations')


a = Analysis(
    ['E:/VideoDesk/desktop/entry.py'],
    pathex=['E:/VideoDesk'],
    binaries=[],
    datas=[('app.py', '.'), ('version.json', '.'), ('static', 'static'), ('.build-assets/third_party', 'third_party'), ('bin', 'bin'), ('desktop/quality/app.ico', 'desktop/quality'), ('desktop/quality/app.png', 'desktop/quality')],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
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
    name='映格画质工作室',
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
)

# 无界面画质工作进程：带控制台子系统，stdout 管道稳定，
# 由桌面壳以 CREATE_NO_WINDOW 启动，用户看不到窗口。
exe_cli = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='映格画质工作室-cli',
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
)

coll = COLLECT(
    exe,
    exe_cli,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='映格画质工作室',
)
