"""Reading values off the plots, as the Octave app's datatips and Period button do.

Readout (PSdatatip_click): a left click on a plot marks the nearest point of its curves (within a tenth of the
view's width or height, Octave's normalised distance) and writes its x and y beside it; on a map it writes the
value under the click; a click with nothing near clears it. (Octave clears on a right click; here that opens the
plot's own menu.)

PeriodTool (PSstepPeriod): after start(), two clicks on any of its plots mark two times on all of them and print
the time between them and the frequency it makes: an oscillation's period read off a trace.
"""
import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QPointF, Qt

from . import theme

NEAR = 0.1  # a tenth of the view, as PSdatatip_click's normalised squared distance under 0.01


def _plot_item(obj):
    return obj if isinstance(obj, pg.PlotItem) else obj.getPlotItem()


def _fmt(v):
    return f'{v:.4g}'


class Readout:
    def __init__(self, plot):
        self.pi = _plot_item(plot)
        self.vb = self.pi.vb
        self.dot = pg.ScatterPlotItem(size=9, brush=pg.mkBrush(theme.TEXT), pen=pg.mkPen(theme.BG, width=1.5))
        self.label = pg.TextItem('', color=theme.TEXT, anchor=(0, 1), fill=pg.mkBrush(theme.PANEL_HI))
        self.label.setZValue(1000)
        self.dot.setZValue(999)
        self.pi.scene().sigMouseClicked.connect(self._clicked)

    @property
    def shown(self):
        """Asked of the plot, not remembered: a tab that draws anew empties its plot (the Log tab takes its lines
        off, the dot one of them), and a readout that still counted itself shown marked nothing at the next click."""
        return self.dot in self.pi.items and self.label in self.pi.items

    def _clicked(self, ev):
        if ev.button() != Qt.LeftButton or ev.double() or getattr(self.pi, 'period_mode', False):
            return
        pos = ev.scenePos()
        if not self.vb.sceneBoundingRect().contains(pos):
            return
        pt = self.vb.mapSceneToView(pos)
        self.click(pt.x(), pt.y())

    def click(self, x, y):
        """A click at view coordinates (x, y): (x, y) of the point marked, (x, y, value) on a map, None if none."""
        for it in self.pi.items:
            if isinstance(it, pg.ImageItem) and it.image is not None and it.isVisible():
                p = it.mapFromView(QPointF(x, y))
                i, j = int(np.floor(p.x())), int(np.floor(p.y()))
                if 0 <= i < it.image.shape[0] and 0 <= j < it.image.shape[1]:
                    z = float(it.image[i, j])
                    self._show(x, y, f'{_fmt(x)}, {_fmt(y)}: {_fmt(z)}')
                    return x, y, z
        (x0, x1), (y0, y1) = self.vb.viewRange()
        best, best_d = None, NEAR ** 2
        for item in self.pi.listDataItems():
            xd, yd = item.getData()
            if xd is None or len(xd) < 2:
                continue
            lx, ly = item.opts.get('logMode', (False, False))
            vx = np.log10(np.where(xd > 0, xd, np.nan)) if lx else np.asarray(xd, float)
            vy = np.log10(np.where(yd > 0, yd, np.nan)) if ly else np.asarray(yd, float)
            with np.errstate(invalid='ignore'):
                d = ((vx - x) / (x1 - x0 or 1)) ** 2 + ((vy - y) / (y1 - y0 or 1)) ** 2
            if not np.isfinite(d).any():
                continue
            k = int(np.nanargmin(d))
            if d[k] < best_d:
                best, best_d = (vx[k], vy[k], float(xd[k]), float(yd[k])), d[k]
        if best is None:
            self.clear()
            return None
        self._show(best[0], best[1], f'{_fmt(best[2])}, {_fmt(best[3])}')
        return best[2], best[3]

    def _show(self, vx, vy, text):
        for item in (self.dot, self.label):
            if item not in self.pi.items:
                self.pi.addItem(item, ignoreBounds=True)
        self.dot.setData([vx], [vy])
        self.label.setText(text)
        self.label.setPos(vx, vy)

    def clear(self):
        for item in (self.dot, self.label):
            if item in self.pi.items:
                self.pi.removeItem(item)
        self.label.setText('')

    def text(self):
        return self.label.toPlainText() if self.shown else ''


class PeriodTool:
    def __init__(self, plots, ms_per_unit=1.0):
        self.plots = list(plots)
        self.ms = ms_per_unit
        self.lines = {id(p): [] for p in self.plots}
        self.first, self.active, self.result = None, False, None
        self.note = pg.TextItem('', color=theme.TEXT, anchor=(0.5, 0), fill=pg.mkBrush(theme.PANEL_HI))
        self.note_on = None
        for p in self.plots:
            _plot_item(p).scene().sigMouseClicked.connect(lambda ev, p=p: self._clicked(p, ev))

    def _set_mode(self, on):
        self.active = on
        for p in self.plots:
            _plot_item(p).period_mode = on  # the readouts keep still meanwhile

    def start(self):
        self.clear()
        self.first = None
        self._set_mode(True)

    def _clicked(self, p, ev):
        pi = _plot_item(p)
        if not self.active or ev.button() != Qt.LeftButton or not pi.vb.sceneBoundingRect().contains(ev.scenePos()):
            return
        self.click(p, pi.vb.mapSceneToView(ev.scenePos()).x())

    def _marked(self):
        """Whether the marks are still on the plots: they go with the lines when a tab draws anew."""
        return any(line in _plot_item(p).items for p in self.plots for line in self.lines[id(p)])

    def click(self, plot, x):
        """A click at time x (the plot's units): None for the first edge, (ms, Hz) for the second."""
        if not self.active:
            return None
        if self.first is not None and not self._marked():
            # drawn anew since the first click: its mark is gone, so this one is the first edge
            self.first = None
            self.lines = {id(p): [] for p in self.plots}
        for p in self.plots:
            line = pg.InfiniteLine(pos=x, angle=90, pen=pg.mkPen(theme.PERIOD, width=1.5))
            _plot_item(p).addItem(line, ignoreBounds=True)
            self.lines[id(p)].append(line)
        if self.first is None:
            self.first = x
            return None
        a, b = sorted((self.first, x))
        dt = (b - a) * self.ms
        f = 1000 / dt if dt else float('inf')
        self.result = (dt, f)
        pi = _plot_item(plot)
        self.note.setText(f'{dt:.0f} ms, {f:.4g} Hz')
        self.note.setPos((a + b) / 2, pi.vb.viewRange()[1][1])
        pi.addItem(self.note, ignoreBounds=True)
        self.note_on = pi
        self._set_mode(False)
        return dt, f

    def label(self):
        on = self.note_on is not None and self.note in self.note_on.items  # not taken off by a redraw
        return self.note.toPlainText() if on else ''

    def clear(self):
        for p in self.plots:
            for line in self.lines[id(p)]:
                _plot_item(p).removeItem(line)
            self.lines[id(p)] = []
        if self.note_on is not None:
            self.note_on.removeItem(self.note)
            self.note_on = None
        self.result = None
        self._set_mode(False)


def install(widget):
    """A readout on every plot inside widget (plot widgets and the plots of layout widgets); kept on the plot."""
    items = [pw.getPlotItem() for pw in widget.findChildren(pg.PlotWidget)]
    for glw in widget.findChildren(pg.GraphicsLayoutWidget):
        items += [it for it in glw.ci.items if isinstance(it, pg.PlotItem)]
    for pi in items:
        if not hasattr(pi, 'readout'):
            pi.readout = Readout(pi)
    return items
