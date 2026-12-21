"""The letters on Windows: drawn in their own shapes. Fitted to the pixels, Windows' default, Inter came out thin and
narrow beside Linux's."""
import os

import pytest

pytest.importorskip('PySide6')
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtGui import QFont  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QListWidget, QStyleOptionViewItem  # noqa: E402

from pidscope.gui import theme  # noqa: E402


@pytest.fixture
def app():
    app = QApplication.instance() or QApplication([])
    font = app.font()
    yield app
    app.setFont(font)


def hinting(widget):
    widget.ensurePolished()
    return widget.font().hintingPreference()


@pytest.mark.parametrize('platform, wanted', [('win32', QFont.PreferNoHinting), ('linux', QFont.PreferDefaultHinting),
                                              ('darwin', QFont.PreferDefaultHinting)])
def test_windows_alone_draws_the_letters_unfitted(app, monkeypatch, platform, wanted):
    monkeypatch.setattr('sys.platform', platform)
    theme.apply(app)
    rows = QListWidget()
    rows.addItem('a flight')
    row = QStyleOptionViewItem()
    rows.initViewItemOption(row)
    rows.itemDelegate().initStyleOption(row, rows.model().index(0, 0))
    assert hinting(QLabel('text')) == hinting(rows) == row.font.hintingPreference() == wanted


def test_the_font_is_set_after_the_style_sheet(monkeypatch):
    """Set before it, Windows gave the lists' rows (the flights) their default font back."""
    calls = []

    class App:
        def __getattr__(self, name):
            return lambda *a: calls.append(name) or QFont()

    monkeypatch.setattr('sys.platform', 'win32')
    theme.apply(App())
    assert 'setFont' in calls and calls.index('setFont') > calls.index('setStyleSheet')
