"""Videos made by hand from the setup page: job folders, validation, script splitting. Standard library only.

A job lives in jobs/<id>/ with spec.json (what was asked), status.json (progress) and log.txt (what the program printed).
"""
import datetime
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import time

import envload
import niches
import quota
import store

ROOT = envload.ROOT
JOBS_DIR = os.path.join(ROOT, "jobs")
VIDEOS_DIR = os.path.join(ROOT, "videos")
SRC = os.path.dirname(os.path.abspath(__file__))
ID_RE = re.compile(r"^\d{8}-\d{6}-[a-f0-9]{4}$")
STEP_LABELS = {"scripts": "Writing the scripts", "long": "Making the long video", "short": "Making the short video", "upload": "Uploading"}
HEARTBEAT_STALE_SECONDS = 90
MIN_LONG_WORDS, MIN_SHORT_WORDS, MAX_SHORT_WORDS = 80, 20, 450       # a Short can be up to about 3 minutes (about 450 spoken words)
PRIVACY = ("private", "unlisted", "public")
PLATFORMS = ("youtube", "facebook", "instagram")


def words(text: str) -> int:
    return len(re.sub(r"\[[^\]]*\]", " ", text or "").split())


def validate_spec(raw: dict, configured: dict[str, bool]) -> dict:
    """Checks what was asked for and returns a clean spec. Raises ValueError with a message the person can act on."""
    fmts = raw.get("formats") or {}
    want_long, want_short = bool(fmts.get("long")), bool(fmts.get("short"))
    if not (want_long or want_short):
        raise ValueError("Tick Short, Long or both.")
    topic = " ".join(str(raw.get("topic") or "").split())[:300]
    title = " ".join(str(raw.get("title") or "").split())[:100]
    script_long = str(raw.get("script_long") or "").replace("\r", "").strip()[:20000]
    script_short = str(raw.get("script_short") or "").replace("\r", "").strip()[:8000]
    if want_long and not (script_long or topic):
        raise ValueError("For the long video, type a topic or paste a script.")
    if want_short and not (script_short or script_long or topic):
        raise ValueError("For the short video, type a topic or paste a script.")
    if script_long and words(script_long) < MIN_LONG_WORDS:
        raise ValueError(f"The long script is only {words(script_long)} words. Add more, or leave it empty and let Chizzify write it from the topic.")
    if script_short and not MIN_SHORT_WORDS <= words(script_short) <= MAX_SHORT_WORDS:
        raise ValueError(f"The short script has {words(script_short)} words. A short video needs {MIN_SHORT_WORDS} to {MAX_SHORT_WORDS} "
                         "(about 60 to 90 seconds is 150 to 250).")
    niche, desc = niches.normalize(raw.get("niche"), raw.get("description") or "")
    upload = bool(raw.get("upload"))
    privacy = raw.get("privacy") if raw.get("privacy") in PRIVACY else os.environ.get("YOUTUBE_PRIVACY", "private")
    platforms = [p for p in (raw.get("platforms") or []) if p in PLATFORMS]
    if upload:
        platforms = [p for p in platforms if configured.get(p)]
        if not platforms:
            raise ValueError("Upload is ticked but no platform is chosen or set up. Add your keys first, or untick Upload to only generate.")
        if "youtube" in platforms:
            import multi_accounts as multi
            targets = multi.selected(["youtube"])
            need = quota.UNITS["youtube_upload"] * (int(want_long) + int(want_short)) * (len(targets) if targets is not None else 1)
            if not quota.can_spend(need):
                raise ValueError(f"YouTube needs {need:,} upload requests for this, and only {quota.status()['remaining']:,} are left today "
                                 f"(resets in {quota.status()['resets_in_hours']} hours). Untick YouTube, or generate only.")
    holder = store.run_lock_holder()
    if holder:
        raise ValueError("A video is being made right now" + (" by the scheduler" if holder == "scheduler" else "") + ". Wait for it to finish, then try again.")
    return {"topic": topic, "title": title, "script_long": script_long, "script_short": script_short,
            "formats": {"long": want_long, "short": want_short}, "niche": niche, "description": desc,
            "upload": upload, "privacy": privacy, "platforms": platforms}


# ----------------------------------------------------------------------------- job folders
def _write(path: str, data: dict) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


