#!/usr/bin/env python3
"""Chizzify launcher. Works the same on Linux, macOS and Windows.

    python chizzify.py setup            open the setup page: keys, schedule, topic lists
    python chizzify.py doctor           check that everything is installed and configured
    python chizzify.py test ["topic"]   make a long video and a short here (a Story Behind post); uploads nothing
    python chizzify.py test-short "t"   make one short video here; uploads nothing
    python chizzify.py series ...       the Story Behind series (e.g.  series run --count 1,  series status)
    python chizzify.py run ...          one short video from the older pipeline (e.g.  run --topic "x" --upload)
    python chizzify.py discover         look for trending topics and queue them
    python chizzify.py schedule         show the schedule, today's runs and today's YouTube quota
    python chizzify.py install-timer    install the one timer that runs the schedule (use --suffix, --status, --print, --remove)
    python chizzify.py tick             run whatever is due right now (the timer does this every 5 minutes)
    python chizzify.py recovery --help   inspect and recover publication attempts
    python chizzify.py paths            show where the project folder and settings file are

You never need to activate the virtual environment: this launcher finds and uses it.
"""
import datetime
import importlib.util
import json
import os
import platform
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(ROOT, "src")
PLACEHOLDER = "12345"


def venv_python() -> str | None:
    sub = ("Scripts", "python.exe") if os.name == "nt" else ("bin", "python")
    path = os.path.join(ROOT, "venv", *sub)
    return path if os.path.isfile(path) else None


def ensure_venv() -> None:
    """Re-run this launcher with the project's virtual environment so no one has to activate it."""
    vp = venv_python()
    inside = os.path.abspath(sys.prefix) == os.path.abspath(os.path.join(ROOT, "venv"))
    if vp and not inside and not os.environ.get("CHIZZIFY_REEXEC"):
        env = dict(os.environ, CHIZZIFY_REEXEC="1")
        sys.exit(subprocess.call([vp, os.path.abspath(__file__)] + sys.argv[1:], env=env))


def run_script(name: str, args: list[str]) -> int:
    return subprocess.call([sys.executable, os.path.join(SRC, name)] + args)


def is_set(name: str) -> bool:
    v = (os.environ.get(name) or "").strip()
    import envload
    return envload.configured_value(v)


