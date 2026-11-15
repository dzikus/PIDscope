"""What the Autotune view shows (PSautotuneUI / PSautotuneRun without the drawing): per axis the plant, the proposal
of a preset and the step as flown and as proposed; the headline and the CLI text.

build        the plant measured from a chirp (identification, gates, verdict; the slow part), then the tune
build_plant  the plant estimated from ordinary flying by pidscope-ml's model, tuned with the plant's own rule (aim
             tune_pm_margin_deg over the preset, the crossover within tune_wcp_max_ratio of the flown); no verdict:
             its thresholds were read off chirp plants
retune       either report for another preset, the plants reused
"""
import numpy as np

from ..chirp.identify import AXES, identify_chirp
from ..core import bode
from ..io import params
from . import gates, presets, search, verdict


def _axis_tune(ax, preset):
    id_ = ax['id']
    ax = dict(ax, result=None, step_proposed=None, preset=preset)
    if not ax['gateOk']:
        return ax
    r = search.autotune_search(id_, presets.search_options(preset, ax['info'], ax.get('spec')))
    ax['result'] = r
    if r.ok:
        p = bode.predict(id_, dict(r.gains, tpa=id_.gains.get('tpa')))
        ax['step_proposed'] = (p['t'], p['step'])
    return ax


def pm_target(preset, axes):
    """The phase margin a preset aims at on these axes (a plant from the model adds its own margin)."""
    spec = next((a['spec'] for a in axes if a.get('spec')), None)
    return presets.search_options(preset, None, spec)['pmTarget']


def _cli(axes, preset):
    from ..cli import autotune_cli

    items = []
    for a in axes:
        r = a['result']
        ok = r is not None and r.ok
        note = a['msg'] if not a['gateOk'] else ('' if ok else f'no tune reaches {preset} on this axis')
        items.append(dict(axisName=a['axis'], ok=ok, gains=r.gains if ok else dict(P=0, I=0, D=0, F=0), note=note))
    return autotune_cli(items, pm_target(preset, axes))


def _summary(axes, preset, source):
    bad = [a['axis'] for a in axes if not a['gateOk']]
    lines = []
    if axes and all(a['msg'] == params.ADRC for a in axes):
        # the plant could be measured; it is the flown loop that is unknown
        return ('FLOWN WITH ADRC: NO PID TUNE', ['The log was flown with ADRC (pid_type 1): the header\'s PID fields '
                                                 'are not the gains that flew, so no PID tune is proposed.'],
                _cli(axes, preset))
    if source == 'model':
        if len(bad) == 3:
            headline = 'NO AXIS COULD BE ESTIMATED'
        else:
            headline = 'TUNE FROM ORDINARY FLYING'
            lines.append('The plant is estimated by the model, not measured: fly the proposal and check it, or fly '
                         'a chirp to measure.')
    else:
        flagged = [a for a in axes if a['gateOk'] and a['needsWork']]
        if len(bad) == 3:
            headline = 'NO AXIS COULD BE MEASURED'
        elif flagged:
            names = [a['axis'] for a in flagged]
            headline = f'{" AND ".join(n.upper() for n in names)} {"NEED" if len(names) > 1 else "NEEDS"} ATTENTION'
            lines.append(flagged[0]['verdictMsgs'][0])
        else:
            headline = 'NOTHING NEEDS CHANGING'
            lines.append('Your tune is within limits; the proposals are optional.')
    if bad:
        what = 'estimated' if source == 'model' else 'read'
        lines.append(f'{" and ".join(bad)} could not be {what} from this log.')
    return headline, lines, _cli(axes, preset)


def _report(axes, preset, source):
    headline, lines, cli = _summary(axes, preset, source)
    return dict(preset=preset, source=source, axes=axes, headline=headline, lines=lines, cli=cli)


