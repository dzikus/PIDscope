"""The Flight Stats window's numbers (PSplotStats).

stick_histograms  roll, pitch and yaw stick (|rcCommand| as percent of 500) and throttle (setpoint[3] / 10) binned
                  on 0..100 % with Octave's hist, as fractions of the flight
mean_sd           per signal group the mean and s.d. per axis: |gyro|, |P|, |I|, |D|, setpoint with the throttle
                  percent as a fourth bar, |F|, motors, |debug|; a column the log lacks reads 0
"""
import numpy as np

from .piderr import hist_centres
from .units import stick_percent

GROUPS = (('gyroADC_', 3, '|Gyro|', True), ('axisP_', 3, '|Pterm|', True), ('axisI_', 3, '|Iterm|', True),
          ('axisD_', 2, '|Dterm|', True), ('setpoint_', 3, '% RPYT', True), ('axisF_', 3, '|Fterm|', True),
          ('motor_', 4, 'Motors', False), ('debug_', 4, '|Debug|', True))


def stick_histograms(T, sel):
    out = []
    centres = np.arange(0, 101, dtype=float)
    share = lambda n: n / n.sum()  # noqa: E731
    with np.errstate(invalid='ignore'):  # a range of no samples: 0 / 0, NaN per bin
        for a, name in enumerate(('roll', 'pitch', 'yaw')):
            col = f'rcCommand_{a}_'
            if col not in T:
                out.append(dict(name=name, x=centres, y=None))
                continue
            _, n = hist_centres(stick_percent(T[col][sel]), centres)
            out.append(dict(name=name, x=centres, y=share(n)))
        _, n = hist_centres(T['setpoint_3_'][sel] / 10, centres)
        out.append(dict(name='throttle', x=centres, y=share(n)))
    return out


def mean_sd(T, sel):
    out = {}
    for prefix, n, label, use_abs in GROUPS:
        m, s = np.zeros(n), np.zeros(n)
        for q in range(n):
            col = f'{prefix}{q}_'
            if col not in T:
                continue
            d = T[col][sel]
            d = np.abs(d) if use_abs else d
            m[q] = d.mean() if d.size else np.nan
            s[q] = np.std(d, ddof=1) if d.size > 1 else (0.0 if d.size == 1 else np.nan)
        if prefix == 'setpoint_':
            d = T['setpoint_3_'][sel] / 10
            m = np.r_[m, d.mean() if d.size else np.nan]
            s = np.r_[s, np.std(d, ddof=1) if d.size > 1 else (0.0 if d.size == 1 else np.nan)]
        out[label] = dict(mean=m, sd=s)
    return out
