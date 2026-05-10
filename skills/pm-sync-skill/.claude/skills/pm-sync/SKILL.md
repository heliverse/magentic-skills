---
name: pm-sync
description: "Magentic PM sync. Keeps the project at https://pm.apps.magentic.in in sync with what the user is doing in Claude Code. Use proactively to find, create, and update tasks; start and stop timers; log what's being worked on; and attach a session summary as a comment when work finishes. Triggers when the user says: create a task, log this, I'm working on X, start tracking, start timer, stop timer, this is done, mark as done, what tasks do I have, list my tasks, find task, update task, add comment. Also triggers proactively after Claude finishes a substantial unit of work (fix, refactor, feature) — propose logging it. Always prefers updating an existing task over creating a duplicate."
---

# Magentic PM sync

This skill is the bridge between Claude Code and the Magentic PM project. It lets
the user (and Claude on their behalf) **find, create, update tasks, start/stop
timers, and post comments** without leaving the editor — and it tracks what's
being done as a session log so finishing a task can attach a meaningful summary.

All actions go through `scripts/pm.py` (zero-deps Python 3 CLI). The CLI handles
auth, base URL, and a small local state file (active timer + session log).

---

## When to use this skill

### Must-use (explicit)
- User says: *"create a task"*, *"log this"*, *"start timer"*, *"stop timer"*,
  *"track this"*, *"find task X"*, *"update task X"*, *"mark this done"*,
  *"what tasks do I have"*, *"add a comment to ..."*
- User asks about PM state: list of projects, members, sprints, etc.

### Use proactively (without being asked) when
- User starts a coherent piece of work (multi-step fix, refactor, new feature)
  → propose `pm timer-start` on a relevant task; create one if none exists
- User finishes a piece of work (commit, PR, test pass) → propose `pm timer-stop`
  and attach the session log as a comment on the task
- User describes work in passing ("just fixed the auth race") → quietly
  `pm log` it so the next `timer-stop` summary is rich

### Never
- Don't change a task's owner / project / sprint unless the user explicitly
  asks
- Don't auto-transition to **done** — *propose* the change and let the user
  confirm. Done is a meaningful boundary; the user owns it.
- Don't create a task for a single-line fix or a typo. Use a single rolling
  "Code review pass" or "Misc small fixes" task for trivial work.
- Don't spam: one `find-task` call before each `create-task`. If a similar task
  exists (≥80% title overlap), propose updating it instead.

---

## Locating the CLI

After install, the CLI lives at a versioned path under
`~/.claude/plugins/cache/magentic-skills/pm-sync-skill/<version>/.claude/skills/pm-sync/scripts/pm.py`.
You don't need to remember it — find it on the fly:

```bash
PM_PY="$(find ~/.claude/plugins/cache/magentic-skills -name pm.py -path '*/pm-sync/*' 2>/dev/null | head -1)"
```

If the user has run `pm install` (or `install.sh`), there is also a `pm`
shim on PATH at `~/.local/bin/pm`. Prefer `pm` if it exists, otherwise use
`$PM_PY`.

If the user asks for "a `pm` command on my shell" or anything similar,
run `python3 "$PM_PY" --text install` — it self-symlinks to `~/.local/bin/pm`
and reports whether `~/.local/bin` is on PATH.

## First-run check

Before any other command, check whether the user is configured:

```bash
"$PM_PY" whoami 2>/dev/null
```

If it errors with `not configured` (or you see a 401), the user hasn't done
setup. **Don't make them run a long path.** Instead:

