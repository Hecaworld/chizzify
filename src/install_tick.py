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
    os.makedirs(
        os.path.dirname(path),
        mode=0o700,
        exist_ok=True
    )
    try:
        fd = os.open(
            path,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL,
            0o600
        )
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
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



def unit_working_directory(path):
    """Encode an absolute path for systemd WorkingDirectory."""
    if not os.path.isabs(path):
        raise ValueError("WorkingDirectory must be absolute.")
    if any(ord(c) < 32 or ord(c) == 127 for c in path):
        raise ValueError("Unsupported control character in installation path.")
    if path != path.rstrip():
        raise ValueError("Installation path has trailing whitespace.")
    return path.replace('%', '%%')


def linux_units(py, name=None):
    name = name or names(config()['suffix'])['Linux']
    service = ('[Unit]\nDescription=Chizzify scheduler\n\n[Service]\nType=oneshot\n'
               f'WorkingDirectory={unit_working_directory(ROOT)}\nExecStart={unit_quote(py)} {unit_quote(SCHEDULER)} tick\n')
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
        if mac_boot_present(name):
            boot = mac_boot_status(name)
            return {
                'active': boot.get('startup_enabled') is True,
                'detail': boot['startup_detail']
            }
        r = command(['launchctl', 'print', f'gui/{os.getuid()}/{name}'], False)
        return {'active': r.returncode == 0, 'detail': 'Loaded' if r.returncode == 0 else 'Not loaded'}
    r = command(['schtasks', '/Query', '/TN', name, '/XML'], False)
    active = r.returncode == 0 and '<Enabled>false</Enabled>' not in r.stdout
    return {'active': active, 'exists': r.returncode == 0, 'detail': 'Task registered and enabled' if active else 'Task missing or disabled'}



def mac_boot_path(name):
    return Path("/Library/LaunchDaemons") / (
        macos_startup.daemon_label(name) + ".plist"
    )


def mac_boot_present(name):
    return os.path.lexists(mac_boot_path(name))


def verify_mac_boot(name):
    """Verify an administrator-installed, non-root daemon."""
    import stat

    path = mac_boot_path(name)
    info = path.lstat()

    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != 0
        or info.st_gid != 0
        or info.st_mode & 0o022
    ):
        raise ValueError("Unsafe LaunchDaemon ownership or permissions.")

    username, uid, home = mac_boot_identity()

    return macos_startup.verify_daemon(
        path.read_bytes(), name, sys.executable,
        SCHEDULER, ROOT, username, uid, home
    )


def mac_boot_status(name):
    result = {
        "startup_enabled": None,
        "before_login": None,
        "linger": None,
        "startup_mode": "unverified",
        "startup_detail": "LaunchDaemon verification required."
    }

    try:
        verified = verify_mac_boot(name)
        label = verified["label"]

        loaded = command(
            ["launchctl", "print", "system/" + label],
            False
        )

        overrides = command(
            ["launchctl", "print-disabled", "system"],
            False
        )

        if overrides.returncode != 0:
            return result

        disabled = False

        for line in overrides.stdout.splitlines():
            key, sep, value = line.strip().partition("=>")
            if sep and key.strip().strip('"') == label:
                value = value.strip().rstrip(";").lower()
                if value not in ("true", "false",
                                 "enabled", "disabled"):
                    return result
                disabled = value in ("true", "disabled")

        if disabled:
            result.update(
                startup_enabled=False,
                before_login=False,
                startup_mode="disabled",
                startup_detail="System LaunchDaemon is disabled."
            )
        elif loaded.returncode == 0:
            agent = mac_login_startup_status(name)

            if agent.get("startup_enabled") is not False:
                result["startup_detail"] = (
                    "Disable the login LaunchAgent before "
                    "resuming boot scheduling."
                )
                return result

            result.update(
                startup_enabled=True,
                before_login=True,
                startup_mode="boot",
                startup_detail=(
                    "System LaunchDaemon configured and loaded. "
                    "Runs under the installation user."
                )
            )
        else:
            result["startup_detail"] = (
                "LaunchDaemon exists but loading is not verified."
            )

    except (OSError, ValueError, RuntimeError,
            subprocess.TimeoutExpired):
        pass

    return result


def mac_startup_status(name):
    if mac_boot_present(name):
        return mac_boot_status(name)
    return mac_login_startup_status(name)


