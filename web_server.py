#!/usr/bin/env python3

import datetime
import json
import os
import signal
import subprocess
import sys
from os.path import dirname, abspath, join as pathjoin

root_dir = dirname(abspath(__file__))
sys.path.insert(0, pathjoin(root_dir, 'crontab'))
sys.path.insert(0, root_dir)

from flask import Flask, Response, render_template, request, jsonify
from praytimes import PrayTimes
from crontab import CronTab
from settings_manager import (
    load_settings, save_settings, get_available_audio_files,
    get_timezone_offset, VALID_PRAYERS,
)
import health
import playback

app = Flask(__name__)
JOB_COMMENT = 'rpiAdhanClockJob'
APP_VERSION = '2'
PLAY_LOCK = pathjoin(root_dir, '.play.lock')
_play_process = None

PRAYER_KEYS = ['imsak', 'fajr', 'dahwaekubra', 'dhuhr', 'asr', 'maghrib', 'iftardua', 'isha']
PRAYER_LABELS = {
    'imsak': 'Imsak', 'fajr': 'Fajr', 'dahwaekubra': 'Dahwa Ekubra',
    'dhuhr': 'Dhuhr', 'asr': 'Asr', 'maghrib': 'Maghrib',
    'iftardua': 'Iftar Dua', 'isha': 'Isha',
}


@app.context_processor
def inject_app_version():
    return {'app_version': APP_VERSION}


def calculate_times(settings, date=None):
    """Calculate prayer times for a given date using current settings."""
    pt = PrayTimes()
    pt.setMethod(settings['method'])
    pt.adjust({'asr': settings.get('asr_method', 'Hanafi')})
    pt.setIftarduaOffset(settings.get('iftardua_offset', 9))
    pt.tune(settings.get('time_offsets', {'fajr': 0, 'sunrise': -6, 'dhuhr': 3, 'asr': 3, 'maghrib': 3, 'isha': 0}))

    if date is None:
        date = datetime.datetime.now()

    # Use timezone from settings if available, otherwise fallback to system timezone
    timezone_name = settings.get('timezone', 'UTC')
    utc_offset, is_dst = get_timezone_offset(timezone_name, date)

    lat = settings.get('latitude')
    lng = settings.get('longitude')
    if lat is None or lng is None:
        return None

    times = pt.getTimes((date.year, date.month, date.day), (lat, lng), utc_offset, is_dst)
    return times


def build_cron_command(prayer, settings):
    """Build the playAzaan.sh command for a given prayer."""
    return playback.build_command(prayer, settings)


def find_next_prayer(settings, times, now, tomorrow_times=None):
    """Return the next enabled prayer after ``now``, sorted by actual time."""
    enabled = settings.get('enabled_prayers', [])

    def candidates(times_map, base_date):
        found = []
        for key in PRAYER_KEYS:
            if key not in enabled:
                continue
            t = (times_map or {}).get(key)
            if not t or t == '--:--':
                continue
            try:
                h, m = map(int, t.split(':'))
            except ValueError:
                continue
            when = base_date.replace(hour=h, minute=m, second=0, microsecond=0)
            if when > now:
                found.append((when, key, t))
        return found

    found = candidates(times, now)
    if not found and tomorrow_times:
        found += candidates(tomorrow_times, now + datetime.timedelta(days=1))
    if not found:
        return None
    when, key, t = min(found)
    return {
        'key': key,
        'label': PRAYER_LABELS.get(key, key),
        'time': t,
        'seconds_until': int((when - now).total_seconds()),
    }


