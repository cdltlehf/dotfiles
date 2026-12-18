#!/bin/sh
#
# Reference: https://adr.github.io/madr/

set -o nounset
set -o errexit

BASE_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
readonly BASE_DIR

# shellcheck source=scripts/lib.sh
. "${BASE_DIR}/scripts/lib.sh"

: "${XDG_CONFIG_HOME:="${HOME}/.config"}"
# shellcheck source=/dev/null
[ -f "${XDG_CONFIG_HOME}/user-dirs.dirs" ] && . "${XDG_CONFIG_HOME}/user-dirs.dirs"
: "${XDG_TEMPLATES_DIR:="${HOME}/Templates"}"
readonly HIDDEN_ALIAS_TEMPLATES="vale.ini"
readonly MADR_TEMPLATE_URL="https://raw.githubusercontent.com/adr/madr/4.0.0/template"
readonly H5BP_INDEX_URL="https://raw.githubusercontent.com/h5bp/html5-boilerplate/v9.0.1/src/index.html"
readonly MADR_FILES="0000-use-markdown-architectural-decision-records.md \
  adr-template-bare-minimal.md \
  adr-template-bare.md \
  adr-template-minimal.md \
  adr-template.md"

download "${MADR_TEMPLATE_URL}/.markdownlint.yml" "${BASE_DIR}/xdg-templates-dir/madr/docs/decisions/.markdownlint.yaml"
for file in ${MADR_FILES}; do
  download "${MADR_TEMPLATE_URL}/${file}" "${BASE_DIR}/xdg-templates-dir/madr/docs/decisions/${file}"
done
download "${H5BP_INDEX_URL}" "${BASE_DIR}/xdg-templates-dir/web/index.html"
symlink "adr-template.md" "${BASE_DIR}/xdg-templates-dir/madr/docs/decisions/{}.md"
symlink "{}.h.snippet.template" "${BASE_DIR}/xdg-templates-dir/cpp/include/{}.hpp.snippet.template"

# The commit template comes from commitizen, so it shows the format that
# the commit-msg hook checks.
if command -v mise >/dev/null 2>&1 && (cd "${BASE_DIR}" && mise which cz >/dev/null 2>&1); then
  schema="$(cd "${BASE_DIR}" && mise exec -- cz schema)"
  info="$(cd "${BASE_DIR}" && mise exec -- cz info)"
  mkdir -p "${BASE_DIR}/xdg-templates-dir/git"
  {
    printf '\n'
    printf '%s\n\n%s\n' "${schema}" "${info}" | sed 's/^/# /; s/^# $//'
  } >"${BASE_DIR}/xdg-templates-dir/git/gitmessage"
fi

[ -L "${XDG_TEMPLATES_DIR}" ] && rm "${XDG_TEMPLATES_DIR}"
mkdir -p "${XDG_TEMPLATES_DIR}"
for item in "${BASE_DIR}/xdg-templates-dir"/*; do
  [ -e "${item}" ] || continue
  name="$(basename "${item}")"
  case "${name}" in
    dot_*) name=".${name#dot_}" ;;
    *) ;;
  esac
  symlink "${item}" "${XDG_TEMPLATES_DIR}/${name}"
  case " ${HIDDEN_ALIAS_TEMPLATES} " in
    *" ${name} "*) symlink "${item}" "${XDG_TEMPLATES_DIR}/.${name}" ;;
    *) ;;
  esac
done

# The project template doubles as the global default style.
symlink "${XDG_TEMPLATES_DIR}/.editorconfig" "${HOME}/.editorconfig"
symlink "${XDG_TEMPLATES_DIR}/git/gitmessage" "${XDG_CONFIG_HOME}/git/gitmessage"
