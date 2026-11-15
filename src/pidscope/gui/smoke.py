"""A smoke test of the whole window, the way a pilot would poke at it: every tab; every button clicked; every
drop-down opened and each of its entries picked; every check box toggled, spin box stepped, slider moved; the plots'
right-click menu and the tooltips shown. After each step: no Python error (raised in a slot, or printed by a tab
into its labels, nor a computation that raised), every piece of text the pilot reads (in the window, in an open
drop-down list, in a menu, in a tooltip) stands out from what is behind it, and a label's font has every character
of it.

Legibility is measured on the rendered pixels, not on the style sheet: the area of the text alone (an item's
rectangle, a button's inside) is grabbed, its most common colour taken as the background, and the WCAG contrast
ratio between that and the strongest text pixel computed. Text the same colour as its background reads 1; WCAG asks
3 of large text and of controls, 4.5 of body text. Under FAIL_RATIO it is a problem; under WARN_RATIO a remark.

    problems, remarks = sweep(window, shots_dir=None)
"""
import html
import os
import re
import sys

import numpy as np
from PySide6.QtCore import QPoint, QRect, Qt, QThreadPool
from PySide6.QtGui import QFontDatabase, QImage, QRawFont
from PySide6.QtWidgets import (QAbstractButton, QAbstractSpinBox, QApplication, QCheckBox, QComboBox, QLabel,
                               QListWidget, QMenu, QPlainTextEdit, QPushButton, QSlider, QTableWidget, QTabBar,
                               QToolTip)

FAIL_RATIO = 3.0
WARN_RATIO = 4.5
MAX_WIDTH = 1600  # a laptop screen: no tab may make the window need more
TABLE_ROWS = 40  # the rows of a table checked (the first ones shown; the rest look the same)
# buttons that open a modal dialog or the browser: a test never opens one
SKIP_BUTTONS = {'open_log', 'support'}
# what a tab prints when an analysis raised instead of answering
ERROR_TEXT = re.compile(r"Traceback|object has no attribute|is not defined|unexpected keyword|takes \d+ positional|"
                        r"unsupported operand|index \d+ is out of bounds|NoneType|could not convert|invalid literal")
# what a computation raises to say the log cannot give it ("No motor data in log", not a blackbox log, a file gone),
# which the tab shows; anything else raised is a fault, and a tab may have drawn nothing for it
SAYS_WHY = (ValueError, OSError)


TRACE = bool(os.environ.get('PIDSCOPE_SMOKE_TRACE'))  # every step to stderr, to find the one a crash follows


def _trace(*what):
    if TRACE:
        print('smoke:', *what, file=sys.stderr, flush=True)


def _settle(app, pool):
    for _ in range(3):
        pool.waitForDone(120000)
        app.processEvents()


def _array(pix):
    img = pix.toImage().convertToFormat(QImage.Format_RGB888)
    w, h, bpl = img.width(), img.height(), img.bytesPerLine()
    a = np.frombuffer(img.constBits(), np.uint8, count=img.sizeInBytes()).reshape(h, bpl)
    # copied while the image lives: a view would point into memory freed with it (a crash on Windows)
    return a[:, :w * 3].reshape(h, w, 3).copy()


