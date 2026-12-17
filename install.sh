#!/usr/bin/env bash
set -euo pipefail

# agent-toolkit universal installer & sync script for macOS and Linux servers
# Supports: Antigravity (AGY / AGY CLI) and Codex

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AGY_PLUGINS_DIR="${AGY_PLUGINS_DIR:-$HOME/.gemini/config/plugins}"
AGY_SKILLS_DIR="${AGY_SKILLS_DIR:-$HOME/.gemini/config/skills}"
CODEX_SKILLS_DIR="${CODEX_SKILLS_DIR:-$HOME/.codex/skills}"
GITHUB_BASE="${GITHUB_BASE:-https://github.com}"

INSTALL_AGY=1
INSTALL_CODEX=1
SKIP_UPSTREAM=0
DRY_RUN=0

usage() {
  cat <<'EOF'
Usage: ./install.sh [OPTIONS]

Install and sync agent-toolkit plugins, custom skills, and upstream skills
to Antigravity (AGY / AGY CLI) and Codex on macOS or Linux.

Options:
  --all             Install for both Antigravity and Codex (default)
  --agy             Install for Antigravity / AGY CLI only (~/.gemini/config/plugins)
  --codex           Install for Codex only (~/.codex/skills)
  --skip-upstream   Sync local repo plugins/skills only; skip fetching upstream GitHub skills
  --dry-run         Print actions without modifying any files
  -h, --help        Show this help message

Environment variables:
  GITHUB_BASE       Override GitHub base URL (default: https://github.com)
  AGY_PLUGINS_DIR   Override AGY plugins dir (default: ~/.gemini/config/plugins)
  CODEX_SKILLS_DIR  Override Codex skills dir (default: ~/.codex/skills)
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

copy_dir_clean() {
  local src="$1"
  local dst="$2"
  if [[ "$DRY_RUN" -eq 1 ]]; then
    log "[dry-run] sync $src -> $dst"
    return 0
  fi
  rm -rf "$dst"
  mkdir -p "$dst"
  cp -RL "$src/." "$dst/"
  find "$dst" -name "__pycache__" -type d -exec rm -rf {} + 2>/dev/null || true
  find "$dst" -name "*.py[co]" -type f -delete 2>/dev/null || true
}

sync_repo_plugins() {
  if [[ ! -d "$SCRIPT_DIR/plugins" ]]; then
    return 0
  fi

  local plugin_dir plugin_name skill_dir skill_name
  for plugin_dir in "$SCRIPT_DIR/plugins"/*; do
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
          copy_dir_clean "$skill_dir" "$CODEX_SKILLS_DIR/$skill_name"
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
      copy_dir_clean "$skill_dir" "$CODEX_SKILLS_DIR/$skill_name"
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
    copy_dir_clean "$src" "$CODEX_SKILLS_DIR/$skill_name"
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

main() {
  log "Starting sync (AGY=$INSTALL_AGY, Codex=$INSTALL_CODEX, SkipUpstream=$SKIP_UPSTREAM, DryRun=$DRY_RUN)"
  sync_repo_plugins
  sync_standalone_skills

  if [[ "$SKIP_UPSTREAM" -eq 0 ]]; then
    fetch_and_install_upstream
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
