#!/usr/bin/env python3
"""Read-only health checks for the adhan clock."""

import datetime
import glob
import os
import re
import shutil
import subprocess
import sys
from os.path import dirname, abspath, join as pathjoin

root_dir = dirname(abspath(__file__))
sys.path.insert(0, pathjoin(root_dir, 'crontab'))
sys.path.insert(0, root_dir)

from crontab import CronTab

JOB_COMMENT = 'rpiAdhanClockJob'
LOG_PATH = pathjoin(root_dir, 'adhan.log')

SCHEDULER_STALE_HOURS = 36
DISK_WARN_FREE_BYTES = 1024 ** 3
DISK_WARN_FREE_PERCENT = 10
DISK_ERROR_FREE_BYTES = 250 * 1024 ** 2
DISK_ERROR_FREE_PERCENT = 2
LOG_WARN_BYTES = 10 * 1024 ** 2
LOG_ERROR_BYTES = 50 * 1024 ** 2


def _result(status, detail):
    return {'status': status, 'detail': detail}


def _human_bytes(value):
    value = float(value)
    for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
        if value < 1024 or unit == 'TB':
            return '{:.1f} {}'.format(value, unit).replace('.0 ', ' ')
        value /= 1024.0


def _tail(path, limit=128 * 1024):
    with open(path, 'rb') as f:
        f.seek(0, os.SEEK_END)
        size = f.tell()
        f.seek(max(0, size - limit))
        return f.read().decode('utf-8', 'replace')