def mac_login_startup_status(name):
    """Inspect the user LaunchAgent without modifying it."""
    result = {
        'startup_enabled': None,
        'before_login': False,
        'linger': None,
        'startup_mode': 'unknown',
        'startup_detail': 'macOS startup status unavailable.'
    }

    path = target_paths('Darwin', name)[0]

    try:
        if not os.path.isfile(path):
            result.update(
                startup_enabled=False,
                startup_mode='not_installed',
                startup_detail='LaunchAgent is not installed.'
            )
            return result

        with open(path, 'rb') as f:
            definition = plistlib.load(f)

        if definition.get('Label') != name:
            result['startup_detail'] = (
                'LaunchAgent label does not match.'
            )
            return result

        domain = f'gui/{os.getuid()}'

        disabled = command([
            'launchctl', 'print-disabled', domain
        ], False)

        if disabled.returncode != 0:
            result['startup_detail'] = (
                'Could not inspect launchd startup settings.'
            )
            return result

        override = None

        for line in disabled.stdout.splitlines():
            key, separator, value = line.strip().partition('=>')

            if not separator:
                continue

            key = key.strip().strip('"')
            value = value.strip().rstrip(';').strip().lower()

            if key != name:
                continue

            if value in ('true', 'disabled'):
                override = True
            elif value in ('false', 'enabled'):
                override = False
            else:
                result['startup_detail'] = (
                    'Unrecognized launchd startup setting.'
                )
                return result

            break

        if override is True:
            result.update(
                startup_enabled=False,
                startup_mode='disabled',
                startup_detail='Automatic startup is disabled.'
            )
            return result

        if definition.get('Disabled') is True and override is None:
            result.update(
                startup_enabled=False,
                startup_mode='disabled',
                startup_detail='LaunchAgent is disabled.'
            )
            return result

        if (
            definition.get('RunAtLoad') is True
            and definition.get('StartInterval')
            == INTERVAL_MIN * 60
        ):
            result.update(
                startup_enabled=True,
                startup_mode='login',
                startup_detail=(
                    'Configured to start automatically at '
                    'macOS user login.'
                )
            )
        else:
            result['startup_detail'] = (
                'LaunchAgent startup settings are incomplete.'
            )

    except (
        OSError, ValueError, TypeError,
        AttributeError, RuntimeError,
        plistlib.InvalidFileException,
        subprocess.TimeoutExpired
    ):
        result['startup_detail'] = (
            'Could not verify macOS startup configuration.'
        )

    return result


import windows_startup


def windows_user_sid():
    """Identify the current Windows user without requesting credentials."""
    result = command([
        'whoami.exe', '/user', '/fo', 'csv', '/nh'
    ])

    import csv

    rows = list(csv.reader(result.stdout.splitlines()))

    if len(rows) != 1 or len(rows[0]) != 2:
        raise ValueError('Could not identify the Windows user.')

    sid = rows[0][1].strip()

    if not windows_startup.valid_sid(sid):
        raise ValueError('Invalid Windows user identity.')

    return sid


def verify_windows_task(name):
    """Verify the actual registered task before changing it."""
    result = command([
        'schtasks.exe', '/Query', '/TN', name, '/XML'
    ])

    return windows_startup.verify_task(
        result.stdout,
        windows_python(),
        SCHEDULER,
        ROOT,
        windows_user_sid()
    )


def windows_startup_status(name):
    """Inspect native Windows startup registration."""
    try:
        return verify_windows_task(name)

    except (
        OSError, ValueError, RuntimeError,
        subprocess.TimeoutExpired
    ):
        return {
            'startup_enabled': None,
            'before_login': None,
            'linger': None,
            'startup_mode': 'unverified',
            'startup_detail': (
                'Windows task configuration could not be verified. '
                'A legacy or modified task may require migration.'
            )
        }


