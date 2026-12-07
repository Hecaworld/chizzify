"""Shared start-up for every Chizzify script, identical on Linux, macOS and Windows.

* Reads the project chizzify.env (or legacy ~/.chizzify.env when no project file exists)
  straight into the program, so nobody has to `source` anything.
* Real environment variables win over the file.
* Makes the working folder the project folder, so relative paths (videos, logs, temp_assets...) always work,
  even from a scheduled task.
* Forces UTF-8 console output so titles with curly quotes never crash a scheduled run on Windows.
"""
import asyncio
import os
import re
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # the project folder (parent of src)
_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$")
_done = False
FROM_FILE: set = set()      # names that init() copied out of chizzify.env (or the active account profile) into os.environ


def configured_value(value) -> bool:
    text = str(value or "").strip().lower()
    return text not in {"", "12345", "paste-key-here", "paste-here", "your-api-key", "your-key-here"}


def env_path() -> str:
    """All systems: chizzify.env in the project folder; legacy ~/.chizzify.env is a fallback.
    CHIZZIFY_ENV_FILE overrides both. If only ~/.chizzify.env exists, that legacy file is used."""
    override = os.environ.get("CHIZZIFY_ENV_FILE")
    if override:
        return os.path.expanduser(override)
    home_file, project_file = os.path.expanduser("~/.chizzify.env"), os.path.join(ROOT, "chizzify.env")
    return project_file if os.path.exists(project_file) or not os.path.exists(home_file) else home_file


def split_value(raw: str) -> tuple[str, str]:
    """'"abc" # note' -> ('abc', '# note');  'abc # note' -> ('abc', '# note');  '"a # b"' -> ('a # b', '')."""
    raw = raw.strip()
    if raw[:1] in ("'", '"'):
        end = raw.find(raw[0], 1)
        if end != -1:
            rest = raw[end + 1:].strip()
            return raw[1:end], (rest if rest.startswith("#") else "")
    if " #" in raw:
        val, _, note = raw.partition(" #")
        return val.rstrip(), "#" + note
    return raw, ""


def parse(path: str) -> dict:
    """KEY=value lines; quotes are stripped; # comments (whole-line or after a value) are ignored."""
    out = {}
    with open(path, encoding="utf-8-sig") as f:        # utf-8-sig: tolerates the BOM Windows Notepad adds
        for ln in f:
            if ln.lstrip().startswith("#"):
                continue
            m = _LINE.match(ln.rstrip("\r\n"))
            if m:
                out[m.group(1)] = split_value(m.group(2))[0]
    return out


def _find_ffmpeg() -> None:
    """Scheduled jobs (cron, launchd, Task Scheduler) often start with a short PATH. If ffmpeg is not on it,
    look in the places package managers install it and add that folder."""
    vendor = os.path.join(ROOT, "vendor", "ffmpeg", "bin")
    exe = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    if os.path.isfile(os.path.join(vendor, exe)):
        os.environ["PATH"] = vendor + os.pathsep + os.environ.get("PATH", "")
        return
    if shutil.which("ffmpeg"):
        return
    if os.name == "nt":
        folders = [os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Links"),
                   r"C:\ProgramData\chocolatey\bin", os.path.expanduser(r"~\scoop\shims")]
    else:
        folders = ["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/snap/bin"]
    exe = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    for folder in folders:
        if os.path.isfile(os.path.join(folder, exe)):
            os.environ["PATH"] = folder + os.pathsep + os.environ.get("PATH", "")
            return


def init(chdir: bool = True) -> None:
    global _done
    if _done:
        return
    _done = True
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    if os.name == "nt":
        try:
            asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
        except Exception:
            pass
    path = env_path()
    if os.path.exists(path):
        for key, val in parse(path).items():
            # A real, filled-in environment variable wins over the file. An empty or placeholder one
            # ("paste-key-here", "12345") must not: it would hide the key you saved in the file.
            if key not in os.environ or not configured_value(os.environ.get(key)):
                os.environ[key] = val
                FROM_FILE.add(key)
    # Publishing credentials always follow the explicitly selected local profile.
    # This also corrects stale exported variables inherited by child upload jobs.
    try:
        from pathlib import Path
        marker = Path(ROOT) / '.local_accounts' / 'active_profile'
        if marker.is_file():
            name = marker.read_text(encoding='utf-8').strip()
            if re.fullmatch(r'[A-Za-z0-9_-]{1,48}', name):
                profile = Path(ROOT) / '.local_accounts' / (name + '.json')
                if profile.is_file():
                    import json
                    values = json.loads(profile.read_text(encoding='utf-8')).get('credentials', {})
                    keys = ('YOUTUBE_CLIENT_ID', 'YOUTUBE_CLIENT_SECRET', 'YOUTUBE_REFRESH_TOKEN',
                            'YOUTUBE_CHANNEL_ID', 'FB_PAGE_ID', 'FB_PAGE_ACCESS_TOKEN',
                            'IG_USER_ID', 'IG_ACCESS_TOKEN')
                    for key in keys:
                        if isinstance(values.get(key), str):
                            os.environ[key] = values[key]
                            FROM_FILE.add(key)
    except (OSError, ValueError, TypeError):
        pass  # Preserve legacy configuration if profile data is unreadable.
    _find_ffmpeg()
    if chdir and not os.environ.get("CHIZZIFY_NO_CHDIR"):
        os.chdir(ROOT)


def child_env() -> dict:
    """Environment for a program started from the setup page (a video job). Values this process only copied from
    chizzify.env at start-up are left out, so the child re-reads the file and sees keys saved since then.
    Variables you really exported in your shell are passed on unchanged."""
    return {k: v for k, v in os.environ.items() if k not in FROM_FILE}
