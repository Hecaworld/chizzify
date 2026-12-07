"""Shared helpers for the schedule, the topic lists and the progress files. Standard library only,
so the scheduler tick (which runs every few minutes) stays light and the setup page can use it too."""
import datetime
import glob
import hashlib
import json
import os
import re
import shutil
import time

import books
import envload
import niches
import quota

ROOT = envload.ROOT
SCHEDULE_FILE = os.path.join(ROOT, "schedule.json")
SCHEDULER_STATE = os.path.join(ROOT, "scheduler_state.json")
BACKUP_DIR = os.path.join(ROOT, "topic_lists", "backups")
TOPIC_META = os.path.join(ROOT, "topic_meta.json")
TOPIC_LISTS = {
    "series": {"label": "Story Behind series", "file": "series_topics.txt", "state": "series_state.json"},
    "parenting": {"label": "Parental Advice series", "file": "parenting_topics.txt", "state": "parenting_state.json"},
    "trends": {"label": "Trending topics", "file": "trend_topics.txt", "state": "trends_state.json"},
    "main": {"label": "Older main list", "file": "topics.txt", "state": "topics_state.json"},
}
MAX_FAILURES = 3
LIMITS = {"series": 2, "parenting": 2, "trends": 4, "discover": 1}
BUILTIN_EDITABLE = ("series", "parenting", "main")

# ----------------------------------------------------------------------------- your own lists
# A list you create in the setup page (name, niche, topics, posting times). It behaves like the built-in series:
# its own topic file, its own progress file, its own place in the schedule. Registered in custom_lists.json.
CUSTOM_FILE = os.path.join(ROOT, "custom_lists.json")
MAX_CUSTOM = 12


