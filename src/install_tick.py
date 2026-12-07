#!/usr/bin/env python3
"""Versioned, folder-owned scheduler. Never disables or replaces another installation's timer."""
import argparse
import hashlib
import json
import os
import platform
import plistlib
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCHEDULER = os.path.join(ROOT, 'src', 'scheduler.py')
SYSTEM = platform.system()
INTERVAL_MIN = 5
CONFIG = os.path.join(ROOT, 'timer.json')


def config():
    try:
        with open(CONFIG, encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return {'suffix': '1.5', 'os': SYSTEM, 'installed': None}


def suffix_value(value):
    value = str(value).strip()
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,47}', value):
        raise ValueError('Use 1–48 letters, numbers, dots, hyphens or underscores; start with a letter or number.')
    return value


def names(suffix):
    suffix = suffix_value(suffix)
    return {'Linux': 'chizzify-tick_' + suffix, 'Darwin': 'com.chizzify.tick_' + suffix,
            'Windows': 'Chizzify tick_' + suffix}


def save_settings(suffix, system):
    if system != SYSTEM:
        raise ValueError('This computer runs ' + SYSTEM + '. Choose its detected OS to execute here.')
    suffix = suffix_value(suffix)
    data = config()
    active = data.get('installed')
    if active and (active['suffix'] != suffix or active['root'] != ROOT):
        raise ValueError('This folder already owns a timer. Remove its own timer before changing its suffix or moving the folder.')
    data.update(suffix=suffix, os=system)
    write_config(data)
    return data


def write_config(data):
    with open(CONFIG + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2)
    os.replace(CONFIG + '.tmp', CONFIG)


def command(args, check=True):
    result = subprocess.run(args, capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=30)
    if check and result.returncode:
        raise RuntimeError((result.stderr or result.stdout or 'OS command failed').strip()[:1500])
    return result


def registry_path(system, name):
    # An exclusive ownership marker prevents two Chizzify folders claiming the same name.
    key = hashlib.sha256((system + ':' + name).encode()).hexdigest()
    return os.path.join(os.path.expanduser('~'), '.chizzify-timers', key + '.json')


def claim(system, name):
    path = registry_path(system, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        with open(path, 'x', encoding='utf-8') as f:
            json.dump({'root': ROOT}, f)
        return True
    except FileExistsError:
        with open(path, encoding='utf-8') as f:
            owner = json.load(f).get('root')
        if owner != ROOT:
            raise ValueError('That timer name belongs to another folder. Choose a different suffix.')
        return False


def unit_quote(path):
    return '"' + path.replace('\\', '\\\\').replace('"', '\\"').replace('%', '%%') + '"'


def linux_units(py, name=None):
    name = name or names(config()['suffix'])['Linux']
    service = ('[Unit]\nDescription=Chizzify scheduler\n\n[Service]\nType=oneshot\n'
               f'WorkingDirectory={unit_quote(ROOT)}\nExecStart={unit_quote(py)} {unit_quote(SCHEDULER)} tick\n')
    timer = (f'[Unit]\nDescription=Chizzify every {INTERVAL_MIN} minutes\n\n[Timer]\n'
             f'Unit={name}.service\nOnBootSec=2min\nOnUnitActiveSec={INTERVAL_MIN}min\n\n[Install]\nWantedBy=timers.target\n')
    return service, timer


def mac_plist(py, name=None):
    name = name or names(config()['suffix'])['Darwin']
    return plistlib.dumps({'Label': name, 'ProgramArguments': [py, SCHEDULER, 'tick'],
                          'WorkingDirectory': ROOT, 'StartInterval': INTERVAL_MIN * 60, 'RunAtLoad': True,
                          'StandardOutPath': os.path.join(ROOT, 'logs', 'tick.log'),
                          'StandardErrorPath': os.path.join(ROOT, 'logs', 'tick.log')}).decode()


def windows_python():
    py = os.path.join(os.path.dirname(sys.executable), 'pythonw.exe')
    return py if os.path.isfile(py) else sys.executable


def target_paths(system, name):
    if system == 'Linux':
        base = os.path.expanduser('~/.config/systemd/user')
        return [os.path.join(base, name + '.service'), os.path.join(base, name + '.timer')]
    if system == 'Darwin':
        return [os.path.expanduser('~/Library/LaunchAgents/' + name + '.plist')]
    return []


def query(system, name):
    if system == 'Linux':
        r = command(['systemctl', '--user', 'is-active', name + '.timer'], False)
        return {'active': r.returncode == 0, 'detail': r.stdout.strip() or r.stderr.strip()}
    if system == 'Darwin':
        r = command(['launchctl', 'print', f'gui/{os.getuid()}/{name}'], False)
        return {'active': r.returncode == 0, 'detail': 'Loaded' if r.returncode == 0 else 'Not loaded'}
    r = command(['schtasks', '/Query', '/TN', name, '/XML'], False)
    active = r.returncode == 0 and '<Enabled>false</Enabled>' not in r.stdout
    return {'active': active, 'exists': r.returncode == 0, 'detail': 'Task registered and enabled' if active else 'Task missing or disabled'}


def install():
    data = config()
    if data.get('os') != SYSTEM:
        raise ValueError('Saved OS does not match this computer. Save the detected OS first.')
    name = names(data['suffix'])[SYSTEM]
    if data.get('installed'):
        if data['installed']['root'] != ROOT:
            raise ValueError('The folder has moved. Restore its location before managing its timer.')
        # Repeated clicks inspect the existing task; they never replace it.
        result = query(SYSTEM, name)
        if not result['active']:
            raise RuntimeError('The owned timer is not active. Remove this folder’s timer, then install it again.')
        return dict(result, name=name, message='This folder’s timer is already installed.')
    paths = target_paths(SYSTEM, name)
    if any(os.path.exists(p) for p in paths):
        raise ValueError('That timer name already exists. Choose another suffix; nothing was changed.')
    if SYSTEM == 'Windows':
        existing = command(['schtasks', '/Query', '/TN', name, '/XML'], False)
        if existing.returncode == 0:
            raise ValueError('That task name already exists. Choose another suffix; nothing was changed.')
    elif SYSTEM == 'Darwin' and query(SYSTEM, name)['active']:
        raise ValueError('That launch agent name already exists. Choose another suffix.')
    claim(SYSTEM, name)
    created = []
    try:
        os.makedirs(os.path.join(ROOT, 'logs'), exist_ok=True)
        if SYSTEM == 'Linux':
            for path, content in zip(paths, linux_units(sys.executable, name)):
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, 'x', encoding='utf-8') as f:
                    f.write(content)
                created.append(path)
            command(['systemctl', '--user', 'daemon-reload'])
            command(['systemctl', '--user', 'enable', '--now', name + '.timer'])
        elif SYSTEM == 'Darwin':
            os.makedirs(os.path.dirname(paths[0]), exist_ok=True)
            with open(paths[0], 'x', encoding='utf-8') as f:
                f.write(mac_plist(sys.executable, name))
            created.append(paths[0])
            command(['launchctl', 'bootstrap', f'gui/{os.getuid()}', paths[0]])
        else:
            tr = subprocess.list2cmdline([windows_python(), SCHEDULER, 'tick'])
            command(['schtasks', '/Create', '/SC', 'MINUTE', '/MO', str(INTERVAL_MIN), '/TN', name, '/TR', tr])
        # Keep ownership even if subsequent OS verification fails, so recovery can touch only this task.
        data['installed'] = {'name': name, 'suffix': data['suffix'], 'root': ROOT, 'os': SYSTEM}
        write_config(data)
        result = query(SYSTEM, name)
        if not result['active']:
            raise RuntimeError('The OS did not confirm an active timer. Use Check timer for details.')
        return dict(result, name=name, message='Installed and verified. Saved schedules are checked every five minutes.')
    except Exception:
        if not data.get('installed'):
            # Keep recoverable ownership if task registration may have partly succeeded.
            data['installed'] = {'name': name, 'suffix': data['suffix'], 'root': ROOT, 'os': SYSTEM}
            write_config(data)
        raise