def register_windows_task(name):
    """Create a login-triggered task without replacing another task."""
    import base64

    definition = windows_startup.task_xml(
        windows_python(),
        SCHEDULER,
        ROOT,
        windows_user_sid()
    )

    # Encode data separately from the PowerShell program.
    xml64 = base64.b64encode(
        definition.encode('utf-8')
    ).decode('ascii')

    name64 = base64.b64encode(
        name.encode('utf-8')
    ).decode('ascii')

    script = (
        "$ErrorActionPreference = 'Stop'; "
        "$xml = [Text.Encoding]::UTF8.GetString("
        "[Convert]::FromBase64String('" + xml64 + "')); "
        "$name = [Text.Encoding]::UTF8.GetString("
        "[Convert]::FromBase64String('" + name64 + "')); "
        "$service = New-Object -ComObject Schedule.Service; "
        "$service.Connect(); "
        "$folder = $service.GetFolder('\\'); "
        "$null = $folder.RegisterTask("
        "$name, $xml, 2, $null, $null, 3, $null); "
    )

    # TASK_CREATE=2: never replace an existing task.
    # TASK_LOGON_INTERACTIVE_TOKEN=3: current user session.
    encoded = base64.b64encode(
        script.encode('utf-16-le')
    ).decode('ascii')

    command([
        'powershell.exe',
        '-NoProfile',
        '-NonInteractive',
        '-EncodedCommand',
        encoded
    ])

    result = verify_windows_task(name)

    if (
        result.get('startup_enabled') is not True
        or result.get('startup_mode') != 'login'
    ):
        raise RuntimeError(
            'Windows login startup could not be verified.'
        )

    return result


def configure_windows_startup(enabled, name):
    """Enable or disable an existing verified Windows task."""

    previous = verify_windows_task(name)

    startup_state.pause()

    command([
        'schtasks.exe', '/Change', '/TN', name,
        '/ENABLE' if enabled else '/DISABLE'
    ])

    result = status()

    if not result.get('owned'):
        raise RuntimeError(
            'Windows task ownership could not be verified.'
        )

    if result.get('startup_enabled') is not enabled:
        raise RuntimeError(
            'Windows startup change could not be verified.'
        )

    if enabled:
        startup_state.resume()
        result['scheduling_paused'] = False

        mode = (
            'boot'
            if result.get('before_login') is True
            else 'login'
        )

        result['message'] = (
            'Windows ' + mode +
            ' startup enabled. Scheduling resumed.'
        )

    else:
        result['scheduling_paused'] = True

        result['message'] = (
            'Windows automatic startup disabled. '
            'Scheduling suspended. Saved schedules preserved. '
            'An already admitted job may finish normally.'
        )

    return result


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
        return mac_startup_status(name)

    elif system == 'Windows':
        return windows_startup_status(name)

    return result


from functools import wraps
from pathlib import Path
from publish_lock import attempt_lock, AttemptBusy


def serialized_startup_action(function):
    """Prevent concurrent native startup changes for this folder."""
    @wraps(function)
    def wrapped(*args, **kwargs):
        marker = startup_state.MARKER.with_name(
            ".startup-control"
        )

        try:
            with attempt_lock(marker):
                return function(*args, **kwargs)
        except AttemptBusy as exc:
            raise RuntimeError(
                "Another startup configuration action is running. "
                "Wait for it to finish and try again."
            ) from exc

    return wrapped


save_settings = serialized_startup_action(save_settings)


@serialized_startup_action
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
        verify_native_timer(SYSTEM, name)
        result = query(SYSTEM, name)
        if not result['active']:
            raise RuntimeError('The owned timer is not active. Remove this folder’s timer, then install it again.')
        return dict(result, name=name, message='This folder’s timer is already installed.')
    paths = target_paths(SYSTEM, name)
    if SYSTEM == 'Darwin' and mac_boot_present(name):
        raise ValueError(
            "A system LaunchDaemon already uses this name. "
            "Choose another suffix."
        )
    if any(os.path.lexists(p) for p in paths):
        raise ValueError('That timer name already exists. Choose another suffix; nothing was changed.')
    if SYSTEM == 'Windows':
        existing = command(['schtasks', '/Query', '/TN', name, '/XML'], False)
        if existing.returncode == 0:
            raise ValueError('That task name already exists. Choose another suffix; nothing was changed.')
    elif SYSTEM == 'Darwin' and query(SYSTEM, name)['active']:
        raise ValueError('That launch agent name already exists. Choose another suffix.')
    startup_state.pause()
    claim(SYSTEM, name)
    created = []
    try:
        os.makedirs(os.path.join(ROOT, 'logs'), exist_ok=True)
        if SYSTEM == 'Linux':
            for path, content in zip(paths, linux_units(sys.executable, name)):
                os.makedirs(os.path.dirname(path), exist_ok=True)
                fd = os.open(
                    path,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                    0o600
                )
                with os.fdopen(fd, 'w', encoding='utf-8') as f:
                    f.write(content)
                created.append(path)
            command(['systemctl', '--user', 'daemon-reload'])
            command(['systemctl', '--user', 'enable', '--now', name + '.timer'])
        elif SYSTEM == 'Darwin':
            os.makedirs(os.path.dirname(paths[0]), exist_ok=True)
            fd = os.open(
                paths[0],
                os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                0o600
            )
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                f.write(mac_plist(sys.executable, name))
            created.append(paths[0])
            command(['launchctl', 'bootstrap', f'gui/{os.getuid()}', paths[0]])
        else:
            register_windows_task(name)
        # Keep ownership even if subsequent OS verification fails, so recovery can touch only this task.
        data['installed'] = {'name': name, 'suffix': data['suffix'], 'root': ROOT, 'os': SYSTEM}
        write_config(data)
        result = query(SYSTEM, name)
        if not result['active']:
            raise RuntimeError('The OS did not confirm an active timer. Use Check timer for details.')
        startup_state.resume()

        return dict(
            result,
            name=name,
            scheduling_paused=False,
            message=(
                'Installed and verified. Scheduling resumed. '
                'Saved schedules are checked every five minutes.'
            )
        )
    except Exception:
        if not data.get('installed'):
            # Keep recoverable ownership if task registration may have partly succeeded.
            data['installed'] = {'name': name, 'suffix': data['suffix'], 'root': ROOT, 'os': SYSTEM}
            write_config(data)
        raise


