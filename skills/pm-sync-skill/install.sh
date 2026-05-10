#!/usr/bin/env bash
# pm-sync-skill: post-install helper.
# Adds a `pm` shell command and (optionally) runs setup.
#
# Run AFTER `/plugin install pm-sync-skill@magentic-skills`:
#
#   bash <(curl -fsSL https://raw.githubusercontent.com/MagenticIn/magentic-skills/main/skills/pm-sync-skill/install.sh)
#
# Or, if you've cloned this repo:
#
#   bash skills/pm-sync-skill/install.sh

set -euo pipefail

CACHE_ROOT="${HOME}/.claude/plugins/cache/magentic-skills/pm-sync-skill"

# 1. Find the latest installed version of the script (sorted by mtime, newest first)
PM_PY="$(find "${CACHE_ROOT}" -name pm.py -path '*/scripts/pm.py' 2>/dev/null \
  | xargs -I{} ls -t {} 2>/dev/null \
  | head -1 || true)"

if [[ -z "${PM_PY}" ]]; then
  echo "✗ Couldn't find pm.py under ${CACHE_ROOT}" >&2
  echo "  Make sure you've installed the plugin in Claude Code first:" >&2
  echo "    /plugin marketplace add MagenticIn/magentic-skills" >&2
  echo "    /plugin install pm-sync-skill@magentic-skills" >&2
  exit 1
fi

echo "✔ Found pm.py at ${PM_PY}"

# 2. Pick a bin dir we can write to
mkdir -p "${HOME}/.local/bin"
LINK="${HOME}/.local/bin/pm"

# Symlink to the real script (versioned path is fine — re-running install.sh
# after a plugin update will refresh the link).
ln -sf "${PM_PY}" "${LINK}"
chmod +x "${PM_PY}"
echo "✔ Symlinked ${LINK} → ${PM_PY}"

# 3. PATH check
if ! echo ":${PATH}:" | grep -q ":${HOME}/.local/bin:"; then
  cat <<EOF
⚠ ${HOME}/.local/bin is not in your PATH. Add this to your shell rc:
    export PATH="\$HOME/.local/bin:\$PATH"
  Then reload: source ~/.zshrc  (or ~/.bashrc)
EOF
fi

# 4. Run setup if not configured
CONFIG="${HOME}/.config/magentic-pm/config.json"
if [[ ! -f "${CONFIG}" ]]; then
  echo
  echo "─── Running setup ───────────────────────────────────────────"
  "${PM_PY}" setup
else
  echo "✔ Already configured at ${CONFIG} — run \`pm whoami --text\` to verify"
fi

echo
echo "Done. Try:"
echo "    pm whoami --text"
echo "    pm tasks --mine --text"
