"""The search options a preset asks for, after the gates and, for a plant estimated from ordinary flying, after
the plant's own tune rule (the model's: aim PM + 5, keep the crossover within 1.5x the flown)."""
import pytest

from pidscope.autotune import presets


def test_expert_moves_d_with_p():
    o = presets.search_options('EXPERT')
    assert tuple(o['dClamp']) == (0.6, 3.5)


def test_dynamic_d_holds_d_in_every_preset():
    for name in presets.PRESETS:
        o = presets.search_options(name, dict(dClampHi=1.0))
        assert o['dClamp'][1] == 1.0, name


def test_gentle_presets_keep_the_octave_clamps():
    assert presets.search_options('NORMAL', dict(dClampHi=1.25)) == dict(pmTarget=60, dClamp=(0.6, 1.25))
    assert presets.search_options('CALM', dict(dClampHi=1.25)) == dict(pmTarget=72.5, dClamp=(0.6, 1.25))


def test_a_plant_from_ordinary_flying_brings_its_rule():
    spec = dict(tune_pm_margin_deg=5, tune_wcp_max_ratio=1.5)
    o = presets.search_options('EXPERT', None, spec)
    assert o['pmTarget'] == 47 and o['wcpMaxRatio'] == 1.5


def test_unknown_preset():
    with pytest.raises(KeyError):
        presets.search_options('SHARPEST')