@serialized_startup_action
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
    verify_native_timer(SYSTEM, name)
    startup_state.pause()

    if SYSTEM == 'Linux':
        command(['systemctl', '--user', 'disable', '--now', name + '.timer'])
    elif SYSTEM == 'Darwin':
        if mac_boot_present(name):
            raise RuntimeError(
                "Remove the system LaunchDaemon through macOS "
                "administrator controls first. Scheduling is suspended."
            )
        # bootout is only needed if the owned agent is loaded.
        if query(SYSTEM, name)['active']:
            command(['launchctl', 'bootout', f'gui/{os.getuid()}/{name}'])
    else:
        state = query(SYSTEM, name)
        if state.get('exists', state['active']):
            verify_windows_task(name)
            startup_state.pause()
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
        if os.path.islink(registry):
            return 'unknown'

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
        scheduling_paused=startup_state.is_paused(),
        **startup
    )



def verify_mac_agent(name):
    """Verify the existing folder-owned LaunchAgent."""
    path = target_paths('Darwin', name)[0]

    if os.path.islink(path) or not os.path.isfile(path):
        raise ValueError(
            'LaunchAgent is missing or invalid.'
        )

    with open(path, 'rb') as f:
        definition = plistlib.load(f)

    expected = plistlib.loads(
        mac_plist(sys.executable, name).encode()
    )

    for key in (
        'Label',
        'ProgramArguments',
        'WorkingDirectory',
        'RunAtLoad',
        'StartInterval',
        'StandardOutPath',
        'StandardErrorPath'
    ):
        if definition.get(key) != expected.get(key):
            raise ValueError(
                'LaunchAgent configuration mismatch: ' + key
            )

    unexpected = set(definition) - set(expected) - {'Disabled'}

    if unexpected:
        raise ValueError(
            'Unexpected LaunchAgent settings. '
            'Startup changes refused.'
        )

    return path


import startup_state


def configure_mac_startup(enabled, name):
    """Manage macOS login or authorized boot scheduling."""
    if mac_boot_present(name):
        startup_state.pause()
        verify_mac_boot(name)

        if enabled:
            result = status()

            if not (
                result.get("owned")
                and result.get("active")
                and result.get("before_login") is True
            ):
                raise RuntimeError(
                    "Authorize and enable the system LaunchDaemon "
                    "and disable the login agent first."
                )

            startup_state.resume()
            result["scheduling_paused"] = False
            result["message"] = (
                "Verified macOS boot configuration. "
                "Automatic scheduling resumed."
            )
        else:
            result = status()
            result["scheduling_paused"] = True
            result["message"] = (
                "Automatic scheduling suspended. "
                "The system LaunchDaemon remains registered. "
                "Administrator authorization is required "
                "to disable or remove the OS service."
            )

        return result

    path = verify_mac_agent(name)
    domain = f'gui/{os.getuid()}'
    target = domain + '/' + name

    if enabled:
        startup_state.pause()

        command([
            'launchctl', 'enable', target
        ])

        if not query('Darwin', name)['active']:
            command([
                'launchctl', 'bootstrap', domain, path
            ])

        result = status()

        if not (
            result.get('owned')
            and result.get('active')
            and result.get('startup_enabled') is True
            and result.get('startup_mode') == 'login'
        ):
            raise RuntimeError(
                'macOS login startup could not be verified.'
            )

        startup_state.resume()

        result['scheduling_paused'] = False

        result['message'] = (
            'Automatic startup at macOS login '
            'enabled and verified. Scheduling resumed.'
        )

    else:
        startup_state.pause()

        command([
            'launchctl', 'disable', target
        ])

        result = status()

        if not (
            result.get('owned')
            and result.get('startup_enabled') is False
        ):
            raise RuntimeError(
                'macOS startup disablement could not be verified.'
            )

        result['scheduling_paused'] = True

        result['message'] = (
            'Automatic startup at future macOS logins disabled. '
            'Scheduling suspended. An already admitted job '
            'may finish normally. Configuration was preserved.'
        )

    return result


