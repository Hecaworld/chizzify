"""Dependency-free local system installer. All commands/download sources are allowlisted."""
import hashlib
import hmac
import json
import os
from pathlib import Path
import platform
import re
import secrets
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.error
import urllib.request
import webbrowser
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

ROOT = Path(__file__).resolve().parents[1]
SYSTEM = platform.system()
VENDOR = ROOT / 'vendor' / 'ffmpeg' / 'bin'
TOKEN = secrets.token_urlsafe(32)
LOCK = threading.RLock()
STATE = {'state': 'idle', 'action': '', 'ok': None, 'message': '', 'checks': {}, 'log': '', 'app_url': None}
APP_PROCESS = None
APP_LOG = None
PORT = 0
LOG_PATH = ROOT / 'logs' / 'system_setup.log'
SAMPLE = ROOT / 'temp_assets' / 'installation_check' / 'media-check.mp4'


def python_path():
    return ROOT / 'venv' / ('Scripts/python.exe' if SYSTEM == 'Windows' else 'bin/python')


def environment():
    env = dict(os.environ)
    env['PATH'] = str(VENDOR) + os.pathsep + env.get('PATH', '')
    env['PYTHONUNBUFFERED'] = '1'
    # Explicitly isolate accounts even when a home settings file exists.
    env['CHIZZIFY_ENV_FILE'] = str(ROOT / 'chizzify.env')
    return env


def log(message):
    text = str(message)
    with LOCK:
        STATE['log'] = (STATE['log'] + text + '\n')[-24000:]
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LOG_PATH.open('a', encoding='utf-8') as f:
        f.write(text + '\n')


def command(args, timeout=90, cwd=None, stream=False):
    if stream:
        # A file-backed pipe avoids blocked readline loops when pip stalls without emitting a newline.
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='chizzify-log-') as temp, open(Path(temp)/'output.log', 'wb') as output, open(Path(temp)/'output.log', 'rb') as reader:
            proc = subprocess.Popen([str(a) for a in args], cwd=str(cwd or ROOT), env=environment(),
                                    stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT)
            start, position = time.monotonic(), 0
            try:
                while True:
                    reader.seek(position)
                    block = reader.read()
                    if block:
                        position += len(block)
                        log(block.decode('utf-8', errors='replace').rstrip())
                    rc = proc.poll()
                    if rc is not None:
                        reader.seek(position)
                        tail = reader.read()
                        if tail: log(tail.decode('utf-8', errors='replace').rstrip())
                        if rc: raise RuntimeError('Installation command failed (exit ' + str(rc) + '). Read the setup log above.')
                        return ''
                    if time.monotonic() - start > timeout:
                        raise RuntimeError('Installation timed out. Check your connection and retry.')
                    time.sleep(0.2)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try: proc.wait(timeout=10)
                    except subprocess.TimeoutExpired: proc.kill(); proc.wait()
    result = subprocess.run([str(a) for a in args], cwd=str(cwd or ROOT), env=environment(),
                            stdin=subprocess.DEVNULL, capture_output=True, text=True,
                            encoding='utf-8', errors='replace', timeout=timeout)
    if result.returncode:
        raise RuntimeError((result.stderr or result.stdout or 'Command failed')[-2000:])
    return result.stdout


def ffmpeg_checks(folder=None):
    path = (str(folder) + os.pathsep if folder else '') + environment()['PATH']
    ff, fp = shutil.which('ffmpeg', path=path), shutil.which('ffprobe', path=path)
    if not (ff and fp): return {'ok': False, 'detail': 'FFmpeg and/or ffprobe are missing.'}
    try:
        filters = command([ff, '-hide_banner', '-filters'])
        encoders = command([ff, '-hide_banner', '-encoders'])
        command([fp, '-version'])
        missing = [label for value, label in [('subtitles', 'subtitles/libass'), ('libx264', 'H.264/libx264'), ('libmp3lame', 'MP3/libmp3lame')] if value not in (filters if value == 'subtitles' else encoders)]
        return {'ok': not missing, 'detail': ('Missing: ' + ', '.join(missing)) if missing else 'Video, audio and caption tools are ready.', 'ffmpeg': ff, 'ffprobe': fp}
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
        return {'ok': False, 'detail': str(e)}


