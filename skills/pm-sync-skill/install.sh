#!/usr/bin/env bash
# pm-sync-skill: optional shell-side helper.
# Symlinks the installed `pm.py` to ~/.local/bin/pm so you can run `pm` from
# any terminal (not just via Claude).
#
# You don't need this script — `pm.py` can self-install:
#
#   python3 "$(find ~/.claude/plugins/cache/magentic-skills -name pm.py \
#     -path '*/pm-sync/*' | head -1)" install
#
# This is just the bash convenience wrapper.

set -euo pipefail

CACHE_ROOT="${HOME}/.claude/plugins/cache/magentic-skills/pm-sync-skill"

PM_PY="$(find "${CACHE_ROOT}" -name pm.py -path '*/scripts/pm.py' 2>/dev/null \
  | xargs -I{} ls -t {} 2>/dev/null \
  | head -1 || true)"

if [[ -z "${PM_PY}" ]]; then
  echo "✗ Couldn't find pm.py under ${CACHE_ROOT}" >&2
  echo "  Install the plugin in Claude Code first:" >&2
  echo "    /plugin marketplace add MagenticIn/magentic-skills" >&2
  echo "    /plugin install pm-sync-skill@magentic-skills" >&2
  exit 1
fi

# Delegate to the script's own install command (so the install logic lives
# in one place).
exec python3 "${PM_PY}" --text install
