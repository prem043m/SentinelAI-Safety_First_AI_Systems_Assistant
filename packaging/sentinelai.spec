# Minimal PyInstaller spec for SentinelAI Desktop (Phase 10 handles full release packaging).
# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path

ROOT = Path(SPECPATH).resolve().parent
BRANDING_DIR = ROOT / "app" / "gui" / "assets" / "branding"

a = Analysis(
    [str(ROOT / "app" / "gui" / "main.py")],
    pathex=[str(ROOT)],
    datas=[(str(BRANDING_DIR), "app/gui/assets/branding")],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="SentinelAI",
    console=False,
    icon=str(BRANDING_DIR / "sentinelai.ico"),
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="SentinelAI",
)
