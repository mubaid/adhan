#!/usr/bin/env python3
"""Shared playback resolution used by the CLI, web server and Play Now."""

import datetime
import os
from os.path import dirname, abspath, join as pathjoin

root_dir = dirname(abspath(__file__))

DEFAULT_AUDIO = 'azaan-dua-new.mp3'


def _as_int(value, fallback):
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


def _rotation_date(date):
    if date is None:
        return datetime.date.today()
    if isinstance(date, datetime.datetime):
        return date.date()
    return date


def select_audio(prayer, settings, date=None):
    """Return the audio filename for a prayer, applying daily rotation."""
    rotation = settings.get('rotation') or {}
    if rotation.get('enabled'):
        pools = rotation.get('pools') or {}
        pool = [f for f in pools.get(prayer, []) if f]
        if pool:
            chosen = pool[_rotation_date(date).toordinal() % len(pool)]
            if os.path.exists(pathjoin(root_dir, chosen)):
                return chosen

    audio_files = settings.get('audio_files') or {}
    return audio_files.get(prayer, DEFAULT_AUDIO)


def resolve_playback(prayer, settings, date=None):
    """Return (audio_filename, volume) for a prayer.

    ``volumes`` is canonical. Legacy keys are only used when it is absent so
    existing settings files keep working without a migration step.
    """
    volumes = settings.get('volumes')
    if isinstance(volumes, dict) and prayer in volumes:
        volume = _as_int(volumes[prayer], 0)
    else:
        azaan = _as_int(settings.get('azaan_volume'), 150)
        if prayer == 'fajr':
            volume = _as_int(settings.get('fajr_volume'), 0)
        elif prayer == 'surahbaqarah':
            volume = _as_int(settings.get('surahbaqarah_volume'), 75)
        elif prayer == 'iftardua':
            volume = int(azaan * 2)
        else:
            volume = azaan

    return select_audio(prayer, settings, date), volume


def build_command(prayer, settings, date=None):
    """Build the playAzaan.sh command line for a prayer."""
    audio_file, volume = resolve_playback(prayer, settings, date)
    return '{}/playAzaan.sh {}/{} {}'.format(root_dir, root_dir, audio_file, volume)
