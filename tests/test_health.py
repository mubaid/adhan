import collections
import datetime
import subprocess

import health
import web_server

DiskUsage = collections.namedtuple('DiskUsage', 'total used free')


def _settings(**overrides):
    value = {
        'timezone': 'Asia/Dubai',
        'enabled_prayers': ['dhuhr', 'maghrib'],
        'audio_files': {'dhuhr': 'dhuhr.mp3'},
        'rotation': {'pools': {}},
    }
    value.update(overrides)
    return value


def _jobs(prefix='playAzaan.sh dhuhr 300'):
    return [
        {'command': prefix},
        {'command': 'playAzaan.sh maghrib 300'},
        {'command': 'python3 updateAzaanTimers.py'},
        {'command': 'truncate -s 0 adhan.log'},
    ]


def test_audio_files_check_reports_missing_and_empty(monkeypatch, tmp_path):
    monkeypatch.setattr(health, 'root_dir', str(tmp_path))
    (tmp_path / 'dhuhr.mp3').write_bytes(b'audio')
    (tmp_path / 'empty.mp3').write_bytes(b'')

    result = health.check_audio_files(_settings(
        audio_files={'dhuhr': 'dhuhr.mp3', 'maghrib': 'missing.mp3'},
        rotation={'pools': {'isha': ['empty.mp3']}},
    ))

    assert result['status'] == 'error'
    assert 'missing.mp3' in result['detail']
    assert 'empty.mp3' in result['detail']


def test_audio_files_check_accepts_present_files(monkeypatch, tmp_path):
    monkeypatch.setattr(health, 'root_dir', str(tmp_path))
    (tmp_path / 'dhuhr.mp3').write_bytes(b'audio')

    result = health.check_audio_files(_settings())

    assert result['status'] == 'ok'
    assert '1 file present' in result['detail']


def test_cron_check_accepts_expected_jobs():
    result = health.check_cron(_settings(), jobs=_jobs())

    assert result['status'] == 'ok'
    assert '4 tagged jobs' in result['detail']


def test_cron_check_errors_when_playback_job_missing():
    result = health.check_cron(_settings(), jobs=_jobs()[1:])

    assert result['status'] == 'error'
    assert 'playback jobs' in result['detail']


def test_last_run_is_ok_when_recent(monkeypatch, tmp_path):
    log = tmp_path / 'adhan.log'
    log.write_text('Script execution finished at: 2026-12-15 03:15:00.123\n')
    monkeypatch.setattr(health, 'LOG_PATH', str(log))

    result = health.check_last_run(datetime.datetime(2026, 12, 15, 8, 0))

    assert result['status'] == 'ok'
    assert '4.7 h ago' in result['detail']


def test_last_run_warns_when_stale(monkeypatch, tmp_path):
    log = tmp_path / 'adhan.log'
    log.write_text('Script execution finished at: 2026-12-15 03:15:00\n')
    monkeypatch.setattr(health, 'LOG_PATH', str(log))

    result = health.check_last_run(datetime.datetime(2026, 12, 17, 8, 0))

    assert result['status'] == 'warning'


def test_last_run_warns_when_log_has_no_completion(monkeypatch, tmp_path):
    log = tmp_path / 'adhan.log'
    log.write_text('[Play Now] nothing\n')
    monkeypatch.setattr(health, 'LOG_PATH', str(log))

    result = health.check_last_run(datetime.datetime(2026, 12, 15, 8, 0))

    assert result['status'] == 'warning'


def test_disk_thresholds(monkeypatch):
    monkeypatch.setattr(health.shutil, 'disk_usage',
                        lambda path: DiskUsage(100 * 1024 ** 3, 0, 5 * 1024 ** 3))
    assert health.check_disk()['status'] == 'warning'

    monkeypatch.setattr(health.shutil, 'disk_usage',
                        lambda path: DiskUsage(100 * 1024 ** 3, 0, 512 * 1024 ** 2))
    assert health.check_disk()['status'] == 'error'

    monkeypatch.setattr(health.shutil, 'disk_usage',
                        lambda path: DiskUsage(100 * 1024 ** 3, 0, 50 * 1024 ** 3))
    assert health.check_disk()['status'] == 'ok'


def test_log_size_thresholds(monkeypatch, tmp_path):
    log = tmp_path / 'adhan.log'
    monkeypatch.setattr(health, 'LOG_WARN_BYTES', 10)
    monkeypatch.setattr(health, 'LOG_ERROR_BYTES', 20)

    log.write_bytes(b'x' * 15)
    assert health.check_log(str(log))['status'] == 'warning'

    log.write_bytes(b'x' * 25)
    assert health.check_log(str(log))['status'] == 'error'


