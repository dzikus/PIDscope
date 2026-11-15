"""blackbox_decode's output picked as PSgetcsv picks it: junk files removed, sections under 1 KB dropped with their
duration labels when a log holds several, the chosen sections kept. A stand-in decoder writes the files."""
import os
import stat
import textwrap

import pytest

from pidscope.io import decode


def fake_decoder(tmp_path, sizes, extra=()):
    """A decoder that writes <log>.NN.csv of the given sizes, plus junk, and prints one duration per section."""
    p = tmp_path / 'fake_decode'
    p.write_text(textwrap.dedent(f'''\
        #!/usr/bin/env python3
        import os, sys
        args = sys.argv[1:]
        out = args[args.index('--output-dir') + 1] if '--output-dir' in args else os.path.dirname(args[-1])
        base = os.path.splitext(os.path.basename(args[-1]))[0]
        for i, n in enumerate({list(sizes)!r}):
            open(os.path.join(out, f'{{base}}.{{i + 1:02d}}.csv'), 'w').write('x' * n)
            print(f'Log {{i + 1}} of {len(sizes)}, start 00:0{{i}}.000, end 00:0{{i + 1}}.000, '
                  f'duration 00:0{{i + 1}}.500')
        for j in {list(extra)!r}:
            open(os.path.join(out, base + j), 'w').write('junk')
    '''))
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return str(p)


def test_one_section(tmp_path):
    log = tmp_path / 'btfl_001.bbl'
    log.write_bytes(b'H x:1\n')
    out = tmp_path / 'out'
    out.mkdir()
    dec = fake_decoder(tmp_path, [10], extra=['.01.event', '.01.gps.gpx', '.01.gps.csv'])
    r = decode.decode(log, out, decoder=dec)
    # a lone section is kept even under 1 KB; the event and GPS files are removed
    assert [os.path.basename(c) for c in r.csv] == ['btfl_001.01.csv']
    assert sorted(os.listdir(out)) == ['btfl_001.01.csv']


def test_a_log_whose_name_holds_bbl(tmp_path):
    # GitHub stores an attachment as x.bbl.txt; the decoder names its sections x.bbl.01.csv, and a csv with .bbl in
    # its name was taken for a side output and skipped: "no flight could be read" (bf-issue-14581's log)
    log = tmp_path / 'Drone_spinns_after_disarm.bbl.txt'
    log.write_bytes(b'H x:1\n')
    out = tmp_path / 'out'
    out.mkdir()
    r = decode.decode(log, out, decoder=fake_decoder(tmp_path, [5000, 4000]))
    assert [os.path.basename(c) for c in r.csv] == ['Drone_spinns_after_disarm.bbl.01.csv',
                                                    'Drone_spinns_after_disarm.bbl.02.csv']


def test_small_sections_dropped_with_their_labels(tmp_path):
    log = tmp_path / 'LOG00004.BFL'
    log.write_bytes(b'H x:1\n')
    out = tmp_path / 'out'
    out.mkdir()
    r = decode.decode(log, out, decoder=fake_decoder(tmp_path, [5000, 200, 3000]))
    assert [os.path.basename(c) for c in r.csv] == ['LOG00004.01.csv', 'LOG00004.03.csv']
    # the label is 18 characters from "duration", paired with its file before the small one is dropped
    assert r.labels == ['duration 00:01.500', 'duration 00:03.500']
    assert sorted(os.listdir(out)) == ['LOG00004.01.csv', 'LOG00004.03.csv']


def test_selected_sections(tmp_path):
    log = tmp_path / 'LOG00004.BFL'
    log.write_bytes(b'H x:1\n')
    out = tmp_path / 'out'
    out.mkdir()
    r = decode.decode(log, out, decoder=fake_decoder(tmp_path, [5000, 4000, 3000]), sel=[3, 1, 9])
    assert [os.path.basename(c) for c in r.csv] == ['LOG00004.03.csv', 'LOG00004.01.csv']
    assert sorted(os.listdir(out)) == ['LOG00004.01.csv', 'LOG00004.03.csv']


