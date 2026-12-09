
# ClaireChan

A voice assistant with an anime overlay (PySide6), driving a hidden Claude Code session. `README.md` says how to run it, `PLAN.md` what is done and planned.

## Layout

- `src/clairechan/app/`: `__init__.py` is the `clairechan` command, which starts the app in the background. `core.py`: the core process, started by `__main__.py`, which lasts as long as the app: her conversations' sessions, the hook and MCP servers, her ears and her voice. It starts her face and relays what each side tells the other, the hooks of the conversation her voice talks to as they come, and only the end of a turn of the others.
- `src/clairechan/face.py`: the face process: her windows (`windows.py`), `Assistant` (`assistant.py`, which turns hook events and heard requests into what Claire shows) and the actions.
- `src/clairechan/link.py`: `PEER`, the other process, one JSON message per line over a local socket.
- `src/clairechan/changes.py`: what the session changed since the code was loaded, and whether it reaches the core.
- `src/clairechan/app/sessions/`: the core's Claude Code sessions. `session.py`: `Session`, what the core reads of a Claude Code session working in `%APPDATA%\ClaireChan\home` (`claude_code.HOME`). `hook_server.py`: the hook server, each session posting to the address of its conversation. `prompt.py`: what a session is told about itself. `stream.py`: `StreamSession`, the engine with `remote_control = false` in the config: one headless `claude --print` per live conversation, in stream-json, its permission requests answered by voice on its own pipes (`--permission-prompt-tool stdio`). `remote.py`: `RemoteSession`, the engine of the remote control mode (`remote_control = true`, the default): one interactive `claude --remote-control` per live conversation, each in a hidden pseudo-terminal that prompts are typed into and Claude's apps follow, its permission dialogs answered by voice through the `PermissionRequest` hook. `mcp_server.py`: the tools server, which relays the sessions' tool calls to the actions.
- `src/clairechan/conversations/`: what the PC app keeps of her conversations: `registry.py` (the `Registry` of conversations, the focused one, kept in `conversations.json`), `accounts.py` (the `Pool` of Claude accounts of `accounts.toml`, each a `CLAUDE_CONFIG_DIR`, and the one a turn goes to once another nears its limits), `permission.py`, `usage_log.py` and `copies.py`.
- `src/clairechan/hub_protocol/`: what the hub, its runners and the PC app tell one another, loaded by all three: `settings.py` (`hub.toml`, the hub's address, networks and branch), `connection.py` (a runner's WebSocket to the hub, connecting again whenever it goes away, shared by `clairechan-runner` and `hub_link.py`), `events.py` (what a conversation's agent tells the hub of its turns) and `handoff.py` (what a conversation is told when it changes machine).
- `src/clairechan/hub/`: the hub on the server (`clairechan-hub`, FastAPI over TLS on the server's home network and VPN addresses, `store.py` in SQLite): devices paired by token, conversations, their history, and which runner holds each. A conversation goes to the `pc` runner while it is connected, else to `server`, told what was said when it changes machine, the PC taking back those the user did not put on `server` (`pinned`). `static/` is the PWA, plain HTML, JS and CSS without a build step, `ears.py` transcribes its recordings, and `service.py` runs it beside the PC app when this PC serves it.
- `src/clairechan/explorer.py`: where an item dropped into the PWA from the PC lies, which a browser never tells, found among what File Explorer shows.
- `src/clairechan/hub_link.py`: the core as the hub's `pc` runner, while `runner.token` exists, in either mode: the hub's prompts run in her sessions, and every conversation's prompts, tools, replies and permission requests are told to the hub.
- `src/clairechan/runner/`: `clairechan-runner <machine>`, headless and running on Windows, WSL or Linux (it loads no Qt), a `claude --print` (`process.py`) or a `codex app-server` (`codex_process.py`) per conversation the hub gives, by the engine of the account, both on `Engine` (`engine.py`, the process, its pipes and how it is stopped), connected to the hub by the outgoing WebSocket of `hub_protocol/connection.py`. `deploy/` holds the systemd user units of the server.
- `src/clairechan/claude_code/`: the only package that knows the formats Claude Code writes and reads (`panels.py` for `/usage` and `/context`, `stream.py` for the stream-json lines and the flags, `background.py`, `transcripts.py`, `trust.py`, `hooks.py`, `mcp_servers.py` for the user's MCP servers and the rules that deny them). `probes.py` has one probe per surface, run at startup when `claude --version` changes, and her face announces what broke. A new format goes in this package with its probe, never in a service.
- `src/clairechan/codex/`: the only package that knows the format of `codex app-server` (`protocol.py`), as `claude_code/` does for Claude Code.
- `src/clairechan/importer.py`: `clairechan-import`, the PC's and WSL's past Claude Code sessions handed to the hub. `scripts/claire.ps1` and `scripts/claire.sh`: the `claire` terminal command, its hooks posting to the hub.
- `src/clairechan/launcher.py`: runs the app, starts it again after a change to the core, and puts the change aside in git when the app then fails to start. It imports nothing of the app.
- `src/clairechan/paths.py`: where the code (`ROOT`) and her files (`APP_DATA`, the log, the captures) lie, without Qt, so that the hub and the runners read them too. `config.py` keeps the settings.
- `src/clairechan/updater.py`: follows the `update_branch` of the config or of `hub.toml`, fast-forwarding the repository when that is safe, so that the app or the hub applies the change as it runs.
- `src/clairechan/modules/`: data folders (`skins/`, `sounds/`, `characters/`) found by kind and id in `__init__.py`, each with a TOML manifest and its `format`: the user's in `%APPDATA%\ClaireChan\<kind>\<id>` win over those packages ship through the `clairechan.content` entry points, which win over the built-in ones in `src/clairechan/content/`. Code comes only from installed packages, through entry points, never from those folders. A broken module is skipped and her face tells it. `api.py` is what such a package may import, stable within a major version. `skins.py` is the skin she wears, a `skins/` data folder checked against its `skin.toml`, and `characters.py` her character, a `characters/` data folder whose `character.toml` gives her name, skin, chimes, voice, personality and wake phrase, the values the config's empty keys take (`Character.layered`, applied by `Config.load`).
- `src/clairechan/actions/`: what she does on the computer, one module per group of actions (a `GROUP` and its `ACTIONS`), `base.py` holding `Action`, and `__init__.py` gathering them with those of packages (`clairechan.actions` entry points). `matrix.py` is the tool matrix of `tools.toml`, which switches groups and tools off. `app/sessions/mcp_server.py` offers the actions on to the session as tools.
- `src/clairechan/services/`: what the actions call (weather, programs, timers, other applications' windows in `desktop.py`, programs on hidden desktops in `hidden_desktop.py` and `hidden_apps.py`, the dream of the shared memory in `dream.py`). Put the code of a new action there when it is more than a few lines.
- `src/clairechan/voice/`: microphone, Whisper, wake and end phrases, meeting transcription, the dictation typed where the focus is (`dictation.py`), and her voice (`speech.py`, on `japanese.py`, the translation and synthesis without Qt that the hub shares, and on `engines/`, a `Synthesizer` per engine: AivisSpeech, VOICEVOX, the Windows voice, and those of packages through `clairechan.voices`). `overlay/`: avatar, bubble, tray and `sounds.py` (her chimes, a `sounds/` data folder of notes or WAV files).
- `tools/sprites/`: a separate uv project that draws `src/clairechan/content/skins/claire/`. Leave it alone unless asked about sprites.
- `tools/minecraft/`: a Fabric mod (Gradle, Java) for the test clients the `minecraft_*` actions drive over HTTP (`services/minecraft.py`). Up to three run at once, shared by every session: each `minecraft_start` takes the first free one and tells its number, which the other actions take, so a test with several players calls it once per player. Client N runs `runClientN` (`runClient` for 1) in `runN/` (`run/`), as player ClaireChanN (ClaireChan), its bridge on port 4762N; a new folder copies its settings, mods and packs from `run/`. It goes through `services/hidden_desktop.py` with `--no-daemon`: a desktop of its own, so no window reaches the user's screen, and an idle-priority job for the whole process tree.

## Adding an action

1. Add one `Action(...)` to the `ACTIONS` of its group's module in `actions/` (a new group is a new module, listed in `BUILT_IN` of `actions/__init__.py` and in the README's group table), with `name`, `description` (what the session reads to choose the tool), `phrases` (a regex matched against the whole request, its named groups being the arguments), `run` (returns what she says, as `tr(english, french)` from `i18n.py`, or a `Report` or a `Picture` from `report.py`, the picture reaching the session as an image), `parameters` when it takes arguments, and `child=True` to offer it to sister sessions too.
2. The same entry is then a voice phrase and the MCP tool `mcp__clairechan__<name>`. Never list an action anywhere else.
3. Add a `>>>` example to `route` or a test in `tests/` for the behaviour that could break. Mock only I/O (network, key presses), as `tests/test_services.py` does.
4. Add a row to the table in `README.md`.

Actions run on the Qt thread: keep them quick, and start a thread for anything long, as `meeting.py` does, or set `threaded=True` on a tool that answers after seconds. An effect on the session itself (typing `/model`, restarting it) goes in `Assistant.run_action`, not in the action.

Once the session has nothing running, a change applies by itself. A change to a module only the face loads (actions, services, overlay, sprites) starts the face again alone in 1.5 s and the session goes on. A change to a module the core loads restarts the whole app on the same conversation, cutting the session's work: keep what the face can do in the face. The face keeps nothing in memory across a restart, so state that must survive one goes in a file of `APP_DATA`, as `ALARMS` and `CHILDREN` do. A new action reaches the hidden session as a tool without a restart, the MCP server telling it the list changed (`notifications/tools/list_changed`).

## Replaceable parts

Each class `parts.ROLES` lists is built through `parts.part(role, default)`, so that a package installed beside ClaireChan replaces it with a subclass declared in its `clairechan.parts` entry points. Mark such a class `@stp.inheritable`, a method that does a job a package may do otherwise `@stp.overridable`, and a method that is not there yet but is useful to a package `@stp.hook`: called at a fixed point of the flow, it does nothing by default, or gives its input back. `@stp.abstract` marks one a subclass must write. Never rename or remove a marked member lightly: `tests/parts_api.txt` keeps them, and `CLAIRECHAN_SNAPSHOT=1 uv run pytest tests/test_parts.py` writes it again after a deliberate change. A new role goes in `ROLES` and is built with `part`.

## Architecture rules

The architecture and clean-up plan of #80 is decided, and lands lot by lot, one sub-issue each. Until a lot lands the code keeps its current shape, the Layout above changing with each move, and these rules hold for every new line.

- **Processes.** The core, the face, the hub and the runners each load their own modules. What only the face needs stays out of every module the core imports (`changes.py` decides what restarts), and what the hub or a runner shares imports no Qt. The contracts of `[tool.importlinter]` in `pyproject.toml` say which package may import which, and `uv run lint-imports` checks them: a broken contract is fixed by moving the code, never by loosening the contract.
- **Modules.** A module hides one decision likely to change. A feature keeps its pieces together: an action beside its service, a hub feature beside its routes. Never a `routes.py`, `utils.py` or `helpers.py`.
- **Boundaries.** What comes from another process, a file or a format of Claude Code is decoded once, at the edge, into typed values, then dispatched by `match` on its class and closed by `assert_never`. `claude_code/stream.py` and `codex/protocol.py` show the model. Past the edge, no `.get()` fallback, `str()` coercion or `isinstance` for what the types say. Values are frozen dataclasses, and a union of messages becomes one frozen `msgspec.Struct` per message with lot 6 (#86).
- **Formats.** A message or a file that crosses machines changes in two steps, as machines run different versions for a while: the reader that accepts both forms first, the writer of the new form next. A refactor changes no byte of them: the tests record the shape of what crosses the hub's WebSockets, the line between the core and the face, the state files and the hub's schema in `tests/recordings/`, so that a pull request changing one fails until `CLAIRECHAN_SNAPSHOT=1 uv run pytest <the failing tests>` writes the recording again and its diff shows the change.
- **Threads.** Each piece of mutable data has one owning thread. Another thread posts it an immutable message (a Qt signal, `asyncio.run_coroutine_threadsafe`) and waits on a `Future` for an answer. The owner decides questions of identity ("is this still the right process?", "does this request still wait?"), and after an `await`, what was read before it is checked again. Only a class that hides its own lock, as `Link` does, shares data across threads.
- **Ratchets.** `tests/ratchets.toml` and the `per-file-ignores` of `pyproject.toml` freeze the length of a file, its `cast`, `Any` and `JsonDict`, and its ruff findings at today's value. Never raise a ceiling to pass: split the file or type the value, and lower the ceiling in the same diff when a count goes down.
- **Permissions.** The decided policy (#87): a request waits without end by default; asked aloud, it takes a spoken yes or no for 15 s, then stays pending on the screen and the phone; both delays are settings that default to no limit; the hub is told of an expiry; and a pending request never blocks the reload of the code. Until lot 7 brings it, add no expiry of your own.

## stouputils

Search stouputils before writing a helper, as `CODING.md` says, and call it by its name.

- `stp.is_generic_instance` in place of an `isinstance` followed by a `cast`: it narrows the type for pyright. It checks the items of a list or a dict, not of a tuple.
- `stp.info` for a status line a person reads in a console. A line a program reads, such as `READY` or a pairing token, stays a `print`.
- `stp.json_dump(data, path)` or `stp.super_open(path, "w")` for a state file, which stouputils 26.14 writes atomically, `stp.kill_process_tree(pid)` to stop a process and what it started, and `stp.run_git_command(args, cwd, timeout=...)` for git.
- Not these: `stp.retry` waits with `time.sleep`, which blocks an asyncio loop; `stp.set_process_priority` sets only the current process and swallows its errors; `stp.handle_error` reports to the console, where the app logs to a file. The standard library stays where it is as short: `dict.fromkeys`, `functools.cache`, `Path.expanduser`.

## Tests

`CODING.md` gives the rules. On top of them:

- A test checks one behaviour that makes sense and could break. A test that checks nothing useful is deleted, whatever it does to the count.
- A test waits for a condition, never for a time: no `time.sleep` or `qWait` to let something happen.
- A race gets a rendezvous: an `Event` blocks a simulated I/O while the test plays the other side.
- The tests run in a random order (pytest-randomly) on every core (pytest-xdist): a test depends on no other. A failure that comes from the order is replayed with the `--randomly-seed` its run printed, `-p no:randomly` keeps the file's order, and `-m "not browser"` leaves Chrome out of a quick run.

## Checks

All must pass before you report: `uv run ruff check`, `uv run pyright`, `uv run lint-imports`, `uv run pytest --doctest-modules src tests --numprocesses auto`, `uv run stouputils check`, `uvx complexipy@9.0.0 src --failed --max-complexity-allowed 15`.

`CLAIRECHAN_SNAPSHOT=1 uv run pytest tests/test_ratchets.py` writes `tests/ratchets.toml` again after a count went down: the diff shows which ones moved.

Before writing or reviewing code, read `CODING.md`: its rules apply to every change, whoever writes it. Then tabs, and a `.py` file ends with two newlines.

Do not commit or push: suggest a short conventional commit message with a gitmoji, and the user commits.

