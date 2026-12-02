# Agent Board

**Mission control for Claude Code agents.** One canvas where you group your coding agents and background programs into categories, see at a glance who is working, idle, done or waiting on you, answer their permission prompts, read their transcripts, and keep track of what each one is spending, all from the browser and without leaving any terminal open.

![The board in demo mode: categories of agents with their status, the outline on the left and past sessions on the right](docs/board.png)

[Live demo (no install, sample data)](board.html): open `board.html` straight from disk or from GitHub Pages and it runs with an example board.

## Why

Running five or ten agents at once turns into a wall of terminal tabs: you lose track of which one is blocked on a question, which one finished an hour ago and which one is burning through its context window. Agent Board puts all of them on one board and makes "who needs me?" a single glance.

## Features

- **A canvas, not a list.** Categories are boxes, agents and programs are windows. Nest, resize, group, color and zoom; several workspaces side by side.
- **Live status from Claude Code hooks**, not from scraping the screen: Working / Idle / Needs you / Done, the exact tool call waiting for approval, and the reply streaming in as it is written.
- **Answer from the board.** Permission prompts and multiple-choice questions show as a bubble on the agent; pick an answer or type a message.
- **Programs with a restart policy.** Run dev servers, builds or scripts next to your agents: on / terminated / off, health checks (URL, TCP, port), restart never, on failure or always (at most 5 tries in 5 minutes), logs kept after a crash.
- **Real terminals and a file browser** inside windows, with Files-style keys, drag and drop and undo.
- **Token usage per agent**: context size, 5-hour and weekly plan use split by agent; deferred `/compact` or `/clear` when a context passes a limit.
- **Rules**: "when a program fails, restart it and notify me", "when an agent's reply matches X, start agent Y", with cooldowns and rate limits.
- **A skill library**: folders of Claude Code skills, assigned per agent or category.
- **Optional public read-only mirror** that replays the board 2 seconds behind for anyone to watch.

## Quick start