def test_sections_decoded_side_by_side(tmp_path):
    # a log of several sections: one decoder per section at once (--index), not all in one after another (7 s for a
    # three-flight 30 MB log); what comes out is the same as from one run, small sections and labels included
    import time

    marker = b'H Product:Blackbox flight data recorder by Nicholas Sherlock\n'
    log = tmp_path / 'LOG00004.BFL'
    log.write_bytes(marker + b'x' * 50 + marker + b'y' * 50 + marker)
    out = tmp_path / 'out'
    out.mkdir()
    p = tmp_path / 'slow_decode'
    p.write_text(textwrap.dedent('''\
        #!/usr/bin/env python3
        import os, sys, time
        args = sys.argv[1:]
        out = args[args.index('--output-dir') + 1]
        base = os.path.splitext(os.path.basename(args[-1]))[0]
        sizes = [5000, 200, 3000]
        ks = [int(args[args.index('--index') + 1])] if '--index' in args else [1, 2, 3]
        for k in ks:
            time.sleep(0.5)
            open(os.path.join(out, f'{base}.{k:02d}.csv'), 'w').write('x' * sizes[k - 1])
            print(f'Log {k} of 3, start 00:0{k - 1}.000, end 00:0{k}.000, duration 00:0{k}.500')
    '''))
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    t = time.perf_counter()
    r = decode.decode(log, out, decoder=str(p))
    assert time.perf_counter() - t < 1.2  # three half-second sections side by side, not 1.5 s in a row
    assert [os.path.basename(c) for c in r.csv] == ['LOG00004.01.csv', 'LOG00004.03.csv']
    assert r.labels == ['duration 00:01.500', 'duration 00:03.500']


def hanging_decoder(tmp_path, hang=(2,)):
    """Decodes sections 1..3 at once each, hangs on the ones in hang (a damaged log: no output, all the CPU)."""
    p = tmp_path / 'hang_decode'
    p.write_text(textwrap.dedent(f'''\
        #!/usr/bin/env python3
        import os, sys, time
        args = sys.argv[1:]
        out = args[args.index('--output-dir') + 1]
        base = os.path.splitext(os.path.basename(args[-1]))[0]
        ks = [int(args[args.index('--index') + 1])] if '--index' in args else [1, 2, 3]
        for k in ks:
            if k in {list(hang)!r}:
                time.sleep(30)
            open(os.path.join(out, f'{{base}}.{{k:02d}}.csv'), 'w').write('x' * 5000)
            print(f'Log {{k}} of 3, start 00:0{{k - 1}}.000, end 00:0{{k}}.000, duration 00:0{{k}}.500')
    '''))
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return str(p)


def test_a_hung_section_is_left_out_and_named(tmp_path):
    # two damaged logs hung the decoder: the window waited 300 s and then showed nothing, no word why
    import time

    marker = b'H Product:Blackbox flight data recorder by Nicholas Sherlock\n'
    log = tmp_path / 'LOG00008.BFL'
    log.write_bytes((marker + b'x' * 50) * 3)
    out = tmp_path / 'out'
    out.mkdir()
    t = time.perf_counter()
    r = decode.decode(log, out, decoder=hanging_decoder(tmp_path), timeout=1)
    assert time.perf_counter() - t < 5
    assert [os.path.basename(c) for c in r.csv] == ['LOG00008.01.csv', 'LOG00008.03.csv'] and r.gave_up == [2]


def test_a_log_the_decoder_hangs_on_says_so(tmp_path):
    log = tmp_path / 'btfl_009.bbl'
    log.write_bytes(b'H x:1\n')
    with pytest.raises(TimeoutError, match='damaged'):
        decode.decode(log, tmp_path, decoder=hanging_decoder(tmp_path, hang=(1, 2, 3)), timeout=1)


