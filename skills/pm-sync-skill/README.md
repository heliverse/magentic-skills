# pm-sync-skill

Claude Code skill that syncs the **Magentic PM** project at
[`pm.apps.magentic.in`](https://pm.apps.magentic.in) with what you're doing in
Claude Code.

Find / create / update tasks, start & stop timers, log notes — all from
inside Claude Code. Activity is attributed to the calling user via
`X-Acting-As`.

---

## Quick install

### One-step (recommended)

In Claude Code:

```
/plugin marketplace add MagenticIn/magentic-skills
/plugin install pm-sync-skill@magentic-skills
```

That's it. The skill is now active. **You don't have to do anything else** —
the next time you ask Claude to log a task / start a timer / etc., Claude
will notice you haven't configured PM yet and walk you through it in chat.

You'll be asked for **just your email** (the address you sign in to PM with).
The org's API key is **bundled** in the skill, so you don't need to paste
anything else.

Stored at `~/.config/magentic-pm/config.json` (`0600`).

> **Note for admins** — the bundled key is the org's `INTELLIGENCE_API_KEY`.
> Repo is private; trust boundary is "anyone with read access to
> `MagenticIn/magentic-skills`". To rotate, see [Rotating the bundled
> key](#rotating-the-bundled-key) below.

### Optional: show active timer in your Claude Code status bar

If you've installed [claude-dashboard](https://github.com/uppinote20/claude-dashboard)
(or any other statusLine plugin), one command appends a second line showing
your active PM task + elapsed time:

```bash
python3 "$(find ~/.claude/plugins/cache/magentic-skills -name pm.py -path '*/pm-sync/*' | head -1)" install-statusline
```

This wraps your existing `statusLine.command` in `~/.claude/settings.json` and
points it at `~/.local/bin/pm-claude-statusline`, which runs the original then
appends `pm sl` (silent when no timer is active). The original command is
preserved under `pmSync._originalStatusLineCommand` and a backup of your
settings.json is saved next to it as `settings.json.pm-sync-backup`.

You'll see something like:

```
◆ Opus(H) │ 81% │ 815K/1.0M │ $186.31 │ 5h: 11% (3h9m) │ 7d: 30% (4d6h)
📁 pm (main) │ 🔑 733fada5 │ ⏱ 103h22m │ 🔥 131/min │ Tasks: 13/13
▶▶ 📂 Internal PM Project · ⏱  pm-sync skill v0.4 (12m)
```

To revert at any time:

```bash
pm uninstall-statusline
```

### Optional: get a `pm` shell command

If you want to run the CLI yourself from any terminal (not just via Claude),
the script can self-install — no download needed since the plugin is already
on disk:

```bash
python3 "$(find ~/.claude/plugins/cache/magentic-skills -name pm.py -path '*/pm-sync/*' | head -1)" install
```

That symlinks `pm.py` to `~/.local/bin/pm` and tells you if `~/.local/bin`
isn't on PATH. After that, `pm whoami --text` works from any shell.

Re-run after a plugin update to refresh the symlink at the new versioned
path.

---

## Use it

Just talk to Claude. The skill activates automatically when you:

- describe new work → Claude proposes `pm timer-start` (and `pm create-task`
  if no matching task exists)
- finish work → Claude proposes `pm timer-stop --comment` and suggests a
  status change
- mention a fix in passing → Claude logs it to the session log
- ask "what's on my plate?" → `pm tasks --mine`

You can also drive it explicitly: *"create a task in Magentic PM for the
date-picker fix"*, *"stop my timer and post the comment"*, *"find any task
about scroll jitter"*.

---

## CLI reference

`pm` (after `install.sh`) or `python3 <pm.py path>`:

```bash
pm setup [--non-interactive --email ... --api-key ... --base-url ...]
pm whoami --text
pm projects --text
pm tasks --mine --text
pm find-task "auth race" --text
pm create-task --project "Magentic PM" --title "Fix scroll jitter" --priority high
pm update-task <task-id> --status in-review --due 2026-05-15
pm comment <task-id> "PR up at #142"
pm timer-start <task-id>
pm log "fixed the gantt scroll restore"
pm timer-stop --comment
pm timer-status --text
pm session show --text
```

Every command emits JSON by default; pass `--text` for human-readable.

---

## Server side

Auth is in `magentic-pm/apps/server/src/middleware/requireAuth.ts`:

```
X-API-Key: <INTELLIGENCE_API_KEY>          # shared, required
X-Acting-As: <user-email>                  # optional; resolves to that user,
                                           # falls back to admin if unknown
```

No new endpoints — the skill drives the same `/api/...` routes the web app uses.

---

## Files

```
skills/pm-sync-skill/
├── README.md                          ← this file
├── install.sh                         ← optional: get a `pm` command on PATH
├── .claude-plugin/
│   └── plugin.json                    ← plugin metadata
└── .claude/
    └── skills/
        └── pm-sync/
            ├── SKILL.md               ← what Claude sees / when to fire
            └── scripts/
                └── pm.py              ← zero-deps Python 3 CLI
```

Local state: `~/.config/magentic-pm/config.json` + `session.json`.

---

## Rotating the bundled key

The `INTELLIGENCE_API_KEY` is embedded in `pm.py` as `BUNDLED_API_KEY`.
When you rotate it on the server, do this:

1. Update `INTELLIGENCE_API_KEY` in the PM server env (Coolify / Docker /
   wherever) and in 1Password (the canonical copy).
2. Edit `skills/pm-sync-skill/.claude/skills/pm-sync/scripts/pm.py` —
   change the value of `BUNDLED_API_KEY`.
3. Bump the plugin version in:
   - `skills/pm-sync-skill/.claude-plugin/plugin.json`
   - `.claude-plugin/marketplace.json` (the `plugins[].version`)
4. Commit + push.
5. Tell the org in #eng: *"PM key rotated; run `/plugin update` then
   `pm setup --non-interactive --email <you>`"* — that re-saves the new
   key into their local config. (Or they can delete
   `~/.config/magentic-pm/config.json` and Claude will re-init on next
   call.)

If you ever leak the key (laptop theft, repo gone public, etc.), rotate
the same way — old key stops working as soon as you replace
`INTELLIGENCE_API_KEY` on the server.

## Roadmap

- [ ] Per-user PATs instead of the shared key (`pm token` + small server
      endpoint). Removes the rotation burden.
- [ ] `pm session push` for cross-task session summaries
- [ ] Auto-detect "done" signals (PR opened, tests pass)
- [ ] MCP wrapper so Cursor / Codex can drive the same skill