def inspect_system():
    packages = {'ok': False, 'detail': 'Python packages are not installed yet.'}
    if python_path().is_file():
        try:
            command([python_path(), '-c', 'import google.genai, google.oauth2, googleapiclient, edge_tts, PIL, requests, pydantic, tzdata'], timeout=45)
            packages = {'ok': True, 'detail': 'Required Python packages are installed.'}
        except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
            packages['detail'] = 'Python packages need installation or repair. ' + str(e)[:300]
    checks = {'python': {'ok': sys.version_info >= (3, 10) and struct.calcsize('P') == 8,
                         'detail': 'Python ' + platform.python_version() + ' (' + platform.machine() + ')'},
              'packages': packages, 'media': ffmpeg_checks(),
              'settings': {'ok': (ROOT/'chizzify.env').is_file(), 'detail': 'Channel settings are kept in this folder.'},
              'sample': {'ok': SAMPLE.is_file(), 'detail': 'Local video test has run.' if SAMPLE.is_file() else 'Run the local video test after installation.'}}
    checks['ready'] = all(checks[k]['ok'] for k in ['python', 'packages', 'media', 'settings'])
    return checks


def check_url(url):
    parsed = urlparse(url)
    allowed = {'api.github.com', 'github.com', 'release-assets.githubusercontent.com', 'objects.githubusercontent.com',
               'www.osxexperts.net', 'osxexperts.net'}
    if parsed.scheme != 'https' or parsed.hostname not in allowed:
        raise ValueError('Download source is not approved: ' + str(parsed.hostname))


def download(url, dest, max_bytes=600*1024*1024):
    check_url(url)
    log('Downloading ' + urlparse(url).hostname + '/' + Path(urlparse(url).path).name)
    req = urllib.request.Request(url, headers={'User-Agent': 'Chizzify-Setup/1.5', 'Accept': 'application/vnd.github+json' if 'api.github.com' in url else '*/*'})
    with urllib.request.urlopen(req, timeout=60) as response, open(dest, 'wb') as f:
        check_url(response.geturl())
        size, reported = 0, 0
        while True:
            data = response.read(1024*1024)
            if not data: break
            size += len(data)
            if size > max_bytes: raise RuntimeError('Download exceeded its allowed size.')
            f.write(data)
            if size - reported >= 20*1024*1024:
                log('Downloaded ' + str(size//(1024*1024)) + ' MB…'); reported = size
    return Path(dest)


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1024*1024), b''): h.update(block)
    return h.hexdigest()


def verify(path, expected):
    if not re.fullmatch('[0-9a-fA-F]{64}', expected or '') or not hmac.compare_digest(sha256(path), expected.lower()):
        raise RuntimeError('Download checksum verification failed. No downloaded program was installed.')


def extract_binaries(archive, target, expected):
    """Read regular files by basename only; never extract archive paths, links or devices."""
    target = Path(target); target.mkdir(parents=True, exist_ok=True)
    found = set()
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():
                name = Path(info.filename.replace('\\', '/')).name
                if name not in expected or info.is_dir(): continue
                if (info.external_attr >> 16) & 0o170000 == 0o120000: raise RuntimeError('Archive contains a symbolic link instead of a program.')
                if name in found or info.file_size > 400*1024*1024: raise RuntimeError('Unexpected or duplicate executable in archive.')
                with z.open(info) as src, open(target/name, 'wb') as dst: shutil.copyfileobj(src, dst)
                found.add(name)
    else:
        with tarfile.open(archive, 'r:*') as tar:
            for info in tar:
                name = Path(info.name).name
                if name not in expected: continue
                if not info.isfile() or name in found or info.size > 400*1024*1024: raise RuntimeError('Archive contains an invalid executable.')
                with tar.extractfile(info) as src, open(target/name, 'wb') as dst: shutil.copyfileobj(src, dst)
                found.add(name)
    if found != set(expected): raise RuntimeError('Archive does not contain all required video tools.')
    for name in found: (target/name).chmod(0o755)