def remove():
    data = config()
    owned = data.get('installed')
    if not owned:
        return {'message': 'This folder has no installed timer.'}
    name = owned['name']
    if owned['root'] != ROOT or owned['os'] != SYSTEM:
        raise ValueError('Timer ownership does not match this folder and OS.')
    path = registry_path(SYSTEM, name)
    with open(path, encoding='utf-8') as f:
        if json.load(f).get('root') != ROOT:
            raise ValueError('Timer belongs to another folder; removal refused.')
    if SYSTEM == 'Linux':
        command(['systemctl', '--user', 'disable', '--now', name + '.timer'])
    elif SYSTEM == 'Darwin':
        # bootout is only needed if the owned agent is loaded.
        if query(SYSTEM, name)['active']:
            command(['launchctl', 'bootout', f'gui/{os.getuid()}/{name}'])
    else:
        state = query(SYSTEM, name)
        if state.get('exists', state['active']):
            command(['schtasks', '/Delete', '/F', '/TN', name])
    for file in target_paths(SYSTEM, name):
        if os.path.exists(file):
            os.remove(file)
    if SYSTEM == 'Linux':
        command(['systemctl', '--user', 'daemon-reload'])
    os.remove(path)
    data['installed'] = None
    write_config(data)
    return {'message': 'Removed only this folder’s timer. Other timers were left alone.'}


def status():
    data = config()
    name = names(data['suffix']).get(SYSTEM, '')
    result = {'active': False, 'detail': 'Timer status unavailable.'}

    try:
        result = query(SYSTEM, name)
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as e:
        result['detail'] = str(e)

    return dict(
        result,
        detected_os=SYSTEM,
        suffix=data['suffix'],
        name=name,
        installed=bool(data.get('installed'))
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--suffix')
    ap.add_argument('--os', choices=['Linux', 'Darwin', 'Windows'])
    ap.add_argument('--remove', action='store_true')
    ap.add_argument('--status', action='store_true')
    ap.add_argument('--print', dest='dry', action='store_true')
    args = ap.parse_args()
    try:
        if args.suffix or args.os:
            save_settings(args.suffix or config()['suffix'], args.os or SYSTEM)
        if args.dry:
            print(json.dumps({'name': names(config()['suffix'])[SYSTEM], 'os': SYSTEM}, indent=2))
            return 0
        result = status() if args.status else remove() if args.remove else install()
        print(json.dumps(result, indent=2))
        return 0
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as e:
        print('Timer action failed: ' + str(e), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
