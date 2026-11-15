"""The filter simulator's CLI in the names of the log's own Betaflight release: before 4.3 the lowpasses, the RPM
filter and the number of dynamic notches had other names, and Copy CLI wrote 4.3's to a 4.2 quad, which knows none
of them."""
from pidscope.core import bf_names, filtersim

LOG = dict(fs=8000, gyro_lpf1=(1, 250), gyro_lpf1_max=500, gyro_lpf2=(1, 500), dterm_lpf1=(1, 75),
           dterm_lpf1_max=150, dterm_lpf2=(1, 150), gyro_notch1=(0, 0), gyro_notch2=(0, 0), dterm_notch=(0, 0),
           rpm_base=200.0, rpm_harmonics=3, rpm_q=500, rpm_min=100, motors=4, pid_denom=2, dyn_count=1, dyn_q=300,
           dyn_min=150, dyn_max=600)


def test_the_release_of_a_log():
    assert bf_names.release('Betaflight 4.2.9 (a62b4ed) STM32F7X2') == '4.2.0'
    assert bf_names.release('Betaflight 4.1.7 (x) STM32F405') == '4.0.0'  # 4.1 names as 4.0's
    assert bf_names.release('Betaflight 2026.6.2 (e0b7bb01b) STM32F411') == '4.3.0'
    assert bf_names.release('Betaflight 3.2.0 (x) STM32F303') == '3.5.0'  # the oldest the table has
    assert bf_names.release('INAV 7.0.0 (x) STM32F405') is None and bf_names.release(None) is None


def test_the_cli_in_the_log_release_names():
    s = dict(LOG, gyro_lpf1=(1, 200), gyro_lpf1_max=0, rpm_q=1000, rpm_min=150, dyn_count=2, dyn_max=700)
    lines = filtersim.cli(s, base=LOG, release='4.2.0').split('\n')
    assert 'set gyro_lowpass_hz = 200' in lines and 'set dyn_lpf_gyro_min_hz = 0' in lines
    assert 'set gyro_lowpass_type = PT1' not in lines  # as the log has it: not written (only the changes)
    assert 'set gyro_rpm_notch_q = 1000' in lines and 'set gyro_rpm_notch_min = 150' in lines
    assert 'set dyn_notch_width_percent = 8' in lines and 'set dyn_notch_max_hz = 700' in lines
    assert not [x for x in lines if 'simplified' in x or 'gyro_lpf' in x or 'dyn_notch_count' in x]
    # 4.0 and 4.1 set the notch's range by dyn_notch_range, no maximum in Hz: said, not set
    assert '# not in Betaflight 4.0: set dyn_notch_max_hz = 700' in filtersim.cli(s, base=LOG, release='4.0.0')
    # 4.3 and later, or not Betaflight: as before; a name the table does not know (an advice's) as it is
    assert filtersim.cli(s, base=LOG, release='4.3.0') == filtersim.cli(s, base=LOG)
    assert 'set motor_poles = 12' in filtersim.cli(s, base=LOG, extra={'motor_poles': 12}, release='4.2.0')


def test_an_advice_in_older_names_applied_to_the_simulator():
    # the advisor writes a 4.2 log's 'set' in 4.2's names: Apply took none of them into the simulator
    a, rest = filtersim.apply_set(LOG, {'gyro_lowpass_hz': 0, 'dyn_lpf_gyro_min_hz': 0})
    assert a['gyro_lpf1'] == (0, 0) and a['gyro_lpf1_max'] == 0 and rest == {}
    a, rest = filtersim.apply_set(LOG, {'gyro_rpm_notch_min': 150, 'gyro_rpm_notch_q': 800,
                                        'dyn_notch_width_percent': 0, 'dterm_lowpass_hz': 90})
    assert (a['rpm_min'], a['rpm_q'], a['dyn_count']) == (150, 800, 1) and rest == {}
    assert filtersim.apply_set(LOG, {'dyn_notch_width_percent': 8})[0]['dyn_count'] == 2