def failing_decoder(tmp_path, fail=(2,)):
    """Decodes sections 1..3, crashes on the ones in fail after writing part of their CSV."""
    p = tmp_path / 'fail_decode'
    p.write_text(textwrap.dedent(f'''\
        #!/usr/bin/env python3
        import os, sys
        args = sys.argv[1:]
        out = args[args.index('--output-dir') + 1]
        base = os.path.splitext(os.path.basename(args[-1]))[0]
        ks = [int(args[args.index('--index') + 1])] if '--index' in args else [1, 2, 3]
        for k in ks:
            open(os.path.join(out, f'{{base}}.{{k:02d}}.csv'), 'w').write('x' * 5000)
            if k in {list(fail)!r}:
                print('Segmentation fault', file=sys.stderr)
                sys.exit(139)
            print(f'Log {{k}} of 3, start 00:0{{k - 1}}.000, end 00:0{{k}}.000, duration 00:0{{k}}.500')
    '''))
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    return str(p)


def test_a_section_the_decoder_fails_on_is_left_out_and_named(tmp_path):
    # the decoder crashing on one section took the whole log with it ("no flight could be read"), the sections it
    # had decoded too; one it hung on was already left out alone
    marker = b'H Product:Blackbox flight data recorder by Nicholas Sherlock\n'
    log = tmp_path / 'LOG00008.BFL'
    log.write_bytes((marker + b'x' * 50) * 3)
    out = tmp_path / 'out'
    out.mkdir()
    r = decode.decode(log, out, decoder=failing_decoder(tmp_path))
    assert [os.path.basename(c) for c in r.csv] == ['LOG00008.01.csv', 'LOG00008.03.csv'] and r.gave_up == [2]
    assert r.labels == ['duration 00:01.500', 'duration 00:03.500']
    assert sorted(os.listdir(out)) == ['LOG00008.01.csv', 'LOG00008.03.csv']  # what it wrote of section 2 is gone
    # on every section: as a log of one section it fails on, nothing read and its words kept
    r = decode.decode(log, out, decoder=failing_decoder(tmp_path, fail=(1, 2, 3)))
    assert r.csv == [] and 'Segmentation fault' in r.output


def test_inav_sections_decoded_side_by_side(tmp_path):
    # the INAV decoder takes --index too (it has no --output-dir: it writes beside a copy of the log); a log of
    # several sections went through it in one run, one section after another
    import time

    marker = b'H Product:Blackbox flight data recorder by Nicholas Sherlock\n'
    log = tmp_path / 'LOG00032.TXT'
    log.write_bytes((marker + b'H Firmware revision:INAV 7.1.0\n' + b'x' * 50) * 3)
    out = tmp_path / 'out'
    out.mkdir()
    p = tmp_path / 'inav_decode'
    p.write_text(textwrap.dedent('''\
        #!/usr/bin/env python3
        import os, sys, time
        args = sys.argv[1:]
        assert '--output-dir' not in args
        out, base = os.path.dirname(args[-1]), os.path.splitext(os.path.basename(args[-1]))[0]
        ks = [int(args[args.index('--index') + 1])] if '--index' in args else [1, 2, 3]
        for k in ks:
            time.sleep(0.5)
            open(os.path.join(out, f'{base}.{k:02d}.csv'), 'w').write('x' * 5000)
            open(os.path.join(out, f'{base}.{k:02d}.gps.csv'), 'w').write('junk')
            print(f'Log {k} of 3, start 00:0{k - 1}.000, end 00:0{k}.000, duration 00:0{k}.500')
    '''))
    p.chmod(p.stat().st_mode | stat.S_IEXEC)
    t = time.perf_counter()
    r = decode.decode(log, out, decoder=str(p), inav=True)
    assert time.perf_counter() - t < 1.2  # three half-second sections side by side, not 1.5 s in a row
    assert [os.path.basename(c) for c in r.csv] == ['LOG00032.01.csv', 'LOG00032.02.csv', 'LOG00032.03.csv']
    assert r.labels == ['duration 00:01.500', 'duration 00:02.500', 'duration 00:03.500']


def test_all_sections_small(tmp_path):
    log = tmp_path / 'LOG00004.BFL'
    log.write_bytes(b'H x:1\n')
    out = tmp_path / 'out'
    out.mkdir()
    assert decode.decode(log, out, decoder=fake_decoder(tmp_path, [10, 20])).csv == []


