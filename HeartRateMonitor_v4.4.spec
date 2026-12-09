# -*- mode: python ; coding: utf-8 -*-
import importlib.util
from PyInstaller.utils.hooks import collect_all

datas = []
binaries = []
hiddenimports = []

for pkg in ('customtkinter', 'bleak'):
    d, b, h = collect_all(pkg)
    datas += d; binaries += b; hiddenimports += h
# 图标：窗口图标 + 界面内展示
datas += [('assets/app.ico', 'assets'), ('assets/icon.png', 'assets')]

# 旧版 bleak 走 winsdk，新版走 winrt-* 包；按当前环境自适应
if importlib.util.find_spec('winsdk'):
    d, b, h = collect_all('winsdk')
    datas += d; binaries += b; hiddenimports += h
if importlib.util.find_spec('winrt'):
    hiddenimports += ['winrt.windows.foundation.collections']

a = Analysis(
    ['hr.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='HeartRateMonitor_v4.4',
    icon='assets/app.ico',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)