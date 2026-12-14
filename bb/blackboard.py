"""Blackboard Learn client that uses your own student session.

The session (browser profile + cookies) lives in BB_STATE_DIR (~/.blackboard-mcp)
and never leaves your machine.
"""
import fcntl
import json
import mimetypes
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

import httpx

from bb.config import BASE_URL as BASE
from bb.config import STATE_DIR

API = "/learn/api/public"
HOST = urlparse(BASE).hostname or ""

PROFILE_DIR = STATE_DIR / "browser-profile"
COOKIES_FILE = STATE_DIR / "cookies.json"

# Assignment types that can be submitted through the API (native Blackboard assignments).
# LTI links (Turnitin, external tools) are excluded: reminders only.
SUBMITTABLE_HANDLERS = {"resource/x-bb-asmt-test-link", "resource/x-bb-assignment"}


class SessionExpired(Exception):
    pass


class NotSubmittable(Exception):
    pass


class BlackboardError(RuntimeError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


# ---------- Session ----------

def _save_cookies(context) -> None:
    cookies = [c for c in context.cookies() if HOST.endswith(c["domain"].lstrip("."))]
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    COOKIES_FILE.write_text(json.dumps(cookies))
    COOKIES_FILE.chmod(0o600)


def _open_profile(playwright, headless: bool):
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    return playwright.chromium.launch_persistent_context(str(PROFILE_DIR), headless=headless)


def login() -> None:
    """bb-login: opens a browser window, you sign in, the session is saved."""
    from playwright.sync_api import sync_playwright

    print(f"Sign in to Blackboard ({BASE}) in the window that opens (5 min max)…")
    with _profile_lock(), sync_playwright() as p:
        ctx = _open_profile(p, headless=False)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(BASE)
        page.wait_for_url("**/ultra/**", timeout=300_000)
        page.wait_for_timeout(2000)
        _save_cookies(ctx)
        ctx.close()
    print("Session saved ✓")


def refresh_session() -> bool:
    """Try to renew the session without you (SSO "stay signed in")."""
    from playwright.sync_api import sync_playwright

    for _ in range(2):  # the first try can time out although the SSO went through: the second one succeeds
        try:
            with _profile_lock(), sync_playwright() as p:
                ctx = _open_profile(p, headless=True)
                page = ctx.new_page()
                page.goto(BASE)
                page.wait_for_url("**/ultra/**", timeout=45_000)
                _save_cookies(ctx)
                ctx.close()
            return True
        except Exception:
            pass
    return False


class _profile_lock:
    """One process at a time on the browser profile (MCP server + watcher)."""

    def __enter__(self):
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        self.fh = open(STATE_DIR / "profile.lock", "w")
        fcntl.flock(self.fh, fcntl.LOCK_EX)

    def __exit__(self, *exc):
        fcntl.flock(self.fh, fcntl.LOCK_UN)
        self.fh.close()


# ---------- API client ----------

def parse_dt(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None


def fmt_dt(dt: datetime | None) -> str | None:
    """Local time of this machine."""
    return dt.astimezone().strftime("%a %d %b %H:%M") if dt else None


class Blackboard:
    def __init__(self):
        self.http = self._client()
        self._me = None

    def _client(self) -> httpx.Client:
        if not COOKIES_FILE.exists():
            raise SessionExpired("No session: run `bb-login`.")
        jar = httpx.Cookies()
        xsrf = None
        for c in json.loads(COOKIES_FILE.read_text()):
            jar.set(c["name"], c["value"], domain=c["domain"], path=c["path"])
            if c["name"] == "BbRouter":
                # BbRouter = "expires:…,id:…,…,xsrf:<token>"
                parts = dict(p.split(":", 1) for p in c["value"].split(",") if ":" in p)
                xsrf = parts.get("xsrf")
        headers = {"Accept": "application/json"}
        if xsrf:
            headers["X-Blackboard-XSRF"] = xsrf
        return httpx.Client(base_url=BASE, cookies=jar, headers=headers, timeout=60, follow_redirects=False)

    def _request(self, method: str, path: str, **kw) -> httpx.Response:
        r = self.http.request(method, path, **kw)
        if r.status_code in (401, 302):
            if not refresh_session():
                raise SessionExpired("Blackboard session expired: run `bb-login`.")
            self.http = self._client()
            r = self.http.request(method, path, **kw)
            if r.status_code in (401, 302):
                raise SessionExpired("Blackboard session expired: run `bb-login`.")
        if r.status_code >= 400:
            raise BlackboardError(r.status_code, f"{method} {path} → {r.status_code}: {r.text[:300]}")
        return r

    def get(self, path: str, **params):
        return self._request("GET", API + path, params=params or None).json()

    def paginate(self, path: str, **params) -> list:
        out, data = [], self.get(path, **params)
        while True:
            out += data.get("results", [])
            nxt = data.get("paging", {}).get("nextPage")
            if not nxt:
                return out
            data = self._request("GET", nxt).json()

    # --- read ---

    def me(self) -> str:
        if not self._me:
            self._me = self.get("/v1/users/me", fields="id")["id"]
        return self._me

    def courses(self) -> list[dict]:
        rows = self.paginate(
            f"/v1/users/{self.me()}/courses",
            expand="course",
            fields="courseId,availability,course.name,course.courseId,course.termId,course.externalAccessUrl",
        )
        return [
            {
                "id": r["courseId"],
                "name": r["course"]["name"],
                "code": r["course"]["courseId"],
                "term": r["course"].get("termId"),
                "url": r["course"].get("externalAccessUrl"),
            }
            for r in rows
            if r.get("availability", {}).get("available") == "Yes"
        ]

    def deadlines(self, since: datetime, until: datetime) -> list[dict]:
        items, start = [], since
        while start < until:  # the API caps each request at 16 weeks (wall-clock: 15 leaves room for a DST change)
            end = min(start + timedelta(weeks=15), until)
            items += self.paginate(
                "/v1/calendars/items",
                type="GradebookColumn",
                since=start.isoformat(),
                until=end.isoformat(),
            )
            start = end
        seen, out = set(), []
        for i in items:
            if i["id"] in seen:
                continue
            seen.add(i["id"])
            out.append({
                "course_id": i["calendarId"],
                "column_id": i["id"],
                "course": i.get("calendarName", "").split(": ", 1)[-1],
                "title": i["title"],
                "due": parse_dt(i.get("end")),
                "kind": i.get("dynamicCalendarItemProps", {}).get("eventType"),
            })
        return sorted(out, key=lambda d: d["due"])

    def upcoming(self, days: int = 30, past_days: int = 0) -> list[dict]:
        now = datetime.now(timezone.utc)
        return self.deadlines(now - timedelta(days=past_days), now + timedelta(days=days))

    def column(self, course_id: str, column_id: str) -> dict:
        return self.get(f"/v2/courses/{course_id}/gradebook/columns/{column_id}")

    def attempts(self, course_id: str, column_id: str) -> list[dict]:
        return self.paginate(f"/v2/courses/{course_id}/gradebook/columns/{column_id}/attempts")

    def is_submitted(self, course_id: str, column_id: str) -> bool:
        return any(a.get("status") != "InProgress" for a in self.attempts(course_id, column_id))

    def contents(self, course_id: str, parent_id: str | None = None) -> list[dict]:
        path = f"/v1/courses/{course_id}/contents" + (f"/{parent_id}/children" if parent_id else "")
        try:
            return self.paginate(path)
        except BlackboardError as e:
            if parent_id and e.status == 400:  # not a folder: the item itself
                return [self.content(course_id, parent_id)]
            raise

    def content(self, course_id: str, content_id: str) -> dict:
        return self.get(f"/v1/courses/{course_id}/contents/{content_id}")

    def attachments(self, course_id: str, content_id: str) -> list[dict]:
        try:
            return self.paginate(f"/v1/courses/{course_id}/contents/{content_id}/attachments")
        except BlackboardError as e:
            if e.status == 400:  # this kind of item (assignment, folder, link…) has no attachments
                return []
            raise

    def download_attachment(self, course_id: str, content_id: str, att: dict, dest_dir: Path) -> Path:
        dest_dir.mkdir(parents=True, exist_ok=True)
        path = API + f"/v1/courses/{course_id}/contents/{content_id}/attachments/{att['id']}/download"
        r = self._request("GET", path, follow_redirects=True)
        dest = dest_dir / Path(att["fileName"]).name
        dest.write_bytes(r.content)
        return dest

    def announcements(self, course_id: str) -> list[dict]:
        return self.paginate(f"/v1/courses/{course_id}/announcements")

    # --- submit ---

    def check_submittable(self, course_id: str, column_id: str) -> dict:
        """Check that submitting is safe. Raises NotSubmittable otherwise."""
        col = self.column(course_id, column_id)
        if col.get("grading", {}).get("type") != "Attempts" or not col.get("contentId"):
            raise NotSubmittable("Not an assignment you hand in.")
        handler = self.content(course_id, col["contentId"]).get("contentHandler", {})
        if handler.get("id") not in SUBMITTABLE_HANDLERS:
            raise NotSubmittable(f"Type '{handler.get('id')}' (external tool?): submit manually.")
        if handler.get("proctoring", {}).get("secureBrowserRequiredToTake"):
            raise NotSubmittable("Secure browser required: submit manually.")
        if self.is_submitted(course_id, column_id):
            raise NotSubmittable("Already submitted.")
        return {
            "title": col["name"],
            "due": parse_dt(col.get("grading", {}).get("due")),
            "attempts_allowed": col.get("grading", {}).get("attemptsAllowed"),
        }

    def submit(self, course_id: str, column_id: str, files: list[Path], comment: str = "") -> dict:
        self.check_submittable(course_id, column_id)
        files = [Path(f) for f in files]
        for f in files:
            if not f.is_file() or f.stat().st_size == 0:
                raise NotSubmittable(f"File missing or empty: {f}")

        upload_ids = []
        for f in files:
            mime = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
            with f.open("rb") as fh:
                r = self._request("POST", API + "/v1/uploads", files={"file": (f.name, fh, mime)})
            upload_ids.append(r.json()["id"])

        base = f"/courses/{course_id}/gradebook/columns/{column_id}/attempts"
        draft = next((a for a in self.attempts(course_id, column_id) if a.get("status") == "InProgress"), None)
        if draft is None:
            draft = self._request(
                "POST", API + "/v2" + base, json={"status": "InProgress", "studentComments": comment}
            ).json()
        for uid in upload_ids:
            self._request("POST", API + f"/v1{base}/{draft['id']}/files", json={"uploadId": uid})
        done = self._request("PATCH", API + f"/v2{base}/{draft['id']}", json={"status": "NeedsGrading"}).json()
        return {"attempt_id": done["id"], "status": done.get("status"), "files": [f.name for f in files]}
