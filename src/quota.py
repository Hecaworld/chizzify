"""Local estimates for separate YouTube upload, search and other-request buckets.
Google Cloud Console remains authoritative, especially when several folders share a project.
"""
import datetime
import json
import os
import envload

UNITS = {'youtube_upload': 1, 'youtube_search': 1, 'youtube_list': 1}
FILE = os.path.join(envload.ROOT, 'quota_state.json')


def limit(bucket='uploads'):
    defaults = {'uploads': ('YOUTUBE_UPLOAD_LIMIT', 100), 'searches': ('YOUTUBE_SEARCH_LIMIT', 100),
                'other': ('YOUTUBE_DAILY_QUOTA', 10000)}
    name, default = defaults[bucket]
    try:
        return max(0, int(os.environ.get(name, default)))
    except ValueError:
        return default


def margin():
    return 0


def _now_pacific(now=None):
    from zoneinfo import ZoneInfo
    return (now or datetime.datetime.now(datetime.timezone.utc)).astimezone(ZoneInfo('America/Los_Angeles'))


def today_key(now=None):
    return _now_pacific(now).strftime('%Y-%m-%d')


def _load():
    try:
        with open(FILE, encoding='utf-8') as f:
            data = json.load(f)
        if data.get('day') == today_key() and data.get('version') == 2:
            return data
        if data.get('day') == today_key():
            # Migrate old successful request log without treating 1600 old units as 1600 uploads.
            counts = {'uploads': 0, 'searches': 0, 'other': 0}
            for row in data.get('log', []):
                if row.get('what') == 'search':
                    counts['searches'] += 1; counts['other'] += 1
                elif 'upload' in row.get('what', '').lower() or row.get('what', '').startswith('youtube_'):
                    counts['uploads'] += 1
            return {'version': 2, 'day': today_key(), 'counts': counts, 'log': []}
    except (OSError, ValueError):
        pass
    return {'version': 2, 'day': today_key(), 'counts': {'uploads': 0, 'searches': 0, 'other': 0}, 'log': []}


def _save(data):
    with open(FILE + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2)
    os.replace(FILE + '.tmp', FILE)


def used_today(bucket='uploads'):
    return int(_load()['counts'].get(bucket, 0))


def can_spend(units, bucket='uploads'):
    return used_today(bucket) + units <= limit(bucket)


def record(units, what='', bucket='uploads'):
    data = _load()
    data['counts'][bucket] += int(units)
    data['log'] = (data['log'] + [{'at': datetime.datetime.now().isoformat(), 'units': units, 'what': what, 'bucket': bucket}])[-500:]
    _save(data)
    return data['counts'][bucket]


def status():
    used, lim = used_today(), limit()
    pac = _now_pacific()
    reset = (pac + datetime.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return {'used': used, 'limit': lim, 'margin': 0, 'remaining': max(0, lim-used), 'uploads_left': max(0, lim-used),
            'search_limit': limit('searches'), 'searches_used': used_today('searches'),
            'other_limit': limit('other'), 'other_used': used_today('other'),
            'resets_in_hours': round((reset-pac).total_seconds()/3600, 1)}
