# How the board works

The board is a **watcher**. You supervise and instruct agents and programs from one canvas. Agents do not message each other.

## Objects

| Object | What it is |
|---|---|
| Category | A box that groups items. |
| Agent | A Claude Code session (conversation, settings) running in a hidden tmux session. |
| Program | Any other process the board runs: a command, a folder, a restart policy, an optional health check. |

## States (agents and programs)

- **On**: the process is alive.
- **Terminated**: it ended without being asked (crash, finish, or the process vanished). Exit code and last output are kept until you acknowledge it or start it again.
- **Off**: stopped on purpose, or never started.

Programs also show a separate **health** badge (healthy / unhealthy) when a health check is set, and restart themselves by policy (never, on failure, always; at most 5 tries in 5 minutes).

## Agents tell you things with

`board status "text"` (shown on the agent's window), and Claude Code's own permission questions (the bubble above the agent).

## You tell agents things with

The message box on an agent (Enter), or the Chat tab.

## Files

`data/board.json` (the board), `data/runtime.json` (what is running and why it ended), `data/flush.json` (queued clears and compacts), `coord/<id>.md` (generated text added to each agent's system prompt, kept short on purpose).

## Limits

Agents run as your Unix user. Deny rules make the API the easy path, but are not isolation.