Requirements: Linux (developed on Fedora; GNOME niceties like the folder picker use XDG portals), Python 3.11+ (standard library only), `tmux`, and the [Claude Code](https://docs.anthropic.com/en/docs/claude-code) CLI on your `PATH`.

```sh
git clone https://github.com/martinprad0/agent-board
cd agent-board
python3 server.py            # prints a one-time sign-in link: http://127.0.0.1:8766/?key=...
```

Open the link once; the browser keeps a sign-in cookie for a year. `python3 server.py --link` prints it again.

To start it at login (systemd user service):

```ini
# ~/.config/systemd/user/agent-board.service
[Service]
ExecStart=/usr/bin/python3 -B %h/agent-board/server.py
[Install]
WantedBy=default.target
```

then `systemctl --user enable --now agent-board`.

## Security model

- The server listens on `127.0.0.1` only. Every page and API call needs the sign-in key (cookie or `?key=`); the key lives in `~/.config/agent-board/key` with mode `600`.
- Agents never get your key. Each agent the board starts receives its own token in `$BOARD_AGENT_TOKEN`, which only opens the agent API (`/agent-api/...`: publish a status, request a context flush). Add a deny rule for the key file to your Claude Code settings so agents can't read it.
- Hooks only report; they never block or alter what Claude Code does.
- The public mirror is opt-in, sends only what the board already shows, and authenticates its pushes with a separate key.

## Architecture

```
browser (board.html) ──HTTP + long-poll──▶ server.py ──▶ procs.py   tmux sessions: agents and programs
                                               │          launch.py  start agents, type into them, read prompts
Claude Code hooks ──POST /agent-api/hook──────▶│          hooklib.py turns, questions, streaming replies
agents: bin/board status "…" ─────────────────▶│          usagelib.py / flushlib.py  tokens, auto-compact
                                               └──▶ data/ board.json, rules.json, skills.json
```

Python standard library only on the server; one self-contained HTML file for the client.

## Tests

```sh
cd tests && npm install && npm test     # ~340 checks: jsdom UI tests plus Python unit tests
```

## License

MIT. See [LICENSE](LICENSE).

---

# Reference

## What's here

| File | What |
|---|---|
| `board.html` | The board page |
| `server.py` | Local server: board state, session history, transcripts, chat, terminals |
| `boardlib.py` | Shared logic: board state, coordination files, status |
| `bin/board` | The command agents use: a client of the agent API |
| `skilllib.py` | The skill library: folders of links to skills, colors, global skills, which agents get which, what they loaded |
| `usagelib.py` | Token use from Claude Code's transcripts: each agent's context size, and 5-hour and weekly use split by agent |
| `bin/statusline` | Status line of the agents the board starts; saves the plan's 5-hour and weekly percentages to `data/usage/` |
| `translib.py` | Reads Claude Code's session file into display items for the CLI and Web views |
| `hooklib.py` | What Claude Code's hooks report: turns, questions, streaming replies |
| `ruleslib.py` | The rules engine (Settings → Rules) |
| `suggestlib.py` | `/command` and `@file` suggestions for the message boxes |
| `flushlib.py` | Deferred clear/compact: queue in `data/flush.json`, idle detection, resume prompts, auto flush by context size |
| `procs.py` | The process layer: on / terminated / off for agents and Programs, program start/stop/restart, restart policy, health, logs |
| `launch.py` | Starting agents in tmux, typing into them, reading their questions |
| `bin/pick-folder` | Opens the desktop's folder chooser (XDG portal) |
| `PROTOCOL.md` | The communication model and its rules |

Data the server creates: `data/board.json`, `data/pastes/`, `data/skills.json` (skill colors), `data/agent-skills/` (each agent's skills for `--add-dir`), `skills/` (the library), `coord/`, `runtime.json`.

## Using it

- **Categories** are boxes and **agents** are windows. Drag either into a box to nest it. Drag an agent window's corner to resize it; minimizing returns it to its default (smallest) size.
- **Programs** are windows for any process the board should run and watch (a dev server, a build, a script): name, command, folder, restart policy and an optional health check (URL, `tcp:host:port` or a port). State is **On**, **Terminated** (it ended on its own; exit code and output stay until you acknowledge or restart) or **Off**. Start, stop, restart and acknowledge are on the window, and the output is in Properties. The window body is a terminal that shows the command as typed (`user@host ~/folder $ command`), its output, and a fresh prompt when it ends. Right-click it for Properties, Run or Stop and Restart, colours and the status.
  - A program with no command is a **terminal**: an interactive shell, started as soon as you add it. Click its window to type into it (the window gets an accent outline and a blinking cursor); every key goes to the program, Ctrl+C with text selected copies, Ctrl+Shift+C / Ctrl+V copy and paste. Click elsewhere to give the keyboard back to the board. Any running program takes typing the same way.
  - **Display** (right-click → View, or Properties): **Output** is the terminal; **Directory** browses the folder the program is in now, like a file manager (it follows the shell's `cd`; double-click opens a folder there or a file in its app, files can be dragged onto a message box); **Command** shows only a button, with an optional icon and text, that runs it, and its status dot. When the command opens a picture (`gio open pic.png`, as set by choosing a picture in the Directory view), Command shows the picture instead, as big as fits in the window without cropping; clicking it opens it.
  - **One folder per terminal**: for a program with no command, its Folder property, the folder its shell is in and the folder its Directory view shows are kept the same. `cd` in the terminal updates the Folder and the view; opening a folder in the view moves the shell there (when it is at its prompt) and sets the Folder; setting the Folder in Properties (typed or chosen) moves the shell and the view. A program with a command keeps its Folder: that is where the command runs.
  - **Directory view like Files**: click selects (Ctrl adds, Shift takes a range), double-click opens a folder (and moves the program's shell there with `cd` when it is waiting at its prompt; a terminal that isn't running starts there next time) or opens a file in its default app. Right-click gives the file manager's menu: Open, Open in Terminal, Show in Files, Cut/Copy/Paste, Rename, Move to Trash, Copy Path, Properties, New Folder, Select All, Show Hidden Files, Undo/Redo, Reload. With the view focused, the keys work as in Files: F5 reload, F2 rename, Delete, Enter, Backspace, arrows, Ctrl+A/C/X/V/H, Shift+Ctrl+N, Ctrl+Z/Ctrl+Y. Undo covers copies, moves, renames, new items and the trash (trashed items go to the desktop's Trash and are put back from there). Nothing is overwritten: taken names get " (copy)".
  - **Dragging files** (from a Directory view or from Files): onto a message box pastes `@path`; onto a running program's terminal types the quoted path; onto a folder moves the files there (Ctrl copies). From Files, a menu asks Move Here or Copy Here; the Flathub Firefox doesn't say where dropped files are, so Move finds them by name, size and date (in the document portal's list, then the home folder) and Copy sends their contents. A picture dragged from a web page is saved as `Dropped Image.png` (`Dropped Image (2).png`…), and Ctrl+V in a folder pastes a picture on the clipboard as `Pasted Image.png`, as Files does. Dropping onto empty board or a category makes a program: a folder becomes a terminal in Directory view, a file becomes a Command button that runs it (`bash`, `python3`, `node`… by extension, `./file` when executable, otherwise it opens in its app). The pointer says what the drop will do.
  - A program with a command has ▶ / ■ on its window. Right-click a running one for **Interrupt** (Ctrl+C, the gentle way), **Kill Running Command** (SIGKILL to what runs inside; the shell stays) and **Kill Program** (SIGKILL to everything; it is then off). Deleting a program asks only while it runs. In a Directory view, **Set as Default Command** on a file makes the program run it from its folder when it is executable, or open it in its default app when it isn't.
- **Workspaces**: the bar at the top switches between boards side by side (+ adds one; right-click a workspace to rename or remove it). Each window or box belongs to one; drag a window onto a workspace in the bar, or use its right-click menu, to move it. Which one you look at, and where each one is scrolled, stay per browser. Settings → Workspaces lists them all with how many items each has: rename them, reorder them, show one, add one or remove one (it asks first and says where its items go).
- **Default sizes**: new agents and programs are 18 × 12 grid points, new categories 20 × 16.
- **Size label**: hovering a resize corner, or resizing from it, shows the size in grid points (wide × high) next to it.
- **F2** on a focused top bar renames the window in place: Enter or clicking away keeps the name, Escape gives back the old one.
- **Edges**: dragging or resizing a window near the edge of the board moves the board slowly that way (faster nearer the edge), with the window staying under the pointer. An edge the drag started near waits until the pointer has left it once.
- **Wheel**: over a window the wheel moves the board, unless that window's body (its terminal, transcript or folder) is focused: click it first, and then the wheel scrolls it. Escape goes back to its top bar.
- **Alt+arrows** go to the nearest window that way and move the board just enough to show all of it, or its top left corner when it is bigger than the board. They work from a focused transcript too.
- **Notifications**: the bell in the top bar collects agents that finished or need you, and programs that ended or failed; click one to go to it. Each window has at most one, the newest, and focusing the window (its top bar or its body) clears it. Tick Desktop to get them as desktop notifications while the tab is in the background.
- **After a reboot**, programs that were on start again by themselves, terminals in the folder they were last in (once per boot).
- **Directory view search**: type to jump to an item; Ctrl+L (or click beside the path) to type a folder. Broken links are struck through.
- **Tests**: `cd tests && npm install && npm test` loads the board in jsdom with a fake server and checks drops, the message box, the Directory view, menus, workspaces, edge panning, the wheel and notifications.
- **Message box** (Enter on an agent): the X on its left or Esc closes it, and the text stays as a draft. Clicking other windows leaves it open.
- **Folders from categories**: a category can have a folder. New agents inside start with it (an agent moved in without a folder or a conversation takes it too); with none, the agent's folder is empty until you fill it. A program without its own folder runs in the folder of the nearest category that has one, else your home folder.
- **Linked agents** have Claude Code running for them in a hidden terminal (tmux, on its own `agentboard` server) that the board can type into. The details window shows Linked or Unlinked; **Link** starts Claude Code with the agent's coordination file and, for a new session, its task. Sessions dragged from the right are linked right away: to the window they're open in, or to a new background process. Properties → Project and session has **Stop process** and **Restart** (both keep the conversation).
- **Writing to an agent:** select it and press Enter. Enter again shows a green check and a red cross; a third Enter (or the check) types the message into the agent's Claude Code. The cross keeps the text. Shift+Enter adds a line. Long pastes become `[Pasted text #1 +N lines]`, images become `[Image #1]` (saved under `data/pastes/`). The terminal button opens the agent's terminal with the text already in the prompt. Unsent text stays with the agent.
- **Questions from Claude Code** (permission prompts and other choices) show as a speech bubble above the agent, with the question, numbered answers and an optional note (sent to the agent right after the answer). The agent also gets an **answer** tag, the Needs you count goes up, and its Chat tab shows the same question. Hiding a bubble keeps it hidden until the agent asks something else; the answer tag brings it back. The board never types into an agent while a question is open, so a message can't accidentally answer it.
- **Agent windows**: the top bar has the name, model, access and status. The body is **Output**: the agent's Claude Code screen (colours, spinner and all) from just after the last message you sent, without the input box. You can scroll it and select text.
- **Chat tab**: the transcript with dates and times, a message box with the same [Pasted text] and [Image] handling, and buttons to paste from the clipboard, attach an image, or open the terminal with the text. Ctrl+Enter sends. The text is shared with the Enter message box. Messages sent while the agent is busy wait in Claude Code's queue; the chat says so and offers **Send now**, which stops the agent's current step and delivers them (Claude Code's Ctrl+X Ctrl+S).
- **Properties** (right-click, or the open button): agents and categories have three tabs, **Settings** (General, Project and session, Model, Skills), **Chat** (agents only) and **Advanced** (permissions, context, instructions and tools, integrations, links, coordination text). Programs show one page. The board's own Settings window has the same split: Settings, Advanced, How it works.
- **Delete** asks before removing an agent. **Ctrl+Z / Ctrl+Y** undo and redo adding or deleting agents, categories and programs (not property changes).
- **Agent options** are grouped in Advanced: Permissions (access, allowed and blocked tools, extra folders, restricted mode), Context (auto-compact, flush), Instructions and tools (extra instructions, custom agent, MCP config, lean start) and Integrations (remote control, Claude in Chrome, git worktree).
- **Right panel** (one scroller): Add (items), Skills, and your Claude Code sessions by folder, last activity or creation date. Each list shows its 5 latest sessions and scrolls for the rest.
- **Lean start** (Advanced → Instructions and tools, on by default): agents start without your own MCP servers, skills, plugins and `settings.json` (`--strict-mcp-config --setting-sources project,local`), about 9k fewer tokens per start. The board's skills and the agent's own MCP config file still load. claude.ai connectors (Gmail, Drive, Calendar…) don't: `--strict-mcp-config` leaves them out, even though `/mcp` may list them as connected. Turn Lean start off for an agent that needs one, and restart it.
- **Context and usage**: an agent's name is white below 50k tokens of context, yellow from 50k, orange from 120k and red from 200k (the chip next to the model shows the number). **Compact** summarizes the conversation (`/compact`); **Clear** starts the agent over with an empty context, keeping its name, task, settings, skills and links (the old conversation stays in Claude Code's history and is listed in `pastSessions`). Both are on the selected agent's title bar, in the right-click menu and in Model & skills. The Overview meters show the plan's current 5-hour window and the week, split by agent in their box colors (striped: other Claude use); the small **Colors** box under the weekly meter says which color is which agent.
- **Active agents** (left panel): every linked agent, the one that replied last first, with its context tokens and Compact, Clear (asks first) and Terminate buttons; hovering a row also shows Terminate on its left. Clicking a row goes to the agent's window and focuses it. **Auto-compact at …k tokens** sets the board-wide threshold (empty: off); an agent's own Advanced → Context setting wins.
- **Phones and tablets**: pinch with two fingers to zoom, and move them to pan.
- **Selecting several items**: right-drag on the canvas draws a box (agents it touches, categories fully inside it); a plain right-click still opens the menu. Ctrl+click adds or removes one item. Shift+click does the same on agents; on a category it selects the category and everything inside it, and when all of that is already selected it lets go of all of it. Drag any selected item to move them together. Right-click → Properties (or Enter) shows the shared properties, with *(Different)* where they differ; whatever you pick is set on all of them. Delete removes all of them (one undo).
- **Skills**: the library at `skills/` holds links to your skills (nothing is copied) and folders of them. The **Manager** imports a skill or a folder of skills (folder chooser or a path), makes folders, renames, colors and removes items (the skill files are never touched), and its Agents tab shows what each agent is given and what its session actually loaded (read from the transcript). Drag a skill or a skill folder onto an agent or a category to give it to them (onto a selected item: to the whole selection); drag it onto a library folder to move it. Right-click a skill (in the panel or the Manager) to change its color or tick **Global skill**: every agent then loads it, without icons on the boxes; Settings → Defaults lists the global skills. Properties → Model & skills lists an item's skills, adds or removes them, and per agent can untick **Load** for one. Boxes show a file or folder icon in the item's color for each skill (dim when it comes from a category). When an agent starts, its skills are linked into `data/agent-skills/<id>/.claude/skills`, passed with `--add-dir`, listed in its coordination text, and its first message asks it to load the ones it hasn't. Changes reach a running agent after Restart.
- **View** (left panel): zoom, fit, the dot grid and **Text size** for everything on the page.
- **Settings** (left panel): board defaults, data (copy, load the example, clear) and How it works.
- An agent can only start in a folder Claude Code already trusts. Properties warns when it doesn't, with a button that opens a terminal there to accept the prompt.

## Agent API

Agents never use the human's sign-in. When the board starts an agent (Link or a dragged session), it gives it its own key in `$BOARD_AGENT_TOKEN` and the address in `$BOARD_URL`. The key is replaced on every start and revoked when the agent stops. Only a hash is stored, in `~/.config/agent-board/agents.json` (mode 600, and agents are denied reading it).

The board is a watcher, not a message bus: agents don't message each other (see `PROTOCOL.md`). The `board` command calls `/agent-api/...` with that key:

| Command | Who may |
|---|---|
| `whoami`, `status`, `usage`, `skills` | any started agent, about itself |
| `flush --clear\|--compact [--then …]`, `flush --cancel` | itself. Deferred until the agent's turn ends; nothing is typed afterwards unless `--then` |
| `skill-add`, `skill-remove` | itself |

Agents are denied editing `bin/`, the board's data, coordination files and the skill library, and reading transcripts and keys. The limit: agents run as your own Unix user, so this is not isolation.

## Notes

- To see what's running: `tmux -L agentboard ls`. To look at one: `tmux -L agentboard attach -t board-<agent id>`.
- A session open in a normal terminal window counts as linked, but the board can only type into it when that window runs tmux.
- Agents get the `board` command pre-approved, and deny rules that stop them reading transcripts and the keys, and editing the board's `data/` and `coord/`.
- A running agent keeps the coordination file it started with. After changing its options, press Restart (the conversation is kept), or tell it to run `board whoami`.
- Models map to `claude-opus-5-5`, `claude-sonnet-5-5`, `claude-haiku-5-5` and `claude-fable-5-1`. Access maps to permission modes `manual`, `acceptEdits`, `auto`, `plan` and `dontAsk`.
- **Scrolling an agent's Output**: Claude Code scrolls itself, so the mouse wheel over an agent's Output is sent to it as wheel events; when it is scrolled up, Output shows its view as it is (it says "Jump to bottom"), otherwise only what came after your last message. Programs scroll in the browser. A transcript view or a program scrolled to the bottom stays locked there as new lines come in, on a redraw or a resize, until you scroll up; scrolling back to the end locks it again.
- **Live properties**: the agent window and Settings show what Claude Code is doing now. The permission mode follows the terminal (Shift+Tab, "switch to auto mode") and is saved as the setting; changing Access on a running agent switches it right away. Model and effort show what the last reply used and apply at the next start (Restart keeps the conversation), because Claude Code saves `/model` and `/effort` into your own settings file. Double-click a category's resize corner to fit it to what is inside.
- **Terminate, Resume and idle stop**: the button right of Minimize on an agent window stops its Claude Code process (frees about 290 MB; the conversation is kept) or starts it again (Link for a new agent, Resume for one with a conversation). Agents unused for 2 hours (no use, no reply, nothing waiting for you) are terminated by the board; change it per agent in Advanced → Context or for all in Settings → Advanced. Terminating and resuming cost no extra tokens by themselves; a resumed conversation is read from scratch on its next message, as it would be after any long idle.
- **Terminal size**: the terminal inside each window gets as many columns and rows as fit its pixel size (font width and line height measured in the browser), so resizing a window resizes the real terminal, and programs and Claude Code redraw for the new width. The size is remembered for the next start.

## Suggestions while typing

In the message box (Enter on an agent) and the Chat tab, typing `/` at the start lists Claude Code's commands (built in, the project's, skills, and your own when the agent isn't a lean start), and `@` lists files in the agent's project folder. Up/Down choose, **Tab** completes (Enter too, when a suggestion is highlighted and the text isn't yet complete), Esc closes. Names with spaces are written as `@"my file.txt"`.

## Output views

An agent window's Output can be shown three ways (switch at the top of the Output pane; the choice is remembered per agent in the browser):

- **CLI**: the conversation read from Claude Code's session file (`~/.claude/projects/*/<session>.jsonl`) and drawn like the Claude Code terminal (`❯` prompts, `●` replies, `⎿` tool results, diffs, a working line).
- **Web**: the same conversation drawn like Claude Code on the web (message bubbles, collapsible tool cards).
- **Raw**: the live tmux screen, as before.

`translib.py` reads the session file incrementally (only new bytes) and gives every item a version, so the browser only receives what changed. One long request (`/api/transcripts`) serves every open agent window, and the server answers the moment a session file grows. Scrolling, selection and wrapping are done by the browser, so these views need no terminal size.

### Copy and paste

Copying and pasting in a program's terminal and in an agent's CLI, Web or Raw view works like GNOME Terminal:

- **Ctrl+Shift+C** copies the selection, and so does **Ctrl+C** when text is selected. With nothing selected, Ctrl+C goes to the program as an interrupt. **Ctrl+Insert** also copies.
- **Ctrl+Shift+X** copies too, since output can't be cut.
- **Ctrl+Shift+V**, **Ctrl+V** or **Shift+Insert** pastes. In a terminal it is a real terminal paste (tmux `paste-buffer -p`), so a shell doesn't run pasted lines one by one. On an agent it opens the message box with the text or image.
- **Ctrl+Shift+A** selects all of the output. In a terminal, plain Ctrl+A still goes to the shell.
- **Right-click** on output gives Copy, Paste, Select All and Copy All Output. On a web address it also gives Open Link and Copy Link Address.

A short note over the window says "Copied to your clipboard". These keys are taken from Firefox, so Ctrl+Shift+C no longer opens the inspector there. A selection in a window is kept while the board redraws, and windows wait to redraw while the mouse is selecting. A selection stays inside the window it started in. The paste keys never make Firefox show its small Paste button; Paste from the menu has to ask for the clipboard, so it may.

A program's terminal can be scrolled back 2000 lines. Terminals on screen refresh 4 times a second, about 20 while their text is changing; the server sends only the screens that changed. Files dragged out of a Directory view can be dropped on other apps: on GNOME Terminal they're typed as quoted paths.

### Moving around and arranging windows with the keyboard

- Drag the board with the left button on empty space, or with the middle button (a wheel click) from anywhere. The wheel scrolls up and down; Shift+wheel or Alt+wheel scrolls sideways.
- The Outline lists windows by their top left corner: left to right, and top to bottom for the same left edge. Clicking an item shows it on the board without opening its properties.
- A window's top bar and its body are focused separately. Click the top bar, and then:
  - **Arrows** slide the window like a Tetris block until it meets another window, the edge of its category or, outside a category, the edge of the visible board.
  - **Shift+arrows** move the window that way until its side away from the arrow is on the next line of its kind (see below): Shift+Right moves it until its left side is on the next left line. With no line before something is in the way, it goes as far as it can.
  - Every other window in the same category (or, outside one, every other window outside one) gives two lines of each kind: a **left** line on its left side and one grid point right of its right side, a **right** line on its right side and one grid point left of its left side, a **top** line on its top and one grid point below its bottom, a **bottom** line on its bottom and one grid point above its top. The lines aren't drawn.
  - **Ctrl+arrow** pushes that side out to the next line of its kind (Ctrl+Right: the next right line, so the right side can line up with the right side of a wider window above, or stop one grid point before a window further right below), or as far as it can go when there is none.
  - **Ctrl+Shift+arrow** shrinks from the other side: that side moves the way of the arrow (Ctrl+Shift+Right moves the left side right) in to the next line of its kind.
  - Snapping to the grid is always on: all four corners of every window and category are on grid points, and a window stops one grid point before a neighbour or inside the edge of its category.
- Resizing from the corner makes room: each window keeps one grid point of space around it, so windows it would cover or come within one grid point of move right or down (the way they were from it) and push the ones behind them, and the categories around it grow and push their own neighbours the same way, up to the board. Shrinking back during the drag puts them back. A category that grows to hold a new window (or one moved into it) pushes its neighbours the same way.
- Moves and resizes slide into place, with the keyboard or the mouse. The resize corner grows as you zoom out, so it stays easy to grab.
- Right-click a program to rename it in the box at the top of its menu.

**Focus and selection are separate.** The focused window is the one whose top bar has the keyboard (outlined, and marked in the Outline); selected windows are highlighted. A click focuses and selects; a right-drag selection box only selects. With a top bar focused:

- **Alt+arrows** go to the nearest window that way, measured from top left corners, among the windows in the same category. With none that way, nothing happens.
- **Escape** goes up to the category around the focused window. In a Directory view it goes back to the window's top bar.
- **Enter** on a category (focused, or selected by clicking its body) goes to its first window; on a Directory view it gives the folder the keys and selects its first item; on a terminal or a Command button it gives it the keys; on an agent it opens the message box as before.
- **Space** selects the focused window alone; Space again deselects it (the focus stays). **Ctrl+Space** and **Shift+Space** work like Ctrl-click and Shift-click.
- **Arrows** (with Ctrl, Ctrl+Shift) act on every selected window in turn when the focused one is selected, the one in front first.
- **G** groups the selected windows: they're selected together and share their color. **Ctrl+G** ungroups them.
- **P** opens Properties.
- **Alt+wheel over the Outline** moves the focus up and down its list.

Restoring a minimized window gives it back its size, unless a window below or the bottom of its category is in the way: then it stops one grid point before it. The category doesn't grow for it.

In a narrow window the name, the status label and the folder path give way first; the buttons stay inside the window.

## Public read-only copy (optional)

A read-only mirror shows the board to anyone, 2 seconds behind, and nobody can change anything from it: dragging moves the view, the wheel scrolls and Ctrl+wheel zooms, and nothing else does anything. Everything the board shows becomes public there (terminal screens, agent chats, folder listings, pictures), so only turn it on for a board you are happy to show.

- `readonly/publish.py` (user service `board-publish.service` on the board's machine) reads the local board like the browser and pushes what changed to the relay at `$BOARD_RELAY` with a secret key (`~/.config/agent-board/publish-key`): screens 10 times a second, live state and board every second, folders every 3 s, pictures every 5 s, transcripts as they grow.
- `readonly/relay.py` (user service `board-ro.service` on a small public server, `~/board-ro`, port 8097, behind your proxy or tunnel) keeps the last 8 s of frames over a copy of everything older. The page plays them back 2 s late, so the terminals move smoothly. If nothing has come for 15 s the page says the board is offline.
- `RELAY_HOST=myserver bash readonly/deploy.sh` copies the relay and the current `board.html` to that ssh host. Run it after changing `board.html` so the copy looks the same.
- **To stop publishing:** `systemctl --user disable --now board-publish.service`.

## Hooks (what Claude Code tells the board)

Agents the board starts get Claude Code hooks (`hooklib.py`) that post to `/agent-api/hook` with the agent's own key: a turn starting or ending, a permission request or question (with the exact tool, command, questions and options), tool use, notifications, and each reply line by line as it streams (`MessageDisplay`). The browser's Working/Idle status, the "needs you" signal and the streaming text come from these, not from the screen. The screen is still read to find the numbered answers, because answering means typing a number. The hooks only report; they never block or change what Claude does. `showThinkingSummaries` is also set for these agents, so the session file keeps the thinking text (display only; it does not change what the model does or costs). Both apply the next time an agent starts.

## Rules

Settings → Rules. A rule is *when* → *then*, run by the server (`ruleslib.py`, saved in `data/rules.json`), so it works with the browser closed.

- When: a Program starts / ends / fails / is stopped, a Program prints a line matching a pattern, an agent finishes a turn / starts one / needs you / fails, an agent's reply matches a pattern, or every N minutes.
- Then: start, stop or restart a Program; start or stop an agent; type a message into a running agent (`{line}`, `{match}`, `{source}`, `{text}`); or notify (rules log, toast, desktop notification through `notify-send`).
- Each rule has a cooldown (default 60 s) and at most 20 rules run per minute. Only the matching line is passed on, never a whole screen.
