import datetime

import playback


def test_select_audio_rotation_is_daily_and_deterministic():
    settings = {
        'audio_files': {'dhuhr': 'azaan-new.mp3'},
        'rotation': {
            'enabled': True,
            'mode': 'daily',
            'pools': {'dhuhr': ['azaan-dua-new.mp3', 'azaan-new.mp3']},
        },
    }
    first = playback.select_audio('dhuhr', settings, datetime.date(2026, 1, 1))
    same_day = playback.select_audio('dhuhr', settings, datetime.date(2026, 1, 1))
    next_day = playback.select_audio('dhuhr', settings, datetime.date(2026, 1, 2))

    assert first == same_day
    assert first in settings['rotation']['pools']['dhuhr']
    assert next_day in settings['rotation']['pools']['dhuhr']
    assert next_day != first


def test_select_audio_falls_back_when_rotation_disabled_or_empty():
    settings = {
        'audio_files': {'fajr': 'Adhan-fajr.mp3'},
        'rotation': {'enabled': False, 'pools': {'fajr': ['azaan-new.mp3']}},
    }
    assert playback.select_audio('fajr', settings) == 'Adhan-fajr.mp3'

    settings['rotation'] = {'enabled': True, 'pools': {'fajr': ['missing.mp3']}}
    assert playback.select_audio('fajr', settings) == 'Adhan-fajr.mp3'


def test_resolve_playback_prefers_volumes_and_keeps_legacy_fallback():
    settings = {
        'volumes': {'dhuhr': 321, 'iftardua': 150},
        'audio_files': {'dhuhr': 'azaan-new.mp3'},
        'azaan_volume': 300,
    }
    assert playback.resolve_playback('dhuhr', settings) == ('azaan-new.mp3', 321)
    assert playback.resolve_playback('iftardua', settings)[1] == 150

    legacy = {
        'audio_files': {'dhuhr': 'azaan-new.mp3', 'iftardua': 'iftardua.mp3'},
        'azaan_volume': 300,
        'fajr_volume': 0,
        'surahbaqarah_volume': 199,
    }
    assert playback.resolve_playback('dhuhr', legacy)[1] == 300
    assert playback.resolve_playback('iftardua', legacy)[1] == 600
    assert playback.resolve_playback('surahbaqarah', legacy)[1] == 199


def test_build_command_uses_repo_absolute_paths():
    settings = {'volumes': {'asr': 300}, 'audio_files': {'asr': 'azaan-new.mp3'}}
    command = playback.build_command('asr', settings)
    assert command.endswith('/playAzaan.sh /root/adhan/azaan-new.mp3 300')