def install_media():
    if ffmpeg_checks()['ok']:
        log('Existing FFmpeg already supports the required features; keeping it.'); return
    machine = platform.machine().lower()
    arm = machine in ('arm64','aarch64')
    if machine not in ('arm64','aarch64','amd64','x86_64'):
        raise RuntimeError('Automatic video-tool installation supports 64-bit Intel/AMD and ARM64 computers.')
    with tempfile.TemporaryDirectory(prefix='chizzify-media-') as temp:
        temp = Path(temp); staged = temp/'bin'; staged.mkdir()
        if SYSTEM in ('Windows','Linux'):
            # GitHub supplies SHA-256 asset digests; a checksum-file fallback supports older release metadata.
            metadata = download('https://api.github.com/repos/BtbN/FFmpeg-Builds/releases/latest', temp/'release.json', 8*1024*1024)
            release = json.loads(metadata.read_text())
            arch = ('winarm64' if arm else 'win64') if SYSTEM == 'Windows' else ('linuxarm64' if arm else 'linux64')
            ext = '.zip' if SYSTEM == 'Windows' else '.tar.xz'
            name = 'ffmpeg-master-latest-' + arch + '-gpl' + ext
            assets = {a['name']: a for a in release['assets']}
            asset = assets.get(name)
            if not asset: raise RuntimeError('The video-tool publisher has no matching ' + arch + ' download.')
            archive = download(asset['browser_download_url'], temp/name)
            digest = asset.get('digest', '')
            if digest.startswith('sha256:'): digest = digest[7:]
            else:
                checksum = assets.get('checksums.sha256')
                if not checksum: raise RuntimeError('Publisher did not supply a SHA-256 checksum.')
                manifest = download(checksum['browser_download_url'], temp/'checksums', 4*1024*1024).read_text()
                digest = next((line.split()[0] for line in manifest.splitlines() if line.split() and line.split()[-1].lstrip('*') == name), '')
            verify(archive, digest)
            extract_binaries(archive, staged, ['ffmpeg.exe','ffprobe.exe'] if SYSTEM == 'Windows' else ['ffmpeg','ffprobe'])
        elif SYSTEM == 'Darwin':
            sources = {
                True: [('ffmpeg','ffmpeg902arm.zip','762f16b2913b8d3b8fdb8092df12b691053b035b13ae9b88205513c55cb8e71e'),
                       ('ffprobe','ffprobe902arm.zip','e9d3ad989b11d1ff4e3b0d140df170a6b38f194f83ac77f0e05a127a0f3a0ae4')],
                False: [('ffmpeg','ffmpeg80intel.zip','df3f1e3facdc1ae0ad0bd898cdfb072fbc9641bf47b11f172844525a05db8d11'),
                        ('ffprobe','ffprobe80intel.zip','5228e651e2bd67bb55819b27f6138351587b16d2b87446007bf35b7cf930d891')]}
            for binary, filename, digest in sources[arm]:
                archive = download('https://www.osxexperts.net/'+filename, temp/filename)
                extract_binaries(archive, staged, [binary])
                verify(staged/binary, digest)
        else: raise RuntimeError('Unsupported operating system.')
        checked = ffmpeg_checks(staged)
        if not checked['ok']: raise RuntimeError('Downloaded video tools could not run: ' + checked['detail'])
        # Stage within the destination filesystem and atomically publish each verified binary.
        VENDOR.mkdir(parents=True, exist_ok=True)
        for binary in staged.iterdir():
            dest = VENDOR/binary.name
            shutil.copy2(binary, str(dest)+'.new')
            os.replace(str(dest)+'.new', dest)
        log('Verified FFmpeg and ffprobe installed privately in this application folder.')


def install_packages():
    if inspect_system()['packages']['ok'] and (ROOT/'chizzify.env').is_file():
        log('Python packages and settings are already installed.'); return
    log('Installing this folder’s private Python environment and application packages…')
    command([sys.executable, ROOT/'install.py'], timeout=3600, stream=True)
    if not inspect_system()['packages']['ok']: raise RuntimeError('Python dependencies did not pass their import check.')


def test_media():
    checked = ffmpeg_checks()
    if not checked['ok']: raise RuntimeError('Install video tools first: ' + checked['detail'])
    folder = SAMPLE.parent; folder.mkdir(parents=True, exist_ok=True)
    # Work with simple relative names so caption rendering also handles Windows drive/path escaping.
    (folder/'check.srt').write_text('1\n00:00:00,000 --> 00:00:02,000\nChizzify: video, audio and captions work.\n', encoding='utf-8')
    target = folder/'pending.mp4'
    command([checked['ffmpeg'],'-y','-f','lavfi','-i','color=c=0x143e69:s=360x640:r=24:d=2',
             '-f','lavfi','-i','sine=frequency=440:duration=2','-vf','subtitles=check.srt',
             '-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac','-shortest',target], timeout=120, cwd=folder)
    data = json.loads(command([checked['ffprobe'],'-v','error','-show_streams','-of','json',target]))
    if not {'audio','video'} <= {x['codec_type'] for x in data.get('streams', [])}:
        raise RuntimeError('The local video test is missing its audio or video stream.')
    os.replace(target,SAMPLE)
    log('Local test passed: H.264 video, audio, and burned-in subtitles. This is a tools test, not a cloud-service test.')


