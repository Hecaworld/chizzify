#!/usr/bin/env python3
"""Chizzify scheduler. The operating system runs  `scheduler.py tick`  every 5 minutes (see install_tick.py).
Each tick reads schedule.json (edited in the setup page) and starts whichever jobs are due, so changing
the schedule never needs a reinstall.

    python src/scheduler.py tick          run whatever is due now (this is what the system timer calls)
    python src/scheduler.py status        show the schedule, what ran today, and today's YouTube quota
    python src/scheduler.py run series    run a job right now: series | trends | discover
Standard library only.
"""
import datetime
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import envload
envload.init()
import quota
import store
import startup_state

ROOT, SRC = store.ROOT, os.path.dirname(os.path.abspath(__file__))
JOB_TIMEOUT_SECONDS = 4 * 3600
BASE_ORDER = ["discover", "trends", "series", "parenting"]     # discovery first so trend topics exist when the trend slot runs


def job_order() -> list[str]:
    return BASE_ORDER + store.custom_ids()                      # then every list you created yourself


ORDER = BASE_ORDER                                                # kept for older callers; use job_order()


def _hhmm_to_dt(day: datetime.date, hhmm: str) -> datetime.datetime:
    return datetime.datetime.combine(day, datetime.time(int(hhmm[:2]), int(hhmm[3:])))


def due_slots(sched: dict, state: dict, now: datetime.datetime) -> tuple[list, list]:
    """Returns (due, missed): slots to run now, and slots that are too old to catch up."""
    due, missed = [], []
    catch = datetime.timedelta(minutes=sched["catchup_minutes"])
    for job in job_order():
        block = sched.get(job) or {}
        if not block.get("enabled"):
            continue
        for hhmm in block.get("times", [])[:store.LIMITS.get(job, 2)]:
            if hhmm in state["ran"].get(job, {}):
                continue
            at = _hhmm_to_dt(now.date(), hhmm)
            if now < at:
                continue
            (due if now - at <= catch else missed).append((at, job, hhmm))
    return sorted(due), sorted(missed)


def command_for(job: str, sched: dict) -> tuple[list[str] | None, str]:
    """Returns (command, skip_reason). A skip reason means this slot is recorded as skipped, not run."""
    py = sys.executable
    if job == "discover":
        return [py, os.path.join(SRC, "discover_topics.py")], ""
    if job == "trends":
        if store.made_today("trends") >= sched["trends"]["max_per_day"]:
            return None, "daily trend limit reached"
        return [py, os.path.join(SRC, "pipeline.py"), "--topics-file", "trend_topics.txt", "--state-file", "trends_state.json",
                "--count", "1", "--upload"], ""
    if job == "parenting":
        if store.made_today("parenting") >= max(1, len(sched["parenting"]["times"])):
            return None, "daily parenting limit reached"
        return [py, os.path.join(SRC, "series.py"), "run", "--series", "parenting"], ""
    if job in store.custom_ids():
        if store.made_today(job) >= max(1, len(sched[job]["times"])):
            return None, f"daily limit for {store.TOPIC_LISTS[job]['label']} reached"
        return [py, os.path.join(SRC, "series.py"), "run", "--series", job], ""
    if job == "series":
        if store.made_today("series") >= max(1, len(sched["series"]["times"])):
            return None, "daily series limit reached"
        return [py, os.path.join(SRC, "series.py"), "run"], ""
    return None, "unknown job"