def apply_cron_jobs(settings):
    """Regenerate all cron jobs from settings. Returns (success, message)."""
    lat = settings.get('latitude')
    lng = settings.get('longitude')
    if lat is None or lng is None:
        return False, 'Latitude and longitude must be configured before applying.'

    times = calculate_times(settings)
    if times is None:
        return False, 'Could not calculate prayer times. Check your location settings.'

    try:
        system_cron = CronTab(user='root')
        system_cron.remove_all(comment=JOB_COMMENT)

        enabled_prayers = settings.get('enabled_prayers', [])

        # Prayer time keys that map to calculated times
        prayer_time_keys = {
            'fajr': 'fajr',
            'imsak': 'imsak',
            'dahwaekubra': 'dahwaekubra',
            'dhuhr': 'dhuhr',
            'asr': 'asr',
            'maghrib': 'maghrib',
            'iftardua': 'iftardua',
            'isha': 'isha',
        }

        for prayer in enabled_prayers:
            if prayer == 'surahbaqarah':
                # Use configurable time from settings
                prayer_time = settings.get('surahbaqarah_time', '10:15')
            elif prayer in prayer_time_keys:
                prayer_time = times.get(prayer_time_keys[prayer])
            else:
                continue

            if not prayer_time:
                continue

            command = build_cron_command(prayer, settings)
            job = system_cron.new(command=command, comment=JOB_COMMENT)
            parts = prayer_time.split(':')
            job.hour.on(int(parts[0]))
            job.minute.on(int(parts[1]))

        # Daily self-update at 3:15 AM
        update_cmd = '{}/updateAzaanTimers.py >> {}/adhan.log 2>&1'.format(root_dir, root_dir)
        update_job = system_cron.new(command=update_cmd, comment=JOB_COMMENT)
        update_job.hour.on(3)
        update_job.minute.on(15)

        # Monthly log truncation
        clear_cmd = 'truncate -s 0 {}/adhan.log 2>&1'.format(root_dir)
        clear_job = system_cron.new(command=clear_cmd, comment=JOB_COMMENT)
        clear_job.day.on(1)
        clear_job.hour.on(0)
        clear_job.minute.on(0)

        system_cron.write_to_user(user='root')
        return True, 'Cron jobs applied successfully.'

    except PermissionError:
        return False, 'Permission denied. Run the server as root to manage cron jobs.'
    except Exception as e:
        return False, 'Failed to apply cron jobs: {}'.format(str(e))


# --- Page Routes ---

@app.route('/')
def dashboard():
    settings = load_settings()
    times = calculate_times(settings)
    now = datetime.datetime.now()

    prayer_list = []
    if times:
        for key in PRAYER_KEYS:
            t = times.get(key, '--:--')
            is_enabled = key in settings.get('enabled_prayers', [])
            prayer_list.append({
                'key': key,
                'label': PRAYER_LABELS.get(key, key),
                'time': t,
                'enabled': is_enabled,
                'audio': playback.select_audio(key, settings),
            })

    tomorrow_times = calculate_times(settings, now + datetime.timedelta(days=1))
    next_info = find_next_prayer(settings, times, now, tomorrow_times) if times else None
    next_prayer = next_info['key'] if next_info else None

    configured = settings.get('latitude') is not None and settings.get('longitude') is not None

    return render_template('dashboard.html',
                           settings=settings,
                           prayer_list=prayer_list,
                           next_prayer=next_prayer,
                           next_info=next_info,
                           configured=configured,
                           health=health.collect_health(settings),
                           now=now)


@app.route('/settings')
def settings_page():
    settings = load_settings()
    audio_files = get_available_audio_files()
    return render_template('settings.html',
                           settings=settings,
                           audio_files=audio_files)


@app.route('/schedule')
def schedule_page():
    try:
        system_cron = CronTab(user='root')
        jobs = []
        for job in system_cron:
            if job.comment == JOB_COMMENT:
                jobs.append({
                    'command': str(job.command),
                    'schedule': str(job.slices),
                    'comment': job.comment,
                })
    except Exception:
        jobs = []
    return render_template('schedule.html', jobs=jobs)


@app.route('/logs')
def logs_page():
    log_path = pathjoin(root_dir, 'adhan.log')
    lines = []
    try:
        with open(log_path, 'rt') as f:
            lines = f.readlines()[-100:]
    except FileNotFoundError:
        pass
    return render_template('logs.html', log_lines=lines)


@app.route('/sw')
def service_worker():
    # Not /sw.js: the Nginx Proxy Manager JS asset rule strips Cache-Control
    # and caches .js files for 30 minutes.
    path = pathjoin(root_dir, 'static', 'js', 'sw.js')
    try:
        with open(path, 'rt') as f:
            body = f.read()
    except FileNotFoundError:
        return Response('', status=404, mimetype='text/plain')
    resp = Response(body, mimetype='application/javascript')
    resp.headers['Cache-Control'] = 'no-cache'
    resp.headers['Service-Worker-Allowed'] = '/'
    return resp


