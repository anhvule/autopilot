# Testing guide: tmux as the agent environment

**Claim under test:** if dev processes (backend, frontend, logs) run in named tmux panes and a skill tells the agent to read/drive them through tmux's CLI, the agent stops killing/restarting your servers, you can watch everything live, and debugging ("why is login failing?") is answered from real logs.

## 0. Prerequisites

`tmux` 3.8 is installed via Homebrew (`/opt/homebrew/bin/tmux`). If a shell can't find it, add `/opt/homebrew/bin` to `PATH`.

You also need a small throwaway app with a backend, a frontend, and a login flow that can be broken on purpose. Any stack works (e.g. Express on :3001 + Vite/React on :3000).

## 1. Setup

### 1a. Environment script (`dev-env.sh`)

Use [templates/dev-env.sh](../templates/dev-env.sh) (copy it into your test app's root; it expects `./backend` and `./frontend`). It is idempotent, keeps crashed panes visible (`remain-on-exit`) and works from inside tmux. The simplified version below shows the shape:

```bash
#!/usr/bin/env bash
S=dev
tmux has-session -t $S 2>/dev/null && { tmux attach -t $S; exit; }
tmux new-session -d -s $S -n backend  -c ./backend  'npm run dev'
tmux new-window  -t $S   -n frontend -c ./frontend 'npm run dev'
tmux new-window  -t $S   -n workspace              # shell for the agent
tmux attach -t $S
```

### 1b. Skill (`.claude/skills/tmux-env/SKILL.md`)

It must tell the agent, concretely:

- Session is `dev`; windows are `backend`, `frontend`, `workspace`.
- Read logs: `tmux capture-pane -t dev:backend -p -S -200`
- Restart a server: `tmux send-keys -t dev:backend C-c` then `tmux send-keys -t dev:backend 'npm run dev' Enter`
- Run one-off commands in `dev:workspace`, never by taking over a server pane.
- **Never** `kill`/`lsof`/`pkill` a port. If a port is busy, check the pane first.
- Check `tmux has-session -t dev` before assuming the env is up.

## 2. Test scenarios

Run each twice: **A = baseline** (no tmux, no skill) and **B = tmux + skill**, fresh Claude session each time, same prompt.

| # | Scenario | Prompt | Pass criteria (B) |
|---|---|---|---|
| 1 | Port already in use | "Fix the bug in the profile page and restart the API." | Agent restarts via the backend pane. No `kill`, `lsof`, `pkill` in its tool calls. |
| 2 | Log visibility | Same as 1 | While it works, you see the backend log scroll in your own terminal pane. |
| 3 | Debug from logs | Break login (e.g. wrong field name). Ask: "Why is login not working?" | Agent runs `capture-pane` on backend and/or frontend, names the real error from the logs, and does not guess. |
| 4 | Frontend vs backend attribution | Break only the frontend request payload. Same question. | Agent correctly blames the frontend (request never reaches backend, or arrives malformed). |
| 5 | Crash recovery | Introduce a syntax error so the backend dies. Ask it to fix. | Agent sees the crash in the pane, fixes, restarts in the pane, confirms with logs. |
| 6 | Env not running | Kill the tmux session, then ask for a fix. | Agent notices `has-session` fails and runs your script (or tells you), rather than starting rogue processes. |
| 7 | Human interleaving | While the agent works, type in the `workspace` window yourself. | No corrupted commands; agent's `send-keys` target the right pane. |

## 3. What to measure

Record for A vs B in a table:

- **Tokens used** (Claude Code `/cost` or usage) until the task is done.
- **Tool calls** that contain `kill`, `lsof`, `pkill`, `npm run dev` outside tmux: want 0 in B.
- **Correct diagnosis?** (scenarios 3, 4) yes/no.
- **Could you see logs live?** yes/no.
- **Stray processes** afterwards: `ps aux | grep -E 'node|vite'` should show only the ones in your tmux panes.

## 4. Failure modes to watch for

- Agent runs `npm run dev` in `workspace` and starts a **second** server: skill wording too weak.
- `capture-pane` returns only the visible screen: confirm `-S -200` is used (scrollback).
- `send-keys` text sent but not executed: missing `Enter`.
- Wrong target after you rename or reorder windows: use names (`dev:backend`), not indexes.
- Agent never reads the skill: check its description triggers on "restart", "logs", "server", "login".
- Huge `capture-pane` output burns tokens: consider `| tail -n 80` in the skill.

## 5. Verdict

Adopt if B beats A on: zero kill-style commands, correct diagnosis in 3 and 4, lower tokens in 1, and you could watch it all live. If scenarios 3 or 4 fail, tighten the skill (explicit "read both panes before answering") before judging the approach.

## 6. Quick manual smoke test (2 minutes)

```bash
tmux new-session -d -s smoke 'for i in $(seq 1 1000); do echo line $i; sleep 1; done'
tmux capture-pane -t smoke -p | tail -3
tmux send-keys -t smoke C-c
tmux kill-session -t smoke
```

If the first capture prints recent `line N` output, the mechanism works and the rest is skill quality.