def run_job(job: str, sched: dict, log_name: str | None = None) -> tuple[str, str]:
    cmd, skip = command_for(job, sched)
    if cmd is None:
        return "skipped", skip
    os.makedirs(os.path.join(ROOT, "logs"), exist_ok=True)
    log_path = os.path.join(ROOT, "logs", f"{log_name or job}_{datetime.date.today()}.log")
    with open(log_path, "a", encoding="utf-8") as log:
        log.write(f"\n===== {datetime.datetime.now():%Y-%m-%d %H:%M:%S} starting {job} =====\n")
        log.flush()
        try:
            rc = subprocess.call(cmd, cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, timeout=JOB_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            return "failed", "timed out"
        log.write(f"===== {datetime.datetime.now():%H:%M:%S} {job} finished with code {rc} =====\n")
    return ("ok", "") if rc == 0 else ("failed", f"exit code {rc} (see {os.path.relpath(log_path, ROOT)})")


def tick(now: datetime.datetime | None = None, runner=run_job) -> list[str]:
    """Run due jobs with serialized state and job admission."""

    if startup_state.is_paused():
        return ["Automatic scheduling is suspended. Saved schedules remain unchanged."]

    if not store.acquire_run_lock("scheduler"):
        return ["Another run is still in progress; trying again at the next tick."]

    notes = []

    try:
        if startup_state.is_paused():
            return ["Automatic scheduling is suspended."]

        now = now or datetime.datetime.now()
        sched = store.load_schedule()
        state = store.load_scheduler_state()

        state["last_tick"] = now.isoformat(timespec="seconds")
        store.save_scheduler_state(state)

        due, missed = due_slots(sched, state, now)

        for at, job, hhmm in missed:
            state["ran"].setdefault(job, {})[hhmm] = {
                "at": now.isoformat(timespec="seconds"),
                "status": "missed",
                "detail": "too late to catch up"
            }

            notes.append(
                f"{job} {hhmm}: missed (older than the catch-up window)"
            )

        if missed:
            store.save_scheduler_state(state)

        for at, job, hhmm in due:

            with startup_state.admission_lock():

                if startup_state.is_paused():
                    notes.append(
                        "Automatic scheduling suspended. "
                        "Remaining jobs were not started."
                    )
                    break

                state["ran"].setdefault(job, {})[hhmm] = {
                    "at": datetime.datetime.now().isoformat(
                        timespec="seconds"
                    ),
                    "status": "running"
                }

                store.save_scheduler_state(state)

            # The job is now admitted. Do not hold the
            # admission lock during generation or publishing.
            status, detail = runner(job, sched)

            state["ran"][job][hhmm].update(
                status=status,
                detail=detail
            )

            store.save_scheduler_state(state)

            notes.append(
                f"{job} {hhmm}: {status}"
                + (f" ({detail})" if detail else "")
            )

    finally:
        store.release_run_lock()

    return notes


def status_lines() -> list[str]:
    sched, state = store.load_schedule(), store.load_scheduler_state()
    est, q = store.estimate(sched), quota.status()
    out = [f"Schedule (local time): catch-up window {sched['catchup_minutes']} minutes"]
    for job in job_order():
        b = sched.get(job) or {"enabled": False, "times": []}
        done = state["ran"].get(job, {})
        slots = ", ".join(f"{t}[{done[t]['status']}]" if t in done else t for t in b["times"]) or "-"
        out.append(f"  {job:<9} {'ON ' if b['enabled'] else 'OFF'} {slots}")
    out.append(f"Planned quota: {est['units']:,} of {est['limit']:,} uploads/day ({est['series_uploads']} series uploads, "
               f"{est['trend_uploads']} trend uploads, {est['searches']} searches)")
    out.append(f"Used today (Pacific day): {q['used']:,} uploads, room for {q['uploads_left']} more upload(s); resets in {q['resets_in_hours']} h")
    out.append(f"Last tick: {state.get('last_tick') or 'never (install the timer: python src/install_tick.py)'}")
    return out


def main() -> int:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "tick":
        for line in tick():
            print(line)
        return 0
    if cmd == "status":
        print("\n".join(status_lines()))
        return 0
    if cmd == "run" and len(sys.argv) > 2 and sys.argv[2] in job_order():
        sched = store.load_schedule()
        status, detail = run_job(sys.argv[2], sched, log_name=sys.argv[2] + "_manual")
        print(f"{sys.argv[2]}: {status} {detail}")
        return 0 if status == "ok" else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
