"""The log header: the "H" lines PIDscope reads per section (PSimport), the firmware version (PSparseBFversion), the
debug-mode positions (PSdebugModeIndices) and the high-resolution scale (PSapplyHighRes)."""
import numpy as np
import pytest

from pidscope.io import header


def two_section_log(tmp_path):
    def section(fw, roll):
        return (b'H Product:Blackbox flight data recorder by Nicholas Sherlock\n'
                b'H Data version:2\n'
                b'H Firmware revision:' + fw + b'\n'
                b'H Log start datetime:2026-11-05T21:00:00.000+00:00\n'
                b'H rollPID:' + roll + b'\n'
                b'H d_max:30,32,0\n'
                b'H debug_mode:96\n'
                b'H looptime:125\n'
                b'I\x00\x01\xff binary frames\n\x02\x03')
    p = tmp_path / 'btfl_001.bbl'
    p.write_bytes(section(b'Betaflight 2026.6.2 (8b4e2b2) STM32F7X2', b'45,80,30')
                  + section(b'Betaflight 2026.6.2 (8b4e2b2) STM32F7X2', b'23,29,24'))
    return p


def test_setup_info_per_section(tmp_path):
    log = two_section_log(tmp_path)
    s1 = header.setup_info(log, 1)
    s2 = header.setup_info(log, 2)
    assert ('rollPID', '45,80,30') in s1
    assert ('rollPID', '23,29,24') in s2
    # the section starts at "Firmware revision" and ends at the first end marker found (debug_mode here):
    # Product and Data version come before it, looptime after it
    keys = [k for k, _ in s1]
    assert keys[0] == 'Firmware revision' and keys[-1] == 'debug_mode'
    # a value with colons of its own is read whole (PSimport dropped such a line)
    assert ('Log start datetime', '2026-11-05T21:00:00.000+00:00') in s1


def test_a_section_whose_header_was_cut_short_keeps_the_others_in_place(tmp_path):
    # pink75's btfl_047.bbl: sections 8 and 11 of 14 end their header before any end marker; paired in order, every
    # later section read the header of another and the last two none ("asked for log section 13 but ... holds 12")
    def section(roll, cut=False):
        head = (b'H Product:Blackbox flight data recorder by Nicholas Sherlock\n'
                b'H Firmware revision:Betaflight 4.5.0 (8b4e2b2) STM32F405\n'
                b'H rollPID:' + roll + b'\n')
        return head + (b'' if cut else b'H debug_mode:6\nH looptime:125\n') + b'I\x00\x01 frames\n'

    p = tmp_path / 'btfl_047.bbl'
    p.write_bytes(section(b'1,1,1') + section(b'2,2,2', cut=True) + section(b'3,3,3') + section(b'4,4,4'))
    for k in range(1, 5):
        assert ('rollPID', f'{k},{k},{k}') == header.setup_info(p, k)[1], k
    assert [key for key, _ in header.setup_info(p, 3)][-1] == 'debug_mode'  # Octave's end where there is one
    # a header without an end marker ends where its "H " lines do: frames that happen to start "H " with one colon
    # (1138 such "keys" in an old Cleanflight log's second section) are not header
    q = tmp_path / 'LOG00570.TXT'
    q.write_bytes(section(b'1,1,1', cut=True) + b'H junk:frame bytes\n' + section(b'2,2,2', cut=True)
                  + b'H more:junk\n')
    assert [k for k, _ in header.setup_info(q, 1)] == ['Firmware revision', 'rollPID']
    assert [k for k, _ in header.setup_info(q, 2)] == ['Firmware revision', 'rollPID']


def test_sections_numbered_as_the_decoder_numbers_them(tmp_path):
    # a public 2026.12 log: its second session stops 2 KB into the header, before any firmware line, and its marker
    # follows frame bytes on their line. The decoder counts every "H Product" line end as a session (3); the header
    # counted the firmware lines (2), so the decoder's third session asked for header 3 ("holds 2"): no flight read
    marker = b'H Product:Blackbox flight data recorder by Nicholas Sherlock\n'

    def head(roll):
        return marker + b'H Data version:2\nH Firmware revision:Betaflight 2026.12.0-alpha (92d5ac18f) STM32F411\n' \
            + b'H rollPID:' + roll + b'\nH debug_mode:6\nH looptime:125\n'

    p = tmp_path / 'ff-test-PR15874.bbl'
    p.write_bytes(head(b'1,1,1') + b'I\x00\x01 frames\x07\xfe' + marker + b'H Data version:2\nH I interval:32\n'
                  + b'\xff' * 40 + head(b'3,3,3') + b'I\x00 frames\n')
    assert header.setup_info(p, 1)[1] == ('rollPID', '1,1,1')
    assert header.setup_info(p, 2) == []  # cut before its firmware line
    assert header.setup_info(p, 3)[1] == ('rollPID', '3,3,3')


