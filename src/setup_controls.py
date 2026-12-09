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
        'enable-boot', 'disable-boot'
    }
    if action not in allowed:
        raise ValueError('Unknown setup action.')
    if action in ('enable-boot', 'disable-boot'):
        if system != 'Linux':
            raise ValueError(
                'Explicit boot startup controls currently support Linux only.'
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
        if action in ('enable-boot', 'disable-boot'):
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
            ok = result.get('active', True) if action == 'check' else True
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