def check_audio_player():
    binary = shutil.which('mpg321')
    if not binary:
        return _result('error', 'mpg321 is not installed or not on PATH')
    try:
        proc = subprocess.run(
            [binary, '--version'], capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return _result('ok', 'mpg321 installed')

    output = (proc.stdout or '') + (proc.stderr or '')
    match = re.search(r'mpg321 version ([0-9]+(?:\.[0-9]+)*)', output)
    if match:
        return _result('ok', 'mpg321 {}'.format(match.group(1)))
    return _result('ok', 'mpg321 installed')


def check_audio_files(settings):
    names = set()
    for name in (settings.get('audio_files') or {}).values():
        if name:
            names.add(name)
    rotation = settings.get('rotation') or {}
    for pool in (rotation.get('pools') or {}).values():
        for name in pool or []:
            if name:
                names.add(name)

    problems = []
    for name in sorted(names):
        path = pathjoin(root_dir, name)
        if not os.path.isfile(path):
            problems.append('{} missing'.format(name))
        elif not os.access(path, os.R_OK):
            problems.append('{} unreadable'.format(name))
        elif os.path.getsize(path) == 0:
            problems.append('{} empty'.format(name))

    if problems:
        detail = '; '.join(problems[:5])
        if len(problems) > 5:
            detail += '; +{} more'.format(len(problems) - 5)
        return _result('error', detail)
    if not names:
        return _result('warning', 'No audio files configured')
    return _result('ok', '{} file{} present'.format(
        len(names), '' if len(names) == 1 else 's'))


def _audio_device_owners(proc_root='/proc'):
    owners = []
    pattern = pathjoin(proc_root, 'asound', 'card*', 'pcm*p', 'sub*', 'status')
    for status_path in glob.glob(pattern):
        try:
            with open(status_path) as f:
                text = f.read()
        except OSError:
            continue
        if not re.search(r'^state:\s*RUNNING', text, re.M):
            continue
        match = re.search(r'^owner_pid\s*:\s*(\d+)', text, re.M)
        if match:
            owners.append(int(match.group(1)))
    return owners


def _process_name(pid, proc_root='/proc'):
    try:
        with open(pathjoin(proc_root, str(pid), 'comm')) as f:
            return f.read().strip() or 'unknown'
    except OSError:
        return 'unknown'


def check_audio_device(proc_root='/proc'):
    owners = _audio_device_owners(proc_root)
    if not owners:
        return _result('ok', 'Audio device available')

    names = ['{} (pid {})'.format(_process_name(pid, proc_root), pid)
             for pid in owners]
    if all(name.startswith('mpg321 ') for name in names):
        return _result('ok', 'In use by adhan playback')
    return _result('error', 'Audio device busy: ' + ', '.join(names))


def _get_tagged_jobs():
    cron = CronTab(user='root')
    return [
        {'command': str(job.command), 'schedule': str(job.slices)}
        for job in cron
        if job.comment == JOB_COMMENT
    ]


def check_cron(settings, jobs=None):
    tagged = jobs if jobs is not None else _get_tagged_jobs()
    commands = []
    for job in tagged:
        if isinstance(job, dict):
            commands.append(str(job.get('command', '')))
        else:
            commands.append(str(getattr(job, 'command', '')))

    enabled = {p for p in (settings.get('enabled_prayers') or []) if p}
    expected = len(enabled) + 2
    prayer_jobs = [c for c in commands if 'playAzaan.sh' in c]
    has_update = any('updateAzaanTimers.py' in c for c in commands)
    has_cleanup = any('truncate' in c for c in commands)

    errors = []
    warnings = []
    if len(tagged) != expected:
        errors.append('{} tagged jobs, expected {} ({} prayers + update + cleanup)'.format(
            len(tagged), expected, len(enabled)))
    if len(prayer_jobs) != len(enabled):
        errors.append('{} playback jobs, expected {}'.format(
            len(prayer_jobs), len(enabled)))
    if not has_update:
        warnings.append('Daily update job is missing')
    if not has_cleanup:
        warnings.append('Monthly log cleanup job is missing')

    if errors:
        return _result('error', '; '.join(errors + warnings))
    if warnings:
        return _result('warning', '; '.join(warnings))
    return _result('ok', '{} tagged jobs ({} prayers + update + cleanup)'.format(
        len(tagged), len(enabled)))


def check_last_run(now=None):
    if not os.path.isfile(LOG_PATH):
        return _result('warning', 'Log file not found')
    try:
        text = _tail(LOG_PATH)
    except OSError:
        return _result('warning', 'Cannot read log file')

    pattern = re.compile(
        r'Script execution finished at:\s*'
        r'(\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:\.\d+)?)')
    matches = pattern.findall(text)
    if not matches:
        return _result('warning', 'No completed scheduler run found in log')

    try:
        finished = datetime.datetime.fromisoformat(matches[-1].replace('T', ' '))
    except ValueError:
        return _result('warning', 'Cannot parse last scheduler run time')

    now = now or datetime.datetime.now()
    if finished.tzinfo is not None:
        now = now.astimezone(finished.tzinfo)
    age_hours = max(0.0, (now - finished).total_seconds() / 3600.0)
    detail = 'Last run {:.1f} h ago ({})'.format(
        age_hours, finished.strftime('%Y-%m-%d %H:%M'))
    if age_hours > SCHEDULER_STALE_HOURS:
        return _result('warning', detail)
    return _result('ok', detail)


def check_disk(path=None):
    try:
        usage = shutil.disk_usage(path or root_dir)
    except OSError as exc:
        return _result('warning', 'Cannot read disk usage: {}'.format(exc))
    percent = (usage.free / usage.total * 100.0) if usage.total else 0.0
    detail = '{} free ({:.1f}% free)'.format(_human_bytes(usage.free), percent)
    if (usage.free < DISK_ERROR_FREE_BYTES
            or percent < DISK_ERROR_FREE_PERCENT):
        return _result('error', detail)
    if (usage.free < DISK_WARN_FREE_BYTES
            or percent < DISK_WARN_FREE_PERCENT):
        return _result('warning', detail)
    return _result('ok', detail)


def check_log(path=None):
    path = path or LOG_PATH
    if not os.path.isfile(path):
        return _result('warning', 'Log file not found')
    try:
        size = os.path.getsize(path)
    except OSError:
        return _result('warning', 'Cannot read log file')
    detail = _human_bytes(size)
    if size > LOG_ERROR_BYTES:
        return _result('error', detail + ' log')
    if size > LOG_WARN_BYTES:
        return _result('warning', detail + ' log')
    return _result('ok', detail + ' log')


def check_clock(settings):
    configured = settings.get('timezone') or 'UTC'
    try:
        proc = subprocess.run(
            ['timedatectl', 'show', '-p', 'NTPSynchronized', '-p', 'Timezone',
             '--no-pager'],
            capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return _result('warning', 'Cannot verify system clock')

    if proc.returncode != 0:
        return _result('warning', 'Cannot verify system clock')

    info = {}
    for line in (proc.stdout or '').splitlines():
        if '=' in line:
            key, value = line.split('=', 1)
            info[key.strip()] = value.strip()

    system_tz = info.get('Timezone')
    synced = info.get('NTPSynchronized')
    if system_tz and system_tz != configured:
        detail = 'System timezone {} does not match configured {}'.format(
            system_tz, configured)
        if synced == 'no':
            detail += '; NTP not synchronized'
        return _result('error', detail)
    if synced == 'yes':
        return _result('ok', 'NTP synchronized ({})'.format(
            system_tz or configured))
    if synced == 'no':
        return _result('warning', 'NTP not synchronized ({})'.format(
            system_tz or configured))
    return _result('warning', 'Cannot verify NTP synchronization')


def summarize(checks):
    counts = {'ok': 0, 'warning': 0, 'error': 0}
    for check in checks:
        counts[check.get('status', 'error')] = counts.get(
            check.get('status', 'error'), 0) + 1
    if counts.get('error'):
        status = 'error'
    elif counts.get('warning'):
        status = 'warning'
    else:
        status = 'ok'
    return status, counts


def collect_health(settings=None, now=None):
    if settings is None:
        from settings_manager import load_settings
        settings = load_settings()

    specs = [
        ('audio_player', 'Audio player', lambda: check_audio_player()),
        ('audio_files', 'Audio files', lambda: check_audio_files(settings)),
        ('audio_device', 'Audio device', lambda: check_audio_device()),
        ('cron', 'Cron jobs', lambda: check_cron(settings)),
        ('last_run', 'Last scheduler run', lambda: check_last_run(now)),
        ('disk', 'Disk space', lambda: check_disk()),
        ('log', 'Log size', lambda: check_log()),
        ('clock', 'Clock', lambda: check_clock(settings)),
    ]

    checks = []
    for check_id, label, runner in specs:
        try:
            result = runner()
        except Exception as exc:
            result = _result('error', 'Check failed: {}'.format(
                exc.__class__.__name__))
        result.update({'id': check_id, 'label': label})
        checks.append(result)

    status, counts = summarize(checks)
    return {
        'status': status,
        'checked_at': datetime.datetime.now().astimezone().isoformat(
            timespec='seconds'),
        'summary': counts,
        'checks': checks,
    }
