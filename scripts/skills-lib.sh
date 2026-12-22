#!/bin/sh
#
# Shared helpers for managing agent skills across harnesses.
# Requires scripts/lib.sh (symlink, die) to be sourced first.
# Reference: https://skills.sh/

# Print tab-separated "source<TAB>skill<TAB>exclude_csv" rows from Skillsfile.
skillsfile_entries() {
  while IFS= read -r _line || [ -n "${_line}" ]; do
    case "${_line}" in
      "" | \#* | [[:space:]]*) continue ;;
      *@*) ;;
      *) continue ;;
    esac
    _spec="${_line%%[[:space:]]*}"
    _rest="${_line#"${_spec}"}"
    _exclude=""
    for _tok in ${_rest}; do
      case "${_tok}" in
        \#*) break ;;
        exclude=*)
          if [ -n "${_exclude}" ]; then
            die "Duplicate exclude= option for ${_spec} in $1"
          fi
          _exclude="${_tok#exclude=}"
          ;;
        *)
          die "Unknown option '${_tok}' for ${_spec} in $1"
          ;;
      esac
    done
    printf '%s\t%s\t%s\n' "${_spec%@*}" "${_spec#*@}" "${_exclude}"
  done <"$1"
  unset _line _spec _rest _tok _exclude
}

# Print 1 if harness appears in comma-separated exclude_csv, else 0.
skill_is_excluded() {
  case ",$2," in
    *",$1,"*) printf '1\n' ;;
    *) printf '0\n' ;;
  esac
}

# Return comma-separated exclude list for skill from a tab-separated entries blob.
skill_exclude_for() {
  _target_skill="$1"
  _entries="$2"
  while IFS='	' read -r _src _name _excl; do
    if [ "${_name}" = "${_target_skill}" ]; then
      printf '%s' "${_excl}"
      unset _target_skill _entries _src _name _excl
      return 0
    fi
  done <<EOF
${_entries}
EOF
  unset _target_skill _entries _src _name _excl
}

# Symlink each valid skill directory in skills_dir into target_dir unless
# excluded for harness. Replaces a legacy directory symlink pointing at
# skills_dir with a real directory.
link_harness_skills() {
  _skills_dir="${1%/}"
  _target_dir="$2"
  _harness="$3"
  _entries="$4"

  if [ -L "${_target_dir}" ]; then
    _cur_target="$(readlink "${_target_dir}" || true)"
    if [ "${_cur_target%/}" = "${_skills_dir}" ]; then
      rm "${_target_dir}"
    fi
    unset _cur_target
  fi
  mkdir -p "${_target_dir}"

  for _skill_path in "${_skills_dir}"/*; do
    [ -d "${_skill_path}" ] || continue
    _skill="${_skill_path##*/}"
    _excl="$(skill_exclude_for "${_skill}" "${_entries}")"
    _dest="${_target_dir}/${_skill}"
    _is_excl="$(skill_is_excluded "${_harness}" "${_excl}")"

    if [ "${_is_excl}" -eq 1 ]; then
      if [ -L "${_dest}" ]; then
        _cur_dest="$(readlink "${_dest}" || true)"
        if [ "${_cur_dest%/}" = "${_skill_path}" ]; then
          rm "${_dest}"
        fi
        unset _cur_dest
      fi
      continue
    fi
    symlink "${_skill_path}" "${_dest}"
  done
  unset _skills_dir _target_dir _harness _entries _skill_path _skill _excl _dest _is_excl
}