def initial_status(job_id: str, spec: dict) -> dict:
    order = ["scripts"] + [k for k in ("long", "short") if spec["formats"][k]] + (["upload"] if spec["upload"] else [])
    return {"id": job_id, "state": "queued", "created": datetime.datetime.now().isoformat(timespec="seconds"), "updated": time.time(),
            "title": spec["topic"] or spec["title"] or "Your script", "formats": [k for k in ("long", "short") if spec["formats"][k]],
            "upload": spec["upload"], "pid": None, "error": "", "result": None,
            "steps": [{"key": k, "label": STEP_LABELS[k], "status": "pending", "detail": ""} for k in order]}


def new_job(spec: dict) -> str:
    os.makedirs(JOBS_DIR, exist_ok=True)
    job_id = f"{datetime.datetime.now():%Y%m%d-%H%M%S}-{secrets.token_hex(2)}"
    folder = os.path.join(JOBS_DIR, job_id)
    os.makedirs(folder)
    _write(os.path.join(folder, "spec.json"), spec)
    _write(os.path.join(folder, "status.json"), initial_status(job_id, spec))
    cleanup()
    return job_id


def folder_of(job_id: str) -> str:
    if not ID_RE.match(job_id or ""):
        raise ValueError("Unknown job.")
    return os.path.join(JOBS_DIR, job_id)


def read_status(job_id: str) -> dict:
    folder = folder_of(job_id)
    try:
        with open(os.path.join(folder, "status.json"), encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError):
        raise ValueError("Unknown job.")
    if st["state"] in ("queued", "running") and time.time() - st.get("updated", 0) > HEARTBEAT_STALE_SECONDS:
        st["state"], st["error"] = "failed", "The job stopped unexpectedly (the program or the computer was interrupted)."
        for s in st["steps"]:
            if s["status"] == "running":
                s["status"] = "failed"
        _write(os.path.join(folder, "status.json"), st)
        if store.run_lock_holder() == "manual":
            store.release_run_lock()
    return st


def log_tail(job_id: str, lines: int = 25) -> list[str]:
    try:
        with open(os.path.join(folder_of(job_id), "log.txt"), encoding="utf-8", errors="replace") as f:
            return [ln.rstrip() for ln in f.readlines()[-lines:]]
    except (OSError, ValueError):
        return []


def list_jobs(limit: int = 8) -> list[dict]:
    if not os.path.isdir(JOBS_DIR):
        return []
    out = []
    for name in sorted(os.listdir(JOBS_DIR), reverse=True)[:limit]:
        try:
            st = read_status(name)
        except ValueError:
            continue
        out.append({k: st.get(k) for k in ("id", "state", "title", "formats", "upload", "created", "error")} | {"result": st.get("result")})
    return out


def cleanup(keep: int = 30) -> None:
    if not os.path.isdir(JOBS_DIR):
        return
    for name in sorted(os.listdir(JOBS_DIR), reverse=True)[keep:]:
        shutil.rmtree(os.path.join(JOBS_DIR, name), ignore_errors=True)


def start(job_id: str) -> int:
    """Runs make.py for the job in the background and returns its process id."""
    folder = folder_of(job_id)
    log = open(os.path.join(folder, "log.txt"), "a", encoding="utf-8")
    kwargs = {}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    else:
        kwargs["start_new_session"] = True
    env = envload.child_env()           # the job re-reads chizzify.env, so keys saved after the page started are used
    proc = subprocess.Popen([sys.executable, os.path.join(SRC, "make.py"), folder], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT, **kwargs)
    threading.Thread(target=proc.wait, daemon=True).start()          # collect the exit status so no zombie is left behind
    st = read_status(job_id)
    st["pid"], st["state"] = proc.pid, "running"
    st["updated"] = time.time()
    _write(os.path.join(folder, "status.json"), st)
    return proc.pid


