"""The Chirp tab (the Octave app's Bode window), the measurement behind Autotune: for one axis the tracking response
and the plant measured by the chirp with their coherence and the trusted band, the step measured and the model's with
the flown gains, and that loop's margins. Other gains are tried in Autotune's CUSTOM column (the Bode window's
sliders were dropped)."""
import numpy as np
import pyqtgraph as pg
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from ..chirp.identify import identify_chirp
from ..core import bode
from . import theme
from .flight_tabs import card, plot
from .worker import AnalysisTab

AXES = ('Roll', 'Pitch', 'Yaw')


def _db(x):
    return 20 * np.log10(np.abs(x) + 1e-12)


def _deg(x):
    """Unwrapped phase in degrees, moved by whole turns so the first bin lies in (-270, 90]: an integrator plant
    then reads near -90 at the bottom of the band instead of wherever the unwrap started."""
    ph = np.unwrap(np.angle(x)) * 180 / np.pi
    if ph.size and np.isfinite(ph[0]):
        ph = ph - 360 * np.floor((ph[0] + 270) / 360)
    return ph


class ChirpTab(QWidget, AnalysisTab):
    def __init__(self, pool):
        super().__init__()
        self.init_analysis(pool)
        self.id = None
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        left = QVBoxLayout()
        self.axis = QComboBox()
        self.axis.addItems(AXES)
        self.axis_idx = 0  # read by the job off the GUI thread, so a plain int, not the widget
        self.axis.currentIndexChanged.connect(self._axis_changed)
        c, v = card('Response', right=self.axis)
        self.band_lbl = theme.words(QLabel('', objectName='dim'))
        self.band_lbl.setWordWrap(True)  # a refusal's reason can be long
        v.addWidget(self.band_lbl)
        self.mag = plot(None, 'dB')
        self.mag.addLegend(offset=(-8, 8))
        self.ph = plot(None, 'phase (deg)')
        self.coh = plot('Hz', 'coherence')
        self.coh.setYRange(0, 1.05)
        for p in (self.mag, self.ph, self.coh):
            p.setLogMode(x=True)
        self.ph.setXLink(self.mag)
        self.coh.setXLink(self.mag)
        v.addWidget(self.mag, 3)
        v.addWidget(self.ph, 2)
        v.addWidget(self.coh, 1)
        left.addWidget(c)
        lay.addLayout(left, 3)

        right = QVBoxLayout()
        c, v = card('Step')
        self.step = plot('ms', None)
        self.step.addLegend(offset=(-8, 8))
        v.addWidget(self.step, 1)
        self.info = QLabel('', objectName='dim')
        self.info.setWordWrap(True)
        v.addWidget(self.info)
        right.addWidget(c, 3)
        lay.addLayout(right, 2)

    def _axis_changed(self, i):
        self.axis_idx = i
        if self.flight is not None:
            self._run()

    def compute(self, L, trim):
        t0, t1 = trim
        sel = (L.tta > t0 * 1e6) & (L.tta < t1 * 1e6)
        a = self.axis_idx
        id_ = identify_chirp(L.T, L.setup_info, 1000 * L.lograte, sel, a)
        return id_, (bode.measured(id_) if id_.ok and id_.G_track is not None else None)

    def show_result(self, res):
        for p in (self.mag, self.ph, self.coh, self.step):
            p.clear()
        if isinstance(res, Exception):  # the last flight's measured step and model go with its plots
            self.band_lbl.setText(str(res))
            self.info.setText('')
            self.id = None
            return
        id_, meas = res
        self.id = id_
        if not id_.ok:
            self.band_lbl.setText(id_.msg)
            self.info.setText('')
            return
        f = id_.freq
        m = f > 0
        ft = id_.fTrust
        self.band_lbl.setText(f'trusted to {ft:.0f} Hz  ·  {id_.nSeg} segments  ·  run {id_.durSec:.1f} s')
        col = theme.AXIS[id_.axisIdx]
        self.mag.plot(f[m], _db(id_.G_track[m]), pen=pg.mkPen(col, width=1.8), name='tracking, measured')
        self.ph.plot(f[m], _deg(id_.G_track[m]), pen=pg.mkPen(col, width=1.8))
        if id_.G_plant is not None:
            self.mag.plot(f[m], _db(id_.G_plant[m]), pen=pg.mkPen(theme.TEXT_DIM, width=1.2), name='plant')
            self.ph.plot(f[m], _deg(id_.G_plant[m]), pen=pg.mkPen(theme.TEXT_DIM, width=1.2))
        self.coh.plot(f[m], id_.C_track[m], pen=pg.mkPen(col, width=1.2))
        if id_.C_uw is not None:
            self.coh.plot(f[m], id_.C_uw[m], pen=pg.mkPen(theme.TEXT_DIM, width=1))
        for p in (self.mag, self.ph, self.coh):
            p.addItem(pg.LinearRegionItem(values=(np.log10(ft), np.log10(f[-1])), movable=False,
                                          brush=pg.mkBrush(255, 255, 255, 14), pen=pg.mkPen(None)))
        # the axes fit what was measured: past the trusted band the curves are noise
        band = m & (f <= ft)
        for p, curves in ((self.mag, [_db(id_.G_track[band])] + ([_db(id_.G_plant[band])] if id_.G_plant is not None
                                                                 else [])),
                          (self.ph, [_deg(id_.G_track[m])[band[m]]] + ([_deg(id_.G_plant[m])[band[m]]]
                                                                      if id_.G_plant is not None else []))):
            v = np.concatenate([c[np.isfinite(c)] for c in curves])
            if v.size:
                pad = 0.08 * (v.max() - v.min() + 1)
                p.setYRange(v.min() - pad, v.max() + pad)
        self.meas = meas
        self._step()

    def _step(self):
        """The step measured and the model's with the gains flown: how far the model can be trusted, and the margins
        of the loop as flown."""
        id_ = self.id
        if id_ is None or not id_.ok or id_.gains is None:
            return
        self.step.clear()
        lines = []
        if self.meas is not None:
            self.step.plot(self.meas['t'], self.meas['step'], pen=pg.mkPen(theme.FLOWN, width=1.6), name='measured')
            lines.append(f'measured: overshoot {self.meas["overshoot"]:.0f} %'
                         + (f', settles in {self.meas["settling"]:.0f} ms' if self.meas['settling'] else ''))
        if id_.G_plant is None:
            lines.append('margins need the PID terms in the log')
            self.info.setText('\n'.join(lines))
            return
        if id_.gains.get('adrc'):
            # the header's PID fields are ADRC's: no flown PID loop to model or take margins of
            lines.append('flown with ADRC (pid_type 1): no PID gains in the header to model the loop with')
            self.info.setText('\n'.join(lines))
            return
        p = bode.predict(id_, dict(id_.gains))
        self.step.plot(p['t'], p['step'], pen=pg.mkPen(theme.PROPOSED, width=2), name='model, flown gains')
        self.step.setXRange(0, 150)
        lines.append(f'model: overshoot {p["overshoot"]:.0f} %'
                     + (f', settles in {p["settling"]:.0f} ms' if p['settling'] else ''))
        lines.append(f'phase margin {p["pm"]:.0f}° at {p["wcp"]:.0f} Hz' if np.isfinite(p['pm'])
                     else 'phase margin: no 0 dB crossing in the band')
        lines.append(f'gain margin {p["gm"]:.1f} dB at {p["wcg"]:.0f} Hz' if np.isfinite(p['gm'])
                     else 'gain margin: no phase crossover in the band')
        self.info.setText('\n'.join(lines))
