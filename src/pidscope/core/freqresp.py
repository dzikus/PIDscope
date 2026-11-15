"""Welch cross-spectral frequency response (PSestimateFreqResponse, after pichim/bf_controller_tuning).

Several windows of the same system pool their Suu/Syu/Syy before G and C are formed, so each window weighs by how
hard it was driven.
"""
import numpy as np
from ..octave import hann, oround


def estimate(inp, out, fs, nest=None, noverlap=None):
    """(G, C, freq, nSeg): complex response, coherence, Hz, segments averaged. inp/out: arrays or lists of them."""
    nest = int(oround(2.5 * fs)) if nest is None else int(nest)
    noverlap = int(oround(0.9 * nest)) if noverlap is None else int(noverlap)
    if not isinstance(inp, (list, tuple)):
        inp, out = [inp], [out]
    if len(inp) != len(out):
        raise ValueError(f'{len(inp)} input windows against {len(out)} output windows')
    nhalf = nest // 2 + 1
    freq = np.arange(nhalf) * fs / nest
    w = hann(nest, periodic=True)
    step = nest - noverlap
    W = w.sum() / nest / 2
    Suu = np.zeros(nhalf)
    Syu = np.zeros(nhalf, dtype=complex)
    Syy = np.zeros(nhalf)
    nseg = 0
    for u, y in zip(inp, out):
        u = np.asarray(u, dtype=float).ravel()
        y = np.asarray(y, dtype=float).ravel()
        n = min(len(u), len(y))
        if n < nest:
            continue
        u = u[:n] - u[:n].mean()
        y = y[:n] - y[:n].mean()
        k = (n - nest) // step + 1
        idx = np.arange(k)[:, None] * step + np.arange(nest)[None, :]
        U = np.fft.fft(u[idx] * w, axis=1)[:, :nhalf] / (nest * W)
        Y = np.fft.fft(y[idx] * w, axis=1)[:, :nhalf] / (nest * W)
        # DC and Nyquist: undo the single-sided doubling (the last bin is halved whatever nest is, as in Octave)
        U[:, [0, -1]] /= 2
        Y[:, [0, -1]] /= 2
        Suu += np.sum((U * np.conj(U)).real, axis=0)
        Syu += np.sum(Y * np.conj(U), axis=0)
        Syy += np.sum((Y * np.conj(Y)).real, axis=0)
        nseg += k
    if nseg < 1:
        return np.zeros(nhalf, dtype=complex), np.zeros(nhalf), freq, 0
    Suu, Syu, Syy = Suu / nseg, Syu / nseg, Syy / nseg
    delta = Suu.max() * 1e-12
    with np.errstate(invalid='ignore', divide='ignore'):  # an unexcited input gives 0/0 = NaN, as in Octave
        G = Syu / (Suu + delta)
        C = np.abs(Syu) ** 2 / (Suu * Syy + delta)
    return G, C, freq, nseg
