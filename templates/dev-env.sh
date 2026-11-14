#!/usr/bin/env bash
set -euo pipefail
S=dev

for d in backend frontend; do
  [ -d "./$d" ] || { echo "missing ./$d"; exit 1; }
done

attach() { if [ -n "${TMUX:-}" ]; then tmux switch-client -t "$S"; else tmux attach -t "$S"; fi; }

if tmux has-session -t "$S" 2>/dev/null; then attach; exit; fi

tmux new-session -d -s "$S" -n backend  -c ./backend  'npm run dev'
# remain-on-exit is per-window, so set it globally before the other windows exist
tmux set-option  -g remain-on-exit on
tmux set-option  -g history-limit 50000
tmux new-window  -t "$S" -n frontend -c ./frontend 'npm run dev'
tmux new-window  -t "$S" -n workspace
attach