def _timedatectl(stdout, returncode=0):
    return subprocess.CompletedProcess([], returncode, stdout=stdout, stderr='')


def test_clock_errors_on_timezone_mismatch(monkeypatch):
    monkeypatch.setattr(health.subprocess, 'run', lambda *a, **k: _timedatectl(
        'NTPSynchronized=yes\nTimezone=Asia/Riyadh\n'))

    result = health.check_clock(_settings())

    assert result['status'] == 'error'
    assert 'does not match' in result['detail']


def test_clock_warns_when_ntp_is_not_synchronized(monkeypatch):
    monkeypatch.setattr(health.subprocess, 'run', lambda *a, **k: _timedatectl(
        'NTPSynchronized=no\nTimezone=Asia/Dubai\n'))

    result = health.check_clock(_settings())

    assert result['status'] == 'warning'


def test_audio_player_reports_version(monkeypatch):
    monkeypatch.setattr(health.shutil, 'which', lambda name: '/usr/bin/mpg321')
    monkeypatch.setattr(health.subprocess, 'run', lambda *a, **k: _timedatectl(
        'mpg321 version 0.3.2\n'))

    result = health.check_audio_player()

    assert result['status'] == 'ok'
    assert result['detail'] == 'mpg321 0.3.2'


def test_audio_player_errors_when_missing(monkeypatch):
    monkeypatch.setattr(health.shutil, 'which', lambda name: None)

    result = health.check_audio_player()

    assert result['status'] == 'error'


def test_summarize_uses_worst_status():
    checks = [{'status': 'ok'}, {'status': 'warning'}, {'status': 'warning'}]

    status, counts = health.summarize(checks)

    assert status == 'warning'
    assert counts == {'ok': 1, 'warning': 2, 'error': 0}


def test_health_api_returns_json(monkeypatch):
    report = {
        'status': 'ok',
        'checked_at': '2026-12-15T08:00:00+04:00',
        'summary': {'ok': 1, 'warning': 0, 'error': 0},
        'checks': [{'id': 'cron', 'label': 'Cron jobs', 'status': 'ok',
                    'detail': '4 tagged jobs'}],
    }
    monkeypatch.setattr(web_server.health, 'collect_health', lambda settings: report)

    response = web_server.app.test_client().get('/api/health')

    assert response.status_code == 200
    assert response.get_json()['checks'][0]['id'] == 'cron'


def test_health_partial_renders_card(monkeypatch):
    report = {
        'status': 'warning',
        'checked_at': '2026-12-15T08:00:00+04:00',
        'summary': {'ok': 0, 'warning': 1, 'error': 0},
        'checks': [{'id': 'disk', 'label': 'Disk space', 'status': 'warning',
                    'detail': '5 GB free'}],
    }
    monkeypatch.setattr(web_server.health, 'collect_health', lambda settings: report)

    response = web_server.app.test_client().get('/partials/health')

    assert response.status_code == 200
    assert b'id="health-card"' in response.data
    assert b'Disk space' in response.data
    assert b'1 warning' in response.data


def _fake_audio_device(tmp_path, state='RUNNING', pid=None, name=None):
    proc = tmp_path / 'proc'
    status = proc / 'asound' / 'card0' / 'pcm0p' / 'sub0' / 'status'
    status.parent.mkdir(parents=True)
    text = 'state: {}\n'.format(state)
    if pid is not None:
        text += 'owner_pid   : {}\n'.format(pid)
        (proc / str(pid)).mkdir()
        (proc / str(pid) / 'comm').write_text(name + '\n')
    status.write_text(text)
    return str(proc)


def test_audio_device_ok_when_available(tmp_path):
    proc = _fake_audio_device(tmp_path, state='closed')

    assert health.check_audio_device(proc)['status'] == 'ok'


def test_audio_device_ok_during_adhan_playback(tmp_path):
    proc = _fake_audio_device(tmp_path, pid=123, name='mpg321')

    result = health.check_audio_device(proc)

    assert result['status'] == 'ok'
    assert result['detail'] == 'In use by adhan playback'


def test_audio_device_errors_when_another_app_holds_it(tmp_path):
    proc = _fake_audio_device(tmp_path, pid=456, name='chromium')

    result = health.check_audio_device(proc)

    assert result['status'] == 'error'
    assert 'chromium (pid 456)' in result['detail']