def test_a_log_read_once_for_all_its_sections(tmp_path, monkeypatch):
    # each section read the whole log again: 0.56 s a time for a 30 MB three-flight log
    log = two_section_log(tmp_path)
    reads = []
    real = header._lines
    monkeypatch.setattr(header, '_lines', lambda p: reads.append(p) or real(p))
    assert ('rollPID', '45,80,30') in header.setup_info(log, 1)
    assert ('rollPID', '23,29,24') in header.setup_info(log, 2)
    assert len(reads) == 1
    log.write_bytes(log.read_bytes().replace(b'45,80,30', b'46,80,30'))  # the file changed: read again
    assert ('rollPID', '46,80,30') in header.setup_info(log, 1)
    # the sections' CSVs are read side by side: the threads asking at once read the log once between them
    from concurrent.futures import ThreadPoolExecutor

    log.write_bytes(log.read_bytes().replace(b'46,80,30', b'47,80,30'))
    reads.clear()
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda k: header.setup_info(log, k), [1, 2, 1, 2]))
    assert len(reads) == 1


def test_repeated_colons_count_as_one(tmp_path):
    # INAV writes "H Craft name::WTD"; Octave's strsplit collapses repeated delimiters, so it is a pair
    p = tmp_path / 'LOG00009.TXT'
    p.write_bytes(b'H Firmware revision:INAV 4.0.0 (x) F4\nH Craft name::WTD\nH looptime:500\n')
    assert ('Craft name', 'WTD') in header.setup_info(p, 1)


def test_a_value_with_colons_is_read(tmp_path):
    # Octave kept a line only with one run of colons: the build date and the log's start time were dropped, so a
    # master 4.6.0 build of a commit not on master (a fork's) never got its debug table by its date
    p = tmp_path / 'btfl_001.bbl'
    p.write_bytes(b'H Product:Blackbox flight data recorder by Nicholas Sherlock\n'
                  b'H Firmware revision:Betaflight 4.6.0 (0123abcde) STM32F405\n'
                  b'H Firmware date:Nov 15 2024 10:00:00\nH Log start datetime:2024-11-16T12:30:00.000+01:00\n'
                  b'H Craft name::WTD\nH looptime:125\n')
    si = header.setup_info(p, 1)
    assert ('Firmware date', 'Nov 15 2024 10:00:00') in si
    assert ('Log start datetime', '2024-11-16T12:30:00.000+01:00') in si and ('Craft name', 'WTD') in si
    from pidscope.io import flight
    from test_io_flight import bf_table

    L = flight.ready(bf_table(), si, name='btfl_001.01.csv')
    assert L.debug_idx['DSHOT_RPM_TELEMETRY'] == 44  # the 954cc1da3 table, by the build's date


def test_section_number_from_csv_name():
    assert header.section_of('/x/btfl_001.02.csv') == 2
    assert header.section_of('LOG00003.01.csv') == 1
    with pytest.raises(ValueError):
        header.section_of('/x/btfl_001.02.gps.csv')


def test_section_out_of_range(tmp_path):
    with pytest.raises(ValueError):
        header.setup_info(two_section_log(tmp_path), 3)


@pytest.mark.parametrize('rev, typ, ver', [
    ('Betaflight 2026.6.2 (8b4e2b2) STM32F7X2', 'Betaflight', (2026, 6)),
    ('Betaflight 4.5.0 (c155f5830) STM32F405', 'Betaflight', (4, 5)),
    ('INAV 7.1.2 (40d6db6e) MATEKF405', 'INAV', (7, 1)),
    ('EmuFlight 0.4.1 (1a2b3c) STM32F7X2', 'EmuFlight', (0, 4)),
])
def test_firmware_version(rev, typ, ver):
    assert header.firmware_version([('Firmware revision', rev)]) == (typ, *ver)


def test_firmware_type_line_wins():
    si = [('Firmware type', 'KISS'), ('Firmware revision', 'KISSFC 2.0.0 F7')]
    assert header.firmware_version(si) == ('KISS', 2, 0)