@serialized_startup_action
def configure_boot(enabled):
    """Manage automatic startup for this folder's owned timer."""

    if SYSTEM not in ('Linux', 'Darwin', 'Windows'):
        raise ValueError(
            'Startup controls are not yet implemented for this OS.'
        )

    data = config()
    name = names(data['suffix'])[SYSTEM]

    if timer_ownership(SYSTEM, name, data) != 'owned':
        raise ValueError(
            'Install this folder\'s own timer first. '
            'No startup settings were changed.'
        )

    if SYSTEM == 'Darwin':
        return configure_mac_startup(enabled, name)

    if SYSTEM == 'Windows':
        return configure_windows_startup(enabled, name)

    repaired = False

    try:
        verify_linux_timer(name)
    except ValueError:
        if not enabled:
            raise

        repaired = repair_linux_timer(name)

    if enabled:
        startup_state.pause()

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

        command(['systemctl', '--user', 'daemon-reload'])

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
            diagnostic = command([
                'systemctl', '--user', 'show',
                name + '.timer', name + '.service',
                '--property=LoadState,ActiveState,SubState,Result',
                '--no-pager'
            ], check=False)

            raise RuntimeError(
                'Automatic boot startup could not be verified. '
                'Scheduling remains suspended. '
                + str(result.get('detail', ''))
                + '\\n'
                + diagnostic.stdout.strip()
            )

        startup_state.resume()

        result['scheduling_paused'] = False

        result['message'] = (
            ('Legacy timer configuration repaired. ' if repaired else '')
            + 'Automatic boot startup enabled and verified. '
            + 'Scheduling resumed.'
        )

    else:
        startup_state.pause()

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

        result['scheduling_paused'] = True

        result['message'] = (
            'Automatic startup disabled. Scheduling suspended. '
            'Timer configuration and user lingering were preserved. '
            'An already running job may finish normally.'
        )

    return result


@serialized_startup_action
def export_windows_boot_task():
    """Prepare an owned Windows task for native boot authorization."""

    if SYSTEM != 'Windows':
        raise ValueError(
            'Windows boot configuration requires Windows.'
        )

    data = config()
    name = names(data['suffix'])[SYSTEM]

    if timer_ownership(SYSTEM, name, data) != 'owned':
        raise ValueError(
            'Install this folder\'s own timer first.'
        )

    verify_windows_task(name)

    definition = windows_startup.task_xml(
        windows_python(),
        SCHEDULER,
        ROOT,
        windows_user_sid(),
        before_login=True
    )

    folder = Path(ROOT) / 'runtime' / 'startup'
    folder.mkdir(parents=True, exist_ok=True)

    destination = folder / (name + '-boot.xml')

    # Export only. Never modify an existing native task here.
    # Never request or store a Windows account password.
    import tempfile

    fd, temporary = tempfile.mkstemp(
        prefix='.boot-task-',
        suffix='.xml',
        dir=str(folder)
    )

    try:
        with os.fdopen(fd, 'w', encoding='utf-16') as f:
            f.write(
                '<?xml version="1.0" encoding="UTF-16"?>\n'
            )
            f.write(definition)

        os.replace(temporary, destination)

    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)

    return {
        'name': name,
        'path': str(destination),
        'startup_mode': 'authorization_required',
        'message': (
            'Windows boot task exported. '
            'Authorize the boot configuration through '
            'Windows Task Scheduler using your own account. '
            'Existing startup settings have not changed.'
        )
    }


