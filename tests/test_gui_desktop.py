"""The Linux program's desktop entry: GNOME on Wayland shows a window's icon only from the entry its app id names;
an AppImage installs none, the dock showed the generic one."""
import os

from pidscope.gui import desktop

ICON = os.path.join(os.path.dirname(desktop.__file__), 'pidscope.png')


def test_an_appimage_writes_its_entry_and_icon_once(tmp_path, monkeypatch):
    monkeypatch.setattr(desktop.sys, 'platform', 'linux')
    app = '/home/pilot/Pobrane/PID scope 100%/pidscope'
    apps = tmp_path / 'icons' / 'hicolor' / '256x256' / 'apps'
    apps.mkdir(parents=True)
    (apps / 'pidscope.png').write_bytes(b'the icon of before, under its old name')
    (apps / 'other.png').write_bytes(b'another program\'s')
    assert desktop.install(ICON, appimage=app, data_home=str(tmp_path))
    entry = (tmp_path / 'applications' / 'pidscope.desktop').read_text()
    [png] = apps.glob('pidscope*.png')
    assert png.read_bytes() == open(ICON, 'rb').read() and (apps / 'other.png').exists()
    assert 'Exec="/home/pilot/Pobrane/PID scope 100%%/pidscope" %F\n' in entry
    assert f'Icon={png}\n' in entry and 'StartupWMClass=pidscope\n' in entry
    # the next start: nothing to write; the AppImage moved: its entry follows it
    assert not desktop.install(ICON, appimage=app, data_home=str(tmp_path))
    assert desktop.install(ICON, appimage='/opt/pidscope', data_home=str(tmp_path))
    assert 'Exec="/opt/pidscope" %F' in (tmp_path / 'applications' / 'pidscope.desktop').read_text()
    # another icon: another file, so another entry (GNOME showed the old one written over under the same name)
    new = tmp_path / 'new.png'
    new.write_bytes(b'a new icon')
    assert desktop.install(str(new), appimage='/opt/pidscope', data_home=str(tmp_path))
    [png2] = apps.glob('pidscope*.png')
    assert png2 != png and f'Icon={png2}\n' in (tmp_path / 'applications' / 'pidscope.desktop').read_text()


def test_nothing_written_outside_an_appimage(tmp_path, monkeypatch):
    monkeypatch.delenv('APPIMAGE', raising=False)
    monkeypatch.setattr(desktop.sys, 'platform', 'linux')
    assert not desktop.install(ICON, data_home=str(tmp_path))
    monkeypatch.setattr(desktop.sys, 'platform', 'win32')
    assert not desktop.install(ICON, appimage='C:/pidscope.exe', data_home=str(tmp_path))
    assert not list(tmp_path.iterdir())


def test_a_folder_that_cannot_be_written_is_no_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(desktop.sys, 'platform', 'linux')
    (tmp_path / 'applications').write_text('a file where the folder goes')
    assert not desktop.install(ICON, appimage='/opt/pidscope', data_home=str(tmp_path))


def test_exec_quoting():
    assert desktop.exec_arg('/a/b c/$x`"\\') == '"/a/b c/\\$x\\`\\"\\\\"'
