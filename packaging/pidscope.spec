# PyInstaller spec: a folder, pidscope/, with the program (the window and the CLI) and _internal/ beside it, which
# holds the blackbox decoders (bin/, where pidscope.io.decode.find_decoder looks). A folder, not one file: the
# one-file executable unpacked its ~400 MB to a temporary folder at every start (2.4 s to `--help` against 1.5 s).
# pidscope-ml's plant model and filter advisor are not in it: they go beside it as a program of their own,
# pidscope-engine/ (pidscope.plant.engine_exe finds it), which tools/build_exe_linux.sh and build_exe_windows.sh take
# from pidscope-ml's release (PIDSCOPE_BUILD_ENGINE) and put in the folder. Built by those two (Linux packs the folder
# into an AppImage) and build_exe.sh, which pass PIDSCOPE_BUILD_DECODER and PIDSCOPE_BUILD_DECODER_INAV.
import os
import sys

ROOT = os.path.abspath(os.path.join(SPECPATH, '..'))

binaries = []
for var, name in (('PIDSCOPE_BUILD_DECODER', 'blackbox_decode'), ('PIDSCOPE_BUILD_DECODER_INAV',
                                                                  'blackbox_decode_INAV')):
    src = os.environ.get(var)
    if not src or not os.path.isfile(src):
        raise SystemExit(f'{var} must name the {name} binary to bundle (got {src!r})')
    binaries.append((src, 'bin'))

# the shipped font (pidscope.gui.theme.load_fonts reads it beside the module) with its licence, and the icon
datas = [(os.path.join(ROOT, 'src', 'pidscope', 'gui', 'fonts'), 'pidscope/gui/fonts'),
         (os.path.join(ROOT, 'src', 'pidscope', 'gui', 'pidscope.png'), 'pidscope/gui')]

# what the program never loads: other Qt stacks, notebook and plotting kits, test tools, pandas; scikit-learn and
# what it needs, which only the engine loads
EXCLUDES = ['tkinter', 'matplotlib', 'IPython', 'jupyter_client', 'notebook', 'pytest', 'pandas', 'PyQt5', 'PyQt6',
            'PySide2', 'sklearn', 'threadpoolctl', 'joblib',
            'PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets', 'PySide6.QtQml', 'PySide6.QtQuick',
            'PySide6.QtQuickWidgets', 'PySide6.Qt3DCore', 'PySide6.QtMultimedia', 'PySide6.QtPdf',
            'PySide6.QtCharts', 'PySide6.QtDataVisualization', 'PySide6.QtBluetooth', 'PySide6.QtNetwork',
            'PySide6.QtSql', 'PySide6.QtTest', 'PySide6.QtDesigner', 'PySide6.QtHelp', 'PySide6.QtSerialPort',
            'PySide6.QtPositioning', 'PySide6.QtLocation', 'PySide6.QtSensors', 'PySide6.QtRemoteObjects',
            'PySide6.QtScxml', 'PySide6.QtSpatialAudio', 'PySide6.QtTextToSpeech', 'PySide6.QtWebSockets',
            'PySide6.QtWebChannel', 'PySide6.QtHttpServer', 'PySide6.QtNfc', 'PySide6.QtGraphs']

a = Analysis([os.path.join(SPECPATH, 'launcher.py')], pathex=[os.path.join(ROOT, 'src')], binaries=binaries,
             datas=datas, hiddenimports=[], excludes=EXCLUDES, noarchive=False)
pyz = PYZ(a.pure)
# a console program, so `pidscope analyze` prints; on Windows its console window is hidden when the program was
# double-clicked rather than started from a console. On macOS PIDSCOPE_TARGET_ARCH (tools/build_exe_macos.sh):
# universal2 for Intel and Apple silicon in one program
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='pidscope', console=True, strip=False, upx=False,
          hide_console='hide-early' if sys.platform == 'win32' else None,
          icon=os.path.join(SPECPATH, 'windows', 'pidscope.ico') if sys.platform == 'win32' else None,
          target_arch=os.environ.get('PIDSCOPE_TARGET_ARCH') if sys.platform == 'darwin' else None)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='pidscope')