import macos_startup


def mac_boot_identity():
    """Resolve the actual macOS installation user's identity."""
    import pwd

    uid = os.getuid()

    if uid != os.geteuid():
        raise ValueError(
            'Run Chizzify without elevated privileges.'
        )

    account = pwd.getpwuid(uid)

    macos_startup.validate_identity(
        account.pw_name, uid
    )

    if account.pw_uid != uid:
        raise ValueError('Account identity mismatch.')

    if os.stat(ROOT).st_uid != uid:
        raise ValueError(
            'The installation must belong to the current user.'
        )

    return account.pw_name, uid, account.pw_dir


@serialized_startup_action
def export_mac_boot_task():
    """Export a non-root LaunchDaemon for administrator review."""

    if SYSTEM != 'Darwin':
        raise ValueError(
            'macOS boot configuration requires macOS.'
        )

    data = config()
    name = names(data['suffix'])[SYSTEM]

    if timer_ownership(SYSTEM, name, data) != 'owned':
        raise ValueError(
            'Install this folder\'s own timer first.'
        )

    verify_mac_agent(name)

    username, uid, home = mac_boot_identity()

    label = macos_startup.daemon_label(name)

    content = macos_startup.daemon_plist(
        name,
        sys.executable,
        SCHEDULER,
        ROOT,
        username,
        uid,
        home
    )

    macos_startup.verify_daemon(
        content,
        name,
        sys.executable,
        SCHEDULER,
        ROOT,
        username,
        uid,
        home
    )

    folder = Path(ROOT) / 'runtime' / 'startup'
    folder.mkdir(parents=True, exist_ok=True)

    destination = folder / (label + '.plist')

    import tempfile

    fd, temporary = tempfile.mkstemp(
        prefix='.boot-daemon-',
        suffix='.plist',
        dir=str(folder)
    )

    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())

        os.replace(temporary, destination)

    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)

    return {
        'name': name,
        'label': label,
        'username': username,
        'path': str(destination),
        'startup_mode': 'authorization_required',
        'message': (
            'macOS boot configuration exported for administrator '
            'review. Existing startup settings have not changed. '
            'Do not run Chizzify itself as root.'
        )
    }



def verify_linux_timer(name, allow_legacy=False):
    """Verify native systemd files and reject overridden units."""
    import stat

    paths = target_paths('Linux', name)
    expected = linux_units(sys.executable, name)

    for filename, content in zip(paths, expected):
        info = os.lstat(filename)

        if not stat.S_ISREG(info.st_mode):
            raise ValueError('Invalid systemd unit: ' + filename)

        if info.st_uid != os.getuid():
            raise ValueError('Systemd unit owner mismatch.')

        if info.st_mode & 0o022:
            raise ValueError('Systemd unit is writable by other users.')

        actual = Path(filename).read_text(encoding='utf-8')

        if actual.strip() != content.strip():
            legacy = content.replace(
                'WorkingDirectory=' + unit_working_directory(ROOT),
                'WorkingDirectory=' + unit_quote(ROOT),
                1
            )

            if not (
                allow_legacy
                and filename == paths[0]
                and legacy != content
                and actual.strip() == legacy.strip()
            ):
                raise ValueError(
                    'Systemd unit differs from the expected configuration: '
                    + filename
                )

        unit = os.path.basename(filename)

        fragment = command([
            'systemctl', '--user', 'show', unit,
            '--property=FragmentPath', '--value'
        ]).stdout.strip()

        if os.path.abspath(fragment) != os.path.abspath(filename):
            raise ValueError('Unexpected systemd unit location.')

        overrides = command([
            'systemctl', '--user', 'show', unit,
            '--property=DropInPaths', '--value'
        ]).stdout.strip()

        if overrides:
            raise ValueError(
                'Systemd overrides detected. Automatic adoption refused.'
            )

    return True



