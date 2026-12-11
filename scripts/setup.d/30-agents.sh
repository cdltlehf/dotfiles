#!/bin/sh

set -o nounset
set -o errexit

BASE_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
readonly BASE_DIR

# shellcheck source=scripts/lib.sh
. "${BASE_DIR}/scripts/lib.sh"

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
  symlink "${XDG_CONFIG_HOME}/agents/pi/settings.json" "${PI_CODING_AGENT_DIR}/settings.json"
  symlink "${XDG_CONFIG_HOME}/agents/pi/APPEND_SYSTEM.md" "${PI_CODING_AGENT_DIR}/APPEND_SYSTEM.md"
fi

if command -v uvx >/dev/null; then
  mcp_src="${BASE_DIR}/homelab/mcp-server"
  add_local_tools() {
    "$@" -- \
      env MCP_ENABLE_IMAGE=0 MCP_ENABLE_AUDIO=0 \
      MCP_ENABLE_SPEECH=0 MCP_ENABLE_MEMORY=0 \
      MCP_ENABLE_VIDEO=0 MCP_ENABLE_MEDIA=0 \
      uvx --from "${mcp_src}" mcp-server --transport stdio
  }

  if command -v claude >/dev/null; then
    claude mcp remove --scope user local-tools 2>/dev/null || true
    add_local_tools claude mcp add --scope user local-tools
  fi

  if command -v agy >/dev/null; then
    add_local_tools agy mcp add local-tools
  fi

  if command -v pi >/dev/null; then
    add_local_tools pi mcp add local-tools
  fi

  unset -f add_local_tools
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
fi

"${BASE_DIR}/scripts/skills-install"

# Claude Code reads only ~/.claude/skills, where it also keeps its own synced
# skills, so it gets one link per skill instead of a link to the directory.
if command -v claude >/dev/null; then
  for skill_dir in "${HOME}/.agents/skills"/*; do
    [ -d "${skill_dir}" ] || continue
    symlink "${skill_dir}" "${HOME}/.claude/skills/$(basename "${skill_dir}")"
  done
fi
