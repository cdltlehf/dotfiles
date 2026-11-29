#!/bin/sh
set -o nounset
set -o errexit

if [ -n "${SD_LLM_VISION:-}" ]; then
  set -- "$@" --llm_vision "${SD_LLM_VISION}"
fi

exec sd-server "$@"
