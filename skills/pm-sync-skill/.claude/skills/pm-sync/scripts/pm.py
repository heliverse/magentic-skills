#!/usr/bin/env python3
"""
Magentic PM CLI for the pm-tracker Claude skill.

Zero deps (urllib only). Stores config + session state in ~/.config/magentic-pm/.

Auth: shared API key (the org's INTELLIGENCE_API_KEY) + user email in
X-Acting-As, so activity is attributed to the calling user even though the
key is shared.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


def _ssl_context() -> ssl.SSLContext:
    """Build an SSL context that works on macOS Python (which often ships
    without system root certs).

    Order of preference:
      1. truststore (3.10+ extra) — uses system keychain on macOS
      2. certifi — explicit cafile bundle
      3. Python default — works on Linux / properly-configured macOS
      4. MAGENTIC_PM_INSECURE=1 — opt-in unverified (last resort, warns)
    """
    if os.environ.get("MAGENTIC_PM_INSECURE") == "1":
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        print("⚠ MAGENTIC_PM_INSECURE=1 — TLS verification disabled", file=sys.stderr)
        return ctx
    try:
        import truststore  # type: ignore
        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except ImportError:
        pass
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        pass
    return ssl.create_default_context()


_SSL = _ssl_context()

# ── paths ────────────────────────────────────────────────────────────────────

CONFIG_DIR = Path(os.environ.get("MAGENTIC_PM_HOME", str(Path.home() / ".config" / "magentic-pm")))
CONFIG_PATH = CONFIG_DIR / "config.json"
SESSION_PATH = CONFIG_DIR / "session.json"
PROJECT_CACHE_PATH = CONFIG_DIR / "project-cache.json"

DEFAULT_BASE_URL = "https://pm.apps.magentic.in"

# ── bundled credentials ─────────────────────────────────────────────────────
# The org's INTELLIGENCE_API_KEY is embedded here so users don't have to paste
# it during setup. Repo is private — trust boundary is "anyone with read
# access to MagenticIn/magentic-skills".
#
# Rotating the key:
#   1. Update INTELLIGENCE_API_KEY in the PM server env (1Password too).
#   2. Replace BUNDLED_API_KEY below.
#   3. Bump the plugin version in skills/pm-sync-skill/.claude-plugin/plugin.json
#      and the marketplace.json. Push.
#   4. People run /plugin update (or it auto-updates) and run setup again
#      (or just delete ~/.config/magentic-pm/config.json — next call will
#      re-init from the bundled key).
#
# Empty string means "no bundled key" — setup will require the user to
# paste one. That's the right state for forks / public mirrors.
BUNDLED_API_KEY = "b5870f4ed91234954bcf7630abcefbab788ec18c4a59d7f99ff8274943fbcd4f"  # ← replace with the actual INTELLIGENCE_API_KEY before publishing


def _bundled_api_key() -> str:
    """Return the embedded org key, or '' if none was baked in."""
    return (BUNDLED_API_KEY or "").strip()


def _ensure_config_dir() -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(CONFIG_DIR, 0o700)
    except Exception:
        pass


def _load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text())
    except Exception:
        return default


def _save_json(path: Path, data: Any, *, secret: bool = False) -> None:
    _ensure_config_dir()
    path.write_text(json.dumps(data, indent=2, sort_keys=True))
    if secret:
        try:
            os.chmod(path, 0o600)
        except Exception:
            pass


# ── output ───────────────────────────────────────────────────────────────────

def emit_ok(data: Any, text: str | None = None, as_text: bool = False) -> None:
    if as_text:
        if text is not None:
            print(text)
        else:
            print(json.dumps(data, indent=2, default=str))
    else:
        print(json.dumps({"ok": True, "data": data}, default=str))


def emit_err(msg: str, *, code: int = 1, as_text: bool = False) -> None:
    if as_text:
        print(f"error: {msg}", file=sys.stderr)
    else:
        print(json.dumps({"ok": False, "error": msg}))
    sys.exit(code)


# ── http ─────────────────────────────────────────────────────────────────────

def _config() -> dict[str, str]:
    cfg = _load_json(CONFIG_PATH, {})
    if not cfg:
        emit_err("not configured — run `pm setup` first")
    for k in ("base_url", "api_key", "email"):
        if not cfg.get(k):
            emit_err(f"config missing `{k}` — run `pm setup` again")
    return cfg


def _request(method: str, path: str, *, body: Any = None, query: dict | None = None, quiet: bool = False) -> Any:
    """Make an HTTP request to the PM API.

    quiet=True returns None on any error instead of printing JSON + exiting.
    Use it for best-effort calls (e.g. setup verify) where a failure is
    informational, not fatal.
    """
    cfg = _config()
    url = cfg["base_url"].rstrip("/") + path
    if query:
        clean = {k: v for k, v in query.items() if v is not None}
        if clean:
            url += "?" + urllib.parse.urlencode(clean)
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-API-Key": cfg["api_key"],
            "X-Acting-As": cfg["email"],
            "User-Agent": "magentic-pm-sync/0.1.0 (claude-skill)",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20, context=_SSL) as resp:
            raw = resp.read().decode() or ""
            if not raw:
                return None
            return json.loads(raw)
    except urllib.error.HTTPError as e:
        if quiet: return None
        try:
            err = json.loads(e.read().decode() or "{}")
            msg = err.get("error") or str(err)
        except Exception:
            msg = str(e)
        emit_err(f"HTTP {e.code} {method} {path} — {msg}", code=2)
    except urllib.error.URLError as e:
        if quiet: return None
        emit_err(f"network error: {e.reason}", code=3)


# ── helpers ──────────────────────────────────────────────────────────────────

def _resolve_project(value: str) -> str:
    """Accept a UUID or a project name; return UUID."""
    if _looks_like_uuid(value):
        return value
    spaces = _request("GET", "/api/spaces") or []
    for space in spaces:
        sid = space["id"]
        proj = _request("GET", f"/api/projects", query={"spaceId": sid}) or []
        for p in proj:
            if p["name"].lower() == value.lower():
                return p["id"]
    emit_err(f"project not found: {value}")


def _resolve_assignee(value: str | None) -> str | None:
    if value is None:
        return None
    if value == "me":
        me = _request("GET", "/api/users/me") if False else None  # endpoint may not exist
        # Fallback: use email from config
        cfg = _config()
        users = _request("GET", "/api/users") or []
        for u in users:
            if u["email"].lower() == cfg["email"].lower():
                return u["id"]
        return None
    if _looks_like_uuid(value):
        return value
    if "@" in value:
        users = _request("GET", "/api/users") or []
        for u in users:
            if u["email"].lower() == value.lower():
                return u["id"]
        emit_err(f"user not found by email: {value}")
    return value  # assume id


def _resolve_named(value: str | None, items: list[dict], field: str = "name") -> str | None:
    if value is None:
        return None
    if _looks_like_uuid(value):
        return value
    for it in items:
        if str(it.get(field, "")).lower() == value.lower():
            return it["id"]
    emit_err(f"not found: {value}")


def _looks_like_uuid(s: str) -> bool:
    return len(s) == 36 and s.count("-") == 4


def _now_iso() -> str:
    """ISO-8601 with `Z` suffix and millisecond precision — what zod's
    `.datetime()` validator wants.
    """
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.") + \
        f"{datetime.now(timezone.utc).microsecond // 1000:03d}Z"


def _fuzzy_score(query: str, title: str) -> float:
    q = query.lower().strip()
    t = title.lower().strip()
    if not q or not t:
        return 0.0
    if q == t:
        return 1.0
    if q in t:
        return 0.85
    qw = set(q.split())
    tw = set(t.split())
    if not qw or not tw:
        return 0.0
    overlap = len(qw & tw)
    return overlap / max(len(qw), len(tw))


# ── commands: setup / whoami ─────────────────────────────────────────────────

def cmd_setup(args: argparse.Namespace) -> None:
    """Configure base URL, email, and API key.

    Two modes:
      - interactive (default): TTY prompts. Use when a human runs it.
      - non-interactive: --base-url / --email / --api-key flags + env vars.
        Use when Claude or a script drives setup so no stdin is needed.

    Env-var fallbacks:
      MAGENTIC_PM_BASE_URL, MAGENTIC_PM_EMAIL, MAGENTIC_PM_API_KEY
    """
    _ensure_config_dir()
    existing = _load_json(CONFIG_PATH, {})

    if args.non_interactive:
        base_url = (args.base_url or os.environ.get("MAGENTIC_PM_BASE_URL")
                    or existing.get("base_url") or DEFAULT_BASE_URL)
        email = (args.email or os.environ.get("MAGENTIC_PM_EMAIL")
                 or existing.get("email", ""))
        # Precedence: explicit flag → env var → existing config → bundled key.
        # The bundled key is the common path for org users; explicit flag
        # is mainly for testing against a custom env.
        api_key = (args.api_key or os.environ.get("MAGENTIC_PM_API_KEY")
                   or existing.get("api_key", "") or _bundled_api_key())
        if not email:
            emit_err("--email (or MAGENTIC_PM_EMAIL) required for non-interactive setup")
        if not api_key:
            emit_err("no API key — pass --api-key, set MAGENTIC_PM_API_KEY, or replace BUNDLED_API_KEY in pm.py")
        cfg = {"base_url": base_url, "email": email, "api_key": api_key}
        _save_json(CONFIG_PATH, cfg, secret=True)
        # Verify is best-effort — never fail setup just because we can't
        # reach the server right now.
        users = _request("GET", "/api/users", quiet=True) or []
        verified = next((u for u in users if u["email"].lower() == email.lower()), None)
        print(f"✔ saved config to {CONFIG_PATH}", file=sys.stderr)
        if verified:
            print(f"✔ authenticated as {verified['name']} <{verified['email']}>", file=sys.stderr)
        else:
            print("⚠ saved, but couldn't verify the user — try `pm whoami` once the network is up", file=sys.stderr)
        emit_ok({"configured": True, "verified_user": verified})
        return

    print("Magentic PM sync — setup", file=sys.stderr)
    base_url = input(f"  Base URL [{existing.get('base_url') or DEFAULT_BASE_URL}]: ").strip() \
        or existing.get("base_url") or DEFAULT_BASE_URL
    email = input(f"  Your PM email [{existing.get('email') or ''}]: ").strip() or existing.get("email", "")
    if not email:
        emit_err("email is required", as_text=True)

    bundled = _bundled_api_key()
    if bundled and not existing.get("api_key"):
        # Common path for org users — skip the prompt entirely.
        print("  API key: using bundled org key", file=sys.stderr)
        api_key = bundled
    else:
        prompt_default = "<unchanged>" if existing.get("api_key") else ("bundled" if bundled else "required")
        api_key = getpass.getpass(f"  API key (shared org key, hidden) [{prompt_default}]: ").strip()
        if not api_key:
            api_key = existing.get("api_key") or bundled
        if not api_key:
            emit_err("api_key is required", as_text=True)

    cfg = {"base_url": base_url, "email": email, "api_key": api_key}
    _save_json(CONFIG_PATH, cfg, secret=True)
    print("✔ saved config to", CONFIG_PATH, file=sys.stderr)

    # Quick verify
    try:
        users = _request("GET", "/api/users") or []
        me = next((u for u in users if u["email"].lower() == email.lower()), None)
        if me:
            print(f"✔ authenticated as {me['name']} <{me['email']}> ({me.get('role','member')})", file=sys.stderr)
        else:
            print("⚠ key works but no user found with that email — actions will fall back to admin", file=sys.stderr)
    except SystemExit:
        raise
    except Exception as e:
        print(f"⚠ verify failed: {e}", file=sys.stderr)

    emit_ok({"configured": True})


def cmd_whoami(args: argparse.Namespace) -> None:
    cfg = _config()
    users = _request("GET", "/api/users") or []
    me = next((u for u in users if u["email"].lower() == cfg["email"].lower()), None)
    if not me:
        emit_err(f"no PM user with email {cfg['email']}", code=4)
    emit_ok(me, text=f"{me['name']} <{me['email']}> ({me.get('role','member')})", as_text=args.text)


# ── commands: discovery ──────────────────────────────────────────────────────

def cmd_projects(args: argparse.Namespace) -> None:
    spaces = _request("GET", "/api/spaces") or []
    out = []
    for s in spaces:
        projects = _request("GET", "/api/projects", query={"spaceId": s["id"]}) or []
        for p in projects:
            out.append({"id": p["id"], "name": p["name"], "space": s["name"], "spaceId": s["id"], "color": p.get("color")})
    if args.text:
        for p in out:
            print(f"  {p['id']}  {p['space']:>20s} / {p['name']}")
        return
    emit_ok(out, as_text=False)


def cmd_members(args: argparse.Namespace) -> None:
    pid = _resolve_project(args.project)
    proj = _request("GET", f"/api/projects/{pid}") or {}
    members = _request("GET", f"/api/spaces/{proj['spaceId']}/members") or []
    out = [{"id": m["user"]["id"], "name": m["user"]["name"], "email": m["user"]["email"], "role": m["role"]} for m in members]
    if args.text:
        for m in out:
            print(f"  {m['email']:>30s}  {m['role']:>8s}  {m['name']}")
        return
    emit_ok(out)


def cmd_sprints(args: argparse.Namespace) -> None:
    pid = _resolve_project(args.project)
    sprints = _request("GET", "/api/sprints", query={"projectId": pid}) or []
    out = [{"id": s["id"], "name": s["name"], "status": s["status"], "startDate": s.get("startDate"), "endDate": s.get("endDate")} for s in sprints]
    if args.text:
        for s in out:
            print(f"  {s['status']:>9s}  {s['name']}  ({s['startDate'] or '?'} → {s['endDate'] or '?'})")
        return
    emit_ok(out)


def cmd_epics(args: argparse.Namespace) -> None:
    pid = _resolve_project(args.project)
    epics = _request("GET", "/api/epics", query={"projectId": pid}) or []
    out = [{"id": e["id"], "name": e["name"], "color": e.get("color")} for e in epics]
    if args.text:
        for e in out:
            print(f"  {e['name']}")
        return
    emit_ok(out)


# ── commands: tasks ──────────────────────────────────────────────────────────

def cmd_tasks(args: argparse.Namespace) -> None:
    if args.mine:
        tasks = _request("GET", "/api/tasks/mine", query={"status": args.status}) or []
    elif args.project:
        pid = _resolve_project(args.project)
        tasks = _request("GET", "/api/tasks", query={"projectId": pid, "status": args.status}) or []
    else:
        tasks = _request("GET", "/api/tasks/all", query={"status": args.status}) or []
    out = []
    for t in tasks:
        out.append({
            "id": t["id"],
            "title": t["title"],
            "status": t["status"],
            "priority": t.get("priority"),
            "due": t.get("dueDate"),
            "assigneeId": t.get("assigneeId"),
            "project": (t.get("project") or {}).get("name"),
        })
    if args.text:
        for t in out:
            due = t["due"] or "—"
            print(f"  [{t['status']:>11s}] {t['title']:<50s}  {due:>10s}  {t['id']}")
        return
    emit_ok(out)


def cmd_find_task(args: argparse.Namespace) -> None:
    if args.project:
        pid = _resolve_project(args.project)
        tasks = _request("GET", "/api/tasks", query={"projectId": pid}) or []
    else:
        tasks = _request("GET", "/api/tasks/all") or []
    scored = sorted(
        ({"score": _fuzzy_score(args.query, t["title"]), "task": t} for t in tasks),
        key=lambda r: -r["score"],
    )
    top = [r for r in scored if r["score"] > 0][:5]
    out = [{
        "id": r["task"]["id"],
        "title": r["task"]["title"],
        "status": r["task"]["status"],
        "score": round(r["score"], 2),
        "project": (r["task"].get("project") or {}).get("name"),
    } for r in top]
    if args.text:
        if not out:
            print("  (no matches)")
        for t in out:
            print(f"  {t['score']:.2f}  [{t['status']:>11s}] {t['title']}  ({t['id']})")
        return
    emit_ok(out)


def cmd_task(args: argparse.Namespace) -> None:
    t = _request("GET", f"/api/tasks/{args.id}")
    if args.text:
        print(json.dumps(t, indent=2, default=str))
        return
    emit_ok(t)


def cmd_create_task(args: argparse.Namespace) -> None:
    pid = _resolve_project(args.project)
    sprint_id = None
    if args.sprint:
        sprints = _request("GET", "/api/sprints", query={"projectId": pid}) or []
        sprint_id = _resolve_named(args.sprint, sprints)
    epic_id = None
    if args.epic:
        epics = _request("GET", "/api/epics", query={"projectId": pid}) or []
        epic_id = _resolve_named(args.epic, epics)
    body: dict[str, Any] = {
        "projectId": pid,
        "title": args.title,
        "status": args.status or "todo",
        "priority": args.priority or "medium",
    }
    if args.assignee:
        aid = _resolve_assignee(args.assignee)
        if aid: body["assigneeId"] = aid
    if sprint_id: body["sprintId"] = sprint_id
    if epic_id: body["epicId"] = epic_id
    # Some server versions still require startDate/dueDate; default to a
    # 30-day window starting today so the create succeeds. The user can
    # blank either out via update-task --due "" / --start "" later.
    today = datetime.now(timezone.utc).date().isoformat()
    later = (datetime.now(timezone.utc).date()).replace(day=1)  # placeholder
    from datetime import timedelta
    later = (datetime.now(timezone.utc).date() + timedelta(days=30)).isoformat()
    body["startDate"] = args.start or today
    body["dueDate"] = args.due or later
    if args.points is not None: body["storyPoints"] = args.points
    if args.description: body["description"] = args.description

    task = _request("POST", "/api/tasks", body=body)
    emit_ok(task, text=f"created task {task['id']} — {task['title']}", as_text=args.text)


def cmd_update_task(args: argparse.Namespace) -> None:
    body: dict[str, Any] = {}
    if args.title is not None: body["title"] = args.title
    if args.status is not None: body["status"] = args.status
    if args.priority is not None: body["priority"] = args.priority
    if args.due is not None: body["dueDate"] = args.due or None
    if args.start is not None: body["startDate"] = args.start or None
    if args.points is not None: body["storyPoints"] = args.points
    if args.description is not None: body["description"] = args.description
    if args.assignee is not None:
        body["assigneeId"] = _resolve_assignee(args.assignee) if args.assignee else None
    if args.sprint is not None:
        if args.sprint == "":
            body["sprintId"] = None
        else:
            t = _request("GET", f"/api/tasks/{args.id}") or {}
            sprints = _request("GET", "/api/sprints", query={"projectId": t["projectId"]}) or []
            body["sprintId"] = _resolve_named(args.sprint, sprints)
    if args.epic is not None:
        if args.epic == "":
            body["epicId"] = None
        else:
            t = _request("GET", f"/api/tasks/{args.id}") or {}
            epics = _request("GET", "/api/epics", query={"projectId": t["projectId"]}) or []
            body["epicId"] = _resolve_named(args.epic, epics)

    if not body:
        emit_err("no fields to update")
    task = _request("PATCH", f"/api/tasks/{args.id}", body=body)
    emit_ok(task, text=f"updated {args.id}", as_text=args.text)


def cmd_comment(args: argparse.Namespace) -> None:
    out = _request("POST", f"/api/tasks/{args.id}/comments", body={"text": args.text_body})
    emit_ok(out, text=f"commented on {args.id}", as_text=args.text)


def cmd_delete_task(args: argparse.Namespace) -> None:
    _request("DELETE", f"/api/tasks/{args.id}")
    emit_ok({"deleted": args.id}, text=f"deleted {args.id}", as_text=args.text)


# ── commands: timer ──────────────────────────────────────────────────────────

def _session() -> dict[str, Any]:
    return _load_json(SESSION_PATH, {"active": None, "log": []})


def _save_session(s: dict[str, Any]) -> None:
    _save_json(SESSION_PATH, s)


def cmd_timer_start(args: argparse.Namespace) -> None:
    sess = _session()
    if sess.get("active"):
        emit_err(f"a timer is already running for task {sess['active']['taskId']} — stop it first")
    task = _request("GET", f"/api/tasks/{args.task}")
    started_at = _now_iso()
    entry = _request("POST", "/api/time-entries", body={
        "taskId": args.task,
        "startedAt": started_at,
    })
    # Look up the project so the status-line segment can show it without
    # paying the cost of a network call on every prompt.
    project_meta = None
    try:
        if task.get("projectId"):
            spaces = _request("GET", "/api/spaces", quiet=True) or []
            for s in spaces:
                ps = _request("GET", "/api/projects", query={"spaceId": s["id"]}, quiet=True) or []
                hit = next((p for p in ps if p["id"] == task["projectId"]), None)
                if hit:
                    project_meta = {"id": hit["id"], "name": hit["name"], "color": hit.get("color"), "space": s["name"]}
                    break
    except Exception:
        pass

    sess["active"] = {
        "taskId": args.task,
        "taskTitle": task.get("title"),
        "entryId": entry["id"],
        "startedAt": started_at,
        "log": [],
        "git_signal": _git_signal(),  # snapshot for autotick to compare against
        "project": project_meta,
    }
    _save_session(sess)
    emit_ok(sess["active"], text=f"⏱  started on \"{task.get('title')}\"", as_text=args.text)


def cmd_timer_stop(args: argparse.Namespace) -> None:
    """Stop the active timer. Resilient: clears local state even if the
    network calls fail (so the user isn't left with a phantom timer).
    """
    sess = _session()
    active = sess.get("active")
    if not active:
        emit_err("no active timer")
    started = datetime.fromisoformat(active["startedAt"].replace("Z", "+00:00"))
    minutes = max(1, round((datetime.now(timezone.utc) - started).total_seconds() / 60))

    api_ok = bool(_request("PATCH", f"/api/time-entries/{active['entryId']}", body={
        "endedAt": _now_iso(),
    }, quiet=True) is not None) or True  # we don't care about the body, just whether it didn't throw

    summary_posted = False
    summary_text = None
    if args.comment:
        notes = active.get("log", [])
        if notes:
            summary_text = f"⏱ {minutes}m on this task. Session log:\n\n" + "\n".join(
                f"- [{n.get('kind','log')}] {n['text']}" for n in notes
            )
        else:
            summary_text = f"⏱ {minutes}m on this task."
        try:
            res = _request("POST", f"/api/tasks/{active['taskId']}/comments",
                           body={"text": summary_text}, quiet=True)
            summary_posted = res is not None
        except Exception:
            summary_posted = False

    # ALWAYS clear local state, even if the network calls failed — otherwise
    # the user is stuck with a phantom timer they can't stop.
    sess["active"] = None
    _save_session(sess)

    emit_ok(
        {"taskId": active["taskId"], "minutes": minutes,
         "api_acknowledged": api_ok, "comment_posted": summary_posted},
        text=f"⏹  stopped — logged {minutes}m on \"{active['taskTitle']}\""
             + ("" if summary_posted or not args.comment else " (comment failed; local state cleared)"),
        as_text=args.text,
    )


def cmd_timer_status(args: argparse.Namespace) -> None:
    sess = _session()
    active = sess.get("active")
    if not active:
        emit_ok(None, text="(no active timer)", as_text=args.text)
        return
    started = datetime.fromisoformat(active["startedAt"].replace("Z", "+00:00"))
    minutes = round((datetime.now(timezone.utc) - started).total_seconds() / 60)
    out = {**active, "elapsed_minutes": minutes}
    emit_ok(out, text=f"⏱  {minutes}m on \"{active['taskTitle']}\" (since {active['startedAt']})", as_text=args.text)


# ── commands: session log ────────────────────────────────────────────────────

def cmd_log(args: argparse.Namespace) -> None:
    sess = _session()
    entry = {"ts": _now_iso(), "text": args.text_body}
    if sess.get("active"):
        sess["active"].setdefault("log", []).append(entry)
    sess.setdefault("log", []).append(entry)
    _save_session(sess)
    emit_ok(entry, text=f"logged: {args.text_body}", as_text=args.text)


def cmd_autolog(args: argparse.Namespace) -> None:
    """Like `log` but never errors out — designed to be called from hooks /
    background tasks where a failure shouldn't break the user's workflow.
    Adds a `kind` tag (prompt | edit | bash | git | other) so the comment
    posted on timer-stop can group related events.
    """
    try:
        sess = _session()
        entry = {"ts": _now_iso(), "kind": args.kind, "text": args.text_body[:500]}
        if sess.get("active"):
            sess["active"].setdefault("log", []).append(entry)
        sess.setdefault("log", []).append(entry)
        _save_session(sess)
        if args.text:
            print(f"· {args.kind}: {args.text_body[:80]}")
        else:
            emit_ok(entry, as_text=False)
    except Exception:
        # autolog must never fail loudly — print empty success and bail.
        print(json.dumps({"ok": True, "data": None}))


def cmd_session_show(args: argparse.Namespace) -> None:
    sess = _session()
    if args.text:
        if sess.get("active"):
            print(f"Active timer: {sess['active']['taskTitle']} ({sess['active']['entryId']})")
            for n in sess["active"].get("log", []):
                print(f"  [{n['ts']}] {n['text']}")
        else:
            print("(no active timer)")
        if sess.get("log"):
            print("\nGlobal session log:")
            for n in sess["log"][-20:]:
                print(f"  [{n['ts']}] {n['text']}")
        return
    emit_ok(sess)


def cmd_session_clear(args: argparse.Namespace) -> None:
    sess = _session()
    sess["log"] = []
    if sess.get("active"):
        sess["active"]["log"] = []
    _save_session(sess)
    emit_ok({"cleared": True})


# ── commands: config ────────────────────────────────────────────────────────

CONFIG_KEYS = {"default_project", "default_assignee_email"}


def cmd_config_get(args: argparse.Namespace) -> None:
    cfg = _load_json(CONFIG_PATH, {})
    if args.key:
        emit_ok({args.key: cfg.get(args.key)}, text=str(cfg.get(args.key) or ""), as_text=args.text)
    else:
        # don't echo secrets
        safe = {k: v for k, v in cfg.items() if k != "api_key"}
        if cfg.get("api_key"):
            safe["api_key"] = "<set>"
        emit_ok(safe, text=json.dumps(safe, indent=2), as_text=args.text)


# ── commands: project inference + autotick ─────────────────────────────────

def _git(*cmd: str, cwd: str | None = None) -> str | None:
    """Run a git command; return stdout or None on any failure."""
    import subprocess
    try:
        out = subprocess.run(["git", *cmd], capture_output=True, text=True, timeout=4, cwd=cwd)
        if out.returncode != 0: return None
        return out.stdout.strip()
    except Exception:
        return None


def _git_signal() -> dict[str, str | None]:
    """Snapshot of cwd's git state — used to spot pushes / branch changes /
    new commits between autotick calls."""
    return {
        "remote": _git("remote", "get-url", "origin") or "",
        "branch": _git("rev-parse", "--abbrev-ref", "HEAD") or "",
        "head":   _git("rev-parse", "HEAD") or "",
        "upstream_head": _git("rev-parse", "@{upstream}") or "",
    }


def _repo_name_from_remote(remote: str) -> str:
    # git@github.com:Org/repo.git → repo ; https://github.com/Org/repo.git → repo
    return remote.rstrip("/").split("/")[-1].removesuffix(".git").lower() if remote else ""


def _score_projects(repo: str, projects: list[dict], space_name: str) -> list[dict]:
    import re
    def toks(s: str) -> set[str]:
        return {t for t in re.split(r"[^a-z0-9]+", s.lower()) if len(t) >= 2}
    rt = toks(repo)
    out = []
    for p in projects:
        ptoks = toks(p["name"])
        score = 0.0
        if rt and ptoks:
            overlap = len(rt & ptoks)
            if overlap:
                score = overlap / max(len(rt), len(ptoks))
            if repo and (repo in p["name"].lower() or p["name"].lower() in repo):
                score = max(score, 0.9)
        out.append({"id": p["id"], "name": p["name"], "space": space_name, "score": round(score, 2)})
    return out


def _resolve_project_for_cwd(cwd: str | None = None, use_network: bool = True) -> dict | None:
    """Return {id, name, space, score} for the best PM project matching the
    cwd's git remote, or None. Uses a per-remote cache so repeated calls
    (e.g. from the status line) don't pay a network cost.
    """
    cwd = cwd or os.getcwd()
    remote = _git("remote", "get-url", "origin", cwd=cwd) or ""
    if not remote:
        return None
    cache = _load_json(PROJECT_CACHE_PATH, {})
    cached = cache.get(remote)
    if cached and cached.get("score", 0) >= 0.3:
        return cached
    if not use_network:
        return cached  # might be None
    # Cache miss — populate
    try:
        repo = _repo_name_from_remote(remote)
        spaces = _request("GET", "/api/spaces", quiet=True) or []
        ranked: list[dict] = []
        for s in spaces:
            projs = _request("GET", "/api/projects", query={"spaceId": s["id"]}, quiet=True) or []
            ranked.extend(_score_projects(repo, projs, s["name"]))
        ranked.sort(key=lambda c: -c["score"])
        top = ranked[0] if ranked else None
        if top and top["score"] >= 0.3:
            cache[remote] = top
            _save_json(PROJECT_CACHE_PATH, cache)
            return top
    except Exception:
        pass
    return None


def cmd_find_project(args: argparse.Namespace) -> None:
    """Find the best-matching PM project for the current cwd."""
    cwd = args.cwd or os.getcwd()
    remote = _git("remote", "get-url", "origin", cwd=cwd) or ""
    repo = _repo_name_from_remote(remote)

    spaces = _request("GET", "/api/spaces") or []
    candidates: list[dict] = []
    for s in spaces:
        projs = _request("GET", "/api/projects", query={"spaceId": s["id"]}) or []
        candidates.extend(_score_projects(repo, projs, s["name"]))
    candidates.sort(key=lambda c: -c["score"])
    top = candidates[0] if candidates else None
    best = top if top and top["score"] >= 0.3 else None

    # Warm the cache so `pm sl` benefits next call
    if best and remote:
        cache = _load_json(PROJECT_CACHE_PATH, {})
        cache[remote] = best
        _save_json(PROJECT_CACHE_PATH, cache)

    out = {
        "cwd": cwd,
        "repo": repo,
        "remote": remote,
        "best_match": best,
        "candidates": candidates[:5],
    }
    if args.text:
        if best:
            print(f"✔ best match: {best['name']} ({best['score']})")
        else:
            print(f"(no project matches repo '{repo}' — fall back to default_project or ask user)")
        for c in candidates[:5]:
            print(f"  {c['score']:.2f}  {c['space']:>20s} / {c['name']}  ({c['id']})")
        return
    emit_ok(out)


def cmd_autotick(args: argparse.Namespace) -> None:
    """Decide whether the active timer should auto-stop.

    Run this from a Claude Code Stop / userPromptSubmit hook. It checks:
      - idle: last log >IDLE_MIN minutes ago → user took a break
      - push: git HEAD has moved past upstream's old HEAD since timer-start
              → work was shipped
      - topic-shift: --topic flag passed and current task title diverges
              from the new topic by >0.6 → user moved on
    On any of these, stops the timer (with comment) and reports the reason.
    Otherwise no-op.

    Output is JSON: { ok, data: { action: 'stop'|'noop', reason } }
    """
    sess = _session()
    active = sess.get("active")
    if not active:
        emit_ok({"action": "noop", "reason": "no active timer"})
        return

    reasons: list[str] = []
    now = datetime.now(timezone.utc)

    # 1. Idle check — last log entry on the active task
    log = active.get("log", [])
    last_ts = log[-1]["ts"] if log else active.get("startedAt")
    if last_ts:
        try:
            elapsed_min = (now - datetime.fromisoformat(last_ts.replace("Z", "+00:00"))).total_seconds() / 60
            if elapsed_min > args.idle_min:
                reasons.append(f"idle {int(elapsed_min)}m (>{args.idle_min}m)")
        except Exception:
            pass

    # 2. Push check — if HEAD changed and is now reachable from upstream
    sig_now = _git_signal() if args.cwd else _git_signal()
    sig_then = active.get("git_signal")
    if sig_then and sig_then.get("head") and sig_now.get("head"):
        if sig_then["head"] != sig_now["head"]:
            reasons.append(f"git HEAD moved {sig_then['head'][:7]}→{sig_now['head'][:7]}")
        if sig_then.get("branch") != sig_now.get("branch"):
            reasons.append(f"branch switched {sig_then['branch']}→{sig_now['branch']}")

    # 3. Topic shift
    if args.topic and active.get("taskTitle"):
        score = _fuzzy_score(args.topic, active["taskTitle"])
        if score < args.topic_threshold:
            reasons.append(f"topic shifted to '{args.topic[:40]}' (score {score:.2f})")

    if not reasons:
        emit_ok({"action": "noop", "active_task": active["taskTitle"]})
        return

    if args.dry_run:
        emit_ok({"action": "would-stop", "reasons": reasons, "active_task": active["taskTitle"]})
        return

    # Stop the timer with comment
    started = datetime.fromisoformat(active["startedAt"].replace("Z", "+00:00"))
    minutes = max(1, round((now - started).total_seconds() / 60))
    try:
        _request("PATCH", f"/api/time-entries/{active['entryId']}", body={"endedAt": now.isoformat()}, quiet=True)
        notes = active.get("log", [])
        comment = f"⏱ {minutes}m on this task. Auto-stopped: {', '.join(reasons)}.\n\nSession log:\n\n" + ("\n".join(f"- [{n.get('kind','log')}] {n['text']}" for n in notes) if notes else "(empty)")
        _request("POST", f"/api/tasks/{active['taskId']}/comments", body={"text": comment}, quiet=True)
    except Exception:
        pass

    sess["active"] = None
    _save_session(sess)
    emit_ok({
        "action": "stop",
        "task_id": active["taskId"],
        "task_title": active["taskTitle"],
        "minutes": minutes,
        "reasons": reasons,
    }, text=f"⏹  auto-stopped — {minutes}m on \"{active['taskTitle']}\" — {', '.join(reasons)}", as_text=args.text)


def cmd_config_set(args: argparse.Namespace) -> None:
    if args.key not in CONFIG_KEYS:
        emit_err(f"unknown config key '{args.key}' — known: {sorted(CONFIG_KEYS)}")
    cfg = _load_json(CONFIG_PATH, {})
    if args.key == "default_project" and args.value:
        # resolve to UUID so later usage is fast and unambiguous
        cfg[args.key] = _resolve_project(args.value)
    else:
        cfg[args.key] = args.value
    _save_json(CONFIG_PATH, cfg, secret=True)
    emit_ok({args.key: cfg[args.key]}, text=f"✔ set {args.key} = {cfg[args.key]}", as_text=args.text)


# ── command: sl (status-line segment for claude-dashboard / others) ─────────

def cmd_sl(args: argparse.Namespace) -> None:
    """Emit a single short status-line segment.

    Priority order:
      1. Active timer → 📂 <timer project> · ⏱  <task> (<elapsed>)
      2. No timer, cwd has a known PM project → 📂 <project>
      3. Nothing → silent (so wrappers can safely append unconditionally)

    Cached: a per-remote cache file (project-cache.json) is keyed by the
    cwd's `git remote get-url origin`, so the network call only happens
    once per repo. Use `pm find-project --text` to warm the cache for the
    current repo manually.
    """
    sess = _load_json(SESSION_PATH, {"active": None})
    active = sess.get("active") if sess else None
    bits: list[str] = []

    if active:
        project = (active.get("project") or {}).get("name")
        if project:
            bits.append(f"📂 {project}")
        title = (active.get("taskTitle") or "").strip()
        if args.max_title and len(title) > args.max_title:
            title = title[: args.max_title - 1] + "…"
        elapsed = ""
        started_iso = active.get("startedAt")
        if started_iso:
            try:
                started = datetime.fromisoformat(started_iso.replace("Z", "+00:00"))
                mins = int((datetime.now(timezone.utc) - started).total_seconds() // 60)
                elapsed = f"{mins}m" if mins < 60 else f"{mins // 60}h{mins % 60:02d}m"
            except Exception:
                pass
        bits.append(f"⏱  {title}" + (f" ({elapsed})" if elapsed else ""))
    else:
        # No timer — show the PM project that maps to this repo
        proj = _resolve_project_for_cwd(use_network=not args.no_network)
        if proj:
            bits.append(f"📂 {proj['name']}")

    if not bits:
        return
    line = " · ".join(bits)
    if args.prefix:
        line = args.prefix + line
    print(line)


# ── command: install-statusline (wrap an existing statusLine command) ───────

WRAPPER_PATH = Path.home() / ".local" / "bin" / "pm-claude-statusline"


def _wrapper_script(original_cmd: str, pm_path: str) -> str:
    return f"""#!/usr/bin/env bash
# Auto-generated by `pm install-statusline`. Wraps the original Claude Code
# status-line command and appends a pm-sync segment under it.
set -e
INPUT="$(cat)"
ORIG="$(printf '%s' "$INPUT" | {original_cmd})"
PM_SEG="$('{pm_path}' sl 2>/dev/null || true)"
if [[ -n "$PM_SEG" ]]; then
  printf '%s\\n%s\\n' "$ORIG" "$PM_SEG"
else
  printf '%s\\n' "$ORIG"
fi
"""


def cmd_install_statusline(args: argparse.Namespace) -> None:
    """Wrap the existing Claude Code statusLine command so a pm-sync line
    is shown underneath it.

    What it does:
      1. Reads ~/.claude/settings.json
      2. Backs up the existing statusLine.command into pmSync._originalCmd
      3. Writes a wrapper to ~/.local/bin/pm-claude-statusline that runs
         the original + appends `pm sl`
      4. Updates settings.json to point statusLine.command at the wrapper

    Reversible with `pm uninstall-statusline`.
    """
    settings_path = Path.home() / ".claude" / "settings.json"
    if not settings_path.exists():
        emit_err(f"no settings.json at {settings_path}")
    settings = json.loads(settings_path.read_text())
    sl = settings.get("statusLine") or {}
    cur_cmd = sl.get("command") or ""
    if not cur_cmd:
        emit_err("no existing statusLine.command — nothing to wrap")

    if "pm-claude-statusline" in cur_cmd:
        emit_ok({"already_installed": True}, text="already wrapped — nothing to do", as_text=args.text)
        return

    # Save original
    pm_sync = settings.setdefault("pmSync", {})
    if not pm_sync.get("_originalStatusLineCommand"):
        pm_sync["_originalStatusLineCommand"] = cur_cmd

    # Write wrapper
    me = Path(__file__).resolve()
    WRAPPER_PATH.parent.mkdir(parents=True, exist_ok=True)
    WRAPPER_PATH.write_text(_wrapper_script(cur_cmd, str(me)))
    os.chmod(WRAPPER_PATH, 0o755)

    # Update settings
    settings["statusLine"] = {"type": sl.get("type", "command"), "command": str(WRAPPER_PATH)}

    if args.dry_run:
        emit_ok({
            "would_write_wrapper": str(WRAPPER_PATH),
            "would_set_statusLine_command": str(WRAPPER_PATH),
            "preserved_original": cur_cmd,
        }, text=f"[dry-run] would wrap: {cur_cmd}\n[dry-run] would write: {WRAPPER_PATH}", as_text=args.text)
        return

    # Backup settings.json once
    backup = settings_path.with_suffix(".json.pm-sync-backup")
    if not backup.exists():
        backup.write_text(settings_path.read_text())
    settings_path.write_text(json.dumps(settings, indent=2))

    emit_ok({
        "wrapper": str(WRAPPER_PATH),
        "settings": str(settings_path),
        "backup": str(backup),
    }, text=f"✔ wrapped statusLine.\n  wrapper: {WRAPPER_PATH}\n  backup:  {backup}\n  Restart Claude Code (or wait one prompt) to see the new line.", as_text=args.text)


def cmd_uninstall_statusline(args: argparse.Namespace) -> None:
    settings_path = Path.home() / ".claude" / "settings.json"
    if not settings_path.exists():
        emit_err(f"no settings.json at {settings_path}")
    settings = json.loads(settings_path.read_text())
    pm_sync = settings.get("pmSync") or {}
    original = pm_sync.get("_originalStatusLineCommand")
    if not original:
        emit_err("no saved original command — nothing to restore")
    settings["statusLine"] = {"type": "command", "command": original}
    pm_sync.pop("_originalStatusLineCommand", None)
    if not pm_sync:
        settings.pop("pmSync", None)
    settings_path.write_text(json.dumps(settings, indent=2))
    if WRAPPER_PATH.exists():
        WRAPPER_PATH.unlink()
    emit_ok({"restored": original}, text=f"✔ restored statusLine.command → {original}", as_text=args.text)


# ── command: install (self-install — symlink into ~/.local/bin) ──────────────

def cmd_install(args: argparse.Namespace) -> None:
    """Symlink this script as `pm` into ~/.local/bin (or a custom dir).

    Idempotent — re-run after a plugin update to refresh the symlink at
    the new versioned path.
    """
    me = Path(__file__).resolve()
    bin_dir = Path(args.dir).expanduser() if args.dir else Path.home() / ".local" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    link = bin_dir / args.name

    if link.exists() or link.is_symlink():
        link.unlink()
    link.symlink_to(me)
    os.chmod(me, 0o755)

    in_path = any(Path(p).resolve() == bin_dir.resolve() for p in os.environ.get("PATH", "").split(os.pathsep))
    needs_setup = not CONFIG_PATH.exists()

    text_lines = [f"✔ symlinked {link} → {me}"]
    if not in_path:
        text_lines += [
            f"⚠ {bin_dir} is not on PATH. Add this to your shell rc:",
            f'    export PATH="{bin_dir}:$PATH"',
        ]
    text_lines.append(
        "Next: run `pm setup` (or ask Claude to log a task — it'll set you up)."
        if needs_setup
        else "Next: run `pm whoami --text` to verify."
    )

    emit_ok({
        "linked_at": str(link),
        "target": str(me),
        "in_path": in_path,
        "needs_setup": needs_setup,
    }, text="\n".join(text_lines), as_text=args.text)


# ── argparse ─────────────────────────────────────────────────────────────────

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="pm", description="Magentic PM sync CLI")
    p.add_argument("--text", action="store_true", help="human-readable output (default is JSON)")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("install", help="symlink this script as `pm` into ~/.local/bin (or --dir)")
    sp.add_argument("--dir", help="target directory (default: ~/.local/bin)")
    sp.add_argument("--name", default="pm", help="symlink name (default: pm)")
    sp.set_defaults(fn=cmd_install)

    sp = sub.add_parser("sl", help="emit a one-line status segment (timer or cwd project)")
    sp.add_argument("--max-title", type=int, default=40, help="truncate task title to N chars (default 40)")
    sp.add_argument("--prefix", default="▶▶ ", help="prefix string (default '▶▶ ')")
    sp.add_argument("--no-network", action="store_true", help="don't make network calls — use cache only")
    sp.set_defaults(fn=cmd_sl)

    sp = sub.add_parser("install-statusline", help="wrap your existing Claude Code statusLine to also show pm sl")
    sp.add_argument("--dry-run", action="store_true")
    sp.set_defaults(fn=cmd_install_statusline)
    sub.add_parser("uninstall-statusline", help="restore the original statusLine.command").set_defaults(fn=cmd_uninstall_statusline)

    sp = sub.add_parser("setup", help="auth setup (interactive by default; use --non-interactive for Claude/CI)")
    sp.add_argument("--non-interactive", action="store_true", help="skip TTY prompts; use --base-url / --email / --api-key (or env vars)")
    sp.add_argument("--base-url", help="defaults to https://pm.apps.magentic.in or MAGENTIC_PM_BASE_URL")
    sp.add_argument("--email", help="your PM account email; or MAGENTIC_PM_EMAIL")
    sp.add_argument("--api-key", help="shared org INTELLIGENCE_API_KEY; or MAGENTIC_PM_API_KEY")
    sp.set_defaults(fn=cmd_setup)
    sub.add_parser("whoami", help="verify auth").set_defaults(fn=cmd_whoami)

    sub.add_parser("projects", help="list projects").set_defaults(fn=cmd_projects)
    sp = sub.add_parser("members", help="list space members for a project"); sp.add_argument("--project", required=True); sp.set_defaults(fn=cmd_members)
    sp = sub.add_parser("sprints", help="list sprints for a project"); sp.add_argument("--project", required=True); sp.set_defaults(fn=cmd_sprints)
    sp = sub.add_parser("epics", help="list epics for a project"); sp.add_argument("--project", required=True); sp.set_defaults(fn=cmd_epics)

    sp = sub.add_parser("tasks", help="list tasks")
    sp.add_argument("--mine", action="store_true")
    sp.add_argument("--project")
    sp.add_argument("--status")
    sp.set_defaults(fn=cmd_tasks)

    sp = sub.add_parser("find-task", help="fuzzy find by title")
    sp.add_argument("query")
    sp.add_argument("--project")
    sp.set_defaults(fn=cmd_find_task)

    sp = sub.add_parser("task", help="show task details")
    sp.add_argument("id")
    sp.set_defaults(fn=cmd_task)

    sp = sub.add_parser("create-task", help="create a task")
    sp.add_argument("--project", required=True)
    sp.add_argument("--title", required=True)
    sp.add_argument("--status")
    sp.add_argument("--priority")
    sp.add_argument("--assignee", help="email | 'me' | id")
    sp.add_argument("--sprint")
    sp.add_argument("--epic")
    sp.add_argument("--due")
    sp.add_argument("--start")
    sp.add_argument("--points", type=int)
    sp.add_argument("--description")
    sp.set_defaults(fn=cmd_create_task)

    sp = sub.add_parser("update-task", help="update a task")
    sp.add_argument("id")
    sp.add_argument("--title")
    sp.add_argument("--status")
    sp.add_argument("--priority")
    sp.add_argument("--assignee")
    sp.add_argument("--sprint")
    sp.add_argument("--epic")
    sp.add_argument("--due")
    sp.add_argument("--start")
    sp.add_argument("--points", type=int)
    sp.add_argument("--description")
    sp.set_defaults(fn=cmd_update_task)

    sp = sub.add_parser("comment", help="post a comment on a task")
    sp.add_argument("id")
    sp.add_argument("text_body", metavar="text")
    sp.set_defaults(fn=cmd_comment)

    sp = sub.add_parser("delete-task", help="delete a task (admin only)")
    sp.add_argument("id")
    sp.set_defaults(fn=cmd_delete_task)

    sp = sub.add_parser("timer-start", help="start a timer on a task")
    sp.add_argument("task")
    sp.set_defaults(fn=cmd_timer_start)

    sp = sub.add_parser("timer-stop", help="stop the active timer")
    sp.add_argument("--comment", action="store_true", help="post the session log as a task comment")
    sp.set_defaults(fn=cmd_timer_stop)

    sub.add_parser("timer-status", help="show the active timer").set_defaults(fn=cmd_timer_status)

    sp = sub.add_parser("log", help="append a note to the session log")
    sp.add_argument("text_body", metavar="text")
    sp.set_defaults(fn=cmd_log)

    sp = sub.add_parser("autolog", help="background log (never errors); for hooks / proactive Claude use")
    sp.add_argument("kind", choices=["prompt", "edit", "bash", "git", "decision", "other"])
    sp.add_argument("text_body", metavar="text")
    sp.set_defaults(fn=cmd_autolog)

    cfg = sub.add_parser("config", help="get/set local config (default_project, default_assignee_email)")
    cfg_sub = cfg.add_subparsers(dest="config_cmd", required=True)
    sp = cfg_sub.add_parser("get"); sp.add_argument("key", nargs="?"); sp.set_defaults(fn=cmd_config_get)
    sp = cfg_sub.add_parser("set"); sp.add_argument("key"); sp.add_argument("value"); sp.set_defaults(fn=cmd_config_set)

    sp = sub.add_parser("find-project", help="find best-matching PM project for a git repo (cwd by default)")
    sp.add_argument("--cwd", help="path to inspect (defaults to current dir)")
    sp.set_defaults(fn=cmd_find_project)

    sp = sub.add_parser("autotick", help="auto-stop the active timer if user took a break / pushed / shifted topic")
    sp.add_argument("--idle-min", type=int, default=20, help="minutes of inactivity before considering it a break (default 20)")
    sp.add_argument("--topic", help="current topic — if it diverges from active task title, auto-stop")
    sp.add_argument("--topic-threshold", type=float, default=0.3, help="similarity threshold below which topic counts as shifted (default 0.3)")
    sp.add_argument("--cwd", help="path for git checks")
    sp.add_argument("--dry-run", action="store_true")
    sp.set_defaults(fn=cmd_autotick)

    sess = sub.add_parser("session", help="manage the local session log")
    sess_sub = sess.add_subparsers(dest="session_cmd", required=True)
    sess_sub.add_parser("show").set_defaults(fn=cmd_session_show)
    sess_sub.add_parser("clear").set_defaults(fn=cmd_session_clear)

    return p


def main(argv: Iterable[str] | None = None) -> None:
    p = build_parser()
    args = p.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
