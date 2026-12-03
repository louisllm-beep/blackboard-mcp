# Blackboard MCP

An [MCP](https://modelcontextprotocol.io) server that gives Claude (or any MCP client) access to your **Blackboard Learn** account: courses, deadlines, announcements and course files.

Ask things like:

> *"What's due this week?"*
> *"Anything new in Big Data since Monday?"*
> *"Download the slides from week 5 of Project Management and summarize them."*

It runs on your computer and uses **your own student session**. No API key, no admin setup, and your credentials never leave your machine.

> [!IMPORTANT]
> **Unofficial project.** Not affiliated with, endorsed by, or supported by Anthology/Blackboard or any university. It uses your personal session the same way your browser does. Check your school's IT acceptable-use policy before using it. Use at your own risk.

---

## Features

| Tool | What it does |
|---|---|
| `list_courses` | Your current courses (or all of them) |
| `get_deadlines` | Upcoming assignments and exams, with submitted / not submitted |
| `get_announcements` | Recent announcements, for one course or all |
| `get_course_content` | Browse a course's modules, folders and items |
| `download_course_files` | Download an item's attachments into `~/Blackboard/<course>/` |

**Read-only by default.** Submitting assignments is an opt-in feature (see [Submitting assignments](#submitting-assignments-opt-in)).

Optional **deadline watcher** (macOS): a notification for new or changed deadlines, and reminders at 72 h, 24 h, 6 h and 2 h before anything you haven't submitted.

## Requirements

- macOS or Linux
- Python 3.11+ and [uv](https://docs.astral.sh/uv/getting-started/installation/)
- [Claude Code](https://code.claude.com), Claude Desktop, or any MCP client
- A school running **Blackboard Learn Ultra**. Defaults to `https://blackboard.ie.edu`. Set `BB_BASE_URL` for another school.

## Install

```bash
git clone https://github.com/louisllm-beep/blackboard-mcp.git
cd blackboard-mcp
bash scripts/setup.sh         # installs everything, then opens a window: sign in to Blackboard
bash scripts/install-mcp.sh   # registers the server in Claude Code
```

Restart Claude Code and ask *"What are my deadlines this week?"*

For another school, set the address before both scripts:

```bash
export BB_BASE_URL=https://blackboard.your-school.edu
```

### Claude Desktop

Add this to `~/Library/Application Support/Claude/claude_desktop_config.json` (replace `YOU` with your macOS username):

```json
{
  "mcpServers": {
    "blackboard": {
      "command": "/Users/YOU/.blackboard-mcp/venv/bin/bb-mcp"
    }
  }
}
```

### Deadline watcher (optional, macOS)

```bash
bash scripts/install-watcher.sh               # every 30 min, and at login
bash scripts/install-watcher.sh --uninstall
```

## Configuration

All optional, set as environment variables:

| Variable | Default | Meaning |
|---|---|---|
| `BB_BASE_URL` | `https://blackboard.ie.edu` | Your school's Blackboard address |
| `BB_DOWNLOAD_DIR` | `~/Blackboard` | Where course files are downloaded |
| `BB_STATE_DIR` | `~/.blackboard-mcp` | Session, browser profile, Python environment, logs |
| `BB_ENABLE_SUBMIT` | off | Set to `1` to enable submitting (below) |
| `BB_SUBMIT_DIR` | `~/Blackboard/to-submit` | One folder per assignment, for submissions |

`install-mcp.sh` and `install-watcher.sh` pass along any `BB_*` variable set in your shell.

## Submitting assignments (opt-in)

> [!WARNING]
> A submission is often **final** (one attempt). A bug, a wrong file or a Blackboard change can cost you a grade. You stay responsible for checking that your work was handed in.

With `BB_ENABLE_SUBMIT=1`, two more tools appear:

- `submit_assignment`: always returns a **preview first** (assignment, deadline, files, attempts allowed). It only submits when called again with `confirm=True`, after you say OK.
- `prepare_submission`: creates a folder for an assignment in `BB_SUBMIT_DIR`.

With the watcher installed, you can also use a safety net for deadlines you might forget:

1. Put your final file in the assignment's folder.
2. Create an empty file named `READY` in that folder (or ask Claude to mark it ready).
3. If it still isn't submitted 2 h before the deadline, the watcher submits it and notifies you.

Without `READY`, nothing is ever submitted automatically. Turnitin and other external tools (LTI), and secure-browser exams, are never submitted: reminders only.

## Session expired?

Sessions are renewed automatically when your school's SSO allows it. Otherwise you get a "Session expired" error (or notification). Sign in again:

```bash
~/.blackboard-mcp/venv/bin/bb-login
```

## Privacy & security

- **Your session stays local.** Cookies are stored in `~/.blackboard-mcp/cookies.json` (readable only by you) and sent only to your school's Blackboard server.
- **Your password is never seen.** You type it in a normal browser window, on your school's own sign-in page.
- **No telemetry.** Nothing is sent anywhere else. What your MCP client does with the results (e.g. sending them to Claude) is up to that client.

## How it works

`bb-login` opens Chromium (via Playwright) with a dedicated profile. Once you're signed in, the session cookies are saved and the server calls Blackboard's REST API (`/learn/api/public/...`) with them. Built with the official [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk).

## License

[MIT](LICENSE). Provided "as is", without warranty of any kind.
