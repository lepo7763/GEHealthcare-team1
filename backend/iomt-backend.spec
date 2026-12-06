# -*- mode: python ; coding: utf-8 -*-
"""Build the desktop backend sidecar as a self-contained onedir directory.

Run through desktop/scripts/build-sidecar.mjs, which passes --distpath/--workpath
and smoke-tests the binary afterwards.
"""

import os

from PyInstaller.utils.hooks import collect_submodules

BACKEND_DIR = SPECPATH  # injected by PyInstaller: this file's directory

hidden_imports = collect_submodules("kubernetes") + collect_submodules("uvicorn") + [
    # FastAPI imports the form parser lazily, so PyInstaller does not see it.
    "multipart",
    "python_multipart",
    # kubernetes.stream (exec/logs) talks over a websocket.
    "websocket",
    # The HTTP implementation chosen in iomt_desktop.py.
    "h11",
]

a = Analysis(
    [os.path.join(BACKEND_DIR, "iomt_desktop.py")],
    pathex=[BACKEND_DIR],
    datas=[
        (
            os.path.join(BACKEND_DIR, "app", "log_analysis", "static"),
            "app/log_analysis/static",
        )
    ],
    hiddenimports=hidden_imports,
    # The app is started with loop="asyncio"; bundling uvloop only adds weight.
    excludes=["pytest", "tests", "uvloop"],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="iomt-backend",
    debug=False,
    strip=False,
    upx=False,
    console=True,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="iomt-backend",
)
