#!/usr/bin/env bash
#
# install.sh — install the dashcam-toolkit skill for every AI coding agent
# on this machine (Claude Code, Codex, Cursor, GitHub Copilot, Gemini CLI, ...).
#
# One-line install:
#   curl -fsSL https://raw.githubusercontent.com/ialimustufa/dashcam-toolkit/main/install.sh | bash
#
# Options (when piping, pass them after `bash -s --`, e.g. `| bash -s -- --agent codex`):
#   --agent NAME   install only for this agent (repeatable); see --list for names
#   --all          install for every supported agent, even ones not detected
#   --list         show supported agents, which are detected, and where the skill goes
#   --uninstall    remove the skill (from detected agents, or those given with --agent)
#   --from DIR     install from a local copy of the repo instead of downloading
#   --with-ai      install and enable the shared CLIP add-on without prompting
#   --no-ai        skip the CLIP offer and leave any existing add-on unchanged
#   --dry-run      show what would happen without changing anything
#   -h, --help     show this help
#
# Re-run it any time to update. Installs that are git clones or symlinks are
# left alone (update those with `git pull`).

main() {
  set -u

  local script="$1"
  shift
  local REPO="ialimustufa/dashcam-toolkit"
  local REF="main"
  local SKILL_NAME="dashcam-toolkit"

  # id | label | folder that shows the agent is installed (under $HOME) | skills folder (under $HOME)
  local AGENTS="
claude-code|Claude Code|.claude|.claude/skills
codex|Codex|.codex|.agents/skills
cursor|Cursor|.cursor|.cursor/skills
github-copilot|GitHub Copilot|.copilot|.copilot/skills
gemini-cli|Gemini CLI|.gemini|.gemini/skills
opencode|OpenCode|.config/opencode|.config/opencode/skills
windsurf|Windsurf|.codeium/windsurf|.codeium/windsurf/skills
goose|Goose|.config/goose|.config/goose/skills
amp|Amp|.config/amp|.config/agents/skills
roo|Roo Code|.roo|.roo/skills
kiro-cli|Kiro|.kiro|.kiro/skills
continue|Continue|.continue|.continue/skills
qwen-code|Qwen Code|.qwen|.qwen/skills
kilo|Kilo Code|.kilo|.kilo/skills
augment|Augment|.augment|.augment/skills
trae|Trae|.trae|.trae/skills
cline|Cline|.cline|.agents/skills
"

  local mode="install" all=0 dry=0 from="" wanted="" ai="ask"

  while [ $# -gt 0 ]; do
    case "$1" in
      --agent|-a)  [ $# -ge 2 ] || { echo "--agent needs a name (see --list)" >&2; return 2; }
                   wanted="$wanted $2"; shift ;;
      --agent=*)   wanted="$wanted ${1#*=}" ;;
      --all)       all=1 ;;
      --list)      mode="list" ;;
      --uninstall) mode="uninstall" ;;
      --from)      [ $# -ge 2 ] || { echo "--from needs a folder" >&2; return 2; }
                   from="$2"; shift ;;
      --with-ai|--no-ai)
                   if [ "$ai" != "ask" ] && [ "$ai" != "$1" ]; then
                     echo "Choose either --with-ai or --no-ai." >&2; return 2
                   fi
                   ai="$1" ;;
      --dry-run)   dry=1 ;;
      -h|--help)   sed -n '2,21p' "${script:-/dev/null}" 2>/dev/null | sed 's/^# \{0,1\}//'
                   [ -n "$script" ] || echo "See https://ialimustufa.github.io/dashcam-toolkit/getting-started/install/"
                   return 0 ;;
      *) echo "Unknown option: $1 (try --help)" >&2; return 2 ;;
    esac
    shift
  done

  # Validate agent names: exact names only, and no globbing (a name like ".*" must not turn into file names).
  local w
  set -f
  for w in $wanted; do
    if ! printf '%s\n' "$AGENTS" | cut -d'|' -f1 | grep -qxF -- "$w"; then
      echo "Unknown agent: $w. Supported:" >&2
      printf '%s\n' "$AGENTS" | awk -F'|' 'NF { printf "  %-15s %s\n", $1, $2 }' >&2
      return 2
    fi
  done
  set +f

  pretty() { case "$1" in "$HOME"/*) printf '~/%s' "${1#"$HOME"/}" ;; *) printf '%s' "$1" ;; esac; }

  is_detected() { # $1 = id, $2 = detect folder
    [ -d "$HOME/$2" ] && return 0
    [ "$1" = "codex" ] && command -v codex >/dev/null 2>&1 && return 0
    return 1
  }

  # --list
  if [ "$mode" = "list" ]; then
    printf '%-15s %-15s %-9s %s\n' "AGENT" "NAME" "DETECTED" "SKILL FOLDER"
    local id label det dir
    while IFS='|' read -r id label det dir; do
      [ -n "$id" ] || continue
      if is_detected "$id" "$det"; then d=yes; else d=no; fi
      printf '%-15s %-15s %-9s %s\n' "$id" "$label" "$d" "~/$dir/$SKILL_NAME"
    done <<EOF
$AGENTS
EOF
    return 0
  fi

  # Pick the agents to act on.
  local targets="" id label det dir
  while IFS='|' read -r id label det dir; do
    [ -n "$id" ] || continue
    if [ -n "$wanted" ]; then
      case " $wanted " in *" $id "*) ;; *) continue ;; esac
    elif [ "$all" -eq 0 ] && ! is_detected "$id" "$det"; then
      continue
    fi
    targets="$targets$id|$label|$dir
"
  done <<EOF
$AGENTS
EOF

  # No agent found: fall back to the shared, cross-agent ~/.agents/skills folder.
  if [ -z "$targets" ]; then
    [ "$mode" = "install" ] && echo "No supported AI agent folders found, so using the shared ~/.agents/skills folder."
    targets="agents|Shared .agents folder|.agents/skills
"
  fi

  # Is this folder a copy of this skill that we manage (not a clone/symlink/someone else's)?
  is_ours() { [ -f "$1/SKILL.md" ] && grep -q "^name: $SKILL_NAME\$" "$1/SKILL.md"; }

  # Find the skill files to install.
  local src="" tmpdir=""
  if [ "$mode" = "install" ]; then
    if [ -n "$from" ]; then
      src="$from"
    elif [ -f "$script" ] && [ -f "$(dirname "$script")/SKILL.md" ]; then
      src="$(dirname "$script")"   # run from inside a clone of the repo
    else
      tmpdir="$(mktemp -d 2>/dev/null || mktemp -d -t vartmp)"
      trap "rm -rf '$tmpdir'" EXIT
      local url="https://codeload.github.com/$REPO/tar.gz/refs/heads/$REF"
      echo "Downloading $REPO ..."
      if command -v curl >/dev/null 2>&1; then
        curl -fsSL "$url" | tar -xz -C "$tmpdir" || { echo "Download failed." >&2; return 1; }
      elif command -v wget >/dev/null 2>&1; then
        wget -qO- "$url" | tar -xz -C "$tmpdir" || { echo "Download failed." >&2; return 1; }
      else
        echo "Need curl or wget to download the skill." >&2; return 1
      fi
      src="$(ls "$tmpdir"/*/SKILL.md 2>/dev/null | head -n1)"
      [ -n "$src" ] || { echo "Download failed: the archive has no SKILL.md." >&2; return 1; }
      src="$(dirname "$src")"
    fi
    src="$(cd "$src" 2>/dev/null && pwd -P)" || { echo "Skill folder not found: $from" >&2; return 1; }
    if [ ! -f "$src/SKILL.md" ] || [ ! -f "$src/scripts/dashcam.py" ]; then
      echo "Not a $SKILL_NAME folder: $src" >&2; return 1
    fi
  fi

  local done_dirs="" ok=0 skipped=0 failed=0 dest pdest entry=""
  while IFS='|' read -r id label dir; do
    [ -n "$id" ] || continue
    dest="$HOME/$dir/$SKILL_NAME"
    pdest="$(pretty "$dest")"

    # Several agents can share one folder (e.g. Codex and Cline use ~/.agents/skills).
    case "$done_dirs" in *"|$dest|"*) echo "  ·     $label uses the same folder ($pdest)"; continue ;; esac
    done_dirs="$done_dirs|$dest|"

    # Never replace the folder we're installing from (e.g. a clone inside ~/.claude/skills).
    if [ -n "$src" ] && [ -d "$dest" ] && [ "$(cd "$dest" && pwd -P)" = "$src" ]; then
      echo "  ·     $label: $pdest is the folder being installed from"; continue
    fi
    if [ -L "$dest" ]; then
      echo "  skip  $label: $pdest is a symlink, managed elsewhere"; skipped=$((skipped + 1)); continue
    fi
    if [ -e "$dest/.git" ]; then
      echo "  skip  $label: $pdest is a git clone; update it with: git -C $pdest pull"
      skipped=$((skipped + 1)); continue
    fi
    if [ -e "$dest" ] && ! is_ours "$dest"; then
      echo "  skip  $label: $pdest exists but isn't this skill; left untouched"
      skipped=$((skipped + 1)); continue
    fi

    if [ "$mode" = "uninstall" ]; then
      if [ ! -e "$dest" ]; then echo "  -     $label: not installed"; continue; fi
      if [ "$dry" -eq 1 ]; then echo "  would remove  $pdest"; continue; fi
      if rm -rf "$dest"; then
        echo "  removed  $label: $pdest"; ok=$((ok + 1))
      else
        echo "  FAIL  $label: couldn't remove $pdest" >&2; failed=$((failed + 1))
      fi
      continue
    fi

    if [ "$dry" -eq 1 ]; then echo "  would install  $label -> $pdest"; continue; fi

    # Stage next to the destination, then swap in, so a failure never leaves half a skill.
    local stage="$dest.installing.$$"
    rm -rf "$stage"
    if mkdir -p "$stage" \
       && cp "$src/SKILL.md" "$stage/" \
       && { [ ! -f "$src/LICENSE" ] || cp "$src/LICENSE" "$stage/"; } \
       && cp -R "$src/scripts" "$stage/scripts" \
       && { [ ! -d "$src/references" ] || cp -R "$src/references" "$stage/references"; } \
       && rm -rf "$stage/scripts/__pycache__" "$stage/scripts/dashcam_core/__pycache__" "$stage/scripts/dashcam_core/cameras/__pycache__" \
       && chmod +x "$stage/scripts/dashcam.py" \
       && rm -rf "$dest" \
       && mv "$stage" "$dest"; then
      entry="$dest/scripts/dashcam.py"
      echo "  ok    $label -> $pdest"
      ok=$((ok + 1))
    else
      rm -rf "$stage"
      echo "  FAIL  $label -> $pdest" >&2
      failed=$((failed + 1))
    fi
  done <<EOF