def load_custom() -> list[dict]:
    try:
        with open(CUSTOM_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    out = []
    for c in (data.get("lists") if isinstance(data, dict) else None) or []:
        if isinstance(c, dict) and re.fullmatch(r"c_[a-z0-9_]{1,30}", str(c.get("id", ""))) and str(c.get("name", "")).strip():
            out.append({"id": c["id"], "name": str(c["name"]).strip()[:60]})
    return out


def register_customs() -> None:
    """Puts your own lists into TOPIC_LISTS/LIMITS, so every part of the program treats them like the built-in ones."""
    for k in [k for k, v in TOPIC_LISTS.items() if v.get("custom")]:
        TOPIC_LISTS.pop(k, None)
        LIMITS.pop(k, None)
    for c in load_custom():
        slug = c["id"][2:]
        TOPIC_LISTS[c["id"]] = {"label": c["name"], "file": f"custom_{slug}_topics.txt", "state": f"custom_{slug}_state.json", "custom": True}
        LIMITS[c["id"]] = 2


def custom_ids() -> list[str]:
    return [k for k, v in TOPIC_LISTS.items() if v.get("custom")]


def editable_kinds() -> list[str]:
    return list(BUILTIN_EDITABLE) + custom_ids()


register_customs()
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
PLATFORM_NAMES = ["facebook", "instagram", "tiktok", "x"]


# ----------------------------------------------------------------------------- schedule
def _env_times(name: str, default: list[str]) -> list[str]:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return sorted({t for t in raw.replace(",", " ").split() if TIME_RE.match(t)})


def default_schedule() -> dict:
    trend_times = _env_times("TREND_TIMES", ["15:00", "21:00"])[:LIMITS["trends"]]
    discover_times = _env_times("DISCOVER_TIMES", ["12:00"])[:1]
    try:
        trend_max = int(os.environ.get("TREND_MAX_PER_DAY", "2"))
    except ValueError:
        trend_max = 2
    return {"version": 1,
            "series": {"enabled": True, "times": ["09:00", "18:00"], "platforms": None},
            "parenting": {"enabled": False, "times": ["19:00"], "platforms": None},
            **{cid: {"enabled": False, "times": ["20:00"], "platforms": None} for cid in custom_ids()},
            "trends": {"enabled": bool(trend_times) and trend_max > 0, "times": trend_times,
                       "max_per_day": max(0, min(trend_max, len(trend_times)))},
            "discover": {"enabled": bool(discover_times), "times": discover_times},
            "catchup_minutes": 180}


def validate_schedule(data: dict) -> dict:
    """Returns a clean schedule or raises ValueError with a message the person can act on."""
    base = default_schedule()
    out = {"version": 1}

    def times(block: dict, job: str) -> list[str]:
        raw = block.get("times") or []
        lab = TOPIC_LISTS.get(job, {}).get("label", job)
        if not isinstance(raw, list):
            raise ValueError(f"{lab}: times must be a list.")
        clean = sorted({str(t).strip() for t in raw})
        for t in clean:
            if not TIME_RE.match(t):
                raise ValueError(f"{lab}: '{t}' is not a time. Use 24-hour HH:MM, for example 09:00 or 18:30.")
        if len(clean) > LIMITS[job]:
            raise ValueError(f"{lab}: at most {LIMITS[job]} time(s) per day.")
        return clean

    s = data.get("series") or base["series"]
    out["series"] = {"enabled": bool(s.get("enabled")), "times": times(s, "series"), "platforms": None}
    plats = s.get("platforms")
    if plats:
        bad = [p for p in plats if p not in PLATFORM_NAMES]
        if bad:
            raise ValueError("series: unknown platform " + ", ".join(bad))
        out["series"]["platforms"] = list(plats)
    if out["series"]["enabled"] and not out["series"]["times"]:
        raise ValueError("series: turn it off, or give it at least one time.")

    p = data.get("parenting") or base["parenting"]
    out["parenting"] = {"enabled": bool(p.get("enabled")), "times": times(p, "parenting"), "platforms": None}
    if out["parenting"]["enabled"] and not out["parenting"]["times"]:
        raise ValueError("parenting: turn it off, or give it at least one time.")

    for cid in custom_ids():
        c = data.get(cid) or base[cid]
        out[cid] = {"enabled": bool(c.get("enabled")), "times": times(c, cid), "platforms": None}
        if out[cid]["enabled"] and not out[cid]["times"]:
            raise ValueError(f"{TOPIC_LISTS[cid]['label']}: turn it off, or give it at least one time.")

    t = data.get("trends") or base["trends"]
    t_times = times(t, "trends")
    try:
        t_max = int(t.get("max_per_day", len(t_times)))
    except (TypeError, ValueError):
        raise ValueError("trends: max per day must be a number.")
    out["trends"] = {"enabled": bool(t.get("enabled")), "times": t_times, "max_per_day": max(0, min(t_max, LIMITS["trends"]))}
    if out["trends"]["enabled"] and not t_times:
        raise ValueError("trends: turn it off, or give it at least one time.")

    d = data.get("discover") or base["discover"]
    out["discover"] = {"enabled": bool(d.get("enabled")), "times": times(d, "discover")}
    if out["discover"]["enabled"] and not out["discover"]["times"]:
        raise ValueError("discover: turn it off, or give it a time.")

    try:
        catch = int(data.get("catchup_minutes", base["catchup_minutes"]))
    except (TypeError, ValueError):
        raise ValueError("Catch-up window must be a number of minutes.")
    out["catchup_minutes"] = max(15, min(catch, 720))
    return out


def initial_schedule() -> dict:
    """What a first-time user gets: the usual times, but every job OFF until they choose and save a schedule."""
    sched = default_schedule()
    for job in ("series", "parenting", "trends", "discover", *custom_ids()):
        sched[job]["enabled"] = False
    return sched


def load_schedule() -> dict:
    try:
        with open(SCHEDULE_FILE, encoding="utf-8") as f:
            return validate_schedule(json.load(f))
    except (OSError, ValueError):
        return initial_schedule()          # nothing saved yet (or unreadable): nothing posts by itself


def save_schedule(data: dict) -> dict:
    clean = validate_schedule(data)
    tmp = SCHEDULE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(clean, f, indent=2)
    os.replace(tmp, SCHEDULE_FILE)
    return clean


def estimate(sched: dict) -> dict:
    """Daily upload and search estimates, kept in separate buckets."""
    series_posts = sum(len(sched[k]["times"]) for k in ("series", "parenting", *custom_ids()) if k in sched and sched[k]["enabled"])
    trend_uploads = min(len(sched["trends"]["times"]), sched["trends"]["max_per_day"]) if sched["trends"]["enabled"] else 0
    try:
        queries = max(1, int(os.environ.get("TREND_QUERIES", "1")))
    except ValueError:
        queries = 1
    searches = len(sched["discover"]["times"]) * queries if sched["discover"]["enabled"] else 0
    uploads, limit = series_posts * 2 + trend_uploads, quota.limit()
    return {"series_posts": series_posts, "series_uploads": series_posts * 2, "trend_uploads": trend_uploads,
            "searches": searches, "search_limit": quota.limit("searches"), "queries_per_run": queries,
            "units": uploads, "limit": limit, "percent": round(100 * uploads / limit, 1) if limit else 0,
            "fits": uploads <= limit and searches <= quota.limit("searches") and searches <= quota.limit("other")}


# ----------------------------------------------------------------------------- one run at a time
RUN_LOCK = os.path.join(ROOT, "logs", ".scheduler.lock")
LOCK_STALE_SECONDS = 6 * 3600


def acquire_run_lock(who: str = "scheduler") -> bool:
    """Only one video job (scheduled or made by hand) runs at a time, so the CPU and the YouTube quota are not fought over."""
    os.makedirs(os.path.dirname(RUN_LOCK), exist_ok=True)
    try:
        if os.path.exists(RUN_LOCK) and time.time() - os.path.getmtime(RUN_LOCK) > LOCK_STALE_SECONDS:
            os.remove(RUN_LOCK)
        fd = os.open(RUN_LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, f"{who} {os.getpid()} {datetime.datetime.now().isoformat(timespec='seconds')}".encode())
        os.close(fd)
        return True
    except OSError:
        return False


def release_run_lock() -> None:
    try:
        os.remove(RUN_LOCK)
    except OSError:
        pass


def run_lock_holder() -> str | None:
    """'scheduler' or 'manual' while a job is running, otherwise None."""
    try:
        if time.time() - os.path.getmtime(RUN_LOCK) > LOCK_STALE_SECONDS:
            return None
        with open(RUN_LOCK, encoding="utf-8") as f:
            return f.read().split()[0]
    except (OSError, IndexError):
        return None


# ----------------------------------------------------------------------------- scheduler progress
def load_scheduler_state() -> dict:
    today = datetime.date.today().isoformat()
    try:
        with open(SCHEDULER_STATE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    if data.get("date") != today:
        data = {"date": today, "ran": {}, "last_tick": data.get("last_tick")}
    data.setdefault("ran", {})
    return data


def save_scheduler_state(data: dict) -> None:
    tmp = SCHEDULER_STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, SCHEDULER_STATE)


# ----------------------------------------------------------------------------- niche per topic
def _load_meta() -> dict:
    try:
        with open(TOPIC_META, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    for key in ("topics", "descriptions", "defaults"):
        data.setdefault(key, {})
    return data


def _save_meta(meta: dict) -> None:
    tmp = TOPIC_META + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=1)
    os.replace(tmp, TOPIC_META)


def _desc_id(meta: dict, description: str) -> str:
    if not description:
        return ""
    key = hashlib.sha1(description.encode("utf-8")).hexdigest()[:10]
    meta["descriptions"][key] = description
    return key


def get_default_niche(kind: str) -> tuple[str, str]:
    meta = _load_meta()
    d = meta["defaults"].get(kind) or {}
    return d.get("niche", niches.DEFAULT), meta["descriptions"].get(d.get("desc", ""), "")


def set_default_niche(kind: str, niche: str, description: str = "") -> tuple[str, str]:
    niche, description = niches.normalize(niche, description)
    meta = _load_meta()
    meta["defaults"][kind] = {"niche": niche, "desc": _desc_id(meta, description)}
    _save_meta(meta)
    return niche, description


def niche_for(topic: str, kind: str = "series") -> tuple[str, str]:
    """The niche (and the owner's description) a topic should be written in."""
    meta = _load_meta()
    t = meta["topics"].get(kind + ":" + norm(topic)) or meta["topics"].get(norm(topic))
    if t:
        return t.get("niche", niches.DEFAULT), meta["descriptions"].get(t.get("desc", ""), "")
    d = meta["defaults"].get(kind) or {}
    return d.get("niche", niches.DEFAULT), meta["descriptions"].get(d.get("desc", ""), "")


def has_topic_niche(topic: str, kind: str) -> bool:
    return (kind + ":" + norm(topic)) in _load_meta()["topics"]


def set_topic_niche(topics: list[str], niche: str, description: str = "", kind: str = "series") -> None:
    niche, description = niches.normalize(niche, description)
    meta = _load_meta()
    key = _desc_id(meta, description)
    for t in topics:
        meta["topics"][kind + ":" + norm(t)] = {"niche": niche, "desc": key}
    used = {v["desc"] for v in meta["topics"].values()} | {v["desc"] for v in meta["defaults"].values()}
    meta["descriptions"] = {k: v for k, v in meta["descriptions"].items() if k in used}      # drop descriptions nothing uses
    _save_meta(meta)


def kind_for_file(filename: str) -> str:
    name = os.path.basename(filename)
    for kind, info in TOPIC_LISTS.items():
        if info["file"] == name:
            return kind
    return "main"


# ----------------------------------------------------------------------------- topic lists
def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def parse_topic_text(text: str) -> list[tuple[str, list[str]]]:
    """One topic per line, optionally 'topic | tag1, tag2'. Blank lines and lines starting with # are ignored."""
    out = []
    for raw in text.replace("\r", "").split("\n"):
        ln = "".join(ch for ch in raw if ch >= " " or ch == "\t").strip()
        if not ln or ln.startswith("#"):
            continue
        topic, _, tags = ln.partition("|")
        topic = " ".join(topic.split())
        if not topic:
            continue
        if len(topic) > 300:
            raise ValueError(f"A topic is longer than 300 characters: {topic[:40]}...")
        out.append((topic, [t.strip().lstrip("#") for t in tags.split(",") if t.strip()]))
    return out


def _path(kind: str) -> str:
    return os.path.join(ROOT, TOPIC_LISTS[kind]["file"])


def read_list(kind: str) -> list[tuple[str, list[str]]]:
    try:
        with open(_path(kind), encoding="utf-8-sig") as f:
            return parse_topic_text(f.read())
    except OSError:
        return []


def read_state(kind: str) -> dict:
    try:
        with open(os.path.join(ROOT, TOPIC_LISTS[kind]["state"]), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    data.setdefault("done", [])
    data.setdefault("failures", {})
    return data


def made_today(kind: str) -> int:
    today = datetime.date.today().isoformat()
    return sum(1 for d in read_state(kind)["done"] if d.get("date") == today)


def _niche_counts(kind: str, topics: list[str]) -> dict:
    counts: dict = {}
    for t in topics:
        n = niche_for(t, kind)[0]
        counts[n] = counts.get(n, 0) + 1
    return counts


def topic_status(kind: str) -> dict:
    info, entries, state = TOPIC_LISTS[kind], read_list(kind), read_state(kind)
    done = {d.get("topic") for d in state["done"]}
    failed = [t for t, _ in entries if state["failures"].get(t, 0) >= MAX_FAILURES and t not in done]
    pending = [t for t, _ in entries if t not in done and state["failures"].get(t, 0) < MAX_FAILURES]
    return {"kind": kind, "label": info["label"], "file": info["file"], "custom": bool(info.get("custom")), "exists": os.path.exists(_path(kind)),
            "total": len(entries), "done": sum(1 for t, _ in entries if t in done), "failed": len(failed),
            "pending": len(pending), "next": pending[:5], "niches": _niche_counts(kind, pending)}


def save_topic_list(kind: str, text: str, mode: str = "replace", niche: str | None = None, description: str = "") -> dict:
    if kind not in editable_kinds():
        raise ValueError("That list cannot be changed here.")
    if mode not in ("replace", "append"):
        raise ValueError("Mode must be replace or append.")
    if niche is not None:
        niche, description = niches.normalize(niche, description)        # check first: a bad niche must not change the list
    entries = parse_topic_text(text)
    if not entries:
        raise ValueError("No topics found. Put one topic per line.")
    if len(entries) > 5000:
        raise ValueError("That list has more than 5,000 topics.")
    existing = read_list(kind) if mode == "append" else []
    seen = {norm(t) for t, _ in existing}
    final, added, dup, fresh = list(existing), 0, 0, []
    for topic, tags in entries:
        if norm(topic) in seen:
            dup += 1
            continue
        seen.add(norm(topic))
        final.append((topic, tags))
        fresh.append(topic)
        added += 1
    path = _path(kind)
    backup = None
    if os.path.exists(path) and os.path.getsize(path) > 0:
        os.makedirs(BACKUP_DIR, exist_ok=True)
        stem = os.path.join(BACKUP_DIR, f"{TOPIC_LISTS[kind]['file']}-{datetime.datetime.now():%Y%m%d-%H%M%S}")
        backup, n = stem, 1
        while os.path.exists(backup):                      # two saves in the same second must not overwrite each other
            n += 1
            backup = f"{stem}-{n}"
        shutil.copy2(path, backup)
        for old in sorted(glob.glob(os.path.join(BACKUP_DIR, TOPIC_LISTS[kind]["file"] + "-*")))[:-20]:
            os.remove(old)
    new_lines = [t + (" | " + ", ".join(tags) if tags else "") for t, tags in final[len(existing):]]
    if mode == "append" and os.path.exists(path) and os.path.getsize(path) > 0:
        # Adding never rewrites what is there: your '# Series 1: ...' headings, blank lines and order stay exactly as they were.
        with open(path, encoding="utf-8") as f:
            text_now = f.read()
        with open(path, "w", encoding="utf-8") as f:
            f.write(text_now.rstrip("\n") + "\n" + "\n".join(new_lines) + ("\n" if new_lines else ""))
    else:
        lines = ["# Chizzify topic list (managed in the setup page). One topic per line: topic | hashtag, hashtag"] + new_lines \
            if mode == "append" else ["# Chizzify topic list (managed in the setup page). One topic per line: topic | hashtag, hashtag"] + \
            [t + (" | " + ", ".join(tags) if tags else "") for t, tags in final]
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    if niche is not None and fresh:
        set_topic_niche(fresh, niche, description, kind)
    posted = {d.get("topic") for d in read_state(kind)["done"]}
    return {"total": len(final), "added": added, "duplicates": dup, "niche": niche, "mode": mode,
            "added_topics": fresh[:8], "already_posted": sum(1 for t in fresh if t in posted),
            "backup": os.path.relpath(backup, ROOT) if backup else None}


def create_list(name: str, niche: str, description: str = "", text: str = "") -> dict:
    """Makes a brand-new list of your own. Topics are optional here; add them any time with Add topics."""
    name = " ".join(str(name or "").split())
    if not (2 <= len(name) <= 40) or not re.fullmatch(r"[A-Za-z0-9 &'’:,.\-]+", name):
        raise ValueError("Give the list a name of 2 to 40 characters, using letters, numbers and spaces.")
    slug = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:30]
    if not slug:
        raise ValueError("Give the list a name that contains letters or numbers.")
    cid = "c_" + slug
    if cid in TOPIC_LISTS or name.lower() in {v["label"].lower() for v in TOPIC_LISTS.values()}:
        raise ValueError(f"A list called “{name}” already exists. Pick a different name.")
    if len(load_custom()) >= MAX_CUSTOM:
        raise ValueError(f"You already have {MAX_CUSTOM} lists of your own, which is the limit. Delete one first.")
    niche, description = niches.normalize(niche, description)       # a bad niche must not leave a half-made list behind
    entries = parse_topic_text(text) if str(text or "").strip() else []
    if len(entries) > 5000:
        raise ValueError("That list has more than 5,000 topics.")
    file = f"custom_{slug}_topics.txt"
    header = "# Chizzify topic list (managed in the setup page). One topic per line: topic | hashtag, hashtag\n"
    with open(os.path.join(ROOT, file), "w", encoding="utf-8") as f:
        f.write(header)
    set_default_niche(cid, niche, description)          # topics with no niche of their own use the list's niche
    tmp = CUSTOM_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"lists": load_custom() + [{"id": cid, "name": name}]}, f, indent=2)
    os.replace(tmp, CUSTOM_FILE)
    register_customs()
    result = save_topic_list(cid, text, "replace", niche, description) if entries else {"total": 0, "added": 0, "duplicates": 0}
    return {"id": cid, "name": name, "file": file, "added": result.get("added", 0), "total": result.get("total", 0)}


