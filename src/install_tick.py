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



def startup_status(system, name):
    """Inspect startup configuration without changing OS settings."""
    result = {
        'startup_enabled': None,
        'before_login': None,
        'linger': None,
        'startup_mode': 'unknown',
        'startup_detail': 'Startup status is unavailable.',
    }

    if system == 'Linux':
        try:
            enabled = command([
                'systemctl', '--user', 'is-enabled',
                name + '.timer'
            ], False)

            state = enabled.stdout.strip()

            if state == 'enabled':
                result['startup_enabled'] = True
            elif state in (
                'disabled', 'masked', 'masked-runtime',
                'enabled-runtime', 'not-found'
            ):
                result['startup_enabled'] = False

            linger = command([
                'loginctl', 'show-user', str(os.getuid()),
                '--property=Linger', '--value'
            ], False)

            value = linger.stdout.strip().lower()

            if linger.returncode == 0 and value in ('yes', 'no'):
                result['linger'] = value == 'yes'

            if result['startup_enabled'] is False:
                result.update(
                    before_login=False,
                    startup_mode='disabled',
                    startup_detail='Automatic startup is disabled.'
                )
            elif result['startup_enabled'] is True:
                if result['linger'] is True:
                    result.update(
                        before_login=True,
                        startup_mode='boot',
                        startup_detail=(
                            'Configured to start at boot, '
                            'without requiring desktop login.'
                        )
                    )
                elif result['linger'] is False:
                    result.update(
                        before_login=False,
                        startup_mode='login',
                        startup_detail=(
                            'Starts with the user session. '
                            'Enable lingering for pre-login operation.'
                        )
                    )
                else:
                    result['startup_detail'] = (
                        'Timer enabled; pre-login status unknown.'
                    )

        except (OSError, RuntimeError, subprocess.TimeoutExpired):
            pass

    elif system == 'Darwin':
        result['startup_detail'] = (
            'LaunchAgent startup is associated with user login. '
            'Pre-login startup is not configured.'
        )
        result['before_login'] = False

    elif system == 'Windows':
        result['startup_detail'] = (
            'Periodic task registration is supported. '
            'Explicit boot-time startup is not yet verified.'
        )

    return result


def install():
    data = config()
    if data.get('os') != SYSTEM:
        raise ValueError('Saved OS does not match this computer. Save the detected OS first.')
    name = names(data['suffix'])[SYSTEM]
    ownership = timer_ownership(SYSTEM, name, data)

    if ownership == 'other_installation':
        raise ValueError(
            'This timer belongs to another Chizzify installation. '
            'Choose a different suffix. Nothing was changed.'
        )

    if ownership in ('unknown', 'unverified'):
        raise ValueError(
            'Timer ownership could not be verified. '
            'No startup settings were changed.'
        )

    if data.get('installed'):
        if ownership != 'owned':
            raise ValueError(
                'This folder does not own a verified timer.'
            )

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
    if timer_ownership(SYSTEM, name, data) != 'owned':
        raise ValueError(
            'Timer ownership could not be verified. '
            'Removal refused.'
        )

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



def timer_ownership(system, name, data):
    """Identify ownership without modifying the timer or registry."""
    owned = data.get('installed')
    registry = registry_path(system, name)

    try:
        with open(registry, encoding='utf-8') as f:
            record = json.load(f)

        if not isinstance(record, dict):
            return 'unknown'

        owner = record.get('root')

        if not isinstance(owner, str) or not owner:
            return 'unknown'

        if owner != ROOT:
            return 'other_installation'

        if (
            isinstance(owned, dict)
            and owned.get('root') == ROOT
            and owned.get('name') == name
            and owned.get('os') == system
            and owned.get('suffix') == data.get('suffix')
        ):
            return 'owned'

        return 'unverified'

    except FileNotFoundError:
        if owned:
            return 'unverified'

        return 'unregistered'

    except (OSError, ValueError, TypeError):
        return 'unknown'


