#!/bin/sh

set -o nounset
set -o errexit

BASE_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
readonly BASE_DIR

# shellcheck source=scripts/lib.sh
. "${BASE_DIR}/scripts/lib.sh"
# shellcheck source=scripts/skills-lib.sh
. "${BASE_DIR}/scripts/skills-lib.sh"

: "${XDG_CONFIG_HOME:="${HOME}/.config"}"
: "${PI_CODING_AGENT_DIR:="${XDG_CONFIG_HOME}/pi/agent"}"
export PI_CODING_AGENT_DIR

mkdir -p "${HOME}/.agents/skills"
symlink "${XDG_CONFIG_HOME}/agents/AGENTS.md" "${HOME}/.agents/AGENTS.md"

if [ -d "${BASE_DIR}/skills" ]; then
  for skill_dir in "${BASE_DIR}/skills"/*; do
    [ -d "${skill_dir}" ] || continue
    symlink "${skill_dir}" "${HOME}/.agents/skills/$(basename "${skill_dir}")"
  done
fi

if command -v claude >/dev/null; then
  symlink "${HOME}/.agents/AGENTS.md" "${HOME}/.claude/CLAUDE.md"
fi

if command -v agy >/dev/null; then
  symlink "${HOME}/.agents/AGENTS.md" "${HOME}/.gemini/GEMINI.md"
fi

if command -v codex >/dev/null; then
  symlink "${HOME}/.agents/AGENTS.md" "${CODEX_HOME:-${HOME}/.codex}/AGENTS.md"
fi

if command -v pi >/dev/null; then
  symlink "${HOME}/.agents/AGENTS.md" "${PI_CODING_AGENT_DIR}/AGENTS.md"
  # pi writes its own state into settings.json, and compaction budgets depend on
  # the local model, so each machine keeps a copy seeded from this repository.
  pi_settings="${PI_CODING_AGENT_DIR}/settings.json"
  if [ -L "${pi_settings}" ] || [ ! -e "${pi_settings}" ]; then
    rm -f "${pi_settings}"
    cp "${XDG_CONFIG_HOME}/agents/pi/settings.json" "${pi_settings}"
  fi
  symlink "${XDG_CONFIG_HOME}/agents/pi/APPEND_SYSTEM.md" "${PI_CODING_AGENT_DIR}/APPEND_SYSTEM.md"
fi

if [ -n "${AGENT_MCP_URL:-}" ] && [ -n "${AGENT_MCP_API_KEY:-}" ]; then
  if command -v claude >/dev/null; then
    claude mcp remove --scope user remote-tools 2>/dev/null || true
    claude mcp add --scope user --transport http remote-tools "${AGENT_MCP_URL}" --header "Authorization: Bearer \${AGENT_MCP_API_KEY}"
  fi

  # agy 1.5.5 neither takes the key by name nor expands ${VAR} in headers.
  if command -v agy >/dev/null; then
    agy mcp add --header "Authorization: Bearer ${AGENT_MCP_API_KEY}" remote-tools "${AGENT_MCP_URL}"
  fi

  if command -v pi >/dev/null; then
    pi mcp add remote-tools --url "${AGENT_MCP_URL}" --bearer-token-env-var AGENT_MCP_API_KEY
  fi
else
  printf 'Skipping remote-tools MCP setup: set AGENT_MCP_URL and AGENT_MCP_API_KEY in ~/.profile.local, source it, and re-run make install.\n' >&2
fi

"${BASE_DIR}/scripts/skills-install"

: "${SKILLSFILE:="${BASE_DIR}/platforms/Skillsfile"}"
skill_entries=""
if [ -f "${SKILLSFILE}" ]; then
  skill_entries="$(skillsfile_entries "${SKILLSFILE}")"
fi

# Link skills per harness so each can exclude skills built into the harness
# (or keep its own synced skills, as Claude Code does in ~/.claude/skills).
if command -v claude >/dev/null; then
  link_harness_skills "${HOME}/.agents/skills" "${HOME}/.claude/skills" "claude" "${skill_entries}"
fi

if command -v agy >/dev/null; then
  link_harness_skills "${HOME}/.agents/skills" "${HOME}/.gemini/antigravity-cli/skills" "agy" "${skill_entries}"
fi

if command -v pi >/dev/null; then
  link_harness_skills "${HOME}/.agents/skills" "${PI_CODING_AGENT_DIR}/skills" "pi" "${skill_entries}"
fi