def delete_list(kind: str) -> dict:
    """Removes one of your own lists from the program. Its topic file is kept in topic_lists/backups."""
    if kind not in custom_ids():
        raise ValueError("Only lists you created can be deleted.")
    info = TOPIC_LISTS[kind]
    os.makedirs(BACKUP_DIR, exist_ok=True)
    path, kept = _path(kind), None
    if os.path.exists(path):
        kept = os.path.join(BACKUP_DIR, f"deleted-{info['file']}-{datetime.datetime.now():%Y%m%d-%H%M%S}")
        shutil.move(path, kept)
    tmp = CUSTOM_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"lists": [c for c in load_custom() if c["id"] != kind]}, f, indent=2)
    os.replace(tmp, CUSTOM_FILE)
    label = info["label"]
    register_customs()
    try:                                                # switch off its posting so nothing refers to a list that is gone
        sched = json.load(open(SCHEDULE_FILE, encoding="utf-8"))
        if kind in sched:
            sched.pop(kind)
            with open(SCHEDULE_FILE, "w", encoding="utf-8") as f:
                json.dump(sched, f, indent=2)
    except (OSError, ValueError):
        pass
    return {"deleted": label, "backup": os.path.relpath(kept, ROOT) if kept else None}


def list_items(kind: str) -> list[dict]:
    """Every topic in a list with its progress: 'posted', 'failed' (gave up after MAX_FAILURES) or 'waiting'."""
    if kind not in TOPIC_LISTS:
        raise ValueError("Unknown list.")
    state = read_state(kind)
    done = {d.get("topic") for d in state["done"]}
    out = []
    for topic, tags in read_list(kind):
        status = "posted" if topic in done else ("failed" if state["failures"].get(topic, 0) >= MAX_FAILURES else "waiting")
        out.append({"topic": topic, "tags": tags, "status": status, "niche": niche_for(topic, kind)[0]})
    return out


