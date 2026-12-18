#!/usr/bin/env bats
# shellcheck shell=bash

setup() {
  cd "${BATS_TEST_DIRNAME:-.}/.." || return
}

@test "web-template-css: swaps style sheets and keeps CRLF" {
  links=""
  for css in style.css xdg-templates-dir/web/css/*.css; do
    css="${css##*/}"
    [[ "${css}" != style.css || -z "${links}" ]] || continue
    links+="  <link rel=\"stylesheet\" href=\"css/${css}\">"$'\r\n'
  done
  input=$'<html>\r\n<head>\r\n  <title>t</title>\r\n  <link rel="stylesheet" href="a.css">\r\n  <style>p{}</style >\r\n</head>\r\n</html>\r\n'
  expected=$'<html>\r\n<head>\r\n  <title>t</title>\r\n'"${links}"$'</head>\r\n</html>\r\n'
  actual="$(printf '%s' "${input}" | scripts/filters/web-template-css && printf x)"
  [[ "${actual%x}" == "${expected}" ]]
}

@test "web-template-css: fails without </head>" {
  run bash -c 'printf "<p>x</p>" | scripts/filters/web-template-css'
  [[ "${status}" -ne 0 ]]
  [[ "${output}" == *"no </head>"* ]]
}