def _lum(rgb):
    c = np.asarray(rgb, float) / 255
    c = np.where(c <= 0.03928, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * c[..., 0] + 0.7152 * c[..., 1] + 0.0722 * c[..., 2]


def contrast(px):
    """(ratio, background, text): the most common colour of an area of text against its strongest other pixel."""
    p = px.reshape(-1, 3)
    if not len(p):
        return None
    vals, counts = np.unique(p, axis=0, return_counts=True)
    bg = vals[counts.argmax()]
    lb, lp = _lum(bg), _lum(vals)
    r = (np.maximum(lp, lb) + 0.05) / (np.minimum(lp, lb) + 0.05)
    k = int(r.argmax())
    return float(r[k]), '#%02x%02x%02x' % tuple(bg), '#%02x%02x%02x' % tuple(vals[k])


class Sweep:
    def __init__(self, window, shots_dir=None):
        self.w, self.shots = window, shots_dir
        self.app = QApplication.instance()
        self.pool = getattr(window, 'pool', None) or QThreadPool.globalInstance()
        self.problems, self.remarks, self.seen = [], [], set()
        self.where = ''
        self._raw = {}  # a font's own glyphs, by its key
        self._grab = (None, None)  # the last grab checked, as an array: check_area
        if shots_dir:
            os.makedirs(shots_dir, exist_ok=True)

    # --- checks ------------------------------------------------------------------------------------------------
    def check_area(self, what, pix, rect, text):
        """The text in rect of pix (a grab) must read against its background."""
        if not text or not text.strip() or rect.width() < 4 or rect.height() < 4:
            return
        key = (self.where, what, text)
        if key in self.seen:
            return
        self.seen.add(key)
        # the grab as an array once: every text of the window is read off the same grab, and each made its own
        # copy of the whole of it
        if self._grab[0] != pix.cacheKey():
            self._grab = (pix.cacheKey(), _array(pix))
        a = self._grab[1]
        r = rect.adjusted(2, 2, -2, -2).intersected(QRect(0, 0, a.shape[1], a.shape[0]))
        c = contrast(a[r.top():r.bottom() + 1, r.left():r.right() + 1])
        if c is None:
            return
        ratio, bg, fg = c
        rec = dict(where=self.where, what=what, text=text[:60], ratio=round(ratio, 2), background=bg, text_colour=fg)
        if ratio < FAIL_RATIO:
            self.problems.append(rec)
        elif ratio < WARN_RATIO:
            self.remarks.append(rec)

    def missing_glyphs(self, font, text):
        """The characters of text the font itself lacks: drawn from another font where the desktop has one, as boxes
        where it has none (the shipped Inter has no box-drawing lines: the Filters legend read as boxes)."""
        raw = self._raw.get(font.key())
        if raw is None:
            raw = self._raw[font.key()] = QRawFont.fromFont(font)
        return sorted({c for c in text if ord(c) > 0x7f and not c.isspace() and not raw.supportsCharacter(ord(c))})

    def check_widget(self, what, wd, pix, rect=None, text=None):
        """A widget as it shows inside the window: pix is the window's grab, so what is behind it counts."""
        if not wd.isVisible():
            return
        r = (rect or wd.rect()).translated(wd.mapTo(self.w, QPoint(0, 0)))
        self.check_area(what, pix, r, text)

    def check_window_text(self):
        """Every visible piece of text of the window: labels, buttons, drop-downs, tabs, lists, spin boxes, check
        boxes; and no error printed into a label, nor a computation that raised (a tab may draw nothing for it)."""
        from .worker import Job

        while Job.failed:
            e = Job.failed.pop(0)
            if isinstance(e, SAYS_WHY):
                continue
            rec = dict(where=self.where, what='computation failed', text=f'{type(e).__name__}: {e}'[:200])
            if rec not in self.problems:
                self.problems.append(rec)
        w = self.w
        pix = w.grab()
        for lab in w.findChildren(QLabel):
            # not a label that is a window of its own (a tooltip's, a child of its button): the window's grab does
            # not hold it, check_tooltip judges it on its own
            if lab.isVisible() and lab.text() and not lab.isWindow():
                plain = re.sub('<[^>]+>', ' ', lab.text())
                if ERROR_TEXT.search(plain):
                    rec = dict(where=self.where, what='error shown', text=plain[:200])
                    if rec not in self.problems:
                        self.problems.append(rec)
                text = html.unescape(plain)
                missing = self.missing_glyphs(lab.font(), text)
                key = ('glyph', self.where, tuple(missing))
                if missing and key not in self.seen:  # once a tab: a legend repeats them for every signal picked
                    self.seen.add(key)
                    self.problems.append(dict(where=self.where, what='glyph missing',
                                              text=f'{" ".join(f"U+{ord(c):04X}" for c in missing)} in '
                                                   f'"{" ".join(text.split())[:60]}"'))
                self.check_widget('label', lab, pix, lab.contentsRect(), plain)
        for b in w.findChildren(QPushButton):
            if b.isEnabled():
                self.check_widget('button' + (' (on)' if b.isChecked() else ''), b, pix, b.contentsRect(), b.text())
        for cb in w.findChildren(QComboBox):
            self.check_widget('drop-down', cb, pix, cb.rect().adjusted(4, 0, -22, 0), cb.currentText())  # not the arrow
        for sp in w.findChildren(QAbstractSpinBox):
            # not the arrows; from the left edge (check_area keeps 2 px of the frame out): a lone "1" begins 4 px
            # in, and from 6 px only its coloured anti-aliasing edge was left to measure
            self.check_widget('spin box', sp, pix, sp.rect().adjusted(0, 0, -18, 0), sp.text())
        for c in w.findChildren(QCheckBox):
            self.check_widget('check box', c, pix, c.rect().adjusted(22, 0, 0, 0), c.text())
        for tb in w.findChildren(QTabBar):
            for i in range(tb.count()):
                self.check_widget('tab' + (' (current)' if i == tb.currentIndex() else ''), tb, pix, tb.tabRect(i),
                                  tb.tabText(i))
        for lw in w.findChildren(QListWidget):
            for i in range(lw.count()):
                it = lw.item(i)
                r = lw.visualItemRect(it).translated(lw.viewport().pos())
                self.check_widget('list item' + (' (selected)' if it.isSelected() else ''), lw, pix, r,
                                  it.text().split('\n')[0])
        for tw in w.findChildren(QTableWidget):
            if not tw.isVisible():
                continue
            shown = [r for r in range(tw.rowCount()) if not tw.isRowHidden(r)][:TABLE_ROWS]
            view = tw.viewport().rect()
            for r in shown:
                for c in range(tw.columnCount()):
                    it = tw.item(r, c)
                    if it is None or not view.contains(tw.visualItemRect(it)):
                        continue  # a cell scrolled out of sight: what is there on screen is something else
                    rect = tw.visualItemRect(it).translated(tw.viewport().pos())
                    self.check_widget(f'table cell (column {c + 1})', tw, pix, rect, it.text())
        for te in w.findChildren(QPlainTextEdit):
            first = te.toPlainText().split('\n')[0]
            if first:
                vp = te.viewport()
                self.check_widget('text box', vp, pix, QRect(0, 0, vp.width(), 22), first)

    def check_fonts(self):
        """Qt must know a font: without one every letter draws as a box about twice as wide (Qt's offscreen
        platform on Windows), and the widths measured then mean nothing."""
        if QFontDatabase.families():
            return []
        rec = dict(where='window', what='no fonts', text='Qt finds no font: every letter draws as a box')
        self.problems.append(rec)
        return [rec]

    def check_width(self):
        """The window must fit MAX_WIDTH: any tab's controls or unwrapped text can push its least width out (every
        tab counts, the hidden ones too)."""
        self.app.processEvents()  # the layouts' pending recalculation (a label just set to wrap)
        # from the pages themselves: the tab widget keeps an old least size until its next layout pass
        tabs = self.w.tabs
        side = self.w.centralWidget().width() - tabs.width()
        widths = {tabs.tabText(i): tabs.widget(i).minimumSizeHint().width() for i in range(tabs.count())}
        widest = max(widths, key=widths.get)
        need = side + widths[widest]
        if need <= MAX_WIDTH:
            return []
        rec = dict(where=self.where or 'window', what=f'window wider than {MAX_WIDTH} px',
                   text=f'needs {need} px, for the {widest} tab: '
                        f'{self._culprit(tabs.widget(list(widths).index(widest)))}')
        if rec not in self.problems:
            self.problems.append(rec)
        return [rec]

    @staticmethod
    def _culprit(w):
        """The path down the tree from w through the widest child at each level, with the widths: what makes a tab
        need its width (a level whose children sit side by side shows as a big drop to the next)."""
        from PySide6.QtWidgets import QWidget

        path = []
        while True:
            text = getattr(w, 'text', None)
            text = text() if callable(text) else ''
            path.append(f'{type(w).__name__}{" " + repr(str(text)[:40]) if text else ""} '
                        f'{w.minimumSizeHint().width()}')
            kids = [k for k in w.findChildren(QWidget, options=Qt.FindDirectChildrenOnly) if k.isVisibleTo(w)]
            if not kids:
                break
            w = max(kids, key=lambda c: c.minimumSizeHint().width())
        return ' > '.join(path)

    def check_popup(self, cb, name):
        """A drop-down opened: each entry of its list must read, the current one (highlighted) too."""
        cb.showPopup()
        self.app.processEvents()
        view = cb.view()
        pix = view.viewport().grab()
        for i in range(cb.count()):
            r = view.visualRect(cb.model().index(i, 0))
            state = ' (highlighted)' if i == cb.currentIndex() else ''
            self.check_area(f'drop-down list of {name}{state}', pix, r, cb.itemText(i))
        if self.shots:
            pix.save(os.path.join(self.shots, f'popup_{self._slug(self.where)}_{self._slug(name)}.png'))
        cb.hidePopup()
        self.app.processEvents()

    def check_menu(self, menu, name):
        menu.popup(QPoint(10, 10))
        self.app.processEvents()
        pix = menu.grab()
        for act in menu.actions():
            if act.text() and act.isVisible() and not act.isSeparator():
                self.check_area(f'menu of {name}', pix, menu.actionGeometry(act), act.text().replace('&', ''))
        if self.shots:
            pix.save(os.path.join(self.shots, f'menu_{self._slug(self.where)}.png'))
        menu.hide()
        self.app.processEvents()

    def check_tooltip(self, wd, name):
        tip = wd.toolTip()
        if not tip:
            return
        QToolTip.showText(wd.mapToGlobal(QPoint(5, 5)), tip, wd)
        self.app.processEvents()
        for top in QApplication.topLevelWidgets():
            if top.isVisible() and top.metaObject().className() == 'QTipLabel':
                self.check_area(f'tooltip of {name}', top.grab(), top.rect(), tip.split('\n')[0])
        QToolTip.hideText()
        self.app.processEvents()

    # --- the walk ----------------------------------------------------------------------------------------------
    @staticmethod
    def _slug(s):
        return re.sub(r'[^A-Za-z0-9]+', '_', s).strip('_').lower()[:40]

    def _name(self, wd):
        return wd.objectName() or wd.accessibleName() or getattr(wd, 'text', lambda: '')() or type(wd).__name__

    def run(self):
        tabs = self.w.tabs
        old_hook = sys.excepthook
        sys.excepthook = lambda t, v, tb: self.problems.append(dict(where=self.where, what='exception',
                                                                     text=f'{t.__name__}: {v}'))
        try:
            fonts = not self.check_fonts()
            for ti in range(tabs.count()):
                tabs.setCurrentIndex(ti)
                page = tabs.widget(ti)
                self.where = tabs.tabText(ti)
                _trace('tab', self.where)
                _settle(self.app, self.pool)
                _trace('text and width')
                self.check_window_text()
                if fonts:
                    self.check_width()
                for b in page.findChildren(QAbstractButton):
                    if not b.isVisible() or not b.isEnabled() or b.objectName() in SKIP_BUTTONS:
                        continue
                    _trace('tooltip of', self._name(b))
                    self.check_tooltip(b, self._name(b))
                    _trace('click', self._name(b))
                    if isinstance(b, QCheckBox):
                        b.toggle()
                        _settle(self.app, self.pool)
                        b.toggle()
                    else:
                        b.click()
                    _settle(self.app, self.pool)
                    self.check_window_text()
                for cb in page.findChildren(QComboBox):
                    if not cb.isVisible() or not cb.isEnabled():
                        continue
                    name = self._name(cb) if cb.objectName() else f'drop-down "{cb.currentText()}"'
                    start = cb.currentIndex()
                    _trace('open list', name)
                    self.check_popup(cb, name)
                    for i in range(cb.count()):
                        _trace('pick', name, i)
                        cb.setCurrentIndex(i)
                        _settle(self.app, self.pool)
                        self.check_window_text()
                    cb.setCurrentIndex(start)
                    _settle(self.app, self.pool)
                for sp in page.findChildren(QAbstractSpinBox):
                    if sp.isVisible() and sp.isEnabled():
                        _trace('step', type(sp).__name__, sp.text())
                        sp.stepUp()
                        _settle(self.app, self.pool)
                        sp.stepDown()
                        _settle(self.app, self.pool)
                for s in page.findChildren(QSlider):
                    if s.isVisible() and s.isEnabled():
                        v = s.value()
                        for x in (s.minimum(), s.maximum(), v):
                            s.setValue(x)
                            _settle(self.app, self.pool)
                        self.check_window_text()
                _trace('label tooltips')
                for lab in page.findChildren(QLabel):
                    if lab.isVisible():
                        self.check_tooltip(lab, f'"{lab.text()[:30]}"')
                # the plots' right-click menu (pyqtgraph's, one kind for every plot)
                vb_menu = next((getattr(pw.getViewBox(), 'menu', None) for pw in self._plots(page)), None)
                if isinstance(vb_menu, QMenu):
                    _trace('plot menu')
                    self.check_menu(vb_menu, 'a plot')
                if self.shots:
                    self.w.grab().save(os.path.join(self.shots, f'tab_{ti + 1:02d}_{self._slug(self.where)}.png'))
        finally:
            sys.excepthook = old_hook
            _settle(self.app, self.pool)
        return self.problems, self.remarks

    @staticmethod
    def _plots(page):
        import pyqtgraph as pg
        return [p for p in page.findChildren(pg.PlotWidget) if p.isVisible()]


def sweep(window, shots_dir=None):
    return Sweep(window, shots_dir).run()


def report(problems, remarks):
    lines = [f'{len(problems)} problem(s), {len(remarks)} remark(s) (contrast under {WARN_RATIO})']
    for tag, rows in (('PROBLEM', problems), ('remark', remarks)):
        for p in rows:
            extra = (f'  contrast {p["ratio"]} ({p["text_colour"]} on {p["background"]})' if 'ratio' in p else '')
            # plain ASCII: a Windows console prints anything else as '?'
            lines.append(f'{tag}  {p["where"]} / {p["what"]} / "{p["text"]}"{extra}')
    return '\n'.join(lines)


def main(log, shots=None):
    """The sweep on a log in a window of its own (offscreen on Linux unless QT_QPA_PLATFORM says otherwise); prints
    the report, returns 1 when there is a problem. `pidscope smoke LOG [SHOTS]` (a packaged build too)."""
    if sys.platform.startswith('linux'):  # elsewhere Qt's offscreen platform knows no fonts
        os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    import tempfile

    from PySide6.QtCore import QSettings

    from .main_window import MainWindow

    app = QApplication.instance() or QApplication(sys.argv[:1])
    # settings of its own: on the user's, the sweep started from whatever they had saved, wrote its own over them
    # (it clicks Save settings) and left the log's folder and its window's size behind
    with tempfile.TemporaryDirectory(prefix='pidscope_smoke_') as d:
        win = MainWindow(settings=QSettings(os.path.join(d, 'pidscope.ini'), QSettings.IniFormat))
        win.resize(1600, 1000)
        win.show()
        win.open_path(log, wait=True)
        _settle(app, win.pool)
        if not win.flights:
            print(f'no flight could be read from {log}: {win.status.text()}')
            win.close()
            return 1
        pr, rm = sweep(win, shots)
        print(report(pr, rm))
        win.pool.waitForDone(120000)
        app.processEvents()
        win.close()
    return 1 if pr else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None))