def test_no_firmware_line():
    assert header.firmware_version([('rollPID', '1,2,3')]) == ('Unknown', 0, 0)


def test_debug_mode_indices():
    bf26 = header.debug_mode_indices('Betaflight', 2026, 6)
    assert bf26['CHIRP'] == 96 and bf26['GYRO_SCALED'] == -1 and bf26['FFT_FREQ'] == 16
    assert header.debug_mode_indices('Betaflight', 2025, 12)['CHIRP'] == 97
    bf40 = header.debug_mode_indices('Betaflight', 4, 0)
    assert bf40['RPM_FILTER'] == 48 and bf40['FEEDFORWARD'] == -1
    assert header.debug_mode_indices('Betaflight', 4, 2)['RPM_FILTER'] == 46


MODES = ('GYRO_FILTERED', 'GYRO_SCALED', 'RC_INTERPOLATION', 'FFT_FREQ', 'DSHOT_RPM_TELEMETRY', 'RPM_FILTER',
         'FEEDFORWARD', 'CHIRP')


def test_debug_modes_of_every_firmware():
    # Betaflight 4.3-4.5's table read every other firmware and version (gap 10): INAV 7's debug_mode 6 (VIBE) taken as
    # the prefiltered gyro, EmuFlight's 45/46 (ANGLE, HORIZON) as motor RPM; positions from each one's debug.h
    m = header.debug_mode_indices
    # Betaflight 3.x: the unfiltered gyro in mode 3 (3.1), 8 (3.2), 6 (3.3-3.5); its final filtered gyro from 3.4
    assert (m('Betaflight', 3, 1)['GYRO_SCALED'], m('Betaflight', 3, 1)['GYRO_FILTERED']) == (3, -1)
    assert (m('Betaflight', 3, 2)['GYRO_SCALED'], m('Betaflight', 3, 2)['FFT_FREQ']) == (8, 21)
    assert (m('Betaflight', 3, 3)['GYRO_SCALED'], m('Betaflight', 3, 3)['GYRO_FILTERED']) == (6, -1)
    b35 = m('Betaflight', 3, 5)
    assert (b35['GYRO_FILTERED'], b35['RPM_FILTER'], b35['FEEDFORWARD']) == (3, -1, -1)
    # INAV 2.6-5.1: GYRO 1, RPM_FREQ 16 (each motor's Hz), DYNAMIC_FILTER_FREQUENCY 19; 6.0 on none of them
    i5 = m('INAV', 5, 1)
    assert (i5['GYRO_SCALED'], i5['RPM_FILTER'], i5['FFT_FREQ'], i5['GYRO_FILTERED']) == (1, 16, 19, -1)
    assert all(m('INAV', 7, 0)[k] == -1 for k in MODES)
    # before 2.6 the 3.0 table read 2.0's debug_mode 16 as each motor's Hz: RPM_FREQ came in 2.4 at 17, the notch
    # centres in 2.5 at 20; 1.x-2.2 have neither (2.3's own FFT_FREQ, 24, is not read: no log to check it on)
    assert [(m('INAV', a, b)['RPM_FILTER'], m('INAV', a, b)['FFT_FREQ']) for a, b in
            ((1, 7), (2, 0), (2, 3), (2, 4), (2, 5), (2, 6))] == [(-1, -1)] * 3 + [(17, -1), (17, 20), (16, 19)]
    assert all(m('INAV', a, b)['GYRO_SCALED'] == 1 for a, b in ((1, 7), (2, 1), (2, 5), (4, 0)))
    # each axis's one notch centre in debug 0..2 until 4.0, roll's three peaks from 4.1
    assert [m('INAV', a, b)['FFT_AXES'] for a, b in ((2, 5), (4, 0), (4, 1), (5, 1))] == [True, True, False, False]
    assert m('Betaflight', 4, 5)['FFT_AXES'] is False
    # EmuFlight: no RPM modes; Rotorflight: the notch centres in 17 in tenths of a Hz, its RPM_FILTER one notch's
    e, r = m('EmuFlight', 0, 4), m('Rotorflight', 4, 5)
    assert (e['RPM_FILTER'], e['DSHOT_RPM_TELEMETRY'], e['FFT_FREQ'], e['GYRO_SCALED']) == (-1, -1, 17, 6)
    assert (r['FFT_FREQ'], r['FFT_SCALE'], r['RPM_FILTER'], r['DSHOT_RPM_TELEMETRY']) == (17, 0.1, -1, 45)
    # Betaflight master builds that say 4.6.0: four tables by their commit (GYRO_SCALED out at 954cc1da3,
    # OPTICALFLOW in at d244239f3, CHIRP at 899ce6731), the notch centres from debug 1 from 1fb73b36f
    rev = lambda h: f'Betaflight 4.6.0 ({h}) STM32F405'  # noqa: E731
    s0 = m('Betaflight', 4, 6, rev('59c93bad6'))
    assert {k: s0[k] for k in MODES} == {k: m('Betaflight', 4, 5)[k] for k in MODES} and s0['FFT_FIRST'] == 0
    s3 = m('Betaflight', 4, 6, rev('954cc1da3'))
    assert [s3[k] for k in MODES] == [3, -1, 6, 16, 44, 45, 58, -1] and s3['FFT_FIRST'] == 1
    assert [m('Betaflight', 4, 6, rev('d244239f3'))[k] for k in MODES] == [3, -1, 6, 16, 45, 46, 59, -1]
    assert m('Betaflight', 4, 6, rev('7edf0ccbf'))['CHIRP'] == 97  # bf-issue-14590's LOG00001
    # a commit not on master (a fork's): by the build's date, which no change it holds can be after
    assert m('Betaflight', 4, 6, rev('0123abcde'), 'Nov 15 2024 10:00:00')['DSHOT_RPM_TELEMETRY'] == 44
    assert m('Betaflight', 4, 5)['FFT_FIRST'] == 0 and m('Betaflight', 2025, 12)['FFT_FIRST'] == 1