def remove_topic(kind: str, topic: str) -> dict:
    """Takes one topic out of a list (backed up first). Its posted history is kept."""
    if kind not in editable_kinds():
        raise ValueError("That list cannot be changed here.")
    entries = read_list(kind)
    keep = [(t, tags) for t, tags in entries if t != topic]
    if len(keep) == len(entries):
        raise ValueError("That topic is not in the list any more. Reload the page.")
    path = _path(kind)
    os.makedirs(BACKUP_DIR, exist_ok=True)
    stem = os.path.join(BACKUP_DIR, f"{TOPIC_LISTS[kind]['file']}-{datetime.datetime.now():%Y%m%d-%H%M%S}")
    backup, n = stem, 1
    while os.path.exists(backup):
        n += 1
        backup = f"{stem}-{n}"
    shutil.copy2(path, backup)
    with open(path, encoding="utf-8") as f:
        raw = f.read().splitlines()
    kept, removed = [], False
    for line in raw:                    # drop only the matching topic line; headings, blank lines and order are untouched
        stripped = line.strip()
        if not removed and stripped and not stripped.startswith("#") and parse_topic_text(stripped) and parse_topic_text(stripped)[0][0] == topic:
            removed = True
            continue
        kept.append(line)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(kept) + "\n")
    return {"total": len(keep), "removed": topic}


def ensure_default_series_list() -> bool:
    """Creates series_topics.txt with the 66 books if it does not exist yet. Returns True if it made it."""
    if os.path.exists(_path("series")):
        return False
    with open(_path("series"), "w", encoding="utf-8") as f:
        f.write(books.default_list_text())
    return True
