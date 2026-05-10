# magentic-skills

Internal **Claude Code skills** for Magentic AI engineers. One repo, multiple
skills — each is a small, installable Claude plugin.

## Install

In Claude Code, two commands and you're done:

```
/plugin marketplace add MagenticIn/magentic-skills
/plugin install pm-sync-skill@magentic-skills
```

The skill is now active. The first time you ask Claude to do something
PM-related, it will notice you haven't configured PM and walk you through
setup in chat — no path-hunting required.

Want a `pm` command on your shell PATH too (optional)? Each skill ships an
`install.sh` for that. See per-skill READMEs.

## Skills

| Skill | What it does | Status |
|---|---|---|
| [`pm-sync-skill`](./skills/pm-sync-skill) | Find / create / update Magentic PM tasks, start & stop timers, log work — all from inside Claude Code. Per-user attribution via `X-Acting-As`. | v0.1.0 |

More to come (CI helpers, Slack ops, deploy shortcuts) — drop them in
`skills/<your-skill>/` and add an entry to `.claude-plugin/marketplace.json`.

## Layout

```
magentic-skills/
├── .claude-plugin/
│   └── marketplace.json          ← catalog of all skills in this repo
├── README.md
└── skills/
    └── <skill-name>/
        ├── README.md             ← per-skill docs
        ├── .claude-plugin/
        │   └── plugin.json       ← per-skill metadata (referenced by marketplace)
        └── .claude/
            └── skills/
                └── <skill-name>/
                    ├── SKILL.md  ← what Claude sees / when to fire
                    └── scripts/  ← any helper executables
```

## Adding a new skill

1. Create `skills/<your-skill>/`
2. Add `.claude-plugin/plugin.json` (name, description, version, license, the
   `skills` array pointing at `./.claude/skills/<your-skill>`)
3. Write `.claude/skills/<your-skill>/SKILL.md` with YAML frontmatter (`name`,
   `description`) — that description is the prompt Claude sees, so make it
   describe trigger phrases + what the skill does
4. Drop helper scripts in `.claude/skills/<your-skill>/scripts/`
5. Append an entry to `.claude-plugin/marketplace.json` `plugins` array
6. PR it

## Conventions

- **Zero deps where possible** — Python 3 stdlib (`urllib`, `argparse`),
  shell builtins. People shouldn't have to `pip install` anything.
- **Output is JSON by default** so Claude can parse; `--text` for humans.
- **Local state under `~/.config/magentic-<thing>/`** with `0600` perms on
  anything carrying secrets.
- **Never auto-execute destructive ops** — propose, then confirm.

## License

UNLICENSED — internal Magentic AI use only.
