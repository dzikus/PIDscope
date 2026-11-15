"""The desktop entry of the Linux program. GNOME on Wayland takes no icon from a window: only from the entry named
by the window's app id. An AppImage installs none, so the program writes its own when started from one, in the
user's folder (XDG_DATA_HOME), its Exec the AppImage it ran from: written again when that moved or changed."""
import hashlib
import os
import re
import sys

APP_ID = 'pidscope'
ENTRY = """[Desktop Entry]
Type=Application
Name=PIDscope
GenericName=Flight Log Analyzer
Comment=Blackbox flight log analyzer for FPV drones
Exec={exe} %F
Icon={icon}
Terminal=false
Categories=Science;Engineering;DataVisualization;
Keywords=PID;drone;FPV;blackbox;betaflight;flight;log;analyzer;
StartupWMClass={app_id}
"""


def exec_arg(path):
    """A path as an Exec argument: quoted, with the characters the desktop entry spec escapes in quotes; % doubled."""
    for c in '\\"`$':
        path = path.replace(c, '\\' + c)
    return '"' + path.replace('%', '%%') + '"'


def _put(path, data):
    """Write data to path unless it holds that already; whether it was written."""
    try:
        with open(path, 'rb') as f:
            if f.read() == data:
                return False
    except OSError:
        pass
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'wb') as f:
        f.write(data)
    os.replace(tmp, path)
    return True


def install(icon, appimage=None, data_home=None):
    """The entry and its icon for an AppImage on Linux (appimage: its path, APPIMAGE as its runtime sets it); nothing
    elsewhere. Whether anything was written; a folder that cannot be written leaves the program without them."""
    appimage = appimage or os.environ.get('APPIMAGE')
    if not sys.platform.startswith('linux') or not appimage:
        return False
    data = data_home or os.environ.get('XDG_DATA_HOME') or os.path.join(os.path.expanduser('~'), '.local', 'share')
    apps = os.path.join(data, 'icons', 'hicolor', '256x256', 'apps')
    try:
        with open(icon, 'rb') as f:
            image = f.read()
        # the icon named by its content: a new icon is a new path and so a new entry, which the desktop loads again
        # (GNOME kept showing the old icon written over under the same name)
        png = os.path.join(apps, f'{APP_ID}-{hashlib.sha256(image).hexdigest()[:8]}.png')
        wrote = _put(png, image)
        entry = ENTRY.format(exe=exec_arg(appimage), icon=png, app_id=APP_ID)
        wrote = _put(os.path.join(data, 'applications', APP_ID + '.desktop'), entry.encode()) or wrote
        for name in os.listdir(apps):  # the icons it wrote before, its own names alone
            if re.fullmatch(APP_ID + r'(-[0-9a-f]{8})?\.png', name) and os.path.join(apps, name) != png:
                os.remove(os.path.join(apps, name))
        return wrote
    except OSError:
        return False