def build(flight, sel, preset=presets.DEFAULT):
    fs = 1000 * flight.lograte
    axes = []
    for a, name in enumerate(AXES):
        id_ = identify_chirp(flight.T, flight.setup_info, fs, sel, a)
        ok, msgs, info = gates.autotune_gates(id_)
        ax = dict(axis=name, id=id_, gateOk=ok, msg='' if ok else '; '.join(msgs), warn='; '.join(msgs) if ok else '',
                  info=info, fTrust=info['fTrust'], plant=id_.G_plant, needsWork=False, verdictMsgs=[],
                  flownPm=np.nan, step_flown=None, spec=None, plantInfo=None)
        if ok:
            needs, vmsgs, vinfo = verdict.autotune_verdict(id_)
            ax.update(needsWork=needs, verdictMsgs=vmsgs, flownPm=vinfo['pm'])
            p = bode.predict(id_, dict(id_.gains))
            ax['step_flown'] = (p['t'], p['step'])
        axes.append(_axis_tune(ax, preset))
    return _report(axes, preset, 'chirp')


def build_plant(flight, preset=presets.DEFAULT, predict=None):
    """predict: plant.predict (pidscope-ml's model, run in place); passed in for tests."""
    from .. import plant

    predict = predict or plant.predict
    pred = predict(flight, k=flight.index, freq=plant.GRID[plant.GRID > 0])
    # an axis the model gave nothing for (none at all on an INAV log) is refused like one it gave no plant
    pas = list(pred['axes']) + [{}] * (len(AXES) - len(pred['axes']))
    adrc = params.flown_with_adrc(flight.setup_info)
    axes = []
    for a, (name, pa) in enumerate(zip(AXES, pas)):
        p = pa.get('plant') or {'refused': 'the model has no plant for this firmware'}
        if adrc:
            # no gates on this path: the plant stands, the loop the tune and the flown step build from the header
            # does not
            p = dict(p, refused=params.ADRC)
            p.pop('freq', None)
        info = dict(k_from=p.get('k_from'), lag_from=p.get('lag_from'), lag_note=p.get('lag_note', ''),
                    on_chirp_logs=p.get('on_chirp_logs'), use=pa.get('use'))
        ax = dict(axis=name, id=None, gateOk='freq' in p, msg=p.get('refused', ''), warn=info['lag_note'],
                  info=None, fTrust=np.nan, plant=None, needsWork=False, verdictMsgs=[], flownPm=np.nan,
                  step_flown=None, spec=p if 'freq' in p else None, plantInfo=info)
        if ax['gateOk']:
            id_ = plant.plant_id(flight, a, p)
            g = id_.gains
            ax.update(id=id_, plant=id_.G_plant, fTrust=id_.fTrust,
                      info=dict(dClampHi=1.0 if g.get('dMax') and g['dMax'] > g['D'] else 1.25))
            s = bode.predict(id_, dict(g))
            ax['step_flown'] = (s['t'], s['step'])
        axes.append(_axis_tune(ax, preset))
    return _report(axes, preset, 'model')


def retune(rep, preset):
    """rep's measured axes tuned for another preset: the plants reused, only the search run again."""
    return _report([_axis_tune(a, preset) for a in rep['axes']], preset, rep.get('source', 'chirp'))


def all_presets(rep):
    """The report for every preset, most margin first, the plants of rep reused (the Octave window's CALM / NORMAL /
    SHARP columns side by side)."""
    return {p: rep if p == rep['preset'] else retune(rep, p) for p in presets.ORDER}


def custom_cli(axes, gains):
    """The CLI text of gains typed by hand, one dict P, I, D, F per axis (None: nothing typed there)."""
    from ..cli import autotune_cli

    items = []
    for a, g in zip(axes, gains):
        note = a['msg'] if not a['gateOk'] else 'nothing typed for this axis'
        items.append(dict(axisName=a['axis'], ok=g is not None, gains=g or dict(P=0, I=0, D=0, F=0), note=note))
    return autotune_cli(items, np.nan)
