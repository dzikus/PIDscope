"""pidscope analyze LOG: the answers as JSON (PSanalyze's contract: flights, step, autotune).

Never opens a window and always prints an answer: a job that cannot run says why in "error".
"""
import argparse
import json
import os
import sys

import numpy as np

from .autotune import gates, presets, search, verdict
from .chirp.identify import identify_chirp
from .core.step import AXES, default_trim, step_all
from .io import load_log
from .io.flight import NO_DATA, has_data


def autotune_cli(items, pm_target):
    """Betaflight CLI text (PSautotuneCLI). items: dicts axisName, ok, gains, note."""
    lines = [f'# PIDscope autotune: phase margin target {pm_target:g} deg' if np.isfinite(pm_target)
             else '# PIDscope autotune: gains typed by hand',
             '# Verify on a test flight before trusting these in anger.']
    n = 0
    for it in items:
        key = it['axisName'].lower()
        if not it['ok']:
            lines.append(f'# {it["axisName"]} refused: {it["note"]}')
            continue
        lines.append(f'# {it["axisName"]}')
        for g in 'PIDF':
            v = it['gains'][g]
            lines.append(f'set {g.lower()}_{key} = {int(np.sign(v) * np.floor(abs(v) + 0.5))}')
        n += 1
    if n:
        lines.append('save')
    return '\n'.join(lines)


def _plain(x):
    """JSON-safe: arrays to lists, NaN to null."""
    if isinstance(x, dict):
        return {k: _plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_plain(v) for v in x]
    if isinstance(x, np.ndarray):
        return _plain(x.tolist())
    if isinstance(x, (np.floating, float)):
        return None if not np.isfinite(x) else float(x)
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, np.bool_):
        return bool(x)
    return x


def autotune(L, sel, preset=presets.DEFAULT):
    fs = 1000 * L.lograte
    axes, items = [], []
    for a, name in enumerate(AXES):
        id_ = identify_chirp(L.T, L.setup_info, fs, sel, a)
        ok, msgs, info = gates.autotune_gates(id_)
        ax = dict(axis=name, gateOk=ok, msg='' if ok else '; '.join(msgs), warn='; '.join(msgs) if ok else '',
                  fTrust=id_.fTrust, fReached=id_.fReached, sweepStopped=info['sweepStopped'],
                  gains=None if id_.gains is None else {g: id_.gains[g] for g in 'PIDF'}, tune=None, verdict=None)
        item = dict(axisName=name, ok=False, gains=dict(P=0, I=0, D=0, F=0), note=ax['msg'])
        if ok:
            r = search.autotune_search(id_, presets.search_options(preset, info))
            ax['tune'] = dict(ok=r.ok, reason=r.reason, notes=r.notes, pm=r.pm, ms=r.ms, wcp=r.wcp, pm0=r.pm0,
                              wcp0=r.wcp0, gains={g: r.gains[g] for g in 'PIDF'} if r.ok else None)
            needs, vmsgs, vinfo = verdict.autotune_verdict(id_)
            ax['verdict'] = dict(needsWork=needs, msgs=vmsgs, pm=vinfo['pm'], ms=vinfo['ms'])
            if r.ok:
                item.update(ok=True, gains=r.gains)
            else:
                item['note'] = f'no tune reaches {preset} on this axis'
        axes.append(ax)
        items.append(item)
    pm = presets.search_options(preset)['pmTarget']
    return dict(preset=preset, pmTarget=pm, axes=axes, cli=autotune_cli(items, pm))


def plant_tune(L, k, preset=presets.DEFAULT):
    """A tune from ordinary flying: pidscope-ml's plant of each axis, the search on it with the plant's own rule."""
    from . import plant

    pred = plant.predict(L, k=k, freq=plant.GRID[plant.GRID > 0])
    axes, items = [], []
    for a, (name, ax) in enumerate(zip(AXES, pred['axes'])):
        t = plant.tune_axis(L, a, ax.get('plant') or {'refused': 'no plant for this firmware'}, preset)
        axes.append(dict(axis=name, use=ax['use'], learned=ax['learned'], measured=ax['measured'], tune=t))
        items.append(dict(axisName=name, ok=bool(t['ok']), gains=t['gains'] or dict(P=0, I=0, D=0, F=0),
                          note='' if t['ok'] else t['reason']))
    pm = presets.search_options(preset)['pmTarget']
    return dict(preset=preset, axes=axes, cli=autotune_cli(items, pm))