# --- API Routes ---

@app.route('/api/settings', methods=['GET'])
def api_get_settings():
    settings = load_settings()
    return jsonify(settings)


@app.route('/api/settings', methods=['POST'])
def api_save_settings():
    if request.is_json:
        data = request.get_json()
    else:
        data = parse_form_data(request.form)
    success, errors = save_settings(data)
    if success:
        return jsonify({'success': True})
    else:
        return jsonify({'success': False, 'errors': errors}), 400


def parse_form_data(form):
    """Parse form-encoded data into settings dict."""
    data = {}
    # Simple numeric/string fields
    for field in ['latitude', 'longitude', 'timezone', 'method', 'asr_method',
                  'surahbaqarah_time', 'iftardua_offset']:
        val = form.get(field)
        if val:
            data[field] = val
    volumes = {}
    for prayer in VALID_PRAYERS:
        val = form.get('volume_' + prayer)
        if val is not None:
            try:
                volumes[prayer] = int(val)
            except ValueError:
                volumes[prayer] = val
    if volumes:
        data['volumes'] = volumes
    for field in ['fajr_volume', 'azaan_volume', 'surahbaqarah_volume']:
        val = form.get(field)
        if val is not None:
            try:
                data[field] = int(val)
            except ValueError:
                pass
    # Enabled prayers (repeated key)
    data['enabled_prayers'] = form.getlist('enabled_prayers')
    # Time offsets from offset_* keys
    offsets = {}
    for key in ['fajr', 'sunrise', 'dhuhr', 'asr', 'maghrib', 'isha']:
        val = form.get('offset_' + key)
        if val is not None:
            try:
                offsets[key] = int(val)
            except ValueError:
                offsets[key] = 0
    data['time_offsets'] = offsets
    # Audio files from audio_* keys
    audio = {}
    for key in form:
        if key.startswith('audio_'):
            prayer = key[6:]
            audio[prayer] = form[key]
    if audio:
        data['audio_files'] = audio
    pools = {}
    for key in form:
        if key.startswith('rotation_') and key != 'rotation_enabled':
            prayer = key[9:]
            files = [f for f in form.getlist(key) if f]
            if files:
                pools[prayer] = files
    data['rotation'] = {
        'enabled': bool(form.get('rotation_enabled')),
        'mode': 'daily',
        'pools': pools,
    }
    return data


@app.route('/api/times', methods=['GET'])
def api_times():
    settings = load_settings()
    date_str = request.args.get('date')
    if date_str:
        try:
            date = datetime.datetime.strptime(date_str, '%Y-%m-%d')
        except ValueError:
            return jsonify({'error': 'Invalid date format. Use YYYY-MM-DD.'}), 400
    else:
        date = datetime.datetime.now()

    times = calculate_times(settings, date)
    if times is None:
        return jsonify({'error': 'Location not configured.'}), 400
    return jsonify(times)


@app.route('/api/schedule', methods=['GET'])
def api_schedule():
    try:
        system_cron = CronTab(user='root')
        jobs = []
        for job in system_cron:
            if job.comment == JOB_COMMENT:
                jobs.append({
                    'command': str(job.command),
                    'schedule': str(job.slices),
                })
        return jsonify(jobs)
    except Exception as e:
        return jsonify({'error': str(e)}), 500


@app.route('/api/logs', methods=['GET'])
def api_logs():
    log_path = pathjoin(root_dir, 'adhan.log')
    n = request.args.get('lines', 50, type=int)
    try:
        with open(log_path, 'rt') as f:
            lines = f.readlines()[-n:]
        return jsonify({'lines': lines})
    except FileNotFoundError:
        return jsonify({'lines': []})


@app.route('/api/apply', methods=['POST'])
def api_apply():
    settings = load_settings()
    success, message = apply_cron_jobs(settings)
    if success:
        return jsonify({'success': True, 'message': message})
    else:
        return jsonify({'success': False, 'message': message}), 400


@app.route('/api/audio-files', methods=['GET'])
def api_audio_files():
    return jsonify(get_available_audio_files())


