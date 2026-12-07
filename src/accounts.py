"""Local publishing profiles for Chizzify. Use setup to authorize each account once.

Profiles are private to this Linux user, not a multi-user web authentication system.
"""
import argparse
import json
import os
import re
import sys
from pathlib import Path
import requests
import envload

ROOT = Path(envload.ROOT)
STORE = ROOT / '.local_accounts'
KEYS = ('YOUTUBE_CLIENT_ID','YOUTUBE_CLIENT_SECRET','YOUTUBE_REFRESH_TOKEN',
        'YOUTUBE_CHANNEL_ID','FB_PAGE_ID','FB_PAGE_ACCESS_TOKEN','IG_USER_ID','IG_ACCESS_TOKEN')

def ensure_store():
    STORE.mkdir(mode=0o700, exist_ok=True)
    os.chmod(STORE, 0o700)

def select_active(name):
    """Persist the active publishing profile atomically (not a timer or schedule)."""
    profile_path(name)  # validate profile name
    marker = STORE / 'active_profile'
    tmp = STORE / 'active_profile.tmp'
    tmp.write_text(name + '\n', encoding='utf-8')
    os.chmod(tmp, 0o600)
    tmp.replace(marker)

def profile_path(name):
    if not re.fullmatch(r'[a-zA-Z0-9_-]{1,48}', name):
        raise ValueError('Profile names may contain only letters, numbers, _ and - (max 48).')
    ensure_store()
    return STORE / (name + '.json')

def update_active_youtube(values, channel_name):
    """Refresh the selected profile only when reconnecting its existing channel."""
    marker = STORE / 'active_profile'
    if not marker.is_file():
        return False
    path = profile_path(marker.read_text(encoding='utf-8').strip())
    data = json.loads(path.read_text(encoding='utf-8'))
    credentials = data['credentials']
    if credentials.get('YOUTUBE_CHANNEL_ID') != values['YOUTUBE_CHANNEL_ID']:
        return False
    credentials.update(values)
    data['youtube_name'] = channel_name
    import tempfile
    fd, tmp = tempfile.mkstemp(dir=STORE, prefix='.profile-', suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return True


def update_active_meta(values, page_name, instagram_name):
    """Reconnect the same Page without replacing unrelated YouTube credentials."""
    marker = STORE / 'active_profile'
    if not marker.is_file():
        return False
    path = profile_path(marker.read_text(encoding='utf-8').strip())
    data = json.loads(path.read_text(encoding='utf-8'))
    credentials = data['credentials']
    if credentials.get('FB_PAGE_ID') != values['FB_PAGE_ID']:
        return False
    credentials.update({k: v for k, v in values.items() if k in KEYS})
    data.update(facebook_name=page_name, facebook_page=values['FB_PAGE_ID'], instagram_name=instagram_name)
    import tempfile
    fd, tmp = tempfile.mkstemp(dir=STORE, prefix='.profile-', suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return True


def read_env():
    return envload.parse(envload.env_path()) if os.path.exists(envload.env_path()) else {}

def write_env(values):
    path = Path(envload.env_path())
    lines = path.read_text(encoding='utf-8').splitlines() if path.exists() else []
    found = set()
    result = []
    for line in lines:
        m = re.match(r'^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=', line)
        if m and m.group(1) in KEYS:
            key = m.group(1)
            if key not in found:
                result.append(f'{key}={values.get(key, "12345")}')
                found.add(key)
        else:
            result.append(line)
    for key in KEYS:
        if key not in found:
            result.append(f'{key}={values.get(key, "12345")}')
    temp = path.with_suffix('.env.tmp')
    temp.write_text('\n'.join(result)+'\n', encoding='utf-8')
    os.chmod(temp, 0o600)
    temp.replace(path)

def google_channels(env):
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    creds = Credentials(token=None, refresh_token=env['YOUTUBE_REFRESH_TOKEN'],
                        token_uri='https://oauth2.googleapis.com/token',
                        client_id=env['YOUTUBE_CLIENT_ID'], client_secret=env['YOUTUBE_CLIENT_SECRET'])
    creds.refresh(Request())
    r = requests.get('https://www.googleapis.com/youtube/v3/channels',
                     params={'part':'snippet','mine':'true','maxResults':50},
                     headers={'Authorization':'Bearer '+creds.token}, timeout=30)
    r.raise_for_status()
    return [(item['id'],item['snippet']['title']) for item in r.json().get('items',[])]

def main():
    p = argparse.ArgumentParser(description='Local YouTube/Facebook publishing profiles')
    sub = p.add_subparsers(dest='cmd', required=True)
    for cmd in ('save','use','delete'):
        sub.add_parser(cmd).add_argument('name')
    sub.add_parser('list')
    sub.add_parser('channels')
    args = p.parse_args()
    try:
        if args.cmd == 'list':
            ensure_store()
            for f in sorted(STORE.glob('*.json')):
                data = json.loads(f.read_text())
                print(f.stem, '| YouTube:',data.get('youtube_name','not selected'), '| Facebook:',data.get('facebook_page','not selected'))
        elif args.cmd == 'channels':
            for id_, name in google_channels(read_env()): print(id_, name)
        elif args.cmd == 'save':
            env = read_env()
            if not any(envload.configured_value(env.get(k)) for k in ('YOUTUBE_REFRESH_TOKEN','FB_PAGE_ACCESS_TOKEN')):
                raise ValueError('First connect YouTube or Facebook in python chizzify.py setup.')
            yt_name = ''
            if envload.configured_value(env.get('YOUTUBE_REFRESH_TOKEN')):
                channels = google_channels(env)
                if not channels: raise ValueError('No accessible YouTube channel; reconnect with the updated read-only scope.')
                for i, (_, name) in enumerate(channels, 1): print(f'{i}. {name}')
                choice = int(input('Choose YouTube channel number: ')) - 1
                if choice not in range(len(channels)): raise ValueError('Invalid channel choice.')
                env['YOUTUBE_CHANNEL_ID'], yt_name = channels[choice]
            data = {'credentials':{k:env.get(k,'12345') for k in KEYS},
                    'youtube_name':yt_name,'facebook_page':env.get('FB_PAGE_ID','')}
            path = profile_path(args.name)
            fd = os.open(path,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
            with os.fdopen(fd,'w') as f: json.dump(data,f)
            os.chmod(path,0o600)
            write_env(data['credentials'])
            select_active(args.name)
            print('Saved and selected profile:',args.name)
        elif args.cmd == 'use':
            data = json.loads(profile_path(args.name).read_text())
            write_env(data['credentials'])
            select_active(args.name)
            print('Selected profile:',args.name,'(future scheduled jobs use this profile)')
        elif args.cmd == 'delete':
            profile_path(args.name).unlink()
            marker = STORE / 'active_profile'
            if marker.exists() and marker.read_text(encoding='utf-8').strip() == args.name:
                marker.unlink()
            print('Deleted stored profile. Current environment credentials remain unchanged.')
    except (ValueError, KeyError, IndexError, OSError, requests.RequestException) as e:
        print('Account error:',e,file=sys.stderr)
        return 1
    return 0

if __name__ == '__main__': sys.exit(main())
