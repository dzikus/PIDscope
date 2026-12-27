"""The decoder's CSV read as PIDscope's readtable shim reads it (src/compat/readtable.m): Octave column names,
numbers as float64, "flags" columns as text."""
import numpy as np
import pytest

from pidscope.io import csvread


@pytest.mark.parametrize('raw, name', [
    ('time (us)', 'time_us_'),
    ('axisP[0]', 'axisP_0_'),
    (' energyCumulative (mAh)', 'energyCumulative_mAh_'),
    ('flightModeFlags (flags)', 'flightModeFlags_flags_'),
    ('1st', 'x1st'),
    ('a-b', 'a_b'),
    ('', 'Var3'),
])
def test_octave_names(raw, name):
    assert csvread.octave_name(raw, 3) == name


def test_read_csv(tmp_path):
    p = tmp_path / 'btfl_001.01.csv'
    p.write_text('loopIteration, time (us), axisP[0], failsafePhase (flags), stateFlags (flags), rssi\n'
                 '0, 100, -3, IDLE, 0, 903\n'
                 '1, 600, 4.5, IDLE, 0,\n')
    T = csvread.read_csv(p)
    assert list(T) == ['loopIteration', 'time_us_', 'axisP_0_', 'failsafePhase_flags_', 'stateFlags_flags_', 'rssi']
    assert T['time_us_'].dtype == np.float64 and np.array_equal(T['time_us_'], [100, 600])
    assert np.array_equal(T['axisP_0_'], [-3, 4.5])
    assert list(T['failsafePhase_flags_']) == ['IDLE', 'IDLE']
    # a "flags" column is text even when it holds numbers
    assert list(T['stateFlags_flags_']) == ['0', '0']
    # an empty field is NaN (textscan EmptyValue)
    assert T['rssi'][0] == 903 and np.isnan(T['rssi'][1])


def test_read_csv_nan_inf_and_spaces(tmp_path):
    p = tmp_path / 'btfl_001.01.csv'
    p.write_text('a, b, c\n1,  nan, Inf\n  2, NaN, -inf\n3, 1e3, \n')
    T = csvread.read_csv(p)
    assert np.array_equal(T['a'], [1, 2, 3])
    assert np.isnan(T['b'][:2]).all() and T['b'][2] == 1000
    assert np.array_equal(T['c'][:2], [np.inf, -np.inf]) and np.isnan(T['c'][2])


def test_read_csv_number_column_with_text_further_down(tmp_path):
    # str2double: what parses is kept, the rest is NaN; the other columns stay as they are
    p = tmp_path / 'btfl_001.01.csv'
    p.write_text('a, b, mode (flags)\n1, 5, IDLE\n2, oops, ARMED\n3, 7, IDLE\n')
    T = csvread.read_csv(p)
    assert np.array_equal(T['a'], [1, 2, 3])
    assert T['b'][0] == 5 and np.isnan(T['b'][1]) and T['b'][2] == 7
    assert list(T['mode_flags_']) == ['IDLE', 'ARMED', 'IDLE']


def test_read_csv_header_only(tmp_path):
    p = tmp_path / 'btfl_001.01.csv'
    p.write_text('a, b\n')
    T = csvread.read_csv(p)
    assert list(T) == ['a', 'b'] and len(T['a']) == 0


def test_read_csv_without_pandas(tmp_path):
    # pyarrow's reader: 0.45 s for the 164 MB CSV of a 4 min flight at 2 kHz that pandas read in 2 s; pandas is
    # then left out of the executables
    import subprocess
    import sys

    p = tmp_path / 'btfl_001.01.csv'
    p.write_text('a, b\n1, 2\n')
    code = (f'import sys; from pidscope.io import csvread; T = csvread.read_csv({str(p)!r}); '
            'print(T["b"].tolist(), "pandas" in sys.modules)')
    out = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, timeout=60)
    assert out.stdout.strip() == '[2.0] False', out.stdout + out.stderr


CSV = ('loopIteration, time (us), gyroADC[0], accSmooth[0], flightModeFlags (flags), navPos[0]\n'
       '0, 100, -3, 12, ANGLE_MODE, 7\n'
       '1, 600, 4.5, x, ANGLE_MODE, 8\n')


def test_read_csv_reads_only_the_columns_asked_for(tmp_path):
    # the columns no tool reads (acceleration, navigation, the flags) are half of an INAV log: left unparsed
    p = tmp_path / 'btfl_001.01.csv'
    p.write_text(CSV)
    every = csvread.read_csv(p)
    T = csvread.read_csv(p, keep=lambda name: name in ('loopIteration', 'time_us_', 'gyroADC_0_'))
    assert list(T) == ['loopIteration', 'time_us_', 'gyroADC_0_']
    assert all(np.array_equal(T[k], every[k]) and T[k].dtype == np.float64 for k in T)
    # none kept: nothing, not an error; a header alone the same
    assert csvread.read_csv(p, keep=lambda name: False) == {}
    p.write_text(CSV.split('\n')[0] + '\n')
    assert list(csvread.read_csv(p, keep=lambda name: name == 'time_us_')) == ['time_us_']


def test_read_csv_hands_pyarrows_memory_back(tmp_path, monkeypatch):
    # pyarrow's pool keeps what the table took after the table is gone: 0.3 GB of a 22 MB log's 0.8 GB, 1 GB of a
    # 46 MB INAV log's 1.9 GB, for as long as the program runs. It is asked for it back once the columns are out
    import pyarrow as pa

    pool, held = pa.default_memory_pool(), []

    class Pool:
        def release_unused(self):
            held.append(pool.bytes_allocated())
            pool.release_unused()

        def __getattr__(self, name):
            return getattr(pool, name)

    monkeypatch.setattr(pa, 'default_memory_pool', lambda: Pool())
    p = tmp_path / 'btfl_001.01.csv'
    p.write_text(CSV)
    T = csvread.read_csv(p)
    assert held == [0], 'asked once, the table already let go of'
    assert np.array_equal(T['time_us_'], [100, 600]) and list(T['flightModeFlags_flags_']) == ['ANGLE_MODE'] * 2