$targets
EOF

  echo
  if [ "$dry" -eq 1 ]; then
    if [ "$mode" = "install" ] && [ "$ai" = "--with-ai" ]; then
      echo "Would install and enable optional CLIP once (about 1.1 GB installed on Mac)."
    fi
    echo "Dry run: nothing was changed."
  elif [ "$mode" = "uninstall" ]; then
    echo "Removed from $ok folder(s)."
  else
    echo "Installed in $ok folder(s), $skipped skipped$([ "$failed" -eq 0 ] || echo ", $failed FAILED")."
    if [ "$ok" -gt 0 ]; then echo "Start a new agent session to pick it up."; fi
    if ! command -v python3 >/dev/null 2>&1 && ! command -v py >/dev/null 2>&1; then
      echo
      echo "Note: the skill needs Python 3.8 or newer, which isn't installed yet (https://www.python.org/downloads/)."
    fi
    if ! command -v ffmpeg >/dev/null 2>&1 || ! command -v ffprobe >/dev/null 2>&1; then
      echo
      echo "Note: the skill needs ffmpeg, which isn't installed yet."
      case "$(uname -s)" in
        Darwin) echo "  Install it with: brew install ffmpeg" ;;
        Linux)  echo "  Install it with: sudo apt install ffmpeg  (or your distro's package manager)" ;;
        *)      echo "  Install it with: winget install Gyan.FFmpeg  (or see https://ffmpeg.org/download.html)" ;;
      esac
    fi
    if [ "$ai" = "--with-ai" ] && [ -z "$entry" ]; then
      # A clone or symlink may have skipped every copy. Only fall back to a local source.
      if [ -n "$tmpdir" ]; then
        echo "CLIP setup failed. No agent folder was installed from the temporary download." >&2
        echo "From a local dashcam-toolkit checkout, run bash install.sh --from . --with-ai" >&2
        return 1
      fi
      entry="$src/scripts/dashcam.py"
      echo "Using the local toolkit at $src for CLIP setup."
    fi
    if [ -n "$entry" ] && [ "$ai" != "--no-ai" ]; then
      # All agent copies use the same model. Never read an answer from a piped script.
      local python="python3"
      if ! command -v python3 >/dev/null 2>&1; then python="py"; fi
      if [ "$ai" = "--with-ai" ]; then
        if ! "$python" "$entry" setup-ai --install </dev/null; then
          if [ "$ok" -gt 0 ]; then
            echo "CLIP setup failed. The standard toolkit is still installed." >&2
          else
            echo "CLIP setup failed using the local toolkit at $src." >&2
          fi
          return 1
        fi
      elif [ -z "${CI:-}" ] && [ -t 1 ] && command -v "$python" >/dev/null 2>&1 && ( : </dev/tty ) 2>/dev/null; then
        if ! "$python" "$entry" setup-ai --prompt </dev/tty; then
          echo "CLIP setup failed. The standard toolkit is still installed." >&2
          return 1
        fi
      else
        echo "Optional CLIP unchanged. To add it later, run the installer with --with-ai."
      fi
    fi
  fi
  [ "$failed" -eq 0 ]
}

# Everything is inside main() so a partially downloaded script never runs.
# Read the script path outside the function. Some Bash versions give functions
# defined on stdin a synthetic source name that resolves to the current directory.
main "${BASH_SOURCE[0]:-}" "$@"
