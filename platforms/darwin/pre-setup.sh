#!/bin/sh

set -o nounset
set -o errexit

: "${__DOTFILES_SETUP:?Do not run directly}"
: "${BASE_DIR:?Do not run directly}"
: "${ARCH:?Do not run directly}"

readonly HOMEBREW_INSTALL_URL="https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh"

if [ "${ARCH}" = "arm64" ] && ! arch -x86_64 /usr/bin/true 2>/dev/null; then
  sudo softwareupdate --install-rosetta
fi

_brew_prefix="${HOMEBREW_PREFIX:-}"
if [ -z "${_brew_prefix}" ]; then
  case "${ARCH}" in
    arm64)
      _brew_prefix="/opt/homebrew"
      ;;
    x86_64)
      _brew_prefix="/usr/local"
      ;;
    *)
      die "Unsupported macOS architecture: ${ARCH}"
      ;;
  esac
fi

BREW_BIN="${_brew_prefix}/bin/brew"

if [ -x "${BREW_BIN}" ]; then
  __cached "${BREW_BIN}" shellenv
fi

xcode-select --print-path >/dev/null 2>&1 || xcode-select --install

if ! command -v brew >/dev/null; then
  installer="$(download "${HOMEBREW_INSTALL_URL}")"
  /bin/bash -c "${installer}"
  if [ -x "${BREW_BIN}" ]; then
    __cached "${BREW_BIN}" shellenv
  fi
fi

brew bundle --file "${BASE_DIR}/platforms/darwin/Brewfile"
