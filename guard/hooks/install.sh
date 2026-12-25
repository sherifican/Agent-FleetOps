#!/usr/bin/env bash
# install.sh — put the version-controlled hooks where Git will actually run them. Git does not
# track its hooks directory, so a reclone silently loses them; that silence is why the source of
# truth lives in guard/hooks/ and why this script verifies what it installed instead of trusting
# its own copy.
#
#   install.sh                                  legacy: install every guard/hooks/* (except this
#                                               script) after the identity-config and scanner self-test preflight
#                                               Refuse differing existing hooks; identical reruns are allowed.
#   install.sh --replace-all                    the same set after the same preflight, but a differing
#                                               pre-existing hook is backed up (bytes + mode) and
#                                               replaced; every hook is installed, or none
#   install.sh --pre-push-config [--replace]    install ONLY guard/hooks/pre-push at Git's
#                                               effective hook path via the git-config identity
#                                               route; --replace backs up and replaces a
#                                               differing pre-existing hook
#   install.sh --check-pre-push-config          the same preflight plus a parity check, READ-ONLY
#
# Exit codes: 0 ok · 1 refused (state conflict, parity failure, missing input) · 2 usage.
#
# The config route never prints an identity value or scanner output: only source categories,
# paths and the reason for a refusal.
set -euo pipefail

# As in pre-push: the caller's settings must not decide which modules Python runs. With CDPATH set, the cd below
# prints a path of its own into root.
unset CDPATH "${!PYTHON@}"
export PYTHONNOUSERSITE=1 PYTHONSAFEPATH=1

root=$(cd "$(dirname "$0")/../.." && pwd -P)
cd "$root"

tracked="$root/guard/hooks/pre-push"
terms="$root/_tools/identity_terms.txt"
default_policy="$root/_tools/approved_identities.txt"
scanner="$root/_tools/scan_gate.py"

mode=legacy
replace=0
tmp_copy=""
sources=()         # per hook: its file in guard/hooks, the staged copy, its destination, its backup and its old mode ("" if there is none)
staged=()
dests=()
backups=()
old_modes=()
swapped=-1         # the last hook that was changed while not all are in place and verified; -1: nothing to undo
backup_path=""
tracked_digest=""
dest_abs=""
dest_unresolved=""
n_local=0

cleanup() {
  # A staged copy that never passed parity must not outlive the run.
  local f
  undo_all
  for f in "$tmp_copy" ${staged[@]+"${staged[@]}"}; do
    if [ -n "$f" ] && { [ -e "$f" ] || [ -L "$f" ]; }; then
      rm -f "$f"
    fi
  done
}
trap cleanup EXIT

usage_line="usage: install.sh [--pre-push-config [--replace] | --check-pre-push-config | --replace-all]"
usage_more="  (no option)               install every hook of guard/hooks; refuse if a different one is in place
  --replace-all             the same, but back up each different hook (bytes and mode) and replace it
  --pre-push-config         install only pre-push; with --replace back up and replace a different one
  --check-pre-push-config   compare the installed pre-push with guard/hooks/pre-push; write nothing"