def repair_linux_timer(name):
    """Repair only an owned, exact legacy systemd configuration."""
    import tempfile
    import stat

    if SYSTEM != 'Linux':
        raise ValueError('Linux timer repair requires Linux.')

    data = config()

    if timer_ownership('Linux', name, data) != 'owned':
        raise ValueError('Timer ownership could not be verified.')

    verify_linux_timer(name, allow_legacy=True)

    service_path = Path(target_paths('Linux', name)[0])
    expected = linux_units(sys.executable, name)[0]
    actual = service_path.read_text(encoding='utf-8')

    if actual.strip() == expected.strip():
        return False

    legacy = expected.replace(
        'WorkingDirectory=' + unit_working_directory(ROOT),
        'WorkingDirectory=' + unit_quote(ROOT),
        1
    )

    if actual.strip() != legacy.strip():
        raise ValueError('Unrecognized legacy service configuration.')

    startup_state.pause()

    info = service_path.lstat()

    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o022
    ):
        raise ValueError('Unsafe systemd service configuration.')

    fd, temporary = tempfile.mkstemp(
        prefix='.chizzify-repair-',
        dir=str(service_path.parent)
    )

    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(expected)
            f.flush()
            os.fsync(f.fileno())

        verify_linux_timer(name, allow_legacy=True)

        if service_path.read_text(encoding='utf-8') != actual:
            raise RuntimeError(
                'Service configuration changed during repair.'
            )

        os.replace(temporary, service_path)

    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)

    command(['systemctl', '--user', 'daemon-reload'])

    verify_linux_timer(name)

    return True


def verify_native_timer(system, name):
    """Verify the actual native registration."""
    if system == 'Linux':
        return verify_linux_timer(name)

    if system == 'Darwin':
        return verify_mac_agent(name)

    if system == 'Windows':
        return verify_windows_task(name)

    raise ValueError('Unsupported operating system.')


@serialized_startup_action
def adopt_legacy():
    """Restore missing metadata only for a verified existing timer."""
    import stat

    if SYSTEM not in ('Linux', 'Darwin', 'Windows'):
        raise ValueError('Unsupported operating system.')

    data = config()

    if data.get('os') != SYSTEM:
        raise ValueError('Saved operating system does not match.')

    name = names(data['suffix'])[SYSTEM]
    ownership = timer_ownership(SYSTEM, name, data)

    if ownership == 'owned':
        verify_native_timer(SYSTEM, name)
        return dict(
            status(),
            message='Existing timer ownership is already verified.'
        )

    if ownership != 'unverified':
        raise ValueError(
            'An existing ownership record is required. '
            'Automatic adoption refused.'
        )

    if data.get('installed') is not None:
        raise ValueError(
            'Conflicting installation metadata. Adoption refused.'
        )

    registry = registry_path(SYSTEM, name)
    info = os.lstat(registry)

    if not stat.S_ISREG(info.st_mode):
        raise ValueError('Invalid ownership registry.')

    if SYSTEM != 'Windows':
        if info.st_uid != os.getuid():
            raise ValueError('Registry owner mismatch.')

        if info.st_mode & 0o022:
            raise ValueError('Unsafe ownership registry permissions.')

    with open(registry, encoding='utf-8') as f:
        record = json.load(f)

    if record.get('root') != ROOT:
        raise ValueError('Ownership record belongs to another folder.')

    verify_native_timer(SYSTEM, name)

    data['installed'] = {
        'name': name,
        'suffix': data['suffix'],
        'root': ROOT,
        'os': SYSTEM
    }

    write_config(data)

    return dict(
        status(),
        message=(
            'Legacy ownership restored. Native startup settings, '
            'suspension state and saved schedules were preserved.'
        )
    )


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
        help='Enable owned automatic startup'
    )
    actions.add_argument(
        '--disable-boot', action='store_true',
        help='Disable owned automatic startup without deleting it'
    )
    actions.add_argument(
        '--export-windows-boot',
        action='store_true',
        help='Export a Windows boot task for native authorization'
    )
    actions.add_argument(
        '--export-macos-boot',
        action='store_true',
        help='Export a macOS boot configuration for authorization'
    )
    actions.add_argument(
        '--adopt-legacy',
        action='store_true',
        help='Restore verified legacy timer ownership metadata'
    )
    args = ap.parse_args()
    try:
        if args.suffix or args.os:
            save_settings(args.suffix or config()['suffix'], args.os or SYSTEM)
        if args.dry:
            print(json.dumps({'name': names(config()['suffix'])[SYSTEM], 'os': SYSTEM}, indent=2))
            return 0
        if args.adopt_legacy:
            result = adopt_legacy()
        elif args.export_macos_boot:
            result = export_mac_boot_task()
        elif args.export_windows_boot:
            result = export_windows_boot_task()
        elif args.enable_boot:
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