def open_app():
    global APP_PROCESS, APP_LOG
    checks = inspect_system()
    if not checks['ready']: raise RuntimeError('Complete installation first; one or more system checks are not ready.')
    if APP_PROCESS and APP_PROCESS.poll() is None:
        return STATE['app_url']
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    APP_LOG = open(ROOT/'logs'/'setup_page.log','a',encoding='utf-8')
    # Let setup_keys bind its own free port. A random handoff nonce identifies this exact child.
    handshake = ROOT/'temp_assets'/('setup-ready-'+secrets.token_hex(12)+'.json')
    handshake.parent.mkdir(exist_ok=True)
    env = environment()
    env['CHIZZIFY_READY_FILE'] = str(handshake)
    env['CHIZZIFY_INSTALLER_URL'] = 'http://127.0.0.1:'+str(PORT)+'/'
    APP_PROCESS = subprocess.Popen([str(python_path()), str(ROOT/'chizzify.py'),'setup','--no-browser'],
                                   cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=APP_LOG, stderr=subprocess.STDOUT)
    deadline = time.monotonic()+45
    try:
        while time.monotonic()<deadline:
            if APP_PROCESS.poll() is not None: raise RuntimeError('The account setup page stopped. Read logs/setup_page.log and use Repair packages.')
            if handshake.is_file():
                data = json.loads(handshake.read_text())
                url = data['url']
                parsed = urlparse(url)
                if parsed.scheme != 'http' or parsed.hostname != '127.0.0.1' or not parsed.port:
                    raise RuntimeError('Invalid setup-page handoff.')
                return url
            time.sleep(.15)
        APP_PROCESS.terminate()
        raise RuntimeError('The setup page did not become ready within 45 seconds. See logs/setup_page.log.')
    finally:
        if handshake.exists(): handshake.unlink()


def snapshot():
    with LOCK: return dict(STATE)


def start_action(action, system):
    allowed = {'all','packages','media','test','check','open','repair'}
    if action not in allowed: raise ValueError('Unknown installer action.')
    if system != SYSTEM: raise ValueError('Choose this computer’s detected operating system: '+SYSTEM+'.')
    with LOCK:
        if STATE['state']=='running': raise ValueError('Wait for the current setup action to finish.')
        if action in ('all','packages','media','repair'):
            lock = ROOT/'logs'/'.scheduler.lock'
            if lock.exists() and time.time()-lock.stat().st_mtime < 6*3600:
                raise ValueError('A video job is running. Let it finish before installing or repairing components.')
            schedule = ROOT/'schedule.json'
            if schedule.is_file():
                try:
                    saved = json.loads(schedule.read_text())
                    if any(isinstance(v,dict) and v.get('enabled') for v in saved.values()):
                        raise ValueError('Pause this folder’s jobs in Schedule and save before changing components. Its timer and other timers are left alone.')
                except json.JSONDecodeError: raise ValueError('The saved schedule is unreadable; repair that file before changing components.')
        STATE.update(state='running',action=action,ok=None,message='Working…',log='')
    threading.Thread(target=worker,args=(action,),daemon=True).start()


