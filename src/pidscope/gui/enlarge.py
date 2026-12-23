"""One plot over the whole window: a double click on a plot takes it there with what belongs to it, another double
click or Escape puts it back.

The plot is taken out of its tab, a blank left in its place, and the rest of the window covered: the tab under it is
not laid out anew, so it comes back as it was. A tab says what belongs to a plot with enlarge(plot): a Part, or None
for the card the plot is in.
"""
import pyqtgraph as pg
from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from .. import __version__


class Part:
    """What goes over the window. widgets: taken out of the tab, side by side (with their stretch); title and legend:
    above them, where they leave their card behind; hide: what else is on those widgets, hidden meanwhile; labels:
    {(plot, side): text}, what the plot leaves to a neighbour's axis in the tab; rows: (graphics layout, its
    rows left empty), which an item over all of them would keep open."""

    def __init__(self, widgets, title='', legend='', hide=(), labels=None, rows=None):
        self.widgets = [w if isinstance(w, tuple) else (w, 1) for w in widgets]
        self.title, self.legend = title, legend
        self.hide, self.labels = [w for w in hide if w.isVisible()], labels or {}
        self.grid, self.rows = (rows[0].ci.layout, rows[1]) if rows else (None, ())

    def show(self):
        for w in self.hide:
            w.hide()
        self.heights = [self.grid.rowMaximumHeight(r) for r in self.rows]
        for r in self.rows:
            self.grid.setRowMaximumHeight(r, 0)
        self.was = {}
        for (p, side), text in self.labels.items():
            axis = p.getAxis(side)
            self.was[(p, side)] = axis.labelText, axis.style['showValues']
            axis.setStyle(showValues=True)
            p.setLabel(side, text)

    def back(self):
        for w in self.hide:
            w.show()
        for r, h in zip(self.rows, self.heights):
            self.grid.setRowMaximumHeight(r, h)
        for (p, side), (text, values) in self.was.items():
            p.getAxis(side).setStyle(showValues=values)
            p.setLabel(side, text or None)


def _plot_items(view):
    return [it for it in view.scene().items() if isinstance(it, pg.PlotItem) and not isinstance(it, pg.ColorBarItem)]


def _views(widget):
    """The view boxes of every plot on widget."""
    on = [widget] if isinstance(widget, pg.GraphicsView) else widget.findChildren(pg.GraphicsView)
    return [it for v in on for it in v.scene().items() if isinstance(it, pg.ViewBox)]


def _card(w):
    while w is not None and w.objectName() != 'card':
        w = w.parentWidget()
    return w


class Enlarged(QWidget):
    """The page a plot is shown large on, in stack beside its other page (the window as it is)."""

    def __init__(self, stack, tabs):
        super().__init__(objectName='root')
        self.stack, self.tabs = stack, tabs
        self.setFocusPolicy(Qt.StrongFocus)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(16, 12, 16, 6)
        self.lay.addWidget(QLabel(f'PIDscope {__version__}', objectName='dim'), 0, Qt.AlignRight)
        self.part = None
        stack.addWidget(self)
        self.clicks = _DoubleClicks(self)
        for view in tabs.findChildren(pg.GraphicsView):
            view.viewport().installEventFilter(self.clicks)

    def toggle(self, view, pos):
        if self.part is not None:
            self.back()
            return
        at = view.mapToScene(pos)
        pi = next((p for p in _plot_items(view) if p.isVisible() and p.sceneBoundingRect().contains(at)), None)
        if pi is None or getattr(pi, 'period_mode', False):  # marking a period: both clicks are its own
            return
        page = self.tabs.currentWidget()
        part = page.enlarge(pi) if hasattr(page, 'enlarge') else None
        if part is None:
            c = _card(view)
            if c is None:
                return
            part = Part([c])
        self._take(part)

    def _take(self, part):
        plots = [p for w, _ in part.widgets for v in ([w] if isinstance(w, pg.GraphicsView) else
                                                      w.findChildren(pg.GraphicsView)) for p in _plot_items(v)]
        for p in plots:
            if hasattr(p, 'readout'):
                p.readout.clear()  # the first click of the two marked a point
        self.part = part
        self.views = _views(self.tabs.currentWidget())
        self.zooms = [(vb, vb.keep_zoom()) for vb in self.views if hasattr(vb, 'keep_zoom')]
        self._hold_links()
        self.places = []
        inner = QWidget()
        if part.title:
            inner = QFrame(objectName='card')
        v = QVBoxLayout(inner)
        v.setContentsMargins(*((14, 12, 14, 12) if part.title else (0, 0, 0, 0)))
        if part.title:
            head = QHBoxLayout()
            head.addWidget(QLabel(part.title, objectName='title'), 1)
            head.addWidget(QLabel(part.legend, objectName='dim'))
            v.addLayout(head)
        row = QHBoxLayout()
        v.addLayout(row, 1)
        for w, stretch in part.widgets:
            blank = QWidget()
            blank.setSizePolicy(w.sizePolicy())
            blank.setMinimumSize(w.minimumSizeHint().expandedTo(w.minimumSize()))
            w.parentWidget().layout().replaceWidget(w, blank)
            self.places.append((w, blank, w.size()))
            row.addWidget(w, stretch)
        self.inner = inner
        self.lay.insertWidget(0, inner, 1)  # over the version, which the side bar showed
        self.stack.setCurrentWidget(self)
        part.show()
        self.setFocus()

    def back(self):
        """The window as it was; nothing when no plot is large."""
        part, self.part = self.part, None
        if part is None:
            return
        self._hold_links(self.zooms)
        part.back()
        for w, blank, size in self.places:
            for p in (p for v in ([w] if isinstance(w, pg.GraphicsView) else w.findChildren(pg.GraphicsView))
                      for p in _plot_items(v)):
                if hasattr(p, 'readout'):
                    p.readout.clear()
            w.resize(size)  # a plot asks its layout for the size it has
            blank.parentWidget().layout().replaceWidget(blank, w)
            w.show()
            blank.setParent(None)
            blank.deleteLater()
        self.inner.setParent(None)
        self.inner.deleteLater()
        self.stack.setCurrentIndex(0)

    def _hold_links(self, zooms=()):
        """The axes linked to another plot's kept still until every plot has its new place: a linked view lines itself
        up with the other on the screen at each resize, and half way through the move it took a range off by the
        distance between them. Then the views are zoomed back (zooms) and lined up."""
        views = self.views
        for vb in views:
            vb.blockLink(True)

        def moved():
            for vb in views:
                vb.blockLink(False)
            for vb, zoom in zooms:
                vb.zoom_back(zoom)
            for vb in views:
                vb.linkedXChanged()
                vb.linkedYChanged()

        QTimer.singleShot(0, self, moved)

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key_Escape:
            self.back()
        else:
            super().keyPressEvent(ev)


class _DoubleClicks(QObject):
    def __init__(self, page):
        super().__init__(page)
        self.page = page

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.MouseButtonDblClick and ev.button() == Qt.LeftButton:
            self.page.toggle(obj.parent(), ev.position().toPoint())
            return True
        return False