def status():
    data = config()
    name = names(data['suffix']).get(SYSTEM, '')
    ownership = timer_ownership(SYSTEM, name, data)

    result = {
        'active': False,
        'detail': 'Timer status unavailable.'
    }

    try:
        result = query(SYSTEM, name)
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as e:
        result['detail'] = str(e)

    startup = startup_status(SYSTEM, name)

    observed_active = bool(result.get('active'))
    observed_startup = startup.get('startup_enabled')

    if ownership != 'owned':
        result['active'] = False

        startup.update(
            startup_enabled=None,
            before_login=None,
            startup_mode='unverified',
            startup_detail=(
                'This installation does not own a verified timer.'
            )
        )

        if ownership == 'other_installation':
            result['detail'] = (
                'This timer belongs to another Chizzify installation. '
                'Choose a different suffix.'
            )
            startup['startup_mode'] = 'other_installation'
            startup['startup_detail'] = (
                'Another installation owns this timer. '
                'Its startup settings will not be changed.'
            )

        elif ownership == 'unregistered' and not observed_active:
            startup.update(
                startup_enabled=False,
                before_login=False,
                startup_mode='not_installed',
                startup_detail='Automatic startup is not installed.'
            )

    return dict(
        result,
        detected_os=SYSTEM,
        suffix=data['suffix'],
        name=name,
        installed=bool(data.get('installed')),
        ownership=ownership,
        owned=ownership == 'owned',
        observed_active=observed_active,
        observed_startup_enabled=observed_startup,
        **startup
    )



def configure_boot(enabled):
    """Manage automatic startup for this folder's owned timer."""

    if SYSTEM != 'Linux':
        raise ValueError(
            'Explicit pre-login boot controls currently support Linux only.'
        )

    data = config()
    name = names(data['suffix'])[SYSTEM]

    if timer_ownership(SYSTEM, name, data) != 'owned':
        raise ValueError(
            'Install this folder\'s own timer first. '
            'No startup settings were changed.'
        )

    if enabled:
        state = startup_status(SYSTEM, name)

        if state.get('linger') is not True:
            command([
                'loginctl', 'enable-linger', str(os.getuid())
            ])

            state = startup_status(SYSTEM, name)

            if state.get('linger') is not True:
                raise RuntimeError(
                    'The OS did not confirm user lingering. '
                    'Boot-time startup could not be verified.'
                )

        command([
            'systemctl', '--user', 'enable', '--now',
            name + '.timer'
        ])

        result = status()

        if not (
            result.get('owned')
            and result.get('active')
            and result.get('startup_enabled') is True
            and result.get('before_login') is True
        ):
            raise RuntimeError(
                'Automatic boot startup could not be verified.'
            )

        result['message'] = (
            'Automatic boot startup enabled and verified.'
        )

    else:
        command([
            'systemctl', '--user', 'disable', '--now',
            name + '.timer'
        ])

        result = status()

        if (
            result.get('active')
            or result.get('startup_enabled') is not False
        ):
            raise RuntimeError(
                'The OS did not confirm startup was disabled.'
            )

        result['message'] = (
            'Automatic startup disabled. '
            'Timer configuration and user lingering were preserved. '
            'An already running job may finish normally.'
        )

    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--suffix')
    ap.add_argument('--os', choices=['Linux', 'Darwin', 'Windows'])
    actions = ap.add_mutually_exclusive_group()
    actions.add_argument('--remove', action='store_true')
    actions.add_argument('--status', action='store_true')
    actions.add_argument('--print', dest='dry', action='store_true')
    actions.add_argument(
        '--enable-boot', action='store_true',
        help='Enable owned Linux timer and pre-login startup'
    )
    actions.add_argument(
        '--disable-boot', action='store_true',
        help='Disable owned Linux timer without deleting it'
    )
    args = ap.parse_args()
    try:
        if args.suffix or args.os:
            save_settings(args.suffix or config()['suffix'], args.os or SYSTEM)
        if args.dry:
            print(json.dumps({'name': names(config()['suffix'])[SYSTEM], 'os': SYSTEM}, indent=2))
            return 0
        if args.enable_boot:
            result = configure_boot(True)
        elif args.disable_boot:
            result = configure_boot(False)
        elif args.status:
            result = status()
        elif args.remove:
            result = remove()
        else:
            result = install()
        print(json.dumps(result, indent=2))
        return 0
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as e:
        print('Timer action failed: ' + str(e), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