def worker(action):
    ok, message, url = False, '', None
    try:
        if action in ('all','packages','media','repair') and APP_PROCESS and APP_PROCESS.poll() is None:
            APP_PROCESS.terminate()
            try: APP_PROCESS.wait(timeout=10)
            except subprocess.TimeoutExpired: APP_PROCESS.kill(); APP_PROCESS.wait()
            if APP_LOG: APP_LOG.close()
            with LOCK: STATE['app_url'] = None
        if action in ('media','all'): install_media()
        if action in ('packages','all','repair'):
            if action=='repair':
                command([sys.executable,ROOT/'install.py'],timeout=3600,stream=True)
                command([python_path(),'-m','pip','install','--upgrade','--force-reinstall','-r',ROOT/'requirements.txt'],timeout=3600,stream=True)
            else: install_packages()
        if action in ('test','all'): test_media()
        if action=='open': url=open_app()
        checks=inspect_system()
        if action=='repair' and not checks.get('packages',{}).get('ok'):
            raise RuntimeError('Python package repair did not pass its import check. Read the component details.')
        if action=='all' and not checks.get('ready'):
            raise RuntimeError('Installation finished but required system checks did not pass. Read the component details and retry.')
        if action=='check':
            ok=checks['ready']; message='System components are ready.' if ok else 'Some system components still need installation.'
        else:
            ok=True;message='System installation and local tools test passed. Continue to accounts and channel setup.' if action=='all' else 'Finished. Review the checks below.'
    except Exception as e:
        message=str(e);log(message)
        try: checks=inspect_system()
        except Exception: checks={}
    with LOCK:
        STATE.update(state='done',ok=ok,message=message,checks=checks)
        if url: STATE['app_url']=url


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args): pass

    def send(self,status,body,ctype='application/json; charset=utf-8'):
        data=body.encode() if isinstance(body,str) else body
        self.send_response(status)
        self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',"default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; media-src 'self'; base-uri 'none'; frame-ancestors 'none'")
        self.end_headers();self.wfile.write(data)

    def handle_request(self,method):
        port=self.server.server_address[1]
        if self.headers.get('Host') not in ('127.0.0.1:'+str(port),'localhost:'+str(port)):
            return self.send(403,json.dumps({'ok':False,'error':'Forbidden host.'}))
        parsed=urlparse(self.path)
        if method=='GET' and parsed.path=='/':
            page=(ROOT/'bootstrap'/'installer.html').read_text(encoding='utf-8')
            return self.send(200,page.replace('__TOKEN__',json.dumps(TOKEN)),'text/html; charset=utf-8')
        provided=(parse_qs(parsed.query).get('token') or [''])[0] if parsed.path=='/sample' else self.headers.get('X-Setup-Token','')
        if not hmac.compare_digest(provided,TOKEN):
            return self.send(403,json.dumps({'ok':False,'error':'Reload the installer page and try again.'}))
        if method=='GET' and parsed.path=='/sample' and SAMPLE.is_file():
            return self.send(200,SAMPLE.read_bytes(),'video/mp4')
        if method=='GET' and parsed.path=='/api/state':
            return self.send(200,json.dumps({'ok':True,**snapshot(),'detected_os':SYSTEM,'root':str(ROOT)}))
        if method=='POST' and parsed.path=='/api/action':
            try:
                size=int(self.headers.get('Content-Length','0'))
                if size<0 or size>4096: raise ValueError('Invalid request size.')
                body=json.loads(self.rfile.read(size))
                if not isinstance(body,dict): raise ValueError('Expected a setup action.')
                start_action(body.get('action'),body.get('os'))
                return self.send(200,json.dumps({'ok':True}))
            except (ValueError,TypeError) as e:
                return self.send(400,json.dumps({'ok':False,'error':str(e)}))
        return self.send(404,json.dumps({'ok':False,'error':'Not found.'}))

    def do_GET(self): self.handle_request('GET')
    def do_POST(self): self.handle_request('POST')


def serve():
    global PORT
    if struct.calcsize('P') != 8: raise RuntimeError('Chizzify’s guided installer requires 64-bit Python.')
    ROOT.joinpath('logs').mkdir(exist_ok=True)
    with LOCK: STATE['checks']=inspect_system()
    server=None
    for port in range(8750,8765):
        try: server=ThreadingHTTPServer(('127.0.0.1',port),Handler);break
        except OSError: pass
    if server is None: raise RuntimeError('Local installer ports are busy. Close an older setup window and retry.')
    PORT=server.server_address[1]
    url='http://127.0.0.1:'+str(PORT)+'/'
    print('Chizzify complete system setup: '+url+'\nKeep this window open while using setup. Ctrl+C stops setup pages; installed timers are not removed.')
    threading.Timer(.5,lambda:webbrowser.open(url)).start()
    try: server.serve_forever()
    except KeyboardInterrupt: print('\nSetup stopped.')
    finally:
        server.server_close()
        if APP_PROCESS and APP_PROCESS.poll() is None:
            APP_PROCESS.terminate()
            try: APP_PROCESS.wait(timeout=10)
            except subprocess.TimeoutExpired: APP_PROCESS.kill();APP_PROCESS.wait()
        if APP_LOG: APP_LOG.close()
