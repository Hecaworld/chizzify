#!/usr/bin/env python3
"""Chizzify installer. Works the same on Linux, macOS and Windows. Needs only Python 3.10 or newer.

    python install.py                 normal install
    python install.py --with-kokoro   also install the offline backup voice (large download)
    python install.py --skip-pip      do not install Python packages (you manage them yourself)
    python install.py --no-font       do not download the caption font
    python install.py --import-from PATH   copy your files from an older Chizzify folder (never overwrites)

Safe to run again: it never overwrites your settings file.
"""
import argparse
import os
import platform
import shutil
import subprocess
import sys
import urllib.request

ROOT = os.path.dirname(os.path.abspath(__file__))
VENV = os.path.join(ROOT, "venv")
FONT_URL = "https://github.com/google/fonts/raw/main/ofl/lilitaone/LilitaOne-Regular.ttf"
FONT_FILE = os.path.join(ROOT, "fonts", "LilitaOne-Regular.ttf")
SYSTEM = platform.system()          # Linux, Darwin (macOS) or Windows

FFMPEG_HELP = {
    "Linux": "  Ubuntu/Debian:  sudo apt install ffmpeg\n  Fedora:         sudo dnf install ffmpeg   (enable RPM Fusion first)\n  Arch:           sudo pacman -S ffmpeg",
    "Darwin": "  Install Homebrew from https://brew.sh if you do not have it, then:  brew install ffmpeg",
    "Windows": "  In PowerShell:  winget install Gyan.FFmpeg\n  Then close this window and open a NEW terminal so the PATH updates.",
}


def step(n: int, total: int, text: str) -> None:
    print(f"\n[{n}/{total}] {text}")


def venv_python() -> str:
    return os.path.join(VENV, "Scripts", "python.exe") if os.name == "nt" else os.path.join(VENV, "bin", "python")


def env_file() -> str:
    """Create isolated project settings on every OS; the runtime also supports legacy home settings."""
    override = os.environ.get("CHIZZIFY_ENV_FILE")
    if override:
        return os.path.expanduser(override)
    home_file, project_file = os.path.expanduser("~/.chizzify.env"), os.path.join(ROOT, "chizzify.env")
    return project_file


def make_venv() -> bool:
    if os.path.isfile(venv_python()):
        print("  Virtual environment already exists.")
        return True
    try:
        subprocess.check_call([sys.executable, "-m", "venv", VENV])
        return True
    except subprocess.CalledProcessError:
        print("  Could not create the virtual environment.")
        if SYSTEM == "Linux":
            print("  On Ubuntu/Debian install it first:  sudo apt install python3-venv   then run this again.")
        return False


def pip_install(requirements: str) -> bool:
    try:
        subprocess.check_call([venv_python(), "-m", "pip", "install", "--upgrade", "pip"])
        subprocess.check_call([venv_python(), "-m", "pip", "install", "-r", os.path.join(ROOT, requirements)])
        return True
    except subprocess.CalledProcessError:
        print(f"  Installing {requirements} failed. Check your internet connection and run this installer again.")
        return False


def check_ffmpeg() -> bool:
    ok = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
    if ok:
        print("  ffmpeg and ffprobe found.")
    else:
        print("  ffmpeg is NOT installed (Chizzify needs it to build videos). Install it:\n" + FFMPEG_HELP.get(SYSTEM, "  See https://ffmpeg.org/download.html"))
    return ok


def get_font() -> None:
    if os.path.exists(FONT_FILE):
        print("  Caption font already present.")
        return
    try:
        with urllib.request.urlopen(FONT_URL, timeout=30) as r:
            data = r.read()
        if data[:4] not in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
            raise ValueError("not a font file")
        os.makedirs(os.path.dirname(FONT_FILE), exist_ok=True)
        with open(FONT_FILE, "wb") as f:
            f.write(data)
        print("  Downloaded the Lilita One caption font (SIL Open Font License).")
    except Exception as e:
        print(f"  Could not download the font ({e}).\n"
              "  Optional: download Lilita One from https://fonts.google.com/specimen/Lilita+One and put the\n"
              f"  .ttf file in {os.path.join(ROOT, 'fonts')}. Without it captions use a plain default font.")


IMPORT_FILES = ["client_secret.json", "bgm.mp3", "niches.txt", "topics.txt", "topics_state.json", "trend_topics.txt", "trends_state.json"]


def is_sample(path: str) -> bool:
    try:
        with open(path, encoding="utf-8") as f:
            return "SAMPLE FILE" in f.readline()
    except OSError:
        return False


