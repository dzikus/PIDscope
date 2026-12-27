"""The decoder's CSV read as PIDscope's readtable shim reads it (src/compat/readtable.m).

A column is numeric (float64) unless its first value is not a number or its name holds "flags"; then it is text.
Names are made Octave field names: 'time (us)' -> 'time_us_', 'axisP[0]' -> 'axisP_0_'.
"""
import re

import numpy as np


def octave_name(raw, i):
    """i is the 1-based column number, used only for an empty name (Var<i>)."""
    s = raw.strip()
    s = re.sub(r'[\[\]() ]+', '_', s)
    s = re.sub(r'[^a-zA-Z0-9_]', '_', s)
    if s and s[0].isdigit():
        s = 'x' + s
    s = re.sub(r'_+', '_', s)
    return s or f'Var{i}'


def _is_number(v):
    # str2double: 'nan' and 'Inf' are numbers too
    try:
        float(v.strip())
    except ValueError:
        return False
    return True


def _float_or_nan(s):
    try:
        return float(s)
    except ValueError:
        return np.nan


def read_csv(path, keep=None):
    """{octave name: column} in file order. keep: which names to read (asked of each); the others are not parsed,
    nor kept."""
    # pyarrow's reader, threaded: 0.45 s for the 164 MB CSV of a 4 min flight at 2 kHz, which pandas read in 2 s.
    # Imported here, not on top: the window opens without it (0.15 s to import)
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.csv as pcsv

    with open(path, 'r', encoding='latin-1') as f:
        head = f.readline()
        first = f.readline()
    raw = head.strip().split(',')
    names = [octave_name(r, i + 1) for i, r in enumerate(raw)]
    take = [j for j, n in enumerate(names) if keep is None or keep(n)]
    if not first:
        return {names[j]: np.zeros(0) for j in take}
    vals = first.rstrip('\r\n').split(',')
    numeric = [j < len(vals) and _is_number(vals[j]) and not re.search('flags', raw[j], re.I)
               for j in range(len(raw))]
    cols = [str(j) for j in range(len(raw))]

    def read(types):
        # the decoder writes ", ": a number parses through its leading space, a null marker has to name it; a row
        # with too few or too many fields (a damaged log) is left out
        return pcsv.read_csv(
            path, read_options=pcsv.ReadOptions(skip_rows=1, column_names=cols, encoding='latin-1'),
            parse_options=pcsv.ParseOptions(invalid_row_handler=lambda row: 'skip'),
            convert_options=pcsv.ConvertOptions(column_types=dict(zip(cols, types)), strings_can_be_null=False,
                                                include_columns=[cols[j] for j in take],
                                                null_values=[s for n in ('', 'nan', 'NaN', 'NAN', 'Nan')
                                                             for s in (n, ' ' + n)]))

    try:
        tb = read([pa.float64() if n else pa.string() for n in numeric])
        text = False
    except pa.ArrowInvalid:
        # a number column with text further down: what parses is kept, the rest is NaN (str2double)
        tb = read([pa.string()] * len(cols))
        text = True
    # the columns taken from pyarrow's buffers: its to_numpy imports pandas when that is installed (0.3 s)
    out = {}
    c = None
    for i, j in enumerate(take):
        n, c = names[j], tb.column(i)
        if not numeric[j]:
            # a flags column holds a few words over and over: each written once, then picked by index
            c = pc.utf8_trim_whitespace(c).combine_chunks().dictionary_encode()
            k = np.frombuffer(c.indices.buffers()[1], np.int32, len(c), c.indices.offset * 4)
            out[n] = np.array(c.dictionary.to_pylist(), dtype=object)[k]
        elif not text:
            if c.null_count:
                c = pc.fill_null(c, np.nan)
            out[n] = np.concatenate([np.zeros(0)] + [np.frombuffer(ch.buffers()[1], np.float64, len(ch), ch.offset * 8)
                                                     for ch in c.chunks if len(ch)])
        else:
            out[n] = np.array([_float_or_nan(s) for s in c.to_pylist()], dtype=np.float64)
    # pyarrow's pool keeps what the table took once the table is gone, for as long as the program runs: 0.3 GB after
    # a 22 MB log (its columns are 0.24 GB), 1 GB after a 46 MB INAV one. Asked for it back, the table let go of
    tb = c = k = None
    pa.default_memory_pool().release_unused()
    return out