def cmd_doctor() -> int:
    import envload
    import store
    import quota
    failures = 0

    def row(status: str, label: str, detail: str = "") -> None:
        nonlocal failures
        failures += status == "FAIL"
        print(f"[{status:<4}] {label}" + (f": {detail}" if detail else ""))

    print(f"Chizzify doctor | {platform.platform()} | Python {platform.python_version()}\n")
    row("OK" if sys.version_info >= (3, 10) else "FAIL", "Python 3.10 or newer", platform.python_version())
    row("OK" if venv_python() else "FAIL", "Project virtual environment", "found" if venv_python() else "missing: run  python install.py")

    needed = {"google.genai": "google-genai", "pydantic": "pydantic", "google.oauth2": "google-auth",
              "googleapiclient": "google-api-python-client", "edge_tts": "edge-tts", "PIL": "Pillow", "requests": "requests"}
    missing = []
    for mod, pip_name in needed.items():
        try:
            if importlib.util.find_spec(mod) is None:
                missing.append(pip_name)
        except (ImportError, ValueError):
            missing.append(pip_name)
    row("FAIL" if missing else "OK", "Python packages", ("missing " + ", ".join(missing) + ": run  python install.py") if missing else "all installed")

    ff, fp = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not (ff and fp):
        row("FAIL", "ffmpeg and ffprobe", "not on PATH. Install ffmpeg (see README), then open a NEW terminal")
    else:
        def ffout(*a):
            return subprocess.run([ff, "-hide_banner", *a], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
        row("OK", "ffmpeg and ffprobe", subprocess.run([ff, "-version"], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout.splitlines()[0][:60])
        has_sub = " subtitles " in ffout("-filters")
        row("OK" if has_sub else "FAIL", "ffmpeg subtitle support (libass)", "" if has_sub else "this ffmpeg build cannot draw captions; install a full build")
        enc = ffout("-encoders")
        row("OK" if "libx264" in enc else "FAIL", "ffmpeg H.264 encoder (libx264)")
        row("OK" if "libmp3lame" in enc else "WARN", "ffmpeg MP3 encoder (libmp3lame)", "" if "libmp3lame" in enc else "needed for pauses in the long video and by the backup voice")

    env_file = envload.env_path()
    row("OK" if os.path.exists(env_file) else "FAIL", "Settings file", env_file if os.path.exists(env_file) else f"{env_file} missing: run  python install.py")
    row("OK" if is_set("GEMINI_API_KEY") else "FAIL", "Gemini key (writes the scripts)", "set" if is_set("GEMINI_API_KEY") else "missing: python chizzify.py setup")
    row("OK" if is_set("PEXELS_API_KEY") else "WARN", "Pexels key (stock photos)", "set" if is_set("PEXELS_API_KEY") else "missing: scenes will use plain text cards")
    client = (is_set("YOUTUBE_CLIENT_ID") and is_set("YOUTUBE_CLIENT_SECRET")) or os.path.exists(os.path.join(ROOT, "client_secret.json"))
    token = is_set("YOUTUBE_REFRESH_TOKEN")
    row("OK" if client and token else "WARN", "YouTube upload sign-in",
        "set" if client and token else ("missing the sign-in token: python chizzify.py setup" if client else
                                         "missing the client (copy client_secret.json here, or use the setup page): you can make videos but not upload"))
    trend_on = store.load_schedule()["trends"]["enabled"] or store.load_schedule()["discover"]["enabled"]
    row("OK" if is_set("YOUTUBE_API_KEY") else ("WARN" if trend_on else "INFO"), "YouTube API key (trending topics)",
        "set" if is_set("YOUTUBE_API_KEY") else "missing" + ("" if trend_on else " (optional: trends are off)"))
    fb = is_set("FB_PAGE_ID") and is_set("FB_PAGE_ACCESS_TOKEN")
    row("OK" if fb else "INFO", "Facebook posting (Reels and the long video)", "configured" if fb else "not configured (optional)")
    row("OK" if is_set("IG_USER_ID") and is_set("FB_PAGE_ACCESS_TOKEN") else "INFO", "Instagram posting (Reels)",
        "configured" if is_set("IG_USER_ID") and is_set("FB_PAGE_ACCESS_TOKEN") else "not configured (optional)")

    fonts = os.path.join(ROOT, "fonts")
    have_font = os.path.isdir(fonts) and any(f.lower().endswith((".ttf", ".otf")) for f in os.listdir(fonts))
    row("OK" if have_font else "WARN", "Caption font in the fonts folder", "found" if have_font else "missing: captions will use a plain default font")
    mode = (os.environ.get("TTS_FALLBACK") or "auto").strip().lower()
    kokoro = importlib.util.find_spec("kokoro") is not None
    espeak = bool(shutil.which("espeak-ng") or shutil.which("espeak"))
    ready = {"auto": kokoro, "kokoro": kokoro, "espeak": espeak, "command": bool((os.environ.get("TTS_COMMAND") or "").strip())}.get(mode, False)
    row("OK" if ready else "WARN", "Backup voice (used if Microsoft's voice is down)", f"{mode}: ready" if ready else f"{mode}: not available. A run then waits and retries later")

    s = store.topic_status("series")
    row("OK" if s["exists"] else "INFO", "Story Behind list", f"{s['total']} topics, {s['pending']} waiting, {s['done']} posted" if s["exists"] else "will be created on first use")
    sched, state = store.load_schedule(), store.load_scheduler_state()
    est = store.estimate(sched)
    row("OK" if est["fits"] else "FAIL", "Planned YouTube quota", f"{est['units']:,} of {est['limit']:,} uploads/day ({est['series_uploads']} series + {est['trend_uploads']} trend uploads)")
    import install_tick
    timer = install_tick.status()
    row("OK" if timer["active"] else "WARN", "Scheduler timer", timer["name"] + ": " + timer["detail"])
    row("INFO", "YouTube quota used today", f"{quota.used_today():,} uploads (Pacific day)")
    row("INFO", "Background music", "bgm.mp3 found" if os.path.exists(os.path.join(ROOT, "bgm.mp3")) else "none (optional: drop a royalty-free bgm.mp3 in this folder)")
    row("INFO", "YouTube privacy for uploads", os.environ.get("YOUTUBE_PRIVACY", "private"))
    print("\n" + ("Everything required is in place." if not failures else f"{failures} problem(s) need fixing before Chizzify can run."))
    return 1 if failures else 0


def main() -> int:
    ensure_venv()
    sys.path.insert(0, SRC)
    import envload
    envload.init()
    cmd, args = (sys.argv[1] if len(sys.argv) > 1 else "help"), sys.argv[2:]
    if cmd == "setup":
        return run_script("setup_keys.py", args)
    if cmd == "connect":
        return run_script("connect_channels.py", args)
    if cmd == "accounts":
        return run_script("accounts.py", args)
    if cmd == "recovery":
        return run_script("recovery_cli.py", args)
    if cmd == "doctor":
        return cmd_doctor()
    if cmd == "test":
        print("Making a long video and a short here. Nothing will be uploaded.")
        return run_script("series.py", ["test"] + (["--topic", " ".join(args)] if args else []))
    if cmd == "test-short":
        topic = " ".join(args) or "Jesus calms the storm: Mark 4:35-41"
        print("Making a short video here. Nothing will be uploaded.")
        return run_script("pipeline.py", ["--topic", topic])
    if cmd == "series":
        return run_script("series.py", args)
    if cmd == "run":
        return run_script("pipeline.py", args)
    if cmd == "discover":
        return run_script("discover_topics.py", args)
    if cmd in ("schedule", "status"):
        return run_script("scheduler.py", ["status"])
    if cmd == "tick":
        return run_script("scheduler.py", ["tick"])
    if cmd == "install-timer":
        return run_script("install_tick.py", args)
    if cmd == "paths":
        print(f"Project folder: {ROOT}\nSettings file:  {envload.env_path()}\nVideos:         {os.path.join(ROOT, 'videos')}\nLogs:           {os.path.join(ROOT, 'logs')}")
        return 0
    print(__doc__)
    return 0 if cmd in ("help", "-h", "--help") else 2


if __name__ == "__main__":
    sys.exit(main())
