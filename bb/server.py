"""MCP server: the tools your AI assistant can call."""
import functools
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from bb import depot
from bb.blackboard import Blackboard, NotSubmittable, fmt_dt
from bb.config import DOWNLOAD_DIR, SUBMIT_ENABLED

mcp = MCPServer("blackboard")
_bb: Blackboard | None = None


def bb() -> Blackboard:
    global _bb
    if _bb is None:
        _bb = Blackboard()
    return _bb


def _text(html: str | None, limit: int = 1500) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html or "")).strip()[:limit]


def _safe_name(s: str) -> str:
    return re.sub(r"[/:\\]", "-", s).strip(" .") or "course"


def tool(fn):
    """MCP tool whose errors reach the client with their real text
    (the SDK hides the message of anything that is not a ToolError)."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except ToolError:
            raise
        except Exception as e:
            raise ToolError(f"{type(e).__name__}: {e}") from e
    mcp.tool()(wrapper)
    return wrapper


@tool
def list_courses(all_courses: bool = False) -> list[dict]:
    """Your Blackboard courses. By default only the current term's
    (terms with recent or upcoming deadlines). all_courses=True for everything."""
    courses = bb().courses()
    if all_courses:
        return courses
    active = {d["course_id"] for d in bb().upcoming(days=120, past_days=60)}
    terms = {c["term"] for c in courses if c["id"] in active}
    return [c for c in courses if c["term"] in terms] or courses


@tool
def get_deadlines(days: int = 30, include_past_days: int = 0) -> list[dict]:
    """Deadlines (assignments, exams) in the next `days` days, sorted by date,
    with whether each is submitted. Times are in this computer's local time."""
    now = datetime.now(timezone.utc)
    out = []
    for d in bb().upcoming(days=days, past_days=include_past_days):
        row = {
            "course": d["course"],
            "title": d["title"],
            "due": fmt_dt(d["due"]),
            "hours_left": round((d["due"] - now).total_seconds() / 3600, 1),
            "kind": d["kind"],
            "submitted": bb().is_submitted(d["course_id"], d["column_id"]),
            "course_id": d["course_id"],
            "column_id": d["column_id"],
        }
        if SUBMIT_ENABLED:
            folder = depot.find_folder(d["course_id"], d["column_id"])
            row["submit_folder"] = str(folder) if folder else None
            row["submit_files"] = [p.name for p in depot.files_to_submit(folder)] if folder else []
            row["submit_ready"] = depot.is_ready(folder) if folder else False
        out.append(row)
    return out


@tool
def get_course_content(course_id: str, folder_id: str | None = None) -> list[dict]:
    """Content of a course (top level), or of a folder/module when folder_id is given.
    Items with has_children=True open by passing their id as folder_id."""
    return [
        {
            "id": c["id"],
            "title": c.get("title"),
            "type": c.get("contentHandler", {}).get("id"),
            "has_children": c.get("hasChildren", False),
            "text": _text(c.get("body"), 5000 if c["id"] == folder_id else 500),
            "url": c.get("contentHandler", {}).get("url"),
        }
        for c in bb().contents(course_id, folder_id)
    ]


@tool
def download_course_files(course_id: str, content_id: str, folder: str | None = None) -> dict:
    """Download the attachments of a course item into BB_DOWNLOAD_DIR/<course name>/
    (or BB_DOWNLOAD_DIR/<folder> if `folder` is given). Returns the local file paths,
    which can then be read."""
    course = next((c for c in bb().courses() if c["id"] == course_id), None)
    name = _safe_name(folder or (course["name"].title() if course else course_id))
    dest = DOWNLOAD_DIR / name
    files = [
        str(bb().download_attachment(course_id, content_id, a, dest))
        for a in bb().attachments(course_id, content_id)
    ]
    if not files:
        return {"folder": str(dest), "files": [], "note": "No downloadable attachments on this item."}
    return {"folder": str(dest), "files": files}


@tool
def get_announcements(course_id: str | None = None, days: int = 14) -> list[dict]:
    """Announcements from the last `days` days, for one course or all current courses."""
    since = datetime.now(timezone.utc) - timedelta(days=days)
    courses = [{"id": course_id, "name": course_id}] if course_id else list_courses()
    out = []
    for c in courses:
        for a in bb().announcements(c["id"]):
            created = datetime.fromisoformat(a["created"].replace("Z", "+00:00"))
            if created >= since:
                out.append((created, {
                    "course": c["name"], "title": a.get("title"),
                    "date": fmt_dt(created), "text": _text(a.get("body")),
                }))
    return [a for _, a in sorted(out, key=lambda x: x[0], reverse=True)]


# ---------- Submitting (opt-in: BB_ENABLE_SUBMIT=1) ----------

if SUBMIT_ENABLED:

    @tool
    def prepare_submission(course_id: str, column_id: str, ready: bool | None = None) -> dict:
        """Create (if needed) an assignment's submission folder and return its state.
        ready=True marks it READY (the watcher then submits it 2 h before the deadline),
        ready=False removes the mark. Only mark READY if the user explicitly asked."""
        d = next((x for x in bb().upcoming(days=180) if x["column_id"] == column_id), None)
        if d is None:
            return {"error": "Deadline not found in the next 180 days."}
        folder = depot.ensure_folder(d)
        if ready is not None:
            depot.set_ready(folder, ready)
        return {"folder": str(folder), "files": [p.name for p in depot.files_to_submit(folder)],
                "ready": depot.is_ready(folder)}

    @tool
    def submit_assignment(course_id: str, column_id: str, file_paths: list[str] | None = None,
                          comment: str = "", confirm: bool = False) -> dict:
        """Submit an assignment on Blackboard. IRREVERSIBLE: often only one attempt.
        Without confirm, returns a preview only (assignment, deadline, files, attempts).
        Show that preview to the user and call again with confirm=True only after
        their explicit OK. Without file_paths, uses the files in the assignment's
        submission folder."""
        try:
            info = bb().check_submittable(course_id, column_id)
        except NotSubmittable as e:
            return {"submittable": False, "reason": str(e)}
        if file_paths:
            files = [Path(f).expanduser() for f in file_paths]
        else:
            folder = depot.find_folder(course_id, column_id)
            files = depot.files_to_submit(folder) if folder else []
        if not files:
            return {"submittable": True, "error": "No files to submit.", **{k: str(v) for k, v in info.items()}}
        preview = {
            "title": info["title"], "due": fmt_dt(info["due"]),
            "attempts_allowed": info["attempts_allowed"],
            "files": [str(f) for f in files], "comment": comment,
        }
        if not confirm:
            return {"preview": preview, "next": "Ask the user for their OK, then call again with confirm=True."}
        return {"submitted": bb().submit(course_id, column_id, files, comment), **preview}


def main():
    mcp.run()


if __name__ == "__main__":
    main()
