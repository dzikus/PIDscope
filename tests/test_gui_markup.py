"""A log's own words are shown as written, never as markup. A header line is what its writer made it: "H Craft
name:<img src=...>" was drawn as the picture it names in the Setup tab and under the step responses, the file opened
by whoever looked at the log (on Windows a path on another machine is a connection to it). The same for a log's file
name, for what a failed computation quotes of the log, and for the advisor's texts."""
import os

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
pytest.importorskip('PySide6')
pytest.importorskip('pyqtgraph')

from test_cli import chirp_flight  # noqa: E402

MARK = '<img src=mark.png>'


@pytest.fixture(scope='module')
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def marked_flight(gains=False):
    """A flight whose header carries MARK wherever a log may say what it likes; gains: in its PID line too, which
    the tabs that read the gains then fail on."""
    L = chirp_flight()
    si = [(k, v) for k, v in L.setup_info if k not in ('Firmware revision', 'Craft name', 'Board information')]
    si += [('Firmware revision', f'Betaflight 2026.6.2 (x) STM32F7X2 {MARK}'), ('Craft name', MARK),
           ('Board information', f'BOARD {MARK}'), (f'note {MARK}', MARK)]
    if gains:
        si = [(k, MARK + v if k == 'rollPID' else v) for k, v in si]
    from pidscope.io.flight import ready
    return ready({k: v for k, v in L.T.items()}, si, name=f'{MARK}.01.csv')


def as_markup(w):
    """Where MARK would be drawn as markup in window w: its labels, its tooltips, the texts on its plots."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import Qt as QtText
    from PySide6.QtWidgets import (QGraphicsTextItem, QGraphicsView, QLabel, QListWidget, QTableWidget, QTreeWidget,
                                   QTreeWidgetItemIterator, QWidget)

    def rich(text):
        return '<img' in text and QtText.mightBeRichText(text)

    out = []
    for lab in w.findChildren(QLabel):
        t = lab.text()
        if '<img' in t and (lab.textFormat() == Qt.RichText or lab.textFormat() == Qt.AutoText and rich(t)):
            out.append(f'label {lab.objectName()}: {t[t.index("<img") - 40 if t.index("<img") > 40 else 0:][:90]}')
    out += [f'tooltip of {type(x).__name__} {x.objectName()}: {x.toolTip()[:70]}' for x in w.findChildren(QWidget)
            if rich(x.toolTip())]
    for tree in w.findChildren(QTreeWidget):
        it = QTreeWidgetItemIterator(tree)
        while it.value():
            out += [f'tooltip of a row of {tree.objectName()}: {it.value().toolTip(c)[:70]}'
                    for c in range(tree.columnCount()) if rich(it.value().toolTip(c))]
            it += 1
    for lw in w.findChildren(QListWidget):
        out += [f'tooltip of a row of the list: {lw.item(r).toolTip()[:70]}' for r in range(lw.count())
                if rich(lw.item(r).toolTip())]
    for tw in w.findChildren(QTableWidget):
        out += [f'tooltip of a cell: {tw.item(r, c).toolTip()[:70]}' for r in range(tw.rowCount())
                for c in range(tw.columnCount()) if tw.item(r, c) is not None and rich(tw.item(r, c).toolTip())]
    for view in w.findChildren(QGraphicsView):
        out += [f'plot text: {it.toPlainText()[:70]!r}' for it in view.scene().items()
                if isinstance(it, QGraphicsTextItem) and '<img' in it.toHtml()]
    return sorted(set(out))


def show_every_tab(app, w):
    for t in w.tools:
        w.tabs.setCurrentWidget(t)
        t._run(wait=True)
        app.processEvents()
    w.pool.waitForDone(60000)
    w.filters_tab.advice_pool.waitForDone(60000)
    app.processEvents()


def test_a_logs_header_and_name_are_never_drawn_as_markup(app):
    from PySide6.QtCore import Qt

    from pidscope.gui.main_window import MainWindow

    w = MainWindow()
    w._loaded(f'/logs/{MARK}a.bbl', [marked_flight()])
    w._loaded(f'/logs/{MARK}b.bbl', [marked_flight(gains=True)])
    show_every_tab(app, w)
    found = as_markup(w)
    # the second flight compared with the first, then shown itself (its gains cannot be read: the tabs say so)
    w.list.item(1).setCheckState(Qt.Checked)
    show_every_tab(app, w)
    found += as_markup(w)
    w.list.setCurrentRow(1)
    show_every_tab(app, w)
    found += as_markup(w)
    w.close()
    assert not found, '\n'.join(sorted(set(found)))


def test_what_a_failed_computation_quotes_is_never_drawn_as_markup(app):
    from pidscope.gui.main_window import MainWindow

    w = MainWindow()
    w._loaded('/logs/btfl_001.bbl', [chirp_flight()])
    show_every_tab(app, w)
    found = []
    for t in w.tools:
        if hasattr(t, 'show_result'):
            w.tabs.setCurrentWidget(t)
            t.show_result(ValueError(f"could not convert string to float: '{MARK}'"))
            app.processEvents()
            found += as_markup(w)
    w._loaded('/logs/bad.bbl', ValueError(f'asked for log section 3 but {MARK} holds 2'))
    found += as_markup(w)
    w.close()
    assert not found, '\n'.join(sorted(set(found)))


def test_the_advisors_texts_are_never_drawn_as_markup(app):
    from pidscope.gui.main_window import MainWindow

    w = MainWindow()
    w._loaded('/logs/btfl_001.bbl', [chirp_flight()])
    show_every_tab(app, w)
    ft = w.filters_tab
    res = dict(findings=[dict(kind='apply', set={'rpm_filter_min_hz': 120}, title=MARK, detail=MARK, check='a'),
                         dict(kind='note', title=MARK, detail=MARK, look='log', check='b'),
                         dict(kind='apply', set={'dyn_notch_count': 2}, held=True, held_text=MARK, title=MARK,
                              detail=MARK, check='c')],
               facts=[MARK], unfilt=dict(held_back=[dict(text=MARK)]), propwash=dict(text=MARK))
    ft._show_advice(ft.token, res)
    app.processEvents()
    found = as_markup(w)
    ft._show_advice(ft.token, dict(findings=[], skip=MARK))
    found += as_markup(w)
    ft._show_advice(ft.token, RuntimeError(MARK))
    found += as_markup(w)
    w.close()
    assert not found, '\n'.join(sorted(set(found)))