@app.route('/api/settings/export', methods=['GET'])
def api_export_settings():
    settings = load_settings()
    payload = dict(settings)
    payload['exported_at'] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    return Response(
        json.dumps(payload, indent=2),
        mimetype='application/json',
        headers={'Content-Disposition': 'attachment; filename=adhan-settings.json'},
    )


@app.route('/api/settings/import', methods=['POST'])
def api_import_settings():
    if request.files.get('file'):
        try:
            data = json.load(request.files['file'])
        except Exception:
            return jsonify({'success': False, 'errors': ['Invalid JSON file']}), 400
    else:
        data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({'success': False, 'errors': ['Expected a JSON settings object']}), 400
    data.pop('exported_at', None)

    success, errors = save_settings(data)
    if not success:
        return jsonify({'success': False, 'errors': errors}), 400

    settings = load_settings()
    applied, message = apply_cron_jobs(settings)
    return jsonify({'success': True, 'applied': applied, 'message': message})


def _log_path():
    return pathjoin(root_dir, 'adhan.log')


def _is_playing():
    global _play_process
    if _play_process is not None:
        if _play_process.poll() is None:
            return True
        _play_process = None
    try:
        result = subprocess.run(
            ['pgrep', '-x', 'mpg321'],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return result.returncode == 0
    except OSError:
        return False


@app.route('/api/play', methods=['POST'])
def api_play():
    global _play_process
    data = request.get_json(silent=True) or request.form
    prayer = data.get('prayer')
    if prayer not in VALID_PRAYERS:
        return jsonify({'success': False, 'message': 'Invalid prayer'}), 400
    if _is_playing():
        return jsonify({'success': False, 'message': 'An adhan is already playing'}), 409

    settings = load_settings()
    audio, volume = playback.resolve_playback(prayer, settings)
    cmd = [
        pathjoin(root_dir, 'playAzaan.sh'),
        pathjoin(root_dir, audio),
        str(volume),
    ]
    try:
        with open(_log_path(), 'at') as logf:
            logf.write('\n[Play Now] {} {}\n'.format(
                datetime.datetime.now().isoformat(timespec='seconds'), prayer))
            logf.flush()
            proc = subprocess.Popen(
                cmd, cwd=root_dir, stdout=logf, stderr=subprocess.STDOUT,
                start_new_session=True)
        with open(PLAY_LOCK, 'wt') as f:
            f.write(str(proc.pid))
        _play_process = proc
    except OSError as e:
        return jsonify({'success': False, 'message': 'Failed to start playback: {}'.format(e)}), 500

    return jsonify({
        'success': True,
        'message': 'Playing {}'.format(PRAYER_LABELS.get(prayer, prayer)),
        'pid': proc.pid,
        'audio': audio,
        'volume': volume,
    }), 202


@app.route('/api/stop', methods=['POST'])
def api_stop():
    global _play_process
    stopped = False
    if _play_process is not None and _play_process.poll() is None:
        try:
            os.killpg(_play_process.pid, signal.SIGTERM)
        except OSError:
            try:
                _play_process.terminate()
            except OSError:
                pass
        try:
            _play_process.wait(timeout=3)
        except Exception:
            pass
        stopped = True
    _play_process = None
    if not stopped:
        # Playback may have been started by cron or before a server restart.
        try:
            if os.path.exists(PLAY_LOCK):
                with open(PLAY_LOCK, 'rt') as f:
                    pid = int(f.read().strip())
                try:
                    os.kill(pid, signal.SIGTERM)
                    stopped = True
                except OSError:
                    pass
        except (OSError, ValueError):
            pass
        if not stopped:
            try:
                result = subprocess.run(['pkill', '-x', 'mpg321'],
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                stopped = result.returncode == 0
            except OSError:
                pass
    try:
        os.remove(PLAY_LOCK)
    except OSError:
        pass
    if not stopped:
        return jsonify({'success': True, 'message': 'Nothing is playing'})
    return jsonify({'success': True, 'message': 'Playback stopped'})


@app.route('/api/health')
def api_health():
    return jsonify(health.collect_health(load_settings()))


@app.route('/partials/health')
def health_partial():
    return render_template('partials/health_card.html',
                           health=health.collect_health(load_settings()))


if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5001))
    app.run(host='0.0.0.0', port=port, debug=False)
