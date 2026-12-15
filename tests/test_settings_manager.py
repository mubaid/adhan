import json

import settings_manager as sm


def _isolate_settings(monkeypatch, tmp_path):
    target = tmp_path / 'settings.json'
    monkeypatch.setattr(sm, 'SETTINGS_JSON', str(target))
    monkeypatch.setattr(sm, 'SETTINGS_CSV', str(tmp_path / 'missing.csv'))
    return target


def _valid_settings():
    return {
        'latitude': 25.28255,
        'longitude': 55.3622,
        'timezone': 'Asia/Dubai',
        'method': 'Karachi',
        'asr_method': 'Hanafi',
        'volumes': {'fajr': 0, 'dhuhr': 300, 'surahbaqarah': 199},
        'audio_files': {
            'fajr': 'Adhan-fajr.mp3',
            'dhuhr': 'azaan-dua-new.mp3',
            'surahbaqarah': 'surahalbaqarah.mp3',
        },
        'enabled_prayers': ['dhuhr', 'surahbaqarah'],
        'time_offsets': {'fajr': 0, 'sunrise': -6, 'dhuhr': 3, 'asr': 3, 'maghrib': 3, 'isha': 1},
        'rotation': {'enabled': False, 'mode': 'daily', 'pools': {}},
        'surahbaqarah_time': '10:15',
    }


def test_legacy_settings_are_migrated_to_volumes(monkeypatch, tmp_path):
    target = _isolate_settings(monkeypatch, tmp_path)
    target.write_text(json.dumps({'azaan_volume': 300, 'fajr_volume': 0,
                                  'surahbaqarah_volume': 199}))
    settings = sm.load_settings()

    assert settings['schema_version'] == sm.SCHEMA_VERSION
    assert settings['volumes']['dhuhr'] == 300
    assert settings['volumes']['iftardua'] == 600
    assert settings['volumes']['surahbaqarah'] == 199
    assert settings['rotation']['mode'] == 'daily'


def test_save_settings_persists_and_syncs_legacy_keys(monkeypatch, tmp_path):
    target = _isolate_settings(monkeypatch, tmp_path)
    ok, errors = sm.save_settings(_valid_settings())

    assert ok, errors
    saved = json.loads(target.read_text())
    assert saved['volumes']['dhuhr'] == 300
    assert saved['azaan_volume'] == 300
    assert saved['fajr_volume'] == 0
    assert saved['surahbaqarah_volume'] == 199
    assert saved['schema_version'] == sm.SCHEMA_VERSION


def test_save_settings_rejects_audio_path_traversal(monkeypatch, tmp_path):
    _isolate_settings(monkeypatch, tmp_path)
    data = _valid_settings()
    data['audio_files']['dhuhr'] = '../../etc/passwd.mp3'
    ok, errors = sm.save_settings(data)

    assert not ok
    assert any('Invalid audio filename' in e for e in errors)


def test_save_settings_rejects_out_of_range_volume(monkeypatch, tmp_path):
    _isolate_settings(monkeypatch, tmp_path)
    data = _valid_settings()
    data['volumes']['dhuhr'] = 5000
    ok, errors = sm.save_settings(data)

    assert not ok
    assert any('Volume for dhuhr' in e for e in errors)


def test_iftardua_offset_defaults_and_validates(monkeypatch, tmp_path):
    target = _isolate_settings(monkeypatch, tmp_path)
    settings = sm.load_settings()
    assert settings['iftardua_offset'] == 9

    data = _valid_settings()
    data['iftardua_offset'] = 12
    ok, errors = sm.save_settings(data)
    assert ok, errors
    assert json.loads(target.read_text())['iftardua_offset'] == 12

    data['iftardua_offset'] = 61
    ok, errors = sm.save_settings(data)
    assert not ok
    assert any('Iftar Dua offset' in e for e in errors)


def test_rotation_requires_valid_files(monkeypatch, tmp_path):
    _isolate_settings(monkeypatch, tmp_path)
    data = _valid_settings()
    data['rotation'] = {'enabled': True, 'mode': 'daily',
                        'pools': {'dhuhr': ['azaan-dua-new.mp3', '../../bad.mp3']}}
    ok, errors = sm.save_settings(data)

    assert not ok
    assert any('Invalid audio filename in rotation' in e for e in errors)
