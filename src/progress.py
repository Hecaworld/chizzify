"""Live progress of video runs started by the scheduler, read from the run logs in logs/. Standard library only.

Each scheduled job writes logs/<job>_<date>.log. This module turns the newest run in that log into a short list of
stages (script, pictures, voice, assembling, publishing) with the stage that is happening now, so the setup page can
show it beside the job's schedule.
"""
import datetime
import glob
import os
import re
import time

import store

STALE_SECONDS = 20 * 60          # a run that has written nothing for this long is shown as possibly stopped
TAIL_BYTES = 400_000

SERIES_STEPS = [("script", "Writing the scripts"),
                ("long_images", "Long video: finding pictures"), ("long_voice", "Long video: voice and captions"),
                ("long_render", "Long video: assembling and mixing music"),
                ("short_images", "Short video: finding pictures"), ("short_voice", "Short video: voice and captions"),
                ("short_render", "Short video: assembling and mixing music"),
                ("publish", "Publishing and uploading")]
SINGLE_STEPS = [("script", "Writing the script"), ("images", "Finding pictures"), ("voice", "Voice and captions"),
                ("render", "Assembling and mixing music"), ("publish", "Publishing and uploading")]

HEADER = re.compile(r"^===== (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) starting (\S+) =====")
FINISH = re.compile(r"^===== \d\d:\d\d:\d\d \S+ finished with code (-?\d+) =====")


def job_ids() -> list[str]:
    return ["discover", "trends", "series", "parenting", *store.custom_ids()]


def steps_for(job: str):
    if job == "discover":
        return []
    return SERIES_STEPS if job in ("series", "parenting") or job in store.custom_ids() else SINGLE_STEPS


def _read_tail(path: str) -> list[str]:
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            if size > TAIL_BYTES:
                f.seek(size - TAIL_BYTES)
            data = f.read().decode("utf-8", "replace")
    except OSError:
        return []
    return data.splitlines()


def latest_log(job: str) -> str | None:
    """Newest log written for this job today or yesterday (a run that crosses midnight)."""
    root = os.path.join(store.ROOT, "logs")
    found = []
    for day in (datetime.date.today(), datetime.date.today() - datetime.timedelta(days=1)):
        for name in (f"{job}_{day}.log", f"{job}_manual_{day}.log"):
            p = os.path.join(root, name)
            if os.path.isfile(p):
                found.append(p)
    return max(found, key=os.path.getmtime) if found else None


