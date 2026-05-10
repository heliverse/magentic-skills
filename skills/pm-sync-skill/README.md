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

You'll be asked for:
- your **PM email**
- the org's **API key** (`INTELLIGENCE_API_KEY` — ask in #eng)

Stored at `~/.config/magentic-pm/config.json` (`0600`).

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

## Roadmap

- [ ] Per-user PATs instead of the shared key (`pm token` + small server
      endpoint)
- [ ] `pm session push` for cross-task session summaries
- [ ] Auto-detect "done" signals (PR opened, tests pass)
- [ ] MCP wrapper so Cursor / Codex can drive the same skill
