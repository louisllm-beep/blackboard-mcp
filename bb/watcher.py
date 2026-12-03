"""Background watcher (macOS, launchd, every 30 min). Optional.

- new deadline or changed date → notification
- not submitted at 72 h / 24 h / 6 h / 2 h → notification
- deadline passed with nothing submitted → notification
- only if BB_ENABLE_SUBMIT=1: at ≤ 2 h, folder marked READY → automatic submission
"""
import json
import subprocess
import sys
import time
from datetime import datetime, timezone

from bb import depot
from bb.blackboard import Blackboard, NotSubmittable, SessionExpired, fmt_dt
from bb.config import STATE_DIR, SUBMIT_ENABLED

STATE_FILE = STATE_DIR / "watch-state.json"
ALERT_HOURS = [72, 24, 6, 2]
AUTO_SUBMIT_HOURS = 2


def notify(title: str, msg: str, urgent: bool = False) -> None:
    print(f"[{datetime.now():%Y-%m-%d %H:%M}] {title} — {msg}", flush=True)
    script = f"display notification {json.dumps(msg)} with title {json.dumps(title)}"
    if urgent:
        script += ' sound name "Sosumi"'
    subprocess.run(["osascript", "-e", script], capture_output=True)


def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return {"known": {}, "alerts": {}, "session_alert": 0}


def run() -> None:
    state = load_state()
    first_run = not state["known"]
    try:
        bb = Blackboard()
        items = bb.upcoming(days=120, past_days=2)
    except SessionExpired:
        if time.time() - state["session_alert"] > 6 * 3600:
            notify("Blackboard", "Session expired: run bb-login.", urgent=True)
            state["session_alert"] = time.time()
            STATE_FILE.write_text(json.dumps(state))
        return

    now = datetime.now(timezone.utc)
    for d in items:
        key = f"{d['course_id']}:{d['column_id']}"
        due_iso = d["due"].isoformat()
        label = f"{d['title']} ({d['course'].title()})"

        if key not in state["known"]:
            if not first_run:
                notify("New deadline", f"{label} — {fmt_dt(d['due'])}")
        elif state["known"][key] != due_iso:
            notify("Deadline changed", f"{label} — now {fmt_dt(d['due'])}")
            state["alerts"][key] = []
        state["known"][key] = due_iso

        hours_left = (d["due"] - now).total_seconds() / 3600
        if hours_left > max(ALERT_HOURS):
            continue
        sent = state["alerts"].setdefault(key, [])
        if "done" in sent or bb.is_submitted(d["course_id"], d["column_id"]):
            sent[:] = ["done"]
            continue

        folder, manual_reason = None, None
        if SUBMIT_ENABLED:
            try:
                bb.check_submittable(d["course_id"], d["column_id"])
                folder = depot.ensure_folder(d)
            except NotSubmittable as e:
                manual_reason = str(e)

        if hours_left <= 0:
            if "late" not in sent:
                notify("⚠️ Deadline passed", f"{label}: nothing was submitted.", urgent=True)
                sent.append("late")
            continue

        if folder and hours_left <= AUTO_SUBMIT_HOURS and depot.is_ready(folder) and "auto" not in sent:
            sent.append("auto")
            try:
                files = depot.files_to_submit(folder)
                if not files:
                    raise NotSubmittable("folder marked READY but empty")
                res = bb.submit(d["course_id"], d["column_id"], files)
                notify("✅ Submitted automatically", f"{label}: {', '.join(res['files'])}")
                sent[:] = ["done"]
                continue
            except Exception as e:
                notify("❌ Auto-submit failed", f"{label}: {e} — submit it yourself!", urgent=True)
                continue

        due_h = next((h for h in sorted(ALERT_HOURS) if hours_left <= h), None)
        if due_h is not None and str(due_h) not in sent:
            sent.extend(str(h) for h in ALERT_HOURS if h >= due_h)
            if not SUBMIT_ENABLED:
                status = "not submitted yet"
            elif folder is None:
                status = f"submit it yourself ({manual_reason})"
            elif depot.is_ready(folder):
                status = "folder READY ✓ (auto-submit at -2 h)"
            else:
                status = "not marked READY"
            notify(f"⏰ Due in {round(hours_left)} h", f"{label} — {status}", urgent=due_h <= 6)

    if first_run:
        notify("Blackboard", f"Watcher on: tracking {len(items)} deadlines.")
    STATE_FILE.write_text(json.dumps(state))


def main() -> None:
    try:
        run()
    except Exception as e:
        notify("Blackboard watcher error", str(e)[:200], urgent=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