def test_a_build_date_read_whatever_the_locale(monkeypatch):
    # the window's Qt sets the user's locale, where strptime's %b wants "lis", not "Nov": every date failed and a fork's
    # 4.6.0 build got the first table (the full test run, its Qt tests first, caught it)
    import locale

    try:
        locale.setlocale(locale.LC_TIME, 'pl_PL.UTF-8')
    except locale.Error:
        pytest.skip('no Polish locale here')
    try:
        idx = header.debug_mode_indices('Betaflight', 4, 6, 'Betaflight 4.6.0 (0123abcde) X', 'Nov  5 2024 10:00:00')
        assert idx['DSHOT_RPM_TELEMETRY'] == 44
    finally:
        locale.setlocale(locale.LC_TIME, 'C')


def test_high_resolution_scale():
    T = {n: np.array([10.0, 20.0]) for n in
         ('gyroADC_0_', 'gyroUnfilt_2_', 'rcCommand_3_', 'setpoint_2_', 'setpoint_3_', 'axisP_0_')}
    out = header.apply_high_res(dict(T), [('blackbox_high_resolution', '1')])
    for n in ('gyroADC_0_', 'gyroUnfilt_2_', 'rcCommand_3_', 'setpoint_2_'):
        assert np.array_equal(out[n], [1.0, 2.0]), n
    # setpoint[3] is the mixer throttle, written unscaled
    for n in ('setpoint_3_', 'axisP_0_'):
        assert np.array_equal(out[n], [10.0, 20.0]), n
    assert header.apply_high_res(dict(T), [('blackbox_high_resolution', '0')]) == T


def test_setups_compared_line_by_line():
    # PSdispSetupInfo: the logs' header lines side by side, keys renamed between versions on one row
    a = [('Firmware revision', 'Betaflight 4.4.3'), ('gyro_lowpass_hz', '250'), ('d_min', '30,32,0'),
         ('rollPID', '45,80,30'), ('only_a', '1')]
    b = [('Firmware revision', 'Betaflight 2025.12.1'), ('gyro_lpf1_static_hz', '250'), ('d_max', '30,34,0'),
         ('rollPID', ' 45,80,30 '), ('only_b', '2')]
    rows = header.compare_setups([a, b])
    by = {r[0]: r for r in rows}
    assert [r[0] for r in rows] == ['Firmware revision', 'gyro_lowpass_hz', 'd_min', 'rollPID', 'only_a', 'only_b']
    assert by['gyro_lowpass_hz'][1:] == (['250', '250'], False)  # renamed, same value
    assert by['d_min'][1:] == (['30,32,0', '30,34,0'], True)
    assert by['rollPID'][2] is False  # spaces around a value are no difference
    assert by['only_a'][1:] == (['1', None], True) and by['only_b'][1:] == ([None, '2'], True)
    assert header.compare_setups([a])[1] == ('gyro_lowpass_hz', ['250'], False)
