"""Autotune presets: what a setting asks the search for.

EXPERT is the default: experts and chirp pilots fly PM ~40-42, and the Octave targets
72.5/60/50 with clamps P 2x / D 1.25x gave half their gain. P and D may move up to 3.5x together; with dynamic D
the gates hold D at or below the flown value whatever the preset. NORMAL and CALM are the Octave PIDscope's
gentle settings, unchanged. Validated against chirp-measured flights (pm42, clampHi 3.5).

A plant estimated from ordinary flying (pidscope-ml's model) carries its own rule: aim
tune_pm_margin_deg above the preset and keep the crossover within tune_wcp_max_ratio of the flown one.
"""
PRESETS = {
    'EXPERT': dict(pmTarget=42, clampHi=3.5),
    'NORMAL': dict(pmTarget=60),
    'CALM': dict(pmTarget=72.5),
}
DEFAULT = 'EXPERT'
ORDER = ('CALM', 'NORMAL', 'EXPERT')  # most margin first, as the Octave window's columns


def search_options(preset=DEFAULT, gate_info=None, plant_spec=None):
    p = PRESETS[preset]
    d_hi = (gate_info or {}).get('dClampHi', 1.25)
    o = dict(pmTarget=p['pmTarget'], dClamp=(0.6, d_hi))
    if 'clampHi' in p:
        c = p['clampHi']
        o['pClamp'] = (0.25, c)
        # static D moves with P; dynamic D (dClampHi under 1.25) stays held
        o['dClamp'] = (0.6, max(c * (d_hi >= 1.25), d_hi))
    if plant_spec:
        o['pmTarget'] = o['pmTarget'] + plant_spec.get('tune_pm_margin_deg', 0)
        if plant_spec.get('tune_wcp_max_ratio') is not None:
            o['wcpMaxRatio'] = plant_spec['tune_wcp_max_ratio']
    return o
