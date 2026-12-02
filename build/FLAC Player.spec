# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files

datas = []
datas += collect_data_files('zhconv')
datas += collect_data_files('soundfile')
datas += collect_data_files('sounddevice')


a = Analysis(
    ['..\\run.py'],
    pathex=['.'],
    binaries=[],
    datas=datas,
    hiddenimports=['soundfile', 'sounddevice', 'soxr', 'mutagen', 'mutagen.flac', 'mutagen.mp3', 'mutagen.mp4', 'mutagen.oggvorbis', 'mutagen.wave', 'mutagen.aiff', 'mutagen.monkeysaudio', 'mutagen.wavpack', 'flacplayer.lyrics', 'flacplayer.lyricswidget', 'flacplayer.fileassoc', 'zhconv'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', 'matplotlib', 'scipy', 'pandas', 'cv2', 'gradio', 'pytest', '_pytest', 'scrapy', 'twisted', 'boto3', 'botocore', 'flask', 'fastapi', 'sqlalchemy', 'litellm', 'openai', 'transformers', 'tokenizers', 'onnxruntime', 'numba', 'llvmlite', 'sympy', 'skimage', 'imageio', 'pymupdf', 'fitz', 'reportlab', 'docx', 'pptx', 'openpyxl', 'xlsxwriter', 'lxml', 'bs4', 'torch'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='FLAC Player',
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
    icon=['D:\\GitHub\\5.pure-flac-player\\build\\app.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='FLAC Player',
)