def test_decoder_failure(tmp_path):
    log = tmp_path / 'btfl_001.bbl'
    log.write_bytes(b'')
    bad = tmp_path / 'bad'
    bad.write_text('#!/bin/sh\necho broken >&2\nexit 3\n')
    bad.chmod(0o755)
    r = decode.decode(log, tmp_path, decoder=str(bad))
    assert r.csv == [] and 'broken' in r.output


def test_flights_know_their_place_in_the_log(tmp_path, monkeypatch):
    # the plant model numbers a log's flights 1, 2, ... (its flight_<k>), skipped sections included
    from pidscope import io
    from pidscope.io import flight

    monkeypatch.setattr(io._decode, 'decode', lambda *a, **k: decode.Decoded(csv=['x.01.csv', 'x.03.csv']))
    monkeypatch.setattr(io, 'read_flight', lambda c, log: flight.Flight(name=c))
    log = tmp_path / 'x.bbl'
    log.write_bytes(b'H x:1\n')
    assert [L.index for L in io.load_log(log)] == [1, 2]


def test_unsupported_extension(tmp_path):
    p = tmp_path / 'notes.log'
    p.write_bytes(b'2026-11-06 12:00 GPS fix\n')
    with pytest.raises(ValueError, match='not a blackbox log'):
        decode.decode(p, tmp_path)


def test_a_blackbox_log_under_another_extension(tmp_path):
    # GitHub attachments named .log (PR15957_gps_bench.log, test2_2026-11-06_full_dump.log): blackbox logs refused
    # for their extension alone; the header says what a file is
    log = tmp_path / 'PR15957_gps_bench.log'
    log.write_bytes(decode.LOG_START + b'H Data version:2\n')
    out = tmp_path / 'out'
    out.mkdir()
    r = decode.decode(log, out, decoder=fake_decoder(tmp_path, [5000]))
    assert [os.path.basename(c) for c in r.csv] == ['PR15957_gps_bench.01.csv']


def test_find_decoder_in_a_packaged_build(tmp_path, monkeypatch):
    # a frozen build carries the decoders in bin/ of its bundle; the environment still wins over them
    monkeypatch.delenv('PIDSCOPE_DECODER', raising=False)
    monkeypatch.delenv('PIDSCOPE_DECODER_INAV', raising=False)
    exe = '.exe' if os.name == 'nt' else ''
    (tmp_path / 'bin').mkdir()
    for name in ('blackbox_decode', 'blackbox_decode_INAV'):
        (tmp_path / 'bin' / (name + exe)).write_text('')
    monkeypatch.setattr(decode.sys, 'frozen', True, raising=False)
    monkeypatch.setattr(decode.sys, '_MEIPASS', str(tmp_path), raising=False)
    assert decode.find_decoder() == str(tmp_path / 'bin' / ('blackbox_decode' + exe))
    assert decode.find_decoder(inav=True) == str(tmp_path / 'bin' / ('blackbox_decode_INAV' + exe))
    monkeypatch.setenv('PIDSCOPE_DECODER', '/opt/bb')
    assert decode.find_decoder() == '/opt/bb'


def test_an_inav_log_is_told_by_a_firmware_line_far_into_its_header(tmp_path):
    # INAV 9 writes its firmware line 3.3-3.5 KB into the header, further with each version; only the first 4 KB
    # were looked at, and past them an INAV log would go to the Betaflight decoder
    from pidscope import io

    head = b'H Product:Blackbox flight data recorder by Nicholas Sherlock\n'
    for where in (100, 3900, 6000):
        log = tmp_path / f'LOG{where}.TXT'
        log.write_bytes(head + b'H x:' + b'1' * where + b'\nH Firmware revision:INAV 9.0.0 (abc) MATEKF405\n')
        assert io.is_inav(log), where
    bf = tmp_path / 'btfl.bbl'
    bf.write_bytes(head + b'H Firmware revision:Betaflight 4.5.0 (abc) STM32F405\n')
    assert not io.is_inav(bf)
