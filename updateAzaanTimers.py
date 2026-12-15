#!/usr/bin/env python3

import datetime
import sys
from os.path import dirname, abspath, join as pathjoin
import argparse

root_dir = dirname(abspath(__file__))
sys.path.insert(0, pathjoin(root_dir, 'crontab'))
sys.path.insert(0, root_dir)

JOB_COMMENT = 'rpiAdhanClockJob'

from praytimes import PrayTimes
PT = PrayTimes()

from crontab import CronTab
system_cron = CronTab(user='root')

# Import shared settings and playback helpers
from settings_manager import get_timezone_offset, load_settings
import playback

#HELPER FUNCTIONS
#---------------------------------
#---------------------------------
#Function to add azaan time to cron
def parseArgs():
    parser = argparse.ArgumentParser(description='Calculate prayer times and install cronjobs to play Adhan')
    parser.add_argument('--lat', type=float, dest='lat',
                        help='Latitude of the location, for example 30.345621')
    parser.add_argument('--lng', type=float, dest='lng',
                        help='Longitude of the location, for example 60.512126')
    parser.add_argument('--method', choices=['MWL', 'ISNA', 'Egypt', 'Makkah', 'Karachi', 'Tehran', 'Jafari'],
                        dest='method',
                        help='Method of calculation')
    parser.add_argument('--fajr-azaan-volume', type=int, dest='fajr_azaan_vol',
                        help='Volume for fajr azaan in millibels, 1500 is loud and -30000 is quiet (default 0)')
    parser.add_argument('--azaan-volume', type=int, dest='azaan_vol',
                        help='Volume for azaan (other than fajr) in millibels, 1500 is loud and -30000 is quiet (default 0)')
    return parser

def mergeArgs(args):
    """Load settings (JSON, or CSV migration) and apply CLI overrides."""
    settings = load_settings()
    print('Loaded settings for {}'.format(settings.get('timezone', 'UTC')))

    if args.lat is not None:
        settings['latitude'] = args.lat
    if args.lng is not None:
        settings['longitude'] = args.lng
    if args.method:
        settings['method'] = args.method
    if args.fajr_azaan_vol is not None:
        settings['volumes']['fajr'] = args.fajr_azaan_vol
        settings['fajr_volume'] = args.fajr_azaan_vol
    if args.azaan_vol is not None:
        for prayer in settings['volumes']:
            if prayer not in ('fajr', 'surahbaqarah'):
                settings['volumes'][prayer] = args.azaan_vol
        settings['azaan_volume'] = args.azaan_vol

    return settings

def addAzaanTime (strPrayerName, strPrayerTime, objCronTab, strCommand):
  job = objCronTab.new(command=strCommand,comment=strPrayerName)  
  timeArr = strPrayerTime.split(':')
  hour = timeArr[0]
  min = timeArr[1]
  job.minute.on(int(min))
  job.hour.on(int(hour))
  job.set_comment(strJobComment)
  print(job)
  return

def addSurahBaqarahTime (strPrayerName, strPrayerTime, objCronTab, strCommand):
  job = objCronTab.new(command=strCommand,comment=strPrayerName)  
  timeArr = strPrayerTime.split(':')
  hour = timeArr[0]
  min = timeArr[1]
  job.minute.on(int(min))
  job.hour.on(int(hour))
  job.set_comment(strJobComment)
  print(job)
  return

def addUpdateCronJob (objCronTab, strCommand):
  job = objCronTab.new(command=strCommand)
  job.minute.on(15)
  job.hour.on(3)
  job.set_comment(strJobComment)
  print(job)
  return

def addClearLogsCronJob (objCronTab, strCommand):
  job = objCronTab.new(command=strCommand)
  job.day.on(1)
  job.minute.on(0)
  job.hour.on(0)
  job.set_comment(strJobComment)
  print(job)
  return
#---------------------------------
#---------------------------------
#HELPER FUNCTIONS END

#Parse arguments
parser = parseArgs()
args = parser.parse_args()
#Merge args with saved values if any
settings = mergeArgs(args)
lat = settings.get('latitude')
lng = settings.get('longitude')
timezone = settings.get('timezone', 'UTC')
method = settings.get('method')
asr_method = settings.get('asr_method', 'Hanafi')
enabled_prayers = settings.get('enabled_prayers', [])
time_offsets = settings.get('time_offsets', {})
surahbaqarah_time = settings.get('surahbaqarah_time', '10:15')
print(lat, lng, timezone, method, surahbaqarah_time)
#Complain if any mandatory value is missing
if lat is None or lng is None or not method:
    parser.print_usage()
    sys.exit(1)

#Set calculation method, utcOffset and dst here
#By default uses timezone from settings
#--------------------
now = datetime.datetime.now()
PT.setMethod(method)
PT.adjust({'asr': asr_method})
PT.setIftarduaOffset(settings.get('iftardua_offset', 9))
utcOffset, isDst = get_timezone_offset(timezone, now)

strUpdateCommand = '{}/updateAzaanTimers.py >> {}/adhan.log 2>&1'.format(root_dir, root_dir)
strClearLogsCommand = 'truncate -s 0 {}/adhan.log 2>&1'.format(root_dir)
strJobComment = JOB_COMMENT

# Remove existing jobs created by this script
system_cron.remove_all(comment=strJobComment)

PT.tune(time_offsets)

# Calculate prayer times

# If you need to setup Offsets / Tune the timings as precautions, uncomment this line
#PT.tune({ 'fajr': 2, 'sunrise': 0, 'dhuhr': 3, 'asr': 3, 'maghrib': 3, 'isha': 3 })

# If you need to use Hanafi asr timings instead of standard, uncomment this line
#PT.adjust({'asr': 'Hanafi'})

times = PT.getTimes((now.year,now.month,now.day), (lat, lng), utcOffset, isDst) 
print(times['imsak'])
print(times['fajr'])
print(times['dahwaekubra'])
print(times['dhuhr'])
print(times['asr'])
print(times['maghrib'])
print(times['isha'])

# Prayer name to time key mapping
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

# Add times to crontab based on enabled_prayers
for prayer in enabled_prayers:
    if prayer == 'surahbaqarah':
        prayer_time = surahbaqarah_time
    elif prayer in prayer_time_keys:
        prayer_time = times.get(prayer_time_keys[prayer])
    else:
        continue
    if not prayer_time:
        continue
    command = playback.build_command(prayer, settings, now)
    addAzaanTime(prayer, prayer_time, system_cron, command)

# Run this script again overnight
addUpdateCronJob(system_cron, strUpdateCommand)

# Clear the logs every month
addClearLogsCronJob(system_cron,strClearLogsCommand)

system_cron.write_to_user(user='root')
print('Script execution finished at: ' + str(now))