def cancel(job_id: str) -> dict:
    st = read_status(job_id)
    if st["state"] not in ("queued", "running"):
        return st
    pid = st.get("pid")
    if pid:
        try:
            if os.name == "nt":
                subprocess.call(["taskkill", "/F", "/T", "/PID", str(pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                os.killpg(pid, signal.SIGTERM)
        except (OSError, ProcessLookupError):
            pass
    st = read_status(job_id)
    st["state"], st["error"] = "cancelled", "Stopped by you."
    for s in st["steps"]:
        if s["status"] == "running":
            s["status"] = "failed"
    st["updated"] = time.time()
    _write(os.path.join(folder_of(job_id), "status.json"), st)
    if store.run_lock_holder() == "manual":
        store.release_run_lock()
    return st


def media_path(name: str) -> str | None:
    """A finished video inside the videos folder, or None. Only plain .mp4 file names are allowed."""
    if not re.fullmatch(r"[A-Za-z0-9._ -]{1,140}\.mp4", name or "") or ".." in name:
        return None
    path = os.path.join(VIDEOS_DIR, name)
    return path if os.path.isfile(path) else None


# ----------------------------------------------------------------------------- scripts written by hand
MARK_PAUSE = re.compile(r"\[\s*PAUSE\s*\]", re.I)
MARK_VISUAL = re.compile(r"\[\s*VISUAL\s*:\s*([^\]]+)\]", re.I)


def _is_heading(line: str) -> bool:
    """A short label such as '# Title', '1. HOOK (first 20 seconds)', 'Application:' or 'AUTHOR', not part of the narration."""
    raw = line.strip()
    plain = re.sub(r"[#*_`>]+", " ", raw).strip()
    if not plain:
        return True
    n = len(plain.split())
    if n > 12 or plain.endswith((".", "!", "?")):
        return False
    letters = re.sub(r"[^A-Za-z]", "", plain)
    first = re.sub(r"^\d+[.)]\s*", "", plain).split()[0] if re.sub(r"^\d+[.)]\s*", "", plain).split() else ""
    return (raw.startswith("#") or plain.endswith(":") or bool(re.match(r"^\d+[.)]\s", plain))
            or (bool(letters) and letters.isupper()) or (len(first) >= 3 and first.isupper()))


def split_script(text: str, target: int = 45, maximum: int = 70) -> list[dict]:
    """Turns a pasted script into scenes of about `target` words: [{narration, visual, pause}].
    [PAUSE] and [VISUAL: ...] cues are honoured; headings are left out of the narration."""
    scenes = []
    for para in [p.strip() for p in re.split(r"\n\s*\n", text.replace("\r", "")) if p.strip()]:
        visual = (MARK_VISUAL.findall(para) or [""])[0].strip()
        pause = bool(MARK_PAUSE.search(para))
        body = MARK_VISUAL.sub(" ", MARK_PAUSE.sub(" ", para))
        lines = [ln for ln in body.split("\n") if ln.strip() and not _is_heading(ln)]
        clean = " ".join(re.sub(r"[#*_`]+", "", " ".join(lines)).split())
        if not clean:
            continue
        chunk, made = [], []
        for sent in re.split(r"(?<=[.!?])\s+", clean):
            n = len(sent.split())
            if chunk and (sum(len(c.split()) for c in chunk) + n > maximum or sum(len(c.split()) for c in chunk) >= target * 1.3):
                made.append(" ".join(chunk))
                chunk = []
            chunk.append(sent)
        if chunk:
            tail = " ".join(chunk)
            if made and len(tail.split()) < 15 and len(made[-1].split()) + len(tail.split()) <= maximum + 15:
                made[-1] += " " + tail
            else:
                made.append(tail)
        for i, m in enumerate(made):
            scenes.append({"narration": m, "visual": visual if i == 0 else "", "pause": pause and i == len(made) - 1})
    # a very short scene ("Amen.") joins its neighbour instead of getting its own picture and voice call
    merged: list[dict] = []
    for sc in scenes:
        n = len(sc["narration"].split())
        if merged and n < 12 and not sc["visual"] and len(merged[-1]["narration"].split()) + n <= maximum + 20:
            merged[-1]["narration"] += " " + sc["narration"]
            merged[-1]["pause"] = merged[-1]["pause"] or sc["pause"]
        else:
            merged.append(sc)
    if len(merged) > 1 and len(merged[0]["narration"].split()) < 12 and not merged[0]["visual"]:
        merged[1]["narration"] = merged[0]["narration"] + " " + merged[1]["narration"]
        merged = merged[1:]
    return merged