# A path is somebody else's text: with a line break in it one message is two lines, and a CI log reads a line that begins
# with `::error::`, or holds `##[error]` or `##vso[...]`, as a command. So a line break is shown as \n, and `[` as \x5b.
no_command() {
  local text=$* out="" command='(##([vV][sS][oO])?)\['
  text=${text//$'\r'/\\r}
  text=${text//$'\n'/\\n}
  while [[ $text =~ $command ]]; do
    out+=${text%%"${BASH_REMATCH[0]}"*}${BASH_REMATCH[1]}'\x5b'
    text=${text#*"${BASH_REMATCH[0]}"}
  done
  printf '%s\n' "$out$text"
}

# A path in a command to copy: between apostrophes, or quoted by Bash when it holds one or cannot be shown as it is.
quoted() {
  if [[ $1 != *\'* ]] && [ "$(no_command "$1")" = "$1" ]; then printf "'%s'" "$1"; else no_command "$(printf '%q' "$1")"; fi
}

usage_error() {
  no_command "$usage_line — $*" >&2
  exit 2
}

refuse() {
  no_command "refused: $*" >&2
  exit 1
}

digest() {
  local out
  out=$(sha256sum "$1") || return 1
  printf '%s\n' "${out%% *}"
}

mode_of() {
  # Octal permission bits without GNU/BSD stat flag divergence; python3 is already required.
  python3 -c 'import os, stat, sys; print("%o" % stat.S_IMODE(os.lstat(sys.argv[1]).st_mode))' "$1"
}

# verify_parity <installed>: succeeds only when <installed> is a regular, executable file that is
# byte-identical to the tracked hook ($tracked) by BOTH sha256sum and cmp -s. Prints the reason and
# returns 1 otherwise; never writes.
verify_parity() {
  local f=$1 d
  if [ ! -f "$f" ]; then
    no_command "parity: no regular file at $f" >&2; return 1
  fi
  if [ ! -x "$f" ]; then
    no_command "parity: $f is not executable" >&2; return 1
  fi
  if ! d=$(digest "$f"); then
    no_command "parity: cannot hash $f" >&2; return 1
  fi
  if [ "$d" != "$tracked_digest" ]; then
    no_command "parity: sha256 of $f differs from guard/hooks/${tracked##*/}" >&2; return 1
  fi
  if ! cmp -s "$tracked" "$f"; then
    no_command "parity: cmp reports $f differs from guard/hooks/${tracked##*/}" >&2; return 1
  fi
  return 0
}

# Git's EFFECTIVE hook path (honours core.hooksPath and linked worktrees; never assumes .git is a
# directory). Two forms: the absolute one FOLLOWS symlinks (measured: a symlinked destination
# resolves to its target), so the symlink test below is made on the unresolved form.
resolve_dest() {
  local rel name=${1:-pre-push}
  rel=$(git rev-parse --git-path "hooks/$name") ||
    refuse "cannot resolve the hook path with git rev-parse (not a git repository?)"
  case "$rel" in
    /*) dest_unresolved=$rel ;;
    *)  dest_unresolved="$root/$rel" ;;
  esac
  dest_abs=$(git rev-parse --path-format=absolute --git-path "hooks/$name" 2>/dev/null) ||
    dest_abs=$dest_unresolved
}

refuse_symlink_dest() {
  local dir=${dest_unresolved%/*}
  if [ -L "$dest_unresolved" ]; then
    refuse "destination is a symlink (ambiguous ownership; parity cannot be established): $dest_unresolved — remove or replace the link yourself, then rerun"
  fi
  if [ -L "$dir" ]; then
    refuse "hooks directory is a symlink (ambiguous ownership): $dir (destination $dest_unresolved)"
  fi
}

# Identity-source preflight for the config route: the hook selects a FILE first
# (FLEETOPS_APPROVED_IDENTITIES, then _tools/approved_identities.txt) and only falls back to
# fleetops.approvedIdentity when the file is empty, so any file/env presence shadows the route
# being activated here. Refuse every shadow; require the repo-local config; require the scanner's
# inputs and self-test. Nothing is written or deleted.
preflight() {
  local v l found placeholder='^<[^@]*>$'
  local -a local_vals=()

  if [ -n "${FLEETOPS_APPROVED_IDENTITIES:-}" ]; then
    refuse "FLEETOPS_APPROVED_IDENTITIES is set and would shadow the git-config identity route; unset it (env -u FLEETOPS_APPROVED_IDENTITIES ...) and rerun"
  fi
  if [ -e "$default_policy" ] || [ -L "$default_policy" ]; then
    refuse "_tools/approved_identities.txt exists (any form — file, empty file, symlink) and would shadow the git-config identity route; move it aside and rerun (nothing was deleted)"
  fi

  while IFS= read -r v; do
    local_vals+=("$v")
  done < <(git config --local --get-all fleetops.approvedIdentity 2>/dev/null || true)
  n_local=0
  for v in ${local_vals[@]+"${local_vals[@]}"}; do
    if [ -n "${v//[[:space:]]/}" ]; then
      n_local=$((n_local + 1))
    fi
  done
  if [ "$n_local" -eq 0 ]; then
    refuse "no nonblank fleetops.approvedIdentity in this repository's --local config; provision it with: git config --local --add fleetops.approvedIdentity <identity>"
  fi
  # The documented command carries a placeholder; it can match no commit email, so an installed hook
  # would refuse every push. Naming the placeholder's form prints no identity. The refusal and the
  # command it prints use one pattern, so the command removes what was refused and nothing else.
  for v in "${local_vals[@]}"; do
    if [[ "$v" =~ $placeholder ]]; then
      refuse "fleetops.approvedIdentity still holds a <placeholder> from the documentation, not an email; remove it with: git config --local --unset-all fleetops.approvedIdentity '$placeholder' — then add the email your commits carry: git config --local --add fleetops.approvedIdentity '<your commit email>'"
    fi
  done
  # Every value Git would resolve must be one this repository provisioned; an identity inherited
  # from global/system/environment config is not accepted for activation.
  while IFS= read -r v; do
    found=0
    for l in ${local_vals[@]+"${local_vals[@]}"}; do
      if [ "$l" = "$v" ]; then found=1; fi
    done
    if [ "$found" -eq 0 ]; then
      refuse "fleetops.approvedIdentity carries a value inherited from outside this repository's --local config (global/system/env); remove it there or add it locally, then rerun (values withheld)"
    fi
  done < <(git config --get-all fleetops.approvedIdentity 2>/dev/null || true)

  if [ ! -r "$terms" ] || [ ! -s "$terms" ]; then
    refuse "_tools/identity_terms.txt is missing, unreadable or empty (see _tools/identity_terms.example.txt)"
  fi
  # The scanner's own rule for what a term is (_load_identity_terms). Only an answered "none" refuses
  # here; a file this cannot read falls through to the self-test. No line of the file is printed.
  if [ "$(python3 - "$terms" 2>/dev/null <<'PY'
import sys
with open(sys.argv[1], encoding="utf-8") as handle:
    rows = (t.lstrip("\ufeff") for t in handle)  # byte order marks at its start are no part of a row
    print("some" if any(t.strip() and not t.startswith("#") for t in rows) else "none")
PY
  )" = none ]; then
    refuse "_tools/identity_terms.txt holds no term yet, only comments and blank lines; add your own terms, one per line, below the comments, then rerun"
  fi
  if [ ! -f "$scanner" ]; then
    refuse "_tools/scan_gate.py is missing; its self-test cannot run"
  fi
  if ! python3 "$scanner" --self-test </dev/null >/dev/null 2>&1; then
    refuse "scanner self-test failed (python3 _tools/scan_gate.py --self-test </dev/null); its output is withheld here — run it yourself"
  fi
  if [ ! -f "$tracked" ]; then
    refuse "tracked hook guard/hooks/pre-push is missing; nothing to install or compare"
  fi
  tracked_digest=$(digest "$tracked") || refuse "cannot hash guard/hooks/pre-push"
}

report_selection() {
  echo "identity source: git-config (fleetops.approvedIdentity in this repository's local config, $n_local value(s); no file or environment shadow)"
  no_command "effective hook path: $dest_abs"
}

report_other_trees() {
  local others field count listed own=0
  if [ "$(git rev-parse --is-inside-work-tree 2>/dev/null)" = true ]; then own=1; fi
  # NUL delimiters keep line breaks in paths out of the count.
  if ! others=$(git worktree list --porcelain -z 2>/dev/null | {
    count=0 listed=0
    while IFS= read -r -d '' field; do
      case "$field" in
        'worktree '*) count=$((count + 1)) listed=1 ;;
        bare) count=$((count - 1)) ;;
      esac
    done
    [ "$listed" -eq 1 ] && printf '%s\n' "$((count > own ? count - own : 0))"
  }); then
    others="count unavailable"
  fi
  echo "other registered working trees: $others (not checked)"
}

do_check() {
  resolve_dest
  report_other_trees                    # before the checks: a refused run did not look at the others either
  preflight || exit 1
  report_selection
  refuse_symlink_dest
  if ! verify_parity "$dest_abs"; then
    refuse "parity check failed for $dest_abs (read-only; nothing repaired) — rerun: guard/hooks/install.sh --pre-push-config [--replace]"
  fi
  no_command "parity: OK — $dest_abs is executable and byte-identical to guard/hooks/pre-push"
}

make_backup() {
  local bdir common old_mode
  common=$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null) ||
    common=$(git rev-parse --git-common-dir)
  case "$common" in
    /*) ;;
    *)  common="$root/$common" ;;
  esac
  bdir="$common/fleetops-hook-backups"
  mkdir -p "$bdir"
  old_mode=$(mode_of "$dest_abs")
  backup_path="$bdir/${dest_abs##*/}.$(date -u +%Y%m%dT%H%M%SZ).$$.bak"
  cat "$dest_abs" > "$backup_path"
  chmod "$old_mode" "$backup_path"
  if [ "$(digest "$backup_path")" != "$1" ]; then
    rm -f "$backup_path"
    refuse "backup at $backup_path does not match the existing hook; nothing was replaced"
  fi
  no_command "backup: $backup_path"
  no_command "restore: install -m $old_mode $(quoted "$backup_path") $(quoted "$dest_abs")"
}

# Whether hook number $1 is as it was before this run: the same bytes and mode, or no file if there was none.
as_before() {
  local d=${dests[$1]}
  if [ -z "${old_modes[$1]}" ]; then
    [ ! -e "$d" ] && [ ! -L "$d" ]
  else
    [ ! -L "$d" ] && [ -f "$d" ] && cmp -s "${backups[$1]:-${sources[$1]}}" "$d" && [ "$(mode_of "$d")" = "${old_modes[$1]}" ]
  fi
}

# Put every hook back that this run has changed, unless all of them are in place. Runs at every exit, so also after a
# signal or a command that failed. What it says is what a comparison finds afterwards, not that the commands reported no error.
undo_all() {
  local i d old from last=$swapped complete=1        # the commands below are silent: the comparison reports, with a safe path
  swapped=-1
  [ "$last" -ge 0 ] || return 0
  for i in "${!dests[@]}"; do
    d=${dests[$i]}
    old=${old_modes[$i]}
    from=${backups[$i]:-${sources[$i]}}      # without a backup the bytes were those of guard/hooks
    if [ "$i" -le "$last" ] && ! as_before "$i"; then
      if [ -z "$old" ]; then
        rm -f "$d" 2>/dev/null || true
      else
        cmp -s "$from" "$d" || { cat "$from" > "$d"; } 2>/dev/null || true
        chmod "$old" "$d" 2>/dev/null || true
      fi
    fi
    as_before "$i" && continue
    complete=0
    if [ -z "$old" ]; then
      no_command "WARNING: $d was NOT put back: there was no such file before, so there is no backup; remove it by hand" >&2
    else
      no_command "WARNING: $d was NOT put back; ${backups[$i]:+its backup: ${backups[$i]}; }restore it by hand: install -m $old $(quoted "$from") $(quoted "$d")" >&2
    fi
  done
  if [ "$complete" -eq 1 ]; then
    no_command "put back: every hook has the bytes and the mode of before" >&2
  fi
}

# put_in_place <staged copy> <destination>: rename the copy over the destination and verify that. Without a copy the
# destination has the bytes of the tracked hook already, so only its mode is set.
put_in_place() {
  if [ -n "$1" ]; then
    mv -f "$1" "$2" || return 1
  elif [ "$(mode_of "$2")" != 755 ]; then
    chmod 755 "$2" || return 1
  fi
  verify_parity "$2"
}

do_install() {
  local hooks_dir old_digest="" old_mode="" identical=0

  resolve_dest
  preflight || exit 1
  report_selection
  refuse_symlink_dest
  hooks_dir=${dest_abs%/*}

  if [ -e "$dest_abs" ]; then
    if [ ! -f "$dest_abs" ]; then
      refuse "destination exists and is not a regular file: $dest_abs"
    fi
    old_mode=$(mode_of "$dest_abs")
    old_digest=$(digest "$dest_abs") || refuse "cannot hash the existing hook at $dest_abs"
    if [ "$old_digest" = "$tracked_digest" ] && cmp -s "$tracked" "$dest_abs"; then
      identical=1
    fi
    if [ "$identical" -eq 0 ] && [ "$replace" -eq 0 ]; then
      refuse "a different hook already exists at $dest_abs; rerun with --pre-push-config --replace to back it up (bytes + mode) and replace it, or remove it yourself. Nothing was changed"
    fi
    if [ "$identical" -eq 0 ]; then
      make_backup "$old_digest"
    fi
  fi

  mkdir -p "$hooks_dir"
  sources=("$tracked"); dests=("$dest_abs"); backups=("$backup_path"); old_modes=("$old_mode")
  if [ "$identical" -eq 0 ]; then
    # Stage beside the destination, verify the staged copy, then rename over the destination: the
    # effective path never holds an unverified copy. The copy tool comes from PATH on purpose.
    tmp_copy=$(mktemp "$hooks_dir/.pre-push.install.XXXXXX")
    if ! install -m 755 "$tracked" "$tmp_copy"; then
      refuse "parity: copying guard/hooks/pre-push to $hooks_dir failed; nothing installed${backup_path:+ (backup kept: $backup_path)}"
    fi
    if ! verify_parity "$tmp_copy"; then
      refuse "parity check of the copy failed; $dest_abs was left as it was${backup_path:+ (backup kept: $backup_path)}"
    fi
  fi
  swapped=0
  if ! put_in_place "$tmp_copy" "$dest_abs"; then
    refuse "guard/hooks/pre-push could not be put at $dest_abs${backup_path:+ (backup kept: $backup_path)}"
  fi
  swapped=-1
  tmp_copy=""
  no_command "installed $dest_abs (guard/hooks/pre-push, mode 755, parity verified by sha256sum and cmp; identity route: git-config)"
}

inputs_note="note: the hooks need _tools/identity_terms.txt and an approved-identity source; both refuse rather than pass when absent"

do_legacy() {
  local hooks_rel hooks_unresolved hooks_abs h n d
  hooks_rel=$(git rev-parse --git-path hooks) ||
    refuse "cannot resolve the hooks directory with git rev-parse (not a git repository?)"
  case "$hooks_rel" in
    /*) hooks_unresolved=$hooks_rel ;;
    *)  hooks_unresolved="$root/$hooks_rel" ;;
  esac
  hooks_abs=$(git rev-parse --path-format=absolute --git-path hooks 2>/dev/null) ||
    hooks_abs=$hooks_unresolved
  # Check every destination before copying any hook, so a later conflict cannot leave a
  # partially installed set. Legacy mode never replaces a differing user hook.
  for h in guard/hooks/*; do
    n=$(basename "$h"); [ "$n" = "install.sh" ] && continue
    if [ -L "$hooks_unresolved/$n" ]; then
      refuse "destination is a symlink (ambiguous ownership): $hooks_unresolved/$n — remove the link yourself, then rerun"
    fi
    if [ -e "$hooks_abs/$n" ]; then
      if [ ! -f "$hooks_abs/$n" ] || ! cmp -s "$h" "$hooks_abs/$n"; then
        refuse "a different hook already exists at $hooks_abs/$n; legacy mode preserves it. Use --replace-all to back up (bytes + mode) and replace every hook that differs, or --pre-push-config --replace for pre-push alone. No hooks were copied"
      fi
    fi
  done
  mkdir -p "$hooks_abs"
  for h in guard/hooks/*; do
    n=$(basename "$h"); [ "$n" = "install.sh" ] && continue
    install -m 755 "$h" "$hooks_abs/$n"
    d=$(digest "$hooks_abs/$n")
    if [ "$d" != "$(digest "$h")" ] || ! cmp -s "$h" "$hooks_abs/$n" || [ ! -x "$hooks_abs/$n" ]; then
      refuse "parity check failed for $hooks_abs/$n after copying $h"
    fi
    no_command "installed $hooks_abs/$n"
  done
  # The installed hooks need two inputs that live OUTSIDE the tree, and both fail CLOSED when absent:
  # _tools/identity_terms.txt (gitignored; see _tools/identity_terms.example.txt) for the scan gate,
  # and the approved-identity list — _tools/approved_identities.txt, FLEETOPS_APPROVED_IDENTITIES, or
  # `git config --add fleetops.approvedIdentity <identity>` — for the pre-push identity check.
  echo "$inputs_note"
}

# The set of the legacy mode, but a differing hook is backed up and replaced. In four steps, each for all hooks before the
# next begins: look at every destination, back up, stage and verify the copies, rename them over the destinations.
do_replace_all() {
  local h n i old_digest
  for h in guard/hooks/*; do
    n=${h##*/}; [ "$n" = "install.sh" ] && continue
    resolve_dest "$n"
    refuse_symlink_dest
    if [ -e "$dest_abs" ] && [ ! -f "$dest_abs" ]; then
      refuse "destination exists and is not a regular file: $dest_abs. Nothing was changed"
    fi
    sources+=("$root/$h")
    dests+=("$dest_abs")
  done
  for i in "${!sources[@]}"; do
    dest_abs=${dests[$i]}
    backup_path=""
    old_modes[$i]=""
    if [ -e "$dest_abs" ]; then
      old_modes[$i]=$(mode_of "$dest_abs")
      if ! cmp -s "${sources[$i]}" "$dest_abs"; then
        old_digest=$(digest "$dest_abs") || refuse "cannot hash the existing hook at $dest_abs; no hook was replaced"
        make_backup "$old_digest"
      fi
    fi
    backups[$i]=$backup_path
  done
  mkdir -p "${dest_abs%/*}"
  for i in "${!sources[@]}"; do
    tracked=${sources[$i]}
    n=${tracked##*/}
    staged[$i]=""
    if [ -n "${old_modes[$i]}" ] && [ -z "${backups[$i]}" ]; then
      continue                                  # the bytes of the tracked hook are in place
    fi
    staged[$i]=$(mktemp "${dests[$i]%/*}/.$n.install.XXXXXX")
    if ! install -m 755 "$tracked" "${staged[$i]}"; then
      refuse "parity: copying guard/hooks/$n failed; no hook was replaced"
    fi
    tracked_digest=$(digest "$tracked")
    if ! verify_parity "${staged[$i]}"; then
      refuse "parity check of the copy of guard/hooks/$n failed; no hook was replaced"
    fi
  done
  for i in "${!sources[@]}"; do
    tracked=${sources[$i]}
    n=${tracked##*/}
    tracked_digest=$(digest "$tracked")
    swapped=$i
    if ! put_in_place "${staged[$i]}" "${dests[$i]}"; then
      refuse "guard/hooks/$n could not be put at ${dests[$i]}"
    fi
  done
  swapped=-1
  for i in "${!sources[@]}"; do
    no_command "installed ${dests[$i]}"
  done
  echo "$inputs_note"
}

for arg in "$@"; do
  case "$arg" in
    --pre-push-config)
      [ "$mode" != replace-all ] || usage_error "--pre-push-config conflicts with --replace-all"
      [ "$mode" = legacy ] || [ "$mode" = install ] || usage_error "--pre-push-config conflicts with --check-pre-push-config"
      mode=install ;;
    --check-pre-push-config)
      [ "$mode" != replace-all ] || usage_error "--check-pre-push-config conflicts with --replace-all"
      [ "$mode" = legacy ] || [ "$mode" = check ] || usage_error "--check-pre-push-config conflicts with --pre-push-config"
      mode=check ;;
    --replace-all)
      [ "$mode" = legacy ] || [ "$mode" = replace-all ] || usage_error "--replace-all takes no other option"
      mode=replace-all ;;
    --replace)
      replace=1 ;;
    -h|--help)
      printf '%s\n' "$usage_line" "$usage_more"; exit 0 ;;
    *)
      usage_error "unknown argument: $arg" ;;
  esac
done
if [ "$replace" -eq 1 ] && [ "$mode" != install ]; then
  usage_error "--replace is only valid with --pre-push-config; for every hook of guard/hooks use --replace-all"
fi

case "$mode" in
  install) do_install ;;
  check)   do_check ;;
  legacy)  preflight || exit 1; do_legacy ;;
  replace-all) preflight || exit 1; do_replace_all ;;
esac