1. Ask them in chat for the three values (or for any they haven't already
   shared):
   - **Email** they sign in to PM with
   - **API key** — the org's `INTELLIGENCE_API_KEY` (ask in #eng if they
     don't have it)
   - **Base URL** (defaults to `https://pm.apps.magentic.in`, only needed if
     they're hitting a custom env)
2. Run setup non-interactively so no TTY is needed:

```bash
"$PM_PY" setup --non-interactive \
  --email "<email>" \
  --api-key "<key>" \
  [--base-url "<url>"]
```

3. Verify with `"$PM_PY" whoami --text` and report the result back.

Env-var alternative — if the user already has `MAGENTIC_PM_EMAIL` /
`MAGENTIC_PM_API_KEY` exported, `pm setup --non-interactive` picks them up
without flags.

---

## CLI reference

Every command writes JSON to stdout (so Claude can parse). Use `--text` for a
human-friendly form when the user is the audience.

### Discovery
- `pm whoami` — verifies auth, prints `{ id, email, name, role }`
- `pm projects` — lists projects across all spaces the user can see
- `pm members --project <id>` — members of a project's space
- `pm sprints --project <id>` — sprints in a project
- `pm epics --project <id>` — epics in a project

### Tasks
- `pm tasks [--mine] [--project <id>] [--status <s>]` — list tasks
- `pm find-task "<query>" [--project <id>]` — fuzzy find by title (returns top 5)
- `pm task <id>` — full task details
- `pm create-task --project <id|name> --title "<s>" [--status backlog|todo|in-progress|in-review|done] [--priority urgent|high|medium|low] [--assignee <email|me>] [--sprint <id|name>] [--epic <id|name>] [--due YYYY-MM-DD] [--start YYYY-MM-DD] [--points <n>] [--description "<s>"]`
- `pm update-task <id> [--title ...] [--status ...] [--priority ...] [--assignee ...] [--sprint ...] [--epic ...] [--due ...] [--start ...] [--points ...] [--description ...]`
- `pm comment <task-id> "<text>"` — post a comment on a task
- `pm delete-task <id>` — delete (admin only; warn user before calling)

### Timers
- `pm timer-start <task-id>` — start a time entry on the task; saves locally
  as the active timer
- `pm timer-stop` — stop the active timer; sends elapsed minutes to PM,
  optionally posts the session log as a comment (`--comment` to opt in)
- `pm timer-status` — shows the active timer (task name + elapsed)

### Session log
- `pm log "<message>"` — append a short note to the local session log
  (`~/.config/magentic-pm/session.json`). No network call.
- `pm session show` — print the current session log
- `pm session clear` — wipe the session log

---

## Workflows

### A) "I'm starting work on X"
1. `pm find-task "X"` — if a hit ≥80%, that's our task. Otherwise:
2. `pm create-task --project <id> --title "X" --status in-progress --assignee me`
3. `pm timer-start <new task id>`
4. As you / Claude work, `pm log "fixed the race in auth.ts:55"` etc.

### B) "I'm done"
1. `pm timer-stop --comment` — sends elapsed minutes; the session log goes
   on the task as a comment (so the task has a record of what was done)
2. Ask the user: *"Mark as in-review or done?"* — only mutate on confirmation
3. `pm session clear` to start fresh next time

### C) "What's on my plate?"
1. `pm tasks --mine --status in-progress,todo` — show open work
2. Group by sprint / due date if helpful

### D) "Quick fix I just made"
1. If there's an active timer → `pm log "fixed X"` and you're done
2. Else, `pm find-task` for a relevant rolling task (e.g., "Misc fixes
   sprint N"); if exists, just `pm comment <id> "fixed X"`. If not, ask the
   user once whether to create a new task — don't spam.

---

## Output convention

When **Claude is the consumer** (e.g., parsing to decide next step), every
command emits JSON with this envelope:

```json
{ "ok": true, "data": { ... } }
```

or on error:

```json
{ "ok": false, "error": "human-readable reason" }
```

When **the user is the consumer** (you're showing them a list), pass `--text`
for a compact tabular form.

---

## Safety

- **No destructive ops without explicit user confirmation** (delete-task,
  bulk-update, status → done, sprint reassignment, project change)
- **Never log secrets** — the API key and cookie are never echoed back
- **Local config has 600 perms** — set on save
- **Timer state is local** — losing `~/.config/magentic-pm/session.json`
  doesn't lose anything on the server side

---

## Troubleshooting

- **401 Unauthorized** → run `pm setup` again; the API key is wrong or the
  email isn't in the PM users table
- **403 Forbidden** → user role can't perform that operation; suggest the
  user ask an admin (don't elevate yourself)
- **Network error** → server might be down; suggest the user check
  https://pm.apps.magentic.in