def parse(lines: list[str], job: str) -> dict:
    """The newest run in these log lines, as stages. Pure function: easy to test."""
    start = 0
    for i, ln in enumerate(lines):
        if HEADER.match(ln):
            start = i
    seg = lines[start:]
    m = HEADER.match(seg[0]) if seg else None
    series_like = steps_for(job) is SERIES_STEPS
    steps = steps_for(job)
    ids = [s[0] for s in steps]
    state = {i: "pending" for i in ids}
    detail = {i: "" for i in ids}
    phase = "long" if series_like else ""
    cur = None
    out = {"topic": "", "note": "", "error": "", "code": None, "started": m.group(1) if m else "", "last_line": ""}

    def key(base: str) -> str:
        return f"{phase}_{base}" if series_like else base

    def activate(sid: str, text: str = ""):
        nonlocal cur
        if sid not in state:
            return
        for earlier in ids[:ids.index(sid)]:
            if state[earlier] in ("pending", "active"):
                state[earlier] = "done"
        if state[sid] != "done":
            state[sid] = "active"
        if text:
            detail[sid] = text
        cur = sid
        out["note"] = ""

    errors = []
    for n, ln in enumerate(seg):
        s = ln.strip()
        if not s:
            continue
        out["last_line"] = s[:160]
        fm = FINISH.match(s)
        if fm:
            out["code"] = int(fm.group(1))
            continue
        low = s.lower()
        if (t := re.match(r"=== Story post: (.+?) \[", s)):
            out["topic"] = t.group(1)
        elif (t := re.match(r"=== Chizzify Pipeline Started: (.+?) ===", s)):
            out["topic"] = t.group(1)
            activate("script", "")
        elif s.startswith("Writing the long script"):
            activate("script", "Long script")
        elif (t := re.match(r"Long draft (\d+)", s)):
            activate("script", f"Long script, draft {t.group(1)}")
        elif s.startswith("Writing the teaser"):
            activate("script", "Short teaser")
        elif (t := re.match(r"Teaser draft (\d+)", s)):
            activate("script", f"Short teaser, draft {t.group(1)}")
        elif (t := re.match(r"Creating image for Scene (\d+)", s)):
            activate(key("images"), f"Scene {t.group(1)}")
        elif (t := re.match(r"Generating voiceover audio .*Scene (\d+)", s)):
            activate(key("voice"), f"Scene {t.group(1)}")
        elif s.startswith("=== Assembling Final Video"):
            activate(key("render"), "Starting")
        elif (t := re.match(r"Rendering Scene (\d+) clip", s)):
            activate(key("render"), f"Scene {t.group(1)}")
        elif s.startswith("Stitching scenes"):
            activate(key("render"), "Joining the scenes")
        elif s.startswith("Mixing background music"):
            activate(key("render"), "Mixing in the music")
        elif (t := re.match(r"Success! Final video generated: (.+)", s)):
            rid = key("render")
            if rid in state:
                activate(rid, "Finished")
                state[rid] = "done"
            if series_like and t.group(1).strip().endswith("_long.mp4"):
                phase = "short"
        elif s.startswith("=== Uploading to YouTube"):
            activate("publish", "YouTube")
        elif (t := re.match(r"=== Posting (?:the long video )?to (\w+)", s)):
            activate("publish", t.group(1).capitalize())
        elif "post complete" in low or "pipeline complete" in low:
            for i in ids:
                state[i] = "done"
            cur = None
        elif "gemini is busy" in low or "gemini model" in low and "not available" in low:
            out["note"] = "Gemini is busy, so this is waiting and retrying. It carries on by itself."
        elif s.startswith("!!"):
            msg = s.lstrip("! ").strip()
            nxt = seg[n + 1].strip() if n + 1 < len(seg) else ""
            if nxt and not nxt.startswith(("!!", "=====", "===")) and seg[n + 1].startswith((" ", "\t")):
                msg += " " + nxt
            errors.append(msg[:400])
    if errors:
        out["error"] = errors[-1]
        if cur and state.get(cur) == "active":
            state[cur] = "error"
    if out["code"] not in (None, 0) and cur and state.get(cur) == "active":
        state[cur] = "error"
    out["steps"] = [{"id": i, "label": lab, "state": state[i], "detail": detail[i] if state[i] in ("active", "error") else ""}
                    for i, lab in steps]
    return out


def _next_slot(block: dict, now: datetime.datetime) -> str:
    times = sorted(block.get("times") or [])
    for t in times:
        if t > now.strftime("%H:%M"):
            return f"today at {t}"
    return f"tomorrow at {times[0]}" if times else ""


def snapshot() -> dict:
    """What every job is doing right now, for the setup page."""
    now = datetime.datetime.now()
    sched, ran = store.load_schedule(), store.load_scheduler_state().get("ran", {})
    jobs = {}
    for job in job_ids():
        block = sched.get(job) or {"enabled": False, "times": []}
        info = {"job": job, "enabled": bool(block.get("enabled")), "state": "idle", "steps": [],
                "next": _next_slot(block, now) if block.get("enabled") else ""}
        slots = ran.get(job, {})
        if slots:
            hhmm = max(slots, key=lambda t: slots[t].get("at", ""))
            r = slots[hhmm]
            info["last"] = {"slot": hhmm, "status": r.get("status", ""), "detail": r.get("detail", ""), "at": r.get("at", "")}
        path = latest_log(job)
        if path:
            parsed = parse(_read_tail(path), job)
            age = time.time() - os.path.getmtime(path)
            finished = parsed["code"] is not None
            if not finished and age < STALE_SECONDS:
                state = "running"
            elif not finished:
                state = "stale"
            else:
                state = "finished" if age < 6 * 3600 else "idle"
            if state != "idle":
                info.update(parsed)
                info["state"] = state
                info["ok"] = finished and parsed["code"] == 0 and not parsed["error"]
                info["age_seconds"] = int(age)
        jobs[job] = info
    return {"ok": True, "jobs": jobs, "now": now.isoformat(timespec="seconds"),
            "busy": os.path.exists(store.RUN_LOCK)}
