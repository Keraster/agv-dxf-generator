# -*- mode: python ; coding: utf-8 -*-
"""Windows 10/11 build. Keep unrelated programs' DLLs out of the bundle."""
import os
import sys
from pathlib import Path

windows = Path(os.environ.get('WINDIR', 'C:/Windows'))
# PyInstaller searches PATH for native dependencies. Other desktop tools may
# ship incompatible ICU or Windows API DLLs under the same names.
os.environ['PATH'] = os.pathsep.join(str(p) for p in (
    Path(sys.executable).parent, Path(sys.base_prefix),
    windows / 'System32', windows,
))

import PySide6
from PyInstaller.utils.hooks import collect_all, collect_delvewheel_libs_directory

datas, binaries, hiddenimports = collect_all('zxingcpp')
datas += [(str(Path(SPECPATH)/'assets/app.ico'), 'assets')]
datas += [(str(Path(SPECPATH)/'assets/h2d_pro_04.json'), 'assets')]
# OCP's native extension uses the hashed OCCT DLLs in its wheel's sibling folder.
datas, binaries = collect_delvewheel_libs_directory(
    'OCP', libdir_name='cadquery_ocp_novtk.libs', datas=datas, binaries=binaries)
a = Analysis(
    [str(Path(SPECPATH) / 'main.py')],
    pathex=[SPECPATH], binaries=binaries, datas=datas,
    hiddenimports=hiddenimports, hookspath=[], hooksconfig={}, runtime_hooks=[],
    excludes=['matplotlib', 'scipy', 'pandas', 'IPython', 'tkinter',
              'PySide6.QtQml', 'PySide6.QtQuick'],
    noarchive=False, optimize=0,
)

# Use one consistent modern MSVC runtime, including the DLL loaded first by
# Python at the bundle root. Do not redistribute Windows system components.
qt_dir = Path(PySide6.__file__).parent
crt_names = ['VCRUNTIME140.dll', 'VCRUNTIME140_1.dll', 'MSVCP140.dll',
             'MSVCP140_1.dll', 'MSVCP140_2.dll', 'MSVCP140_CODECVT_IDS.dll',
             'CONCRT140.dll']
crt_sources = {name.lower(): str(qt_dir / name) for name in crt_names
               if (qt_dir / name).is_file()}
fixed = []
for dest, source, kind in a.binaries:
    basename = Path(dest).name.lower()
    if basename.startswith(('api-ms-win-', 'ext-ms-win-')) or basename in (
        'ucrtbase.dll', 'icuuc.dll', 'icuin.dll', 'icudt.dll'
    ):
        continue
    fixed.append((dest, crt_sources.get(basename, source), kind))
for name, source in crt_sources.items():
    if not any(dest.lower() == name for dest, _, _ in fixed):
        fixed.append((name, source, 'BINARY'))
a.binaries = fixed

pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name='AGV_DXF_Generator', icon=str(Path(SPECPATH)/'assets/app.ico'),
    version=str(Path(SPECPATH)/'windows-version.txt'), debug=False, bootloader_ignore_signals=False,
    strip=False, upx=False, runtime_tmpdir=None,
    console=os.environ.get('AGV_BUILD_CONSOLE') == '1',
    disable_windowed_traceback=False,
)
