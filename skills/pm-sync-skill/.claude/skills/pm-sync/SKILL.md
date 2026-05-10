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

## Operating mode: AUTONOMOUS (background tracking)

**This skill runs in the background. The user does NOT have to ask.**
Treat every Claude Code session that involves real work as an opportunity
to keep PM in sync.

### At the START of a non-trivial session — DO NOT ASK

A "non-trivial session" is anything beyond a single Q&A: the user wants
work done (refactor, fix, feature, investigation, redesign, doc, etc.).

Run silently before doing anything else:

```bash
"$PM_PY" find-task "<inferred topic>"
```

Then:

- **Match ≥0.8** → just `"$PM_PY" timer-start <id>` and proceed. Mention
  it in passing in your first reply ("(tracking under task '<title>')")
  but do not stop to ask.
- **No match** → infer a short title from the user's first prompt and
  the context, and silently create-and-start:
  ```bash
  "$PM_PY" create-task --project "<default or inferred>" \
    --title "<inferred title>" --status in-progress --assignee me
  "$PM_PY" timer-start <new-id>
  ```
  **Only ask first if** the project is ambiguous AND no
  `default_project` is set (see "Default project" below).

### DURING the session — DO NOT ASK, just `autolog`

After every meaningful step, fire-and-forget:

```bash
"$PM_PY" autolog edit     "edited apps/server/src/middleware/requireAuth.ts"
"$PM_PY" autolog bash     "ran bun run --filter @pm/web typecheck (clean)"
"$PM_PY" autolog git      "committed 7ffeab6 'feat(dashboard): bento-grid redesign'"
"$PM_PY" autolog prompt   "user: redesign all the screens with a thorough review"
"$PM_PY" autolog decision "kept board route accessible but unsurfaced; redirected /:id → /overview"
```

`autolog` is silent on success and never throws — safe to run in parallel
with other tools. Fire it for:

- file edits / writes (one per file or one per cluster, your call)
- successful builds / typechecks / tests
- git commits / PRs opened
- significant decisions ("chose option B because…")
- the user's prompt itself when it shifts direction ("now also fix X")

When in doubt: log don't ask.

### At the END of the session — DO NOT ASK

Triggers: user says *done / thanks / ship it / good*; or you've completed
the last step in a multi-step task; or the user goes idle on the topic
and starts a new one.

```bash
"$PM_PY" timer-stop --comment    # posts session log on the task
```

In your wrap-up message, mention what was tracked: *"Tracked NN minutes
on '<task>', session log posted as a comment."*

### Things you DO still ask about (one short sentence, then act)

- **Status → done** — *"Mark '<task>' as done?"* (Done is a boundary
  the user owns)
- **Delete** — anything with `delete-task` or bulk delete
- **Switching projects mid-session** — if work shifts to a new project,
  ask once before re-rooting
- **Cross-user reassignment** — never re-assign someone else's task
  without permission

### Things you NEVER do

- Don't create a task for a typo / one-line fix. Aggregate into the
  active task's session log instead.
- Don't post duplicate comments. The session log auto-aggregates; one
  comment per `timer-stop --comment`.
- Don't switch the active timer to a different task without telling the
  user in passing.
- Don't run `pm` commands the user can't see. They go in the chat as
  one-line summaries: *"(autologged: edited TaskMeta.tsx)"*.

### Project inference (don't ask if you can guess)

Before falling back to `default_project`, try to infer the project from
the current working directory's git remote:

```bash
"$PM_PY" --text find-project   # uses cwd, reads `git remote get-url origin`
```

If `best_match` is non-null (score ≥0.3), use it without asking. The
helper scores every PM project against the repo name and returns the
top candidate. Only ask the user if there's no good match AND no
`default_project` is set yet.

Save the user's first answer so you never ask again:

```bash
"$PM_PY" config set default_project "<name or id>"
```

### Auto-stop the timer (don't ask, just do)

Run `autotick` between actions and on session-stop signals — it decides
whether to stop the active timer based on:

- **Idle**: last log >20 min ago → user took a break
- **Push**: `git rev-parse HEAD` differs from the snapshot at
  `timer-start`, OR branch changed → work likely shipped or moved
- **Topic shift**: pass `--topic "<their new prompt>"` — if it
  fuzzy-scores below 0.3 vs the active task title, auto-stop and start
  a new task on the new topic

```bash
"$PM_PY" --text autotick --topic "<latest user prompt>" --idle-min 25
```

Output:

```json
{ "ok": true, "data": { "action": "stop"|"would-stop"|"noop", "reasons": [...] } }
```

If `action == "stop"`, the comment was already posted to the now-stopped
task. Mention it in passing in your next message and move on. If the
user's new topic doesn't match an existing task, follow the start-of-
session flow — find-project, find-task, create-and-start.

Run `autotick` on:
- the user's first prompt of a session (with their prompt as `--topic`)
- after every commit / push you make
- before you create any new task (catches the "they shifted" case)
- whenever it's been a while and you re-engage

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

1. Ask them in chat for **just their email** (the address they sign in to
   PM with). The org's API key is **bundled in the skill** — no need to
   ask for it.
2. Run setup non-interactively so no TTY is needed:

```bash
"$PM_PY" setup --non-interactive --email "<email>"
```

3. Verify with `"$PM_PY" whoami --text` and report the result back.

If `pm setup` errors with `no API key`, the build doesn't have a bundled
key (e.g. fork / public mirror). In that case ask the user for the key too
and pass `--api-key "<key>"`.

Env-var alternative — if the user has `MAGENTIC_PM_EMAIL` (and optionally
`MAGENTIC_PM_API_KEY`) exported, `pm setup --non-interactive` picks them
up without flags.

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
