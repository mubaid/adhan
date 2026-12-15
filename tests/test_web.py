import datetime
import io
import json

import settings_manager as sm
import web_server

SETTINGS = {
    'enabled_prayers': ['iftardua', 'maghrib', 'isha', 'fajr'],
    'audio_files': {'maghrib': 'azaan-new.mp3'},
    'volumes': {'maghrib': 300},
}


def test_find_next_prayer_uses_actual_times_not_list_order():
    now = datetime.datetime(2026, 12, 14, 17, 20)
    times = {'iftardua': '17:25', 'maghrib': '17:34', 'isha': '18:53', 'fajr': '05:00'}
    result = web_server.find_next_prayer(SETTINGS, times, now)

    assert result['key'] == 'iftardua'
    assert result['seconds_until'] == 5 * 60


def test_find_next_prayer_rolls_over_to_tomorrow():
    now = datetime.datetime(2026, 12, 14, 23, 50)
    times = {'iftardua': '17:25', 'maghrib': '17:34', 'isha': '18:53', 'fajr': '05:00'}
    tomorrow = {'iftardua': '17:25', 'maghrib': '17:34', 'isha': '18:53', 'fajr': '05:00'}
    result = web_server.find_next_prayer(SETTINGS, times, now, tomorrow)

    assert result['key'] == 'fajr'
    assert result['seconds_until'] == 5 * 3600 + 10 * 60


def test_export_returns_settings_attachment():
    client = web_server.app.test_client()
    response = client.get('/api/settings/export')

    assert response.status_code == 200
    assert 'attachment' in response.headers['Content-Disposition']
    assert 'schema_version' in json.loads(response.data)


def test_import_rejects_invalid_file(monkeypatch):
    monkeypatch.setattr(web_server, 'apply_cron_jobs', lambda settings: (True, 'ok'))
    client = web_server.app.test_client()
    response = client.post('/api/settings/import', data={
        'file': (io.BytesIO(b'{not json'), 'broken.json'),
    }, content_type='multipart/form-data')

    assert response.status_code == 400
    assert json.loads(response.data)['success'] is False


def _valid_payload():
    return {
        'latitude': 25.28255,
        'longitude': 55.3622,
        'timezone': 'Asia/Dubai',
        'method': 'Karachi',
        'asr_method': 'Hanafi',
        'volumes': {'dhuhr': 300},
        'audio_files': {'dhuhr': 'azaan-dua-new.mp3', 'maghrib': 'azaan-new.mp3'},
        'enabled_prayers': ['dhuhr', 'maghrib'],
        'time_offsets': {'fajr': 0, 'sunrise': -6, 'dhuhr': 3, 'asr': 3, 'maghrib': 3, 'isha': 1},
        'rotation': {
            'enabled': True,
            'mode': 'daily',
            'pools': {'dhuhr': ['azaan-dua-new.mp3', 'azaan-new.mp3']},
        },
        'surahbaqarah_time': '10:15',
    }


def test_settings_save_export_import_roundtrip(monkeypatch, tmp_path):
    target = tmp_path / 'settings.json'
    monkeypatch.setattr(sm, 'SETTINGS_JSON', str(target))
    monkeypatch.setattr(sm, 'SETTINGS_CSV', str(tmp_path / 'missing.csv'))
    applied = []
    monkeypatch.setattr(web_server, 'apply_cron_jobs',
                        lambda settings: (applied.append(settings) or (True, 'ok')))
    client = web_server.app.test_client()

    response = client.post('/api/settings', json=_valid_payload())
    assert response.status_code == 200
    saved = json.loads(target.read_text())
    assert saved['rotation']['enabled'] is True
    assert saved['rotation']['pools']['dhuhr'] == ['azaan-dua-new.mp3', 'azaan-new.mp3']

    exported = client.get('/api/settings/export')
    assert exported.status_code == 200
    target.unlink()

    imported = client.post('/api/settings/import', data={
        'file': (io.BytesIO(exported.data), 'adhan-settings.json'),
    }, content_type='multipart/form-data')
    assert imported.status_code == 200
    body = json.loads(imported.data)
    assert body['success'] is True and body['applied'] is True
    assert len(applied) == 1
    assert 'exported_at' not in json.loads(target.read_text())


def _fake_process(monkeypatch, tmp_path, web_server):
    class FakeProcess:
        pid = 4242

        def poll(self):
            return None

        def wait(self, timeout=None):
            return 0

        def terminate(self):
            self.terminated = True

    lock = tmp_path / 'play.lock'
    monkeypatch.setattr(web_server, 'PLAY_LOCK', str(lock))
    monkeypatch.setattr(web_server, '_play_process', FakeProcess())
    return lock


def test_stop_terminates_tracked_playback(monkeypatch, tmp_path):
    lock = _fake_process(monkeypatch, tmp_path, web_server)
    lock.write_text('4242')
    killed = []
    monkeypatch.setattr(web_server.os, 'killpg', lambda pid, sig: killed.append((pid, sig)))

    response = web_server.app.test_client().post('/api/stop')

    assert response.status_code == 200
    assert json.loads(response.data)['message'] == 'Playback stopped'
    assert killed == [(4242, web_server.signal.SIGTERM)]
    assert not lock.exists()
    assert web_server._play_process is None


def test_stop_says_nothing_playing_when_no_process(monkeypatch, tmp_path):
    lock = tmp_path / 'play.lock'
    monkeypatch.setattr(web_server, 'PLAY_LOCK', str(lock))
    monkeypatch.setattr(web_server, '_play_process', None)
    monkeypatch.setattr(web_server.subprocess, 'run', lambda *a, **k: type(
        'Result', (), {'returncode': 1})())

    response = web_server.app.test_client().post('/api/stop')

    assert response.status_code == 200
    assert json.loads(response.data)['message'] == 'Nothing is playing'


def test_stop_falls_back_to_lock_pid_after_restart(monkeypatch, tmp_path):
    lock = tmp_path / 'play.lock'
    lock.write_text('777')
    monkeypatch.setattr(web_server, 'PLAY_LOCK', str(lock))
    monkeypatch.setattr(web_server, '_play_process', None)
    killed = []
    monkeypatch.setattr(web_server.os, 'kill', lambda pid, sig: killed.append((pid, sig)))

    response = web_server.app.test_client().post('/api/stop')

    assert json.loads(response.data)['message'] == 'Playback stopped'
    assert killed == [(777, web_server.signal.SIGTERM)]
