#!/usr/bin/env bash
set -euo pipefail

# agent-toolkit universal installer & sync script for macOS and Linux servers
# Supports: Antigravity (AGY / AGY CLI) and Codex

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AGY_PLUGINS_DIR="${AGY_PLUGINS_DIR:-$HOME/.gemini/config/plugins}"
AGY_SKILLS_DIR="${AGY_SKILLS_DIR:-$HOME/.gemini/config/skills}"
CODEX_SKILLS_DIR="${CODEX_SKILLS_DIR:-$HOME/.codex/skills}"
CODEX_SYMLINK_DIR="${CODEX_SYMLINK_DIR:-}"
GITHUB_BASE="${GITHUB_BASE:-https://github.com}"

INSTALL_AGY=1
INSTALL_CODEX=1
SKIP_UPSTREAM=0
DRY_RUN=0
SELECTED_PLUGIN_DIRS=()

usage() {
  cat <<'EOF'
Usage: ./install.sh [OPTIONS]

Install and sync agent-toolkit plugins, custom skills, and upstream skills
to Antigravity (AGY / AGY CLI) and Codex on macOS or Linux.

Options:
  --all             Install for both Antigravity and Codex (default)
  --agy             Install for Antigravity / AGY CLI only (~/.gemini/config/plugins)
  --codex           Install for Codex only (~/.codex/skills)
  --plugin <name>   Sync a local plugin (repeatable, defaults to all local plugins)
  --codex-symlink-dir <dir>
                    Create or update links to installed Codex skills in this dir
  --skip-upstream   Sync local repo plugins/skills only; skip fetching upstream GitHub skills
  --dry-run         Print actions without modifying any files
  -h, --help        Show this help message

Environment variables:
  GITHUB_BASE       Override GitHub base URL (default: https://github.com)
  AGY_PLUGINS_DIR   Override AGY plugins dir (default: ~/.gemini/config/plugins)
  CODEX_SKILLS_DIR  Override Codex skills dir (default: ~/.codex/skills)
  CODEX_SYMLINK_DIR Optional Codex symlink dir (overridden by --codex-symlink-dir)
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --all)
      INSTALL_AGY=1
      INSTALL_CODEX=1
      ;;
    --agy)
      INSTALL_AGY=1
      INSTALL_CODEX=0
      ;;
    --codex)
      INSTALL_AGY=0
      INSTALL_CODEX=1
      ;;
    --plugin)
      if [[ -z "${2:-}" || "$2" == --* ]]; then
        echo "Error: --plugin requires a plugin name." >&2
        exit 1
      fi
      if [[ "$2" == */* || "$2" == "." || "$2" == ".." || ! -d "$SCRIPT_DIR/plugins/$2" ]]; then
        echo "Error: Unknown plugin '$2' in $SCRIPT_DIR/plugins." >&2
        exit 1
      fi
      SELECTED_PLUGIN_DIRS+=("$SCRIPT_DIR/plugins/$2")
      shift
      ;;
    --codex-symlink-dir)
      if [[ -z "${2:-}" || "$2" == --* ]]; then
        echo "Error: --codex-symlink-dir requires a directory." >&2
        exit 1
      fi
      CODEX_SYMLINK_DIR="$2"
      shift
      ;;
    --skip-upstream)
      SKIP_UPSTREAM=1
      ;;
    --dry-run)
      DRY_RUN=1
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Error: Unknown option '$1'" >&2
      usage >&2
      exit 1
      ;;
  esac
  shift
done

log() {
  printf '[agent-toolkit] %s\n' "$*"
}

run_cmd() {
  if [[ "$DRY_RUN" -eq 1 ]]; then
    printf '[dry-run] %s\n' "$*"
  else
    eval "$@"
  fi
}

require_cmd() {
  if ! command -v "$1" >/dev/null 2>&1; then
    echo "Error: required command '$1' not found." >&2
    exit 1
  fi
}

TMP_DIR=""
cleanup() {
  if [[ -n "$TMP_DIR" && -d "$TMP_DIR" ]]; then
    rm -rf "$TMP_DIR"
  fi
}
trap cleanup EXIT

resolve_skill_link() {
  local target="$1" next
  local hops=0
  # Older readlink versions lack -f, and missing parent directories can make it fail.
  if next="$(readlink -f "$target" 2>/dev/null)"; then
    printf '%s\n' "$next"
    return
  fi
  while [[ -L "$target" ]]; do
    if [[ "$hops" -ge 40 ]]; then
      printf "Error: Cannot resolve skill symlink '%s'.\n" "$1" >&2
      return 1
    fi
    next="$(readlink "$target")" || return 1
    if [[ "$next" == /* ]]; then
      target="$next"
    else
      target="$(dirname "$target")/$next"
    fi
    hops=$((hops + 1))
  done
  printf '%s\n' "$target"
}

copy_dir_clean() {
  local src="$1" dst="$2"
  local target="$dst" link_parent source_dir
  if [[ -L "$dst" ]]; then
    target="$(resolve_skill_link "$dst")"
  fi
  if [[ "$DRY_RUN" -eq 1 ]]; then
    log "[dry-run] sync $src -> $target"
    return 0
  fi
  if [[ -L "$dst" ]]; then
    mkdir -p -- "$target"
    target="$(cd -P -- "$target" && pwd -P)"
    link_parent="$(cd -P -- "$(dirname "$dst")" && pwd -P)"
    source_dir="$(cd -P -- "$src" && pwd -P)"
    if [[ "$target" == / || "$link_parent/" == "$target/"* || "$source_dir/" == "$target/"* ]]; then
      printf "Error: Skill symlink '%s' points to an overlapping directory '%s'.\n" "$dst" "$target" >&2
      return 1
    fi
    # Security guard: refuse to wipe a symlink target unless it is empty or already a skill directory.
    if [[ -n "$(ls -A "$target" 2>/dev/null)" && ! -f "$target/SKILL.md" ]]; then
      printf "Error: Refusing to clear non-skill symlink target '%s' for '%s' (missing SKILL.md).\n" "$target" "$dst" >&2
      return 1
    fi
    find "$target" -mindepth 1 -maxdepth 1 -exec rm -rf -- {} +
  else
    rm -rf -- "$target"
    mkdir -p -- "$target"
  fi
  cp -RL "$src/." "$target/"
  find "$target" -name "__pycache__" -type d -exec rm -rf {} + 2>/dev/null || true
  find "$target" -name "*.py[co]" -type f -delete 2>/dev/null || true
}

normalize_dir_path() {
  local raw="$1"
  if command -v python3 >/dev/null 2>&1; then
    python3 -c 'import os, sys; print(os.path.abspath(os.path.normpath(sys.argv[1])))' "$raw"
    return 0
  fi
  if [[ "$raw" != /* ]]; then
    raw="$PWD/$raw"
  fi
  printf '%s\n' "$raw"
}

sync_codex_skill() {
  local src="$1" skill_name="$2"
  local codex_root dst link
  codex_root="$(normalize_dir_path "$CODEX_SKILLS_DIR")"
  dst="$codex_root/$skill_name"
  copy_dir_clean "$src" "$dst"

  if [[ -z "$CODEX_SYMLINK_DIR" ]]; then
    return 0
  fi
  local link_root
  link_root="$(normalize_dir_path "$CODEX_SYMLINK_DIR")"
  if [[ "$codex_root" == "$link_root" || "$codex_root" -ef "$link_root" ]]; then
    return 0
  fi
  link="$link_root/$skill_name"
  if [[ -e "$link" && ! -L "$link" ]]; then
    printf "Error: Cannot create Codex symlink '%s': path already exists.\n" "$link" >&2
    return 1
  fi
  if [[ "$DRY_RUN" -eq 1 ]]; then
    log "[dry-run] link $link -> $dst"
    return 0
  fi
  mkdir -p -- "$link_root"
  ln -sfn -- "$dst" "$link"
}

sync_repo_plugins() {
  if [[ ! -d "$SCRIPT_DIR/plugins" ]]; then
    return 0
  fi

  local plugin_dir plugin_name skill_dir skill_name
  local plugin_dirs
  if [[ -n "${SELECTED_PLUGIN_DIRS[0]:-}" ]]; then
    plugin_dirs=("${SELECTED_PLUGIN_DIRS[@]}")
  else
    plugin_dirs=("$SCRIPT_DIR/plugins"/*)
  fi
  for plugin_dir in "${plugin_dirs[@]}"; do
    [[ -d "$plugin_dir" ]] || continue
    plugin_name="$(basename "$plugin_dir")"

    if [[ "$INSTALL_AGY" -eq 1 ]]; then
      log "Syncing AGY plugin '$plugin_name' -> $AGY_PLUGINS_DIR/$plugin_name"
      if [[ "$DRY_RUN" -eq 0 ]]; then
        mkdir -p "$AGY_PLUGINS_DIR/$plugin_name"
        # Copy top-level plugin files (plugin.json, README.md, assets, etc.)
        for item in "$plugin_dir"/*; do
          [[ -e "$item" ]] || continue
          local base
          base="$(basename "$item")"
          if [[ "$base" == "skills" ]]; then
            continue
          fi
          rm -rf "$AGY_PLUGINS_DIR/$plugin_name/$base"
          cp -RL "$item" "$AGY_PLUGINS_DIR/$plugin_name/$base"
        done
      fi
    fi

    # Sync each bundled local skill inside this plugin
    if [[ -d "$plugin_dir/skills" ]]; then
      for skill_dir in "$plugin_dir/skills"/*; do
        [[ -d "$skill_dir" ]] || continue
        skill_name="$(basename "$skill_dir")"

        if [[ "$INSTALL_AGY" -eq 1 ]]; then
          log "Syncing skill '$skill_name' -> AGY plugin '$plugin_name'"
          copy_dir_clean "$skill_dir" "$AGY_PLUGINS_DIR/$plugin_name/skills/$skill_name"
        fi
        if [[ "$INSTALL_CODEX" -eq 1 ]]; then
          log "Syncing skill '$skill_name' -> Codex ($CODEX_SKILLS_DIR/$skill_name)"
          sync_codex_skill "$skill_dir" "$skill_name"
        fi
      done
    fi
  done
}

sync_standalone_skills() {
  if [[ ! -d "$SCRIPT_DIR/skills" ]]; then
    return 0
  fi

  local skill_dir skill_name
  for skill_dir in "$SCRIPT_DIR/skills"/*; do
    [[ -d "$skill_dir" ]] || continue
    skill_name="$(basename "$skill_dir")"

    if [[ "$INSTALL_AGY" -eq 1 ]]; then
      log "Syncing standalone skill '$skill_name' -> AGY ($AGY_SKILLS_DIR/$skill_name)"
      copy_dir_clean "$skill_dir" "$AGY_SKILLS_DIR/$skill_name"
    fi
    if [[ "$INSTALL_CODEX" -eq 1 ]]; then
      log "Syncing standalone skill '$skill_name' -> Codex ($CODEX_SKILLS_DIR/$skill_name)"
      sync_codex_skill "$skill_dir" "$skill_name"
    fi
  done
}

install_upstream_skill() {
  local src="$1"
  local skill_name="$2"
  local agy_plugin="$3"

  if [[ "$INSTALL_AGY" -eq 1 ]]; then
    log "Installing upstream '$skill_name' -> AGY plugin '$agy_plugin'"
    copy_dir_clean "$src" "$AGY_PLUGINS_DIR/$agy_plugin/skills/$skill_name"
  fi
  if [[ "$INSTALL_CODEX" -eq 1 ]]; then
    log "Installing upstream '$skill_name' -> Codex ($CODEX_SKILLS_DIR/$skill_name)"
    sync_codex_skill "$src" "$skill_name"
  fi
}

fetch_and_install_upstream() {
  require_cmd git

  if [[ "$DRY_RUN" -eq 1 ]]; then
    log "[dry-run] Would fetch 5 upstream skills from $GITHUB_BASE:"
    log "  1. anthropics/skills (skills/doc-coauthoring) -> doc-coauthoring"
    log "  2. op7418/humanizer-zh                        -> humanizer-zh"
    log "  3. blader/humanizer                           -> humanizer"
    log "  4. coleam00/excalidraw-diagram-skill          -> excalidraw-diagram"
    log "  5. nicobailon/visual-explainer                -> visual-explainer"
    return 0
  fi

  TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/agent-toolkit-upstream.XXXXXX")"
  log "Fetching 5 upstream skills into temporary directory..."

  # 1. doc-coauthoring (anthropics/skills)
  log "Fetching anthropics/skills (doc-coauthoring)..."
  git clone --quiet --depth 1 --filter=blob:none --sparse \
    "$GITHUB_BASE/anthropics/skills.git" "$TMP_DIR/anthropics-skills"
  (cd "$TMP_DIR/anthropics-skills" && git sparse-checkout set skills/doc-coauthoring)
  install_upstream_skill "$TMP_DIR/anthropics-skills/skills/doc-coauthoring" "doc-coauthoring" "doc-writing-suite"

  # 2. humanizer-zh (op7418/humanizer-zh)
  log "Fetching op7418/humanizer-zh..."
  git clone --quiet --depth 1 "$GITHUB_BASE/op7418/humanizer-zh.git" "$TMP_DIR/humanizer-zh-raw"
  mkdir -p "$TMP_DIR/humanizer-zh"
  cp "$TMP_DIR/humanizer-zh-raw/SKILL.md" "$TMP_DIR/humanizer-zh/"
  [[ -f "$TMP_DIR/humanizer-zh-raw/README.md" ]] && cp "$TMP_DIR/humanizer-zh-raw/README.md" "$TMP_DIR/humanizer-zh/"
  [[ -f "$TMP_DIR/humanizer-zh-raw/LICENSE" ]] && cp "$TMP_DIR/humanizer-zh-raw/LICENSE" "$TMP_DIR/humanizer-zh/"
  install_upstream_skill "$TMP_DIR/humanizer-zh" "humanizer-zh" "doc-writing-suite"

  # 3. humanizer (blader/humanizer)
  log "Fetching blader/humanizer..."
  git clone --quiet --depth 1 "$GITHUB_BASE/blader/humanizer.git" "$TMP_DIR/humanizer-raw"
  mkdir -p "$TMP_DIR/humanizer"
  cp "$TMP_DIR/humanizer-raw/SKILL.md" "$TMP_DIR/humanizer/"
  [[ -f "$TMP_DIR/humanizer-raw/README.md" ]] && cp "$TMP_DIR/humanizer-raw/README.md" "$TMP_DIR/humanizer/"
  [[ -f "$TMP_DIR/humanizer-raw/LICENSE" ]] && cp "$TMP_DIR/humanizer-raw/LICENSE" "$TMP_DIR/humanizer/"
  [[ -d "$TMP_DIR/humanizer-raw/scripts" ]] && cp -R "$TMP_DIR/humanizer-raw/scripts" "$TMP_DIR/humanizer/"
  install_upstream_skill "$TMP_DIR/humanizer" "humanizer" "doc-writing-suite"

  # 4. excalidraw-diagram (coleam00/excalidraw-diagram-skill)
  log "Fetching coleam00/excalidraw-diagram-skill..."
  git clone --quiet --depth 1 "$GITHUB_BASE/coleam00/excalidraw-diagram-skill.git" "$TMP_DIR/excalidraw-raw"
  mkdir -p "$TMP_DIR/excalidraw-diagram"
  cp "$TMP_DIR/excalidraw-raw/SKILL.md" "$TMP_DIR/excalidraw-diagram/"
  [[ -f "$TMP_DIR/excalidraw-raw/README.md" ]] && cp "$TMP_DIR/excalidraw-raw/README.md" "$TMP_DIR/excalidraw-diagram/"
  [[ -d "$TMP_DIR/excalidraw-raw/references" ]] && cp -R "$TMP_DIR/excalidraw-raw/references" "$TMP_DIR/excalidraw-diagram/"
  install_upstream_skill "$TMP_DIR/excalidraw-diagram" "excalidraw-diagram" "doc-writing-suite"

  # 5. visual-explainer (nicobailon/visual-explainer)
  log "Fetching nicobailon/visual-explainer..."
  git clone --quiet --depth 1 "$GITHUB_BASE/nicobailon/visual-explainer.git" "$TMP_DIR/visual-explainer-raw"
  mkdir -p "$TMP_DIR/visual-explainer"
  cp -RL "$TMP_DIR/visual-explainer-raw/plugins/visual-explainer/." "$TMP_DIR/visual-explainer/"
  rm -rf "$TMP_DIR/visual-explainer/.claude-plugin"
  install_upstream_skill "$TMP_DIR/visual-explainer" "visual-explainer" "doc-writing-suite"
}

plugin_selected() {
  local wanted="$1" dir
  if [[ -z "${SELECTED_PLUGIN_DIRS[0]:-}" ]]; then
    return 0
  fi
  for dir in "${SELECTED_PLUGIN_DIRS[@]}"; do
    if [[ "$(basename "$dir")" == "$wanted" ]]; then
      return 0
    fi
  done
  return 1
}

main() {
  log "Starting sync (AGY=$INSTALL_AGY, Codex=$INSTALL_CODEX, SkipUpstream=$SKIP_UPSTREAM, DryRun=$DRY_RUN)"
  sync_repo_plugins
  if [[ -z "${SELECTED_PLUGIN_DIRS[0]:-}" ]]; then
    sync_standalone_skills
  fi

  if [[ "$SKIP_UPSTREAM" -eq 0 ]]; then
    if plugin_selected "doc-writing-suite"; then
      fetch_and_install_upstream
    else
      log "Skipping upstream fetch (doc-writing-suite not selected via --plugin)."
    fi
  else
    log "Skipping upstream fetch (--skip-upstream)."
  fi

  log "Done!"
  if [[ "$INSTALL_AGY" -eq 1 ]]; then
    log "  AGY plugins dir : $AGY_PLUGINS_DIR"
  fi
  if [[ "$INSTALL_CODEX" -eq 1 ]]; then
    log "  Codex skills dir: $CODEX_SKILLS_DIR"
  fi
}

main "$@"
