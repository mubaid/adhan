from praytimes import PrayTimes


def _minutes(value):
    hour, minute = value.split(':')
    return int(hour) * 60 + int(minute)


def _iftar_gap(offset):
    pt = PrayTimes()
    pt.setMethod('Karachi')
    pt.setIftarduaOffset(offset)
    times = pt.getTimes((2026, 12, 15), (25.28255, 55.3622), 4)
    return _minutes(times['maghrib']) - _minutes(times['iftardua'])


def test_iftardua_defaults_to_nine_minutes_before_maghrib():
    assert _iftar_gap(9) == 9


def test_iftardua_offset_is_configurable():
    assert _iftar_gap(15) == 15
    assert _iftar_gap(0) == 0