def import_old(old: str) -> None:
    """Copies your own files from an older Chizzify folder. Nothing is overwritten and the old folder is not changed."""
    old = os.path.abspath(os.path.expanduser(old))
    if not os.path.isdir(old):
        print(f"  Not a folder: {old}")
        return
    copied = []
    for name in IMPORT_FILES:
        src, dst = os.path.join(old, name), os.path.join(ROOT, name)
        if not os.path.isfile(src):
            continue
        if not os.path.exists(dst) or is_sample(dst):         # sample files shipped here are replaced; your own are kept
            shutil.copy2(src, dst)
            copied.append(name)
        else:
            print(f"  Kept the one already here: {name}")
    fonts = os.path.join(old, "fonts")
    if os.path.isdir(fonts):
        os.makedirs(os.path.join(ROOT, "fonts"), exist_ok=True)
        for f in os.listdir(fonts):
            dst = os.path.join(ROOT, "fonts", f)
            if f.lower().endswith((".ttf", ".otf")) and not os.path.exists(dst):
                shutil.copy2(os.path.join(fonts, f), dst)
                copied.append("fonts/" + f)
    print("  Copied from the old folder: " + (", ".join(copied) if copied else "nothing new"))


def make_settings_file(old: str | None = None) -> str:
    path = env_file()
    if os.path.exists(path):
        print(f"  Settings file already exists, left untouched: {path}")
        return path
    old_env = os.path.join(os.path.abspath(os.path.expanduser(old)), "chizzify.env") if old else ""
    if old_env and os.path.isfile(old_env):
        shutil.copyfile(old_env, path)                       # macOS/Windows keep the keys file inside the project folder
        print(f"  Copied your keys file from the old folder: {path}")
    else:
        legacy = os.path.expanduser("~/.chizzify.env")
        source = legacy if os.path.isfile(legacy) else os.path.join(ROOT, "chizzify.env.example")
        shutil.copyfile(source, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    print(f"  Created your settings file: {path}")
    return path


def main() -> int:
    ap = argparse.ArgumentParser(description="Install Chizzify.")
    ap.add_argument("--with-kokoro", action="store_true", help="install the offline backup voice (large download)")
    ap.add_argument("--skip-pip", action="store_true", help="do not install Python packages")
    ap.add_argument("--no-font", action="store_true", help="do not download the caption font")
    ap.add_argument("--import-from", metavar="PATH", default=None, help="copy your files from an older Chizzify folder")
    args = ap.parse_args()

    print(f"Chizzify installer | {platform.platform()} | Python {platform.python_version()}")
    if sys.version_info < (3, 10):
        print("Python 3.10 or newer is required. Get it from https://www.python.org/downloads/ and run this again.")
        return 1

    total = 6
    step(1, total, "Creating the project's private Python environment (venv folder)")
    if not make_venv():
        return 1

    step(2, total, "Installing Python packages")
    if args.skip_pip:
        print("  Skipped (--skip-pip).")
    elif not pip_install("requirements.txt"):
        return 1

    step(3, total, "Backup voice (used only if Microsoft's free voice is down)")
    want = args.with_kokoro
    if not want and not args.skip_pip and sys.stdin.isatty():
        want = False
        if sys.stdin is not None and sys.stdin.isatty():
            try:
                want = input("  Install the offline Kokoro voice now? Large download (PyTorch). [y/N] ").strip().lower().startswith("y")
            except EOFError:
                want = False
        else:
            print("  Non-interactive setup: skipping optional Kokoro voice.")
    if want and not args.skip_pip:
        if not pip_install("requirements-kokoro.txt"):
            print("  Continuing without it. You can retry later with:  python install.py --with-kokoro")
    else:
        print("  Not installing it. Add it any time with:  python install.py --with-kokoro")

    step(4, total, "Checking ffmpeg")
    ffmpeg_ok = check_ffmpeg()

    step(5, total, "Creating folders, caption font and settings file")
    for name in ("videos", "logs", "temp_assets", "fonts"):
        os.makedirs(os.path.join(ROOT, name), exist_ok=True)
    if args.import_from:
        import_old(args.import_from)
    if not args.no_font:
        get_font()
    settings = make_settings_file(args.import_from)

    step(6, total, "Done")
    print("\nNext steps:")
    n = 1
    if not ffmpeg_ok:
        print(f"  {n}. Install ffmpeg (see above), then open a NEW terminal in this folder.")
        n += 1
    for cmd, what in (("setup", "opens the setup page: keys, schedule, topic lists"),
                      ("doctor", "checks everything"),
                      ("test", "makes a long video and a short here, uploads nothing"),
                      ("install-timer", "installs this folder's named timer; other timers are left alone")):
        print(f"  {n}. python chizzify.py {cmd:<30} ({what})")
        n += 1
    print(f"\nYour settings and keys live in: {settings}  (keep this file private)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
