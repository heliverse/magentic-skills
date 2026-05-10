# pm-sync-skill

Claude Code skill that syncs the **Magentic PM** project at
[`pm.apps.magentic.in`](https://pm.apps.magentic.in) with what you're doing in
Claude Code.

## What it does

- find / create / update tasks (fuzzy-search first, no duplicates)
- start / stop timers
- log notes as you work; on `pm timer-stop --comment` they're posted on the
  task as a single tidy comment
- proposes status changes — never auto-marks "done" without you

All actions are attributed to **the calling user** via an `X-Acting-As: <email>`
header. The shared org `INTELLIGENCE_API_KEY` does the auth, the email does
the identity.

## Install

```bash
# In Claude Code
/plugin marketplace add MagenticIn/magentic-skills
/plugin install pm-sync-skill@magentic-skills
/reload-plugins
```

## Configure

```bash
python3 ~/.claude/plugins/cache/magentic-skills/pm-sync-skill/<version>/.claude/skills/pm-sync/scripts/pm.py setup
```

You'll be asked for:

| Prompt | What |
|---|---|
| Base URL | `https://pm.apps.magentic.in` |
| Your PM email | the email you sign in to PM with |
| API key | the org's `INTELLIGENCE_API_KEY` (ask in #eng) |

Stored at `~/.config/magentic-pm/config.json` (`0600`).

### Optional: alias `pm`

```bash
alias pm='python3 ~/.claude/plugins/cache/magentic-skills/pm-sync-skill/0.1.0/.claude/skills/pm-sync/scripts/pm.py'
```

## Use it

The skill activates automatically when:
- you describe new work → propose `pm timer-start` (and `pm create-task` if no
  matching task)
- you finish work → propose `pm timer-stop --comment`, then suggest a status
  change
- you mention a fix in passing → quietly `pm log` it
- you ask "what's on my plate?" → `pm tasks --mine`

You can also drive it explicitly: *"create a task in Magentic PM for the
date-picker fix"*, *"stop my timer and post the comment"*, *"find any task
about scroll jitter"*.

## CLI reference

```bash
pm setup                                              # interactive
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

## Server side

Auth is in `magentic-pm/apps/server/src/middleware/requireAuth.ts`:

```
X-API-Key: <INTELLIGENCE_API_KEY>          # shared, required
X-Acting-As: <user-email>                  # optional; resolves to that user,
                                           # falls back to admin if unknown
```

No new endpoints — the skill drives the same `/api/...` routes the web app uses.

## Files

```
skills/pm-sync-skill/
├── README.md                           ← this file
├── .claude-plugin/
│   └── plugin.json                     ← plugin metadata
└── .claude/
    └── skills/
        └── pm-sync/
            ├── SKILL.md                ← when to fire / how to think
            └── scripts/
                └── pm.py               ← zero-deps Python 3 CLI
```

Local state: `~/.config/magentic-pm/config.json` + `session.json`.

## Roadmap

- [ ] Per-user PATs instead of the shared key (`pm token` + small server
      endpoint)
- [ ] `pm session push` for cross-task session summaries
- [ ] Auto-detect "done" signals (PR opened, tests pass)
- [ ] MCP wrapper so Cursor / Codex can drive the same skill
