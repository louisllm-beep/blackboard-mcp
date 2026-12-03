"""Submission folders: one sub-folder per assignment inside BB_SUBMIT_DIR.

To have an assignment submitted automatically 2 h before its deadline
(only if BB_ENABLE_SUBMIT=1 and the watcher is installed):
  1. put your final file in its folder
  2. create a file named READY in that same folder
"""
import json
import re
import subprocess
import time
from pathlib import Path

from bb.config import SUBMIT_DIR as DEPOT

META = ".bb.json"
READY = "READY"


def _clean(s: str) -> str:
    return re.sub(r"[/:\\\n]+", "-", s).strip()[:90]


def find_folder(course_id: str, column_id: str) -> Path | None:
    for meta in DEPOT.glob(f"*/{META}"):
        m = json.loads(meta.read_text())
        if m["course_id"] == course_id and m["column_id"] == column_id:
            return meta.parent
    return None


def ensure_folder(d: dict) -> Path:
    """d = one deadline returned by Blackboard.deadlines()."""
    existing = find_folder(d["course_id"], d["column_id"])
    if existing:
        return existing
    name = f"{d['due']:%Y-%m-%d} – {_clean(d['course'].title())} – {_clean(d['title'])}"
    folder = DEPOT / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / META).write_text(json.dumps({
        "course_id": d["course_id"], "column_id": d["column_id"],
        "course": d["course"], "title": d["title"],
    }, ensure_ascii=False, indent=1))
    return folder


def is_ready(folder: Path) -> bool:
    return any(p.stem.upper() == READY for p in folder.iterdir())


def set_ready(folder: Path, ready: bool = True) -> None:
    if ready:
        (folder / READY).touch()
    else:
        for p in folder.iterdir():
            if p.stem.upper() == READY:
                p.unlink()


def files_to_submit(folder: Path) -> list[Path]:
    """Files in the folder (except READY and hidden files).
    On macOS, downloads files that iCloud Drive has offloaded."""
    placeholders = list(folder.glob(".*.icloud"))
    for ph in placeholders:
        subprocess.run(["brctl", "download", str(ph)], capture_output=True)
    for _ in range(60 if placeholders else 0):
        if not list(folder.glob(".*.icloud")):
            break
        time.sleep(2)
    return sorted(
        p for p in folder.iterdir()
        if p.is_file() and not p.name.startswith(".") and p.stem.upper() != READY
    )
