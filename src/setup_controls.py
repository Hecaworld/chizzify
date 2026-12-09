"""Allowlisted background setup actions; no browser-supplied shell commands."""
import os
import subprocess
import sys
import threading
import uuid
import envload
import install_tick

LOCK = threading.Lock()
STATE = {'state': 'idle', 'action': '', 'output': '', 'ok': None}
ROOT = install_tick.ROOT


def snapshot():
    with LOCK:
        return dict(STATE)


def save_timer(suffix, system):
    with LOCK:
        if STATE['state'] == 'running':
            raise ValueError('Wait for the current setup action to finish before saving.')
        return install_tick.save_settings(suffix, system)


def start(action, system):
    if system != install_tick.SYSTEM:
        raise ValueError('Choose the detected operating system. This page controls only this computer.')
    allowed = {
        'install', 'remove', 'check', 'doctor', 'tick',
        'enable-boot', 'disable-boot',
        'export-windows-boot', 'export-macos-boot'
    }
    if action not in allowed:
        raise ValueError('Unknown setup action.')
    if action in ('enable-boot', 'disable-boot'):
        if system not in ('Linux', 'Darwin', 'Windows'):
            raise ValueError(
                'Automatic startup is unsupported on this OS.'
            )

    if action == 'export-windows-boot' and system != 'Windows':
        raise ValueError(
            'Windows boot authorization requires Windows.'
        )

    if action == 'export-macos-boot' and system != 'Darwin':
        raise ValueError(
            'macOS boot authorization requires macOS.'
        )

    with LOCK:
        if STATE['state'] == 'running':
            raise ValueError('A setup action is still running. Wait for its result.')
        STATE.update(state='running', action=action, output='Working…', ok=None)
    threading.Thread(target=worker, args=(action,), daemon=True).start()
    return snapshot()


def worker(action):
    ok, output = False, ''
    try:
        if action in (
            'export-windows-boot', 'export-macos-boot'
        ):
            exporter = (
                install_tick.export_windows_boot_task
                if action == 'export-windows-boot'
                else install_tick.export_mac_boot_task
            )

            result = exporter()
            output = result['message'] + '\n' + result['path']
            ok = True

        elif action in ('enable-boot', 'disable-boot'):
            result = install_tick.configure_boot(
                action == 'enable-boot'
            )
            output = result.get('message') or result.get(
                'startup_detail', ''
            )
            ok = True

        elif action in ('install', 'remove', 'check'):
            result = {'install': install_tick.install, 'remove': install_tick.remove, 'check': install_tick.status}[action]()
            output = result.get('message') or result.get('detail', '')
            if result.get('name'):
                output = result['name'] + '\n' + output
            if action == 'check':
                suspended = (
                    result.get('owned') is True
                    and result.get('installed') is True
                    and result.get('scheduling_paused') is True
                )

                if suspended:
                    output += (
                        '\\nScheduling is suspended. '
                        'Saved schedules are preserved.'
                    )

                ok = bool(result.get('active') or suspended)
            else:
                ok = True
        else:
            os.makedirs(os.path.join(ROOT, 'logs'), exist_ok=True)
            path = os.path.join(ROOT, 'logs', 'setup_' + action + '_' + uuid.uuid4().hex[:8] + '.log')
            with open(path, 'w', encoding='utf-8') as log:
                result = subprocess.run([sys.executable, os.path.join(ROOT, 'chizzify.py'), action],
                                        cwd=ROOT, env=envload.child_env(), stdout=log, stderr=subprocess.STDOUT,
                                        timeout=4 * 3600 if action == 'tick' else 90)
            with open(path, encoding='utf-8', errors='replace') as log:
                output = log.read()[-20000:]
            output += '\nFull output: ' + os.path.relpath(path, ROOT)
            ok = result.returncode == 0
        if action == 'tick':
            output += '\nThis checks saved times. Jobs outside the catch-up window are not started. Use Create a video for an immediate manual video.'
    except Exception as e:
        output = str(e)
    with LOCK:
        STATE.update(state='done', ok=ok, output=output or 'Finished.')
