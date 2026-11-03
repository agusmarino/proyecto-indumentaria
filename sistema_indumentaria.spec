# -*- mode: python ; coding: utf-8 -*-
"""Especificacion de PyInstaller (--onedir) para SistemaIndumentaria.exe."""

from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

RAIZ_PROYECTO = Path(SPECPATH).resolve()

datos_empaquetados = [
    (str(RAIZ_PROYECTO / "acceso_datos" / "migraciones"), "acceso_datos/migraciones"),
    (str(RAIZ_PROYECTO / ".env.example"), "."),
]
datos_empaquetados += collect_data_files("tzdata")
datos_empaquetados += collect_data_files("escpos")

modulos_ocultos = [
    "psycopg",
    "psycopg_binary",
    "sqlalchemy.dialects.postgresql.psycopg",
    "alembic",
    "alembic.config",
    "alembic.command",
    "alembic.runtime.environment",
    "alembic.script",
    "tzdata",
    "dotenv",
    "cryptography",
    "escpos",
    "escpos.printer",
    "usb",
    "usb.core",
    "usb.backend.libusb1",
    "usb.backend.libusb0",
    "PySide6.QtCore",
    "PySide6.QtGui",
    "PySide6.QtWidgets",
]
modulos_ocultos += collect_submodules("acceso_datos")
modulos_ocultos += collect_submodules("configuracion")
modulos_ocultos += collect_submodules("importacion")
modulos_ocultos += collect_submodules("integracion_arca")
modulos_ocultos += collect_submodules("logica")
modulos_ocultos += collect_submodules("ui")
modulos_ocultos += collect_submodules("usb")

modulos_excluidos = [
    "PyQt5",
    "PyQt6",
    "tkinter",
    "pytest",
]

a = Analysis(
    [str(RAIZ_PROYECTO / "main.py")],
    pathex=[str(RAIZ_PROYECTO)],
    binaries=[],
    datas=datos_empaquetados,
    hiddenimports=modulos_ocultos,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=modulos_excluidos,
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="SistemaIndumentaria",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="SistemaIndumentaria",
)