ANALYSES = ('flights', 'step', 'autotune', 'plant', 'advice')


def analyze(log, flight=1, trim=None, analyses=('flights', 'step', 'autotune'), preset=presets.DEFAULT):
    out = dict(error='', trim=None, flights=None, step=None, autotune=None, plant=None, advice=None)
    try:
        unknown = [a for a in analyses if a not in ANALYSES]
        if unknown:  # a slip (stpe) answered with every field empty and no error
            raise ValueError(f'no such analysis: {", ".join(unknown)} (there are {", ".join(ANALYSES)})')
        logs = load_log(log)
        if not logs:
            raise ValueError(f'no flight could be read from {log}')
        # a session with its header and no data (the window leaves it out): listed, its number kept, not analysed
        empty = [L.name for L in logs if not has_data(L)]
        if len(empty) == len(logs):
            raise ValueError(f'{os.path.basename(log)}: {NO_DATA} ({", ".join(empty)})')
        if 'flights' in analyses:
            out['flights'] = [dict(name=L.name, durSec=L.tta[-1] / 1e6 if len(L.tta) else 0.0, lograte=L.lograte,
                                   fwType=L.fw_type, fwMajor=L.fw_major, fwMinor=L.fw_minor, debugmode=L.debug_mode,
                                   rollPIDF=L.roll_pidf, pitchPIDF=L.pitch_pidf, yawPIDF=L.yaw_pidf) for L in logs]

        def chosen():
            if not 1 <= flight <= len(logs):
                raise ValueError(f'flight {flight} not found in {log}')
            if not has_data(logs[flight - 1]):
                raise ValueError(f'flight {flight} of {os.path.basename(log)}: {NO_DATA}')
            return logs[flight - 1]

        if 'advice' in analyses:
            # pidscope-ml's filter advisor finds its own steady hover in the whole flight: no trim
            from . import plant
            out['advice'] = plant.advise(chosen(), k=flight)
        if {'step', 'autotune', 'plant'} & set(analyses):
            L = chosen()
            t0, t1 = trim if trim else default_trim(L)
            out['trim'] = [t0, t1]
            sel = (L.tta > t0 * 1e6) & (L.tta < t1 * 1e6)
            if 'step' in analyses:
                out['step'] = step_all(L, (t0, t1))
            if 'autotune' in analyses:
                out['autotune'] = autotune(L, sel, preset)
            if 'plant' in analyses:
                out['plant'] = plant_tune(L, flight, preset)
    except (ValueError, RuntimeError, OSError) as e:  # what the program raises to say why, in its own words
        out['error'] = str(e)
    except Exception as e:  # noqa: BLE001 - the answer says why: a fault, named (a KeyError reads as its key alone)
        out['error'] = f'{type(e).__name__}: {e}'
    return _plain(out)


def main(argv=None):
    p = argparse.ArgumentParser(prog='pidscope')
    sub = p.add_subparsers(dest='cmd', required=True)
    a = sub.add_parser('analyze', help='analyse a blackbox log, answer in JSON')
    a.add_argument('log')
    a.add_argument('--flight', type=int, default=1)
    a.add_argument('--trim', type=float, nargs=2, metavar=('T0', 'T1'))
    a.add_argument('--analyses', default='flights,step,autotune')
    a.add_argument('--preset', default=presets.DEFAULT, choices=list(presets.PRESETS))
    g = sub.add_parser('gui', help='open the PIDscope window')
    g.add_argument('logs', nargs='*')
    s = sub.add_parser('smoke', help='a test: click through the whole window on LOG, check that every text reads')
    s.add_argument('log')
    s.add_argument('shots', nargs='?', help='a folder for the screenshots of each tab and open list')
    args = p.parse_args(argv)
    if args.cmd == 'gui':
        from .gui import main as gui_main
        return gui_main(args.logs)
    if args.cmd == 'smoke':
        from .gui import smoke
        return smoke.main(args.log, args.shots)
    out = analyze(args.log, args.flight, args.trim, tuple(args.analyses.split(',')), args.preset)
    json.dump(out, sys.stdout)
    sys.stdout.write('\n')
    return 1 if out['error'] else 0


COMMANDS = ('analyze', 'gui', 'smoke', '-h', '--help')


def app_main(argv=None):
    """The packaged program's entry: no arguments (double-clicked) or only log files (opened with it) open the
    window; a subcommand runs as `pidscope`."""
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in COMMANDS:
        argv = ['gui'] + argv
    return main(argv)


if __name__ == '__main__':
    sys.exit(main())
