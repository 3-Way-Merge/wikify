# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller onedir spec for the desktop sidecar (managed by Django manage.py)."""

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

hiddenimports = [
    "config",
    "config.settings",
    "config.urls",
    "config.wsgi",
    # management/commands is a namespace package, skipped by collect_submodules.
    "search_rag.management.commands.download_embedding_model",
]
# Django 훅이 INSTALLED_APPS·마이그레이션을 모으고, 동적 import가 잦은 패키지는 여기서 보충한다.
for package in [
    "collector",
    "wiki",
    "search_rag",
    "rest_framework",
    "drf_spectacular",
    "corsheaders",
    "langchain",
    "langchain_openai",
    "langchain_anthropic",
    "langchain_google_genai",
    "onnxruntime",
    "tokenizers",
    "psycopg",
    "psycopg_binary",
    "elasticsearch",
    "pypdf",
    "bs4",
]:
    hiddenimports += collect_submodules(package)

# seeds는 settings.FIXTURE_DIRS(= BASE_DIR / "seeds")에서 읽는다.
datas = [("seeds", "seeds")]
for package in ["rest_framework", "drf_spectacular", "corsheaders"]:
    datas += collect_data_files(package, include_py_files=False)

a = Analysis(
    ["manage.py"],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["pytest", "ruff", "tkinter"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [("X utf8", None, "OPTION")],  # Windows pipes and logs must preserve Korean output.
    exclude_binaries=True,
    name="wikify-backend",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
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
    name="wikify-backend",
)
