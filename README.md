
# 🎙️ ClaireChan

<div align="center">

*Say "Hey Claire": Claire pops up on your screen while hidden Claude Code conversations, running on your Claude subscription, do the work.*

</div>

https://github.com/user-attachments/assets/362c7b06-fcf6-4984-8b7d-4766ba969d6c

> [!NOTE]
> Work in progress: what is planned is in the [issues](https://github.com/Stoupy51/ClaireChan/issues).

## ✨ Features

- 🎙️ **Voice**: say *"Hey Claire, ..."* and Whisper transcribes you on your own GPU, or on the CPU after a wake phrase spotter.
- 🗂️ **Conversations**: start, name and resume several conversations by voice, which run side by side, and go on with another Claude account when one reaches its limits.
- ✅ **Permissions by voice**: answer her permission requests with *"yes"* or *"no"*, and Claude's questions with an option, *"other"* and your own answer, or *"no"*, without touching the keyboard.
- 🧵 **Background work**: long tasks go to an Opus agent while she waits as a small pill, and she tells you when they are done.
- 🌐 **Any language**: the session answers in the language you speak, and she says her replies aloud in Japanese, her bubble being their subtitles.
- 🖼️ **Overlay and tray menu**: drag her or her pill anywhere, open the links of her bubble, and set her voice and options from her menu.
- 🖥️ **Actions on the computer**: screenshots, meeting transcripts, timers, weather, programs, other apps' windows and ShadowPlay clips, see [Actions](#-actions).
- ⛏️ **Minecraft test client**: a Minecraft client of its own, never your game, that the session drives on a server: commands, chat, keys and screenshots.
- ♻️ **She changes her own code**: ask for a new action and she writes it, restarts her face on it in 1.5 s without losing the conversation, and puts a change that breaks her aside in git.

## 📋 Requirements

- Windows 10 or 11 and a microphone.
- Preferably an NVIDIA GPU with the CUDA 12 runtime, which the [CUDA Toolkit 12](https://developer.nvidia.com/cuda-downloads) installs, for Whisper. Without one, it runs on the CPU: see [Without an NVIDIA GPU](#without-an-nvidia-gpu).
- [uv](https://docs.astral.sh/uv/getting-started/installation/), which installs Python 3.14 by itself.
- [Claude Code](https://code.claude.com/docs/en/setup), signed in with a Claude Pro or Max subscription.

## 🔧 Installation

```powershell
git clone https://github.com/Stoupy51/ClaireChan
cd ClaireChan
uv run clairechan-setup
```

Most dependencies are in uv's dependency groups, not in the package's own: `pc` (her ears, her voice, the windows), `hub` and `dev`.
`uv run` and `uv sync` install the three, while `pip install .` installs only PySide6, stouputils and websockets, which start none of the programs: install with uv.
A server that only serves the hub takes its group alone, `uv sync --no-default-groups --group hub` (see [Hub and runners](#%EF%B8%8F-hub-and-runners)).

The setup installs the dependencies, downloads Whisper (1.6 GB, or 0.5 GB without an NVIDIA GPU) and runs it once, downloads the wake phrase spotter (18 MB),
then downloads [AivisSpeech](https://aivis-project.com/), her voice (0.5 GB, unless `voice = false` in the config).
Then, only when needed, it opens Claude Code's sign-in page, and Claude Code itself in her folder, `%APPDATA%\ClaireChan\home`, so that you trust it:
pick *Yes, I trust this folder*, then type `/exit`. This dialog is Claude Code's safety check before it works in a folder, so the app never answers it for you.

The setup first asks for a mode, and you can run it again to switch:

| Mode | What you get |
| --- | --- |
| `app` | The Windows app alone: her voice and her avatar on this PC, nothing reachable from elsewhere. |
| `both` | The Windows app and a hub, on this PC or on a server: a web app follows and drives her conversations from another device. See *Hub and runners* below. |
| `hub` | The hub alone, as on a server: it serves your devices, and runs conversations on this machine's own accounts when you want. |

Then it asks, as the mode needs:

- **The machines**: with a hub, whether WSL runs conversations too, beside the PC, and whether the hub's own machine does.
- **The remote control mode**, on by default: each conversation is an interactive `claude --remote-control` in a hidden terminal, which claude.ai and the Claude app follow and drive, the hub too when there is one. Off, for a plan without Remote Control such as some business plans, each is a headless Claude Code. It is `remote_control` in her config, read when she starts.
- **The Claude Desktop app**: whether she may write in its conversations. Desktop has neither an API nor a sync, so she fills and sends its prompt through its window, as the user would, asking before each send.
- **Her voice**: her replies said aloud in Japanese on the PC, and on the phone when the hub runs here and an AivisSpeech Engine with it.
- **How you speak to her**: the wake phrase and the push to talk keys, or the keys alone (`wake_phrase = false`), which "Push to talk" in her tray menu records.
- **Updates**: whether she follows a git branch, such as `main` (see *Updates* below).
- **Her accounts**: more Claude accounts, each signed in from a folder of its own, or an OpenAI-compatible API run by Codex (see *Conversations and accounts* below).

With the Windows app alone, everything stays on the PC. Headless, one Claude Code runs per conversation, the voice talking to one of them.

```mermaid
flowchart LR
	you((You)) -- voice, push to talk --> app[ClaireChan on the PC]
	app -- one per conversation --> cc[Claude Code]
	app -- avatar, bubble, Japanese voice --> you
```

In the remote control mode, each conversation's Claude Code runs in a hidden terminal, and Claude's own apps follow it.

```mermaid
flowchart LR
	you((You)) -- voice, push to talk --> app[ClaireChan on the PC]
	app -- types into, one per conversation --> cc[claude --remote-control]
	phone((claude.ai or the Claude app)) <-- Remote Control --> cc
```

With a hub, the hub keeps every conversation and gives each to a runner: the PC while it is on, else the server. Another device follows and drives them in its browser.
A file or a folder dropped into its message box from the PC's File Explorer puts its absolute path there for a conversation on the PC, which reads it in place. For a conversation on the server, a file is sent to the hub, up to 50 MB, and its path on the server put there instead; a folder is refused, to be zipped first.

```mermaid
flowchart LR
	phone((Phone or laptop)) -- web app over HTTPS --> hub[Hub]
	terminal((claire in a terminal)) -- hooks --> hub
	subgraph pc [PC]
		app[ClaireChan] --> ccpc[Claude Code]
	end
	subgraph server [Server]
		runner[clairechan-runner server] --> ccsrv[Claude Code or Codex]
	end
	subgraph wsl [WSL]
		runnerwsl[clairechan-runner wsl] --> ccwsl[Claude Code]
	end
	app <-- WebSocket, runner pc --> hub
	runner <-- WebSocket --> hub
	runnerwsl <-- WebSocket --> hub
```

The hub runs on this PC or on a server, reachable only from the networks it is told, such as a VPN. A runner always connects out to it, so the PC opens no port.

An agent or a script runs it without questions, from its flags: `uv run clairechan-setup --mode app --no-remote-control`, `--mode both --url https://claire.example.org:8443`,
with `--listen`, `--network` and `--tls` when the hub runs on this machine, and `--wsl`, `--runner`, `--phone-voice`, `--claude-desktop`, `--voice`, `--wake-phrase` and `--update-branch main`, each kept as it is when not given.
A hub mode needs `--url` until one is set. A hub served here goes on being served under a new `--url` on the same host, with its addresses, networks and certificate, while a `--url` on another host without `--listen` means the hub now runs on that host.
Going back to `app` puts the hub's settings aside in `%APPDATA%\ClaireChan\hub.off.toml`, and the next `--mode both` takes them again with the tokens.
Each token has a record beside it, such as `runner.token.toml`, of the hub and the device it was issued for: once either changes, the setup pairs this machine again when it serves the hub, else drops the token and asks for a new one.

Optional, once:

- Windows hides new tray icons behind the `^` arrow: drag Claire's next to the clock to keep it in sight.
- Turn on *Start with Windows* in her tray menu to start her at logon.

## ▶️ Usage

```powershell
uv run clairechan
```

The app starts in the background and keeps running until you quit it from her tray icon. She then says goodbye and stays on screen until the app has quit, which takes up to 3 minutes when she first compacts a long conversation. Your conversations with her, which you start, name and switch between by voice, run side by side, and she starts on the one you last talked to.
By default (`remote_control = true` in her config), each is a Claude Code session with Remote Control (`claude --remote-control`) in a hidden terminal in her folder, named ClaireChan followed by the conversation's title in claude.ai's list and the Claude app, which notifies your phone when it waits for you. The app prints the link of the first one and your plan usage once ready. A session stays in claude.ai's list after you quit, and the app resumes it on its next start.
With `remote_control = false`, for a plan without Remote Control, each conversation is a headless Claude Code (`claude --print`) instead.
Say *"Hey Claire, ..."*: she shows up as soon as she hears it, shows the sentence she understood, then what the session does and its answer.
Or hold the push to talk keys, which "Push to talk" in her tray menu records, while you speak: she sends what you said when you release them. Held with Ctrl, what you say is typed where the keyboard focus is (a chat, a search field) as you speak, a few words behind, instead of being sent, and she does not show up. A word is typed once two hearings agree on it, and nothing typed is erased or sends itself with Enter. Not when the keys themselves include Ctrl, nor in a window run as administrator. Pressing them stops her voice, and a line she has ready while you hold them waits until what you said is handled. Windows hides the keyboard from her while a window run as administrator has the focus, as Genshin Impact's does: `scripts/key_relay/install.ps1`, run once from an elevated PowerShell, builds a small relay into Program Files that reads it for her, started elevated at each logon. It reads only the keys of her two shortcuts, at most four each, never what you type: run it again after recording other keys. It only reads the state of those few keys, injecting nothing and reading no other program's memory, yet an anti-cheat may still flag an elevated process that runs all the time: should a game complain, remove it from an elevated PowerShell with `Unregister-ScheduledTask 'ClaireChan key relay (admin)' -TaskPath '\ClaireChan\' -Confirm:$false; Stop-Process -Name key-relay; Remove-Item -Recurse "$env:ProgramFiles\ClaireChan"`. The close key, which "Close key" records, does what the cross of her bubble does from any window: she stops speaking, drops what she was listening to and steps aside.
Her own lines are in French when you speak French, in English otherwise.
A request said while she works is sent at once: Claude Code takes it at the next step of the running turn, which answers both. Only a permission she asks, a compaction you asked for, or in the remote control mode a question Claude Code shows on its terminal, holds it until it is settled.
Her Japanese voice says her replies and her permission requests: Claude Haiku translates each line, which takes a little of your plan's usage, and AivisSpeech says it on the CPU, about 4 s after the bubble shows.
`voice_engine` picks another engine: `voicevox` (the [VOICEVOX](https://voicevox.hiroshiba.jp/) app, which you start, its style ids at `http://127.0.0.1:50021/speakers`), `windows` (the voice of Windows' speech settings, nothing to install, her mouth following its loudness), or one a package adds through the `clairechan.voices` entry points, a subclass of `clairechan.voice.engines.Synthesizer`.
`voice_language = "same"` has her say her lines as they are written, without Haiku: the Windows voice then reads them in their own language, and a Japanese engine says only the lines already in Japanese.

You may pause while you speak: she sends your request after 15 s of silence, or as soon as you say *"done"* (or *"terminé"*, *"termine"*) as a sentence of its own after a pause, or end it with *"over"* (or *"c'est tout"*). *"Cancel"* said alone, or *"cancel prompt"* at the end, drops it. The bubble reminds you of the word.

- When she asks your permission, say *"yes"* or *"no"* as a sentence of its own. A request of another conversation names it, and waits until you answered the one she asks.
- When Claude asks you a question, her bubble lists its options, then *Other* and *Chat about this* after them, without numbers, the answers marked ○ for a single choice and ☐ for several. Say an option's label or its place in the list (several in one sentence for a multiple choice), *"other"* or the number after the options and then your answer, or *"no"* or the number after that: Claude then asks what you would like to clarify, as with Claude Code's own *Chat about this*. Several questions come one after the other.
  A request takes a spoken answer for `permission_voice_s` (15 s) once her voice has said it (once it shows when her voice is off): she takes no answer before, so that a word meant for the last request never answers the next one. Then it stays open and she asks the next one: her pill counts the open requests, a click on her asks the first again, and the phone answers them too. Without the hub, the remote control mode hands it to Claude Code's own dialog instead: answer it there, on claude.ai or in the Claude app. A request waits without end unless `permission_wait_s` bounds it (in the config, and in `hub.toml` for a runner): past it, the remote control mode hands it to the dialog, the headless mode and the runners refuse it, and the phone shows it expired.
- A click on a link or a path in her bubble opens it. A click on her or on her pill opens the session of the conversation your voice talks to on claude.ai (lists your conversations with `remote_control = false`), unless "On click" in her tray menu (`click` in the config) has it show the agents' usage, by model or by conversation, or close her as the close key does. A long press on either drags it.
- Dropped on a second screen, she comes back there, and shows up on the main screen while it is unplugged.
- Her tray icon, with a left or a right click, or her pill with a right click, opens her menu: the session, then submenus that open beside it as the cursor rests on their row. A row the cursor stays on says what it does. *Session*: your conversations, the context of the current one, your plan usage and the agents' usage. *Appearance*: her size, the size of her text, the width and height of her bubble, how fast it types, the frame rate of her windows (from the screen's own refresh rate to unlimited) and the screen she stands on. *Voice*: speaking aloud, the volume (zero also stops her voice's processes once the menu closes), the engine, the language she says her lines in, the voice and her chimes. *Listening*: the wake phrase, the wake gate, the push to talk keys, the language and the pause that sends a request. *Meetings*: the microphones and speakers a transcription records, and naming the voices. *Controls*: the close key and what a click on her does. *Agent*: the models of the session and of its agent, whether she commits her changes, and RTK. *Tools*: the tool matrix below. *System*: the config, the log, her folder and the start with Windows. Each setting is saved in the config at once; the regexes, `prompt`, `apps` and `trusted_folders` stay in the file.

### 🧰 Actions

A request that is exactly one of the phrases below is done by the app itself, at once and without the session. Any other wording goes to the session, which has the same actions as tools (`mcp__clairechan__*`) and calls them itself.

| Action | Say | Does |
|---|---|---|
| Screenshot | *"take a screenshot of screen 2"*, *"capture l'écran 2"* | Saves the screen (1 to 3, the first by default) in `Pictures\Screenshots` |
| Clipboard | *"read my clipboard"*, *"lis mon presse-papier"* | Shows what you copied: text, file paths, or a picture saved in `%APPDATA%\ClaireChan\captures`. The session can also put text in it for you to paste |
| Screen | *"va sur l'écran 2"*, *"move to screen 2"*, or *Next screen* in the tray menu | She stands in the bottom-right corner of that screen from then on, her pill next to her |
| Start a transcription | *"transcribe the meeting"*, *"transcris la réunion"* | Writes everything the PC plays and your microphone hears into `Documents\Transcriptions`, one timed line per sentence, from the Windows default devices or those `meeting_microphones` and `meeting_speakers` name in the config. With `meeting_diarization = true` in the config, once stopped and as an experiment, a copy beside it names the speakers of the PC's lines, Person 1, Person 2, told apart by NVIDIA's [Nemotron 3 Diarization](https://huggingface.co/nvidia/Nemotron-3-Diarization) (OpenMDW 1.1, up to 8 voices) run on the CPU by NVIDIA's [NeMo-Speech.cpp](https://github.com/NVIDIA/NeMo-Speech.cpp) (Apache 2.0) in a program of its own, both downloaded the first time and checked (110 MB) |
| Stop the transcription | *"stop the transcription"*, *"arrête la transcription"* | Closes that file |
| Conversations | *"mes conversations"*, *"list the conversations"*, or the tray menu | Lists your conversations, newest first, the one your voice talks to marked |
| New conversation | *"nouvelle conversation sur la météo"*, *"new conversation"* | Starts a conversation, which your voice talks to from then on. Without a title, it takes the first words of your first request |
| Resume a conversation | *"reprends la conversation 2"*, *"passe sur la conversation des tests"* | Your voice talks to that conversation again, picked by its number in the list or by its title, while the others go on. She tells you when one of them ends its turn |
| Rename the conversation | *"renomme la conversation en refonte du menu"* | Renames the one your voice talks to |
| Stop everything | *"stop everything"*, *"arrête tout"* | Drops the queued commands and stops the running request. With `remote_control = false` and no background agent, the request is interrupted and the session goes on. Otherwise the request and its agents are killed, and the session starts again on the same conversation. The app keeps running |
| Agents progress | *"il en est où ?"*, *"agent progress"* | Tells what each background agent of the session works on: running or finished, its age, its tool calls and the last one |
| Restart the app | *"restart yourself"*, *"relance-toi"* | Quits and starts the whole app again on the same conversation, for the rare change she cannot apply by herself |
| Switch model | *"switch to Opus"*, *"passe en Sonnet"* | Types `/model` into the session once its current request is done |
| Compact the conversation | *"compacte la conversation"* | Types `/compact` into the session once its current request is done |
| Context of the session | *"show me the context"*, *"le contexte"*, or the tray menu | How full the hidden session's context window is, as `/context` reports it |
| Sister session | (tool only) | Starts a `claude --bg` session the user reads in their Code list on claude.ai, and tells the session when it has finished. The web app shows it and sends it your messages, which the PC types into it with `claude attach`, except while it waits for a permission. Their pictures are saved on the PC and named in the message, for the session to read, and the web app shows them as thumbnails. Never stop it with `claude stop`, which removes it from the list |
| Agent usage | *"usage des agents"*, *"agent costs"* | What the background agents used over the last day, or over the last N days when asked (*"agent usage over the last week"*), in all and by model, or by conversation, which the session can ask for and a click on her can show: turns, largest context, tokens read from the cache, written to it, uncached and output. Each agent that stops adds a line to `usage.jsonl` next to the config |
| Dream | *"lance le rêve"*, *"start the dream"* | Starts a sister session that reads what every Claude Code session did since the last dream and proposes changes to the shared memory, `~/.claude/memory`, as commits on a branch `dream` of its repository. Its `rapport.md` is in `%APPDATA%\ClaireChan\dream`, a folder to list in `trusted_folders` |
| Dream proposals | *"montre les propositions"*, *"applique la proposition 2"*, *"refuse la proposition 2, parce que ..."* | Lists the proposals with their diff, carries one into the memory and pushes it, or refuses one with a reason the next dream reads. Nothing reaches the memory without your word |
| Plan usage | *"my usage"*, *"mon usage"*, or the tray menu | Share of the 5-hour window and of the week used, as `/usage` reports it |
| Timer | *"set a timer for 10 minutes"*, *"mets un minuteur de 5 min"* | Rings with a chime and a message once the time is up |
| Weather | *"what's the weather in Lyon"*, *"quel temps fait-il"* | The weather now and for the day, in the city you name |
| Google search | *"Google how to center a div"* (by voice only, any request starting with "Google") | Searches the rest on Google, in the default browser |
| Mute | *"mute"*, *"coupe le son"* | Mutes the PC's sound, or unmutes it |
| Open a program | Any request, through the session (`launch_program` tool) | Opens the program whose Start menu shortcut matches the name |
| Use an application | Any request, through the session (`list_windows`, `read_window`, `look_window`, `press`, `fill` tools) | Reads the windows of the applications of the `apps` config key, and presses or fills what they show in those set to `"act"`, after asking you, again every 10 min and each time for a button that sends, pays, deletes or logs in. *"Tu peux agir dans Firefox"* lets her act for 10 min in a program set to `"read"`. She never takes the focus from a game |
| ShadowPlay clip | *"clip that"*, *"enregistre ça"* | Presses Alt+F10 |
| Test Minecraft | Any request, through the session (`minecraft_*` tools) | Starts a Minecraft 26.3 test client of its own (`tools/minecraft/`, never your game), up to three at once for sessions testing in parallel, on a hidden desktop at idle priority so it never takes your focus or cursor, joins a server, runs commands, reads the chat, holds keys, clicks in screens, takes screenshots and films MP4 videos |
| Test any program out of sight | Any request, through the session (`hidden_*` tools) | Looks at, clicks, types into and closes a program the session started from its shell on a hidden desktop of its own, such as VS Code or a browser, so a test never takes your screen, focus or cursor. The mouse and keyboard are posted as window messages, which a classic menu bar and a game ignore, and the sound and clipboard stay shared with you |

#### Tool matrix

The actions come in groups, which the *Tools* submenu of her tray menu switches on and off: a switch per themed group, then per group of actions in it, then a list of its tools. A group switched off leaves her tools and her phrases at once, the session being told its tools changed; the switches below it are kept and apply again once it is back on. *Her session* (stop, restart, model, compact, context, plan usage) and *Conversations* never go off.

The MCP servers you added to Claude Code (blender, a browser, the claude.ai connectors...) are in the matrix too, each with the tools a session of hers showed: in *Other* unless a themed group names them. A server or a tool switched off is denied to her sessions, her sister sessions and the remote control mode by a rule of `permissions.deny` (`--disallowedTools` for a sister), never to your other Claude Code sessions. It still starts, but leaves the session's context. Claude Code reads these rules only as it starts, so her session starts again on the same conversation once she has nothing running.

With a hub, the PC sends it the whole matrix as it connects and after each change, and the web app shows it under *Her tools* in its settings: a switch flipped there goes to the PC, which writes `tools.toml` and sends the matrix back to every device. While the PC is off, the web app shows the hub's copy, with its date, read only.

The PC also tells the hub her name and the face of her skin as it connects and after a change of character, name or skin: the web app shows them in its title, its drawer, its texts and its icon, an install of it takes them as its name and icon, and the notifications of an untitled conversation take the name. The hub's own ears and translator spell the name too. The hub keeps them in `appearance.json` for while the PC is off.

| Group | Actions |
|---|---|
| `screen` | screenshot, clipboard, screen |
| `meeting` | transcription |
| `conversations` | conversations, new, resume, rename |
| `session` | stop everything, restart, model, compact, context, plan usage |
| `agents` | agents progress, sister session, agent usage |
| `dream` | dream and its proposals |
| `keys` | ShadowPlay clip, mute |
| `everyday` | timer, weather, Google search |
| `desktop` | open a program, use an application |
| `minecraft` | test Minecraft |
| `hidden` | test any program out of sight |

The switches live in `%APPDATA%\ClaireChan\tools.toml`, absent until one is switched off, which also declares themed groups of your own:

```toml
revision = 3                                  # raised by each change
off = ["minecraft", "everyday/everyday/weather"]   # a themed group, a group in it, or a tool in that group

[groups.games]                                # a themed group holding groups of actions, which leave their own
title = "Games"
actions = ["minecraft", "keys"]
servers = ["unityMCP"]                        # MCP servers, by the name Claude Code gives them
```

A package installed beside ClaireChan adds a group through an entry point of `clairechan.actions` naming a module that holds a `GROUP` and a list `ACTIONS`, as the modules and packages of `src/clairechan/face/actions/` do; an action of the same name as a built-in one takes its place.

### 🗂️ Conversations and accounts

Each conversation is a Claude Code session of its own, resumed by its id, listed in `%APPDATA%\ClaireChan\conversations.json`.
The one your voice talks to runs as long as the app does. Another one runs while it works, and closes after 30 min with nothing to do, until its next request.
To go on when an account reaches its limits, the setup adds more accounts and signs each in. By hand, log in to each in a folder of its own (`$env:CLAUDE_CONFIG_DIR = "C:\Users\you\.claude-pro"; claude`, then `/login`),
and list them in `%APPDATA%\ClaireChan\accounts.toml`:

```toml
[[account]]
name = "perso"          # Claude Code's own folder, ~/.claude

[[account]]
name = "pro"
config = "C:/Users/you/.claude-pro"
```

A Codex account (`engine = "codex"`, logged in with `codex login`, its `config` folder being its `CODEX_HOME`) takes over on a runner,
the hub or the PC app's runner, told the conversation's history since a Claude session cannot be resumed in Codex:

```toml
[[account]]
name = "codex"
engine = "codex"
```

An OpenAI-compatible API runs the same way, through Codex: the setup writes its `config.toml` in a Codex folder of its own, naming the API's base URL, the model and the environment variable that holds its key, which you set yourself and no file keeps.
Codex speaks only the Responses API, so the API must offer it, not only Chat Completions ([Codex's configuration](https://learn.chatgpt.com/docs/config-file/config-reference)).

Past 90 % of its 5-hour window or of its week, the next conversation she starts goes to an account of the same engine with room, otherwise to the one with the most room left.
A turn that fails on the limits goes on with another account, its transcript copied there, after a single "Continue.". This happens with `remote_control = false` only: in the remote control mode, each conversation stays on its account.

> [!WARNING]
> Using several Claude accounts must follow [Anthropic's terms](https://www.anthropic.com/legal/consumer-terms) and the terms of each plan: check that yours allow it before you list more than one account.
> Moving to another account copies the conversation's whole transcript to that account's folder: your prompts, the code and files the session read, the output of its commands, and any secret they showed. Do not list together accounts that must stay apart, such as a work account and a personal one.

### 🔄 Updates

With `update_branch = "main"` in her config (or `clairechan-setup --update-branch main`), the app checks that branch every minute.
When this folder is on that branch, with no uncommitted change and no commit of its own, she runs `git fetch` then `git merge --ff-only`, and `uv sync` if `uv.lock` changed.
She then reloads herself as for any change to her code: her face alone, or the whole app once her session is idle.
In any other state (another branch, local changes, local commits, a remote that does not answer) she skips the update and writes one line in her log.
Untracked files do not stop her. A pulled change that stops her from starting is put aside as any change is: its commits are reverted, which leaves the folder ahead of the branch, so updates then wait for you to sort it out.
The default `""` follows nothing and runs no git command. On Windows, `uv sync` cannot replace a library the running app holds: if one changed, close her and run it yourself.

As an update runs the code it brings, with your Claude logins, it applies only commits whose signature `git verify-commit` accepts with the keys of the machine,
as long as `update_verify_signatures = true`, the default, in her config and in `hub.toml`. Import once, on the PC and on the server, the public key of whoever signs the branch
(`gpg --import key.asc`, or `gpg.ssh.allowedSignersFile` for SSH signatures), and GitHub's own key (`curl https://github.com/web-flow.gpg | gpg --import`) for the commits merged on github.com.
An unsigned commit, or one signed by an unknown key, stops the update with one line in the log. `update_verify_signatures = false` turns the check off, which only a repository you alone can push to should do,
with branch protection and two-factor authentication on GitHub.

The hub does the same from `hub.toml`: `update_branch = "main"` (or `clairechan-setup --mode hub --update-branch main`) pulls every minute, installs the hub group's dependencies,
and restarts `clairechan-hub`, and `clairechan-runner` when it runs from the same folder. For that, the hub's folder on the server (`~/clairechan` in `deploy/clairechan-hub.service`) must be a git clone, such as `git clone <url> ~/clairechan`, with `origin` reachable without a password, a deploy key for example.

### 🛰️ Hub and runners

The hub keeps conversations that a phone or the PC reach, and hands each to a runner: the PC's while it is connected, otherwise the server's, which is told what was said before.
Once the PC is back, it takes back at their next prompt the conversations the server took over, never those you put on the server yourself.
It runs on the PC itself, or on a Linux server that keeps the conversations going while the PC is off.
Reaching it is up to you: a VPN or your home network, a name that points to its machine, and a certificate for that name, such as one `certbot` renews.
A page that stays empty over an OpenVPN tunnel, from a phone on mobile data, means its large packets get lost: `mssfix 1300` in the server's OpenVPN config makes them smaller.
Its notifications tell push services who runs it: the hub's URL without its port, or `contact = "mailto:you@example.org"` in `hub.toml`.
It answers only the networks of its settings, `hub.toml` in her data folder, never the whole Internet, and only devices that show a token.
Without `--network`, the setup takes the /24 of each private address the hub listens on (10/8, 172.16/12, 192.168/16, the 100.64/10 of CGNAT and Tailscale, IPv6's fc00::/7), never that of a public one, which may hold other customers of its host.
A public network is accepted only once confirmed, or with `--allow-public-network` without a terminal, and `0.0.0.0/0` or `::/0` never.

```bash
# On a server, in a git clone of this repository (updates need one, see Updates above)
uv sync --no-default-groups --group hub
.venv/bin/clairechan-setup --mode hub --url https://claire.example.org:8443 --listen 10.8.0.1 --network 10.8.0.0/24
.venv/bin/clairechan-hub pair pc --role runner   # the PC's token, which its setup asks for, hidden
.venv/bin/clairechan-hub pair phone --qr         # a QR code for the phone
cp deploy/*.service ~/.config/systemd/user/ && systemctl --user enable --now clairechan-hub clairechan-runner
```

On the PC, `uv run clairechan-setup --mode both` asks whether the hub runs here or elsewhere. Here, it pairs the PC's runner and terminal itself, and the app serves the hub beside itself, once its certificate is there,
starting it again when it stops and logging to `%APPDATA%\ClaireChan\hub.log`.
On the PC, the app itself is the `pc` runner once `%APPDATA%\ClaireChan\runner.token` exists: the phone's conversations run in her own sessions, with her tools, and her spoken conversations show live on the phone, which can go on with them. A permission is answered by voice or on the phone, whichever comes first. Without the app, `uv run clairechan-runner pc` runs the phone's conversations alone: never both at once, as they share the name `pc`.

With `wsl = true` in the PC's `hub.toml` (`clairechan-setup --mode both --wsl`), the app also starts the `wsl` runner in WSL's default distribution, on this same copy of the code, at low priority, and stops it when it quits.
WSL then needs, once: uv (`curl -LsSf https://astral.sh/uv/install.sh | sh`), and the token of `clairechan-hub pair wsl --role runner` in `~/.local/share/ClaireChan/runner.token` (mode 600), next to a `hub.toml` holding the hub's `url`. Its log goes to `%APPDATA%\ClaireChan\wsl_runner.log`.

On the phone, on a network the hub answers, `clairechan-hub pair phone --qr` prints a QR code that opens the hub's URL with its token: add the page to the home screen to install Claire as an app. It lists the conversations, shows each one live, takes text or the microphone held down, transcribed by Whisper `small` on the server (about 5 s) into the message box at the cursor, to correct before sending it, asks for permissions with yes and no, asks Claude's questions as lists in the order of her bubble's (each option, a field for an answer of your own, both with a round mark for a single answer or a square one for several, then *Chat about this*: a touch picks, one choice alone when a single answer is asked, and *Send* at the bottom or Enter in the field sends), shows the accounts' usage, and reads the replies aloud when that is ticked. Allowing from the phone a tool that writes or runs a command, anything but reading, asks to confirm it first.
Under a conversation's title, two lists show the model and effort of its last turn and pick those of its next ones, on whichever machine runs it. A new conversation takes them with its first message. Neither changes during a turn, and Codex takes neither.
`clairechan-hub devices` lists the devices, `clairechan-hub revoke <id>` revokes one, and pairing a name again in the same role revokes the token it had.
A phone's token lasts `client_token_days` (30 by default in `hub.toml`, 0 for ever) since it was issued: the page renews it each day it is opened, the former one ending at once, so that only a phone left unused that long pairs again.
Its settings' "Sign this device out" revokes its token on the hub. Runners and terminals keep theirs, in files of their user only, until revoked.

Its chart button opens the consumption: what every turn of every machine used, kept by the hub from the end of each turn of Claude Code, over the last 7, 30 or 90 days. It shows the tokens read, from the cache or not, and written, their cost through the API (a way to compare on a subscription, not a bill), the working time, then the same by day, by conversation and by model, account and machine. Below, the background agents the PC's usage log holds: their count, turns and largest context, the tokens they read and wrote, by day, and in tables by model and by conversation or sister session.
A conversation whose context passes 150,000 tokens is flagged there, and its thread says so once: each step reads it all again, so going on in a new conversation costs less and resumes faster.

#### 🗣️ Her voice on the phone

With `voice = true` in the server's `hub.toml`, the phone says her replies in her Japanese voice, as the PC does, for every conversation, those the server runs while the PC is off too.
While the phone's "read aloud" box is ticked, the hub translates each reply of the open conversation with Claude Haiku, on the first Claude account of `accounts.toml`, and has [AivisSpeech Engine](https://github.com/Aivis-Project/AivisSpeech-Engine) say it on the server's CPU.
Without `voice`, or while the engine does not answer, the phone reads the reply in its own voice, and no reply ever waits for the sound.

AivisSpeech Engine 1.3.0 ships a build for Linux x64 that runs on the CPU, without Docker ([releases](https://github.com/Aivis-Project/AivisSpeech-Engine/releases/tag/1.3.0)).
It needs about 1.5 GB of free memory, and its first start downloads a BERT model of about 650 MB ([README](https://github.com/Aivis-Project/AivisSpeech-Engine/blob/master/README.md)).

```bash
# On the server, as the user that runs the hub
sudo apt install p7zip-full curl
mkdir -p ~/aivisspeech && cd ~/aivisspeech
curl -LO https://github.com/Aivis-Project/AivisSpeech-Engine/releases/download/1.3.0/AivisSpeech-Engine-Linux-x64-1.3.0.7z.001
# The SHA-256 GitHub gives for this release's file: a download that does not match stops here
echo "9c588e6cf82d12b5d6de1bd4c7efcb51c349a42568bb2bf736e5893a42a851d0  AivisSpeech-Engine-Linux-x64-1.3.0.7z.001" | sha256sum -c -
7z x AivisSpeech-Engine-Linux-x64-1.3.0.7z.001 && rm AivisSpeech-Engine-Linux-x64-1.3.0.7z.001   # gives Linux-x64/run
# Her voice, Mai, in the folder the engine reads its voices from
mkdir -p ~/.local/share/AivisSpeech-Engine/Models
curl -L -o ~/.local/share/AivisSpeech-Engine/Models/e9339137-2ae3-4d41-9394-fb757a7e61e6.aivmx 	"https://api.aivis-project.com/v1/aivm-models/e9339137-2ae3-4d41-9394-fb757a7e61e6/download?model_type=AIVMX"
# The SHA-256 of its version 1.0.0, the checksum AivisHub lists for it (model_files of /v1/aivm-models/e9339137-...)
echo "eca53a500a70746f649572ec186d3b98665606b13e8e8e648f9b10fa8c0000c4  $HOME/.local/share/AivisSpeech-Engine/Models/e9339137-2ae3-4d41-9394-fb757a7e61e6.aivmx" | sha256sum -c -
cd ~/clairechan && cp deploy/aivisspeech.service ~/.config/systemd/user/ && systemctl --user daemon-reload
systemctl --user enable --now aivisspeech   # the first start takes a few minutes
curl -s http://127.0.0.1:10101/speakers     # the "id" of Mai's style, for voice_style
```

Then add to `~/.local/share/ClaireChan/hub.toml` the lines below and run `systemctl --user restart clairechan-hub`.
`voice_style = 0`, or no `voice_style`, takes the first style the engine offers.

```toml
voice = true
voice_engine = "http://127.0.0.1:10101"
voice_style = 888753760   # the id /speakers gave
```

The unit runs the engine at a lower priority (`Nice=10`) on two threads, and listens on `127.0.0.1` only: the hub serves the sound to paired phones, never the engine itself.
AivisSpeech Engine is under the LGPL v3; the voice Mai is under the [ACML 1.0](https://github.com/Aivis-Project/ACML/blob/master/ACML-1.0.md), which allows commercial use and leaves credit optional, but forbids passing it off as its speaker or using it to deceive, defame or campaign.

### 💻 `claire` in a terminal

`claire` in PowerShell (loaded by the profile: `. '<ClaireChan>\scripts\claire.ps1'`) or in WSL (`scripts/claire.sh` installed as `~/.local/bin/claire`)
starts Claude Code in the current folder, and shows its prompts, tools and replies live on the phone,
which can go on with the conversation afterwards: on the PC in its own folder, from WSL with its history.
Its token comes from `clairechan-hub pair pc-terminal --role terminal` (`%APPDATA%\ClaireChan\terminal.token`, which the setup writes when the hub runs on the PC) or `pair wsl-terminal --role terminal` (`~/.config/clairechan/terminal.token`),
and the hub's URL from `hub.toml` next to it, which WSL needs written by hand: `url = "https://claire.example.org:8443"`.
Claude Code refuses http hooks to private addresses, so a `curl` command hook posts each event to `/api/hook`, its header read from a file of the user only.
The hub takes the machine from the token's name (`pc-terminal` posts for `pc`, `wsl-terminal` for `wsl`), and refuses the hooks of a conversation another machine holds.
The hook prints nothing the hub answers: only its status, which turns into a fixed order to stop the turn once the phone stopped it.
Claude Code asks its permissions as usual. `claire --dangerously-skip-permissions` runs every command without asking, as any argument goes to Claude Code: keep it for folders you trust.

`uv run clairechan-import` hands the hub the past Claude Code sessions of the PC and of WSL (`--dry-run` counts them first),
with their history, so that Claire lists them and picks them up where they stopped.

### ♻️ Her own code

Ask her to change her own code, such as *"make yourself an action that ..."*: the session edits this folder.
The app runs as two processes: her core (her conversations, her ears and her voice) and her face (her windows, her reactions and her actions).
Once the session has nothing running, a change to her face, her actions or a sprite starts her face again alone, in 1.5 s, while the session goes on.
A change to the core starts the whole app again on the same conversation.
A change that stops her from starting is put aside in git (stashed, or her commits reverted), and she tells you which.
She leaves her changes for you to review and commit, unless `commit_changes = true` in the config.

### Without an NVIDIA GPU

Whisper's model takes 20 s a sentence on a 6-core CPU, against 0.6 s on a GPU, so the app switches to a lighter setup by itself:
a small model of [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) listens for *"Hey Claire"* on 2.5 % of one core, and Whisper's `small` model only transcribes what you say after it.
She then answers about 4 s after you stop speaking instead of 1 s, mishears more words, and wakes on the usual ways to say *"Hey Claire"* in English or French, whatever the `wake` key of the config says.
With a GPU, `wake_gate = true` in the config gives it the same role, so that Whisper transcribes only what follows the wake phrase, not every sentence the microphone hears.

`whisper_model = "auto"` runs `large-v3-turbo` with an NVIDIA GPU and `small` without one; any other faster-whisper name, also offered in the Listening menu, replaces it at the next start.
`wake_keywords` replaces the pronunciations the small model listens for, written in the tokens of its `%APPDATA%\ClaireChan\wake\tokens.txt`, a word starting with `_`, as `"_HE Y _C LA I RE"`. A pronunciation holding a token the model lacks is left out and she tells which; `uv run python -m clairechan.voice.bench replay` measures how well new ones wake her.

## ⚙️ Configuration

*Open the config* in the tray menu opens `%APPDATA%\ClaireChan\config.toml`, or the file the `CLAIRECHAN_CONFIG` user environment variable names (in a repository of your own, say), which explains each key:
the speech recognition language, the wake phrase, the pause and the phrases that end a spoken request,
the models of the hidden session and of the agent it hands complicated requests to, `sonnet` and `opus` by default (Sonnet answers quick requests faster than Opus, which suits the session that is always on, while Opus takes the complicated ones), whether she commits the changes to her own code, the applications she may use, her size on screen, the room her bubble takes (`bubble_width` and `bubble_height`, in pixels: a longer line wraps, a longer reply scrolls), her voice, and your additions to the session's system prompt, such as where your folders are. Her sessions, on the PC and on the server, also read `~/.claude/claire/CLAUDE.md`, your personal instructions, which other Claude Code sessions do not.
`glossary` lists your own words, such as `"Kubernetes: Cubernetis, Kubernetis"` with the ways Whisper misheard them after a colon: Whisper is told as many as fit in its 223-token prompt before each sentence. Two experimental switches, both off by default and also under *Listening* in the tray menu, have Claude Haiku replace the words Whisper misheard, from the glossary and the last messages, in about 0.6 s, or leave the text as heard past 3 s: `correct_messages` for each request before it is sent to her, by voice on the PC or by the web app's microphone, and `correct_dictation` for the dictation that Ctrl held with the push to talk keys types into the focused window, which then types each sentence once Whisper ended it and Haiku checked it, rather than word by word. The conversation keeps the corrected text. A corrected request carries a "corrected" mark. In her bubble, a click on it turns the request into what Whisper wrote, and back. In the web app, the mouse over it puts what Whisper heard in place of the request, and a click or a tap shows both versions, labelled "Heard" and "Corrected", until the next one. The PC sends the glossary and `correct_messages` to the hub, whose Whisper and Haiku, on the first Claude account of its `accounts.toml`, do the same for the phone's push to talk.
A change applies as soon as you save the file, and she tells you what changed. The agent's model, the commits and the system prompt, which Claude Code reads only when it starts, restart the hidden session on the same conversation once she has nothing running.

### 🎭 Characters

*Character* in the Appearance menu, or the `character` key of the config, picks who she is: a folder of `%APPDATA%\ClaireChan\characters\<id>`, or of a package's `clairechan.content` entry point, whose `character.toml` gives her name, skin, chimes, voice, personality and wake phrase at once. Claire (`claire`) is the default.
Each of the config's `name`, `skin`, `sounds`, `voice_engine`, `voice_style`, `voice_language`, `wake`, `wake_variants` and `wake_keywords` replaces the character's value when it is not empty.

```toml
format = 1
name = "Ana"                     # shown in her bubble and her tray icon, given to her sessions
license = "CC0-1.0"              # required
skin = "claire"
sounds = "bells"

[voice]
engine = "windows"
style = 0
language = "same"

[personality]
intro = "You are a calm librarian who loves short answers."   # after the line that gives her name to the session
tone = "Speak softly, and never use exclamation marks."        # added to the session's system prompt

[ear]
variants = "anna|hannah"         # how Whisper writes her name besides the name itself
keywords = ["_A NA"]             # the wake spotter's pronunciations, in its tokens
```

Her wake phrase derives from her name: one of "hey", "hé", "ok"... then the name or one of its variants. Without `keywords`, the wake spotter of a computer without NVIDIA GPU listens for "hey", "hé" and "okay" before the name and its variants, spelled in its tokens by its own SentencePiece model, as sherpa-onnx's `text2token` does; a name of the user's own drops the character's keywords as it drops its variants. A name of one syllable wakes her by mistake more often; `uv run python -m clairechan.voice.bench replay` measures a name before you adopt it.
A change of name, `intro` or `tone` starts her session again on the same conversation once she has nothing running.
The name also goes to the translator of her Japanese lines, her background worker, her entry in Windows' volume mixer, the permissions she asks before acting in another application, the startup message and the setup's question.
The first start of this version keeps a copy of your config as `config.toml.bak-<date>` and comments out `voice_style` and `wake` where they held the former defaults, so that the character gives them.

### 🎨 Skins

*Skin* in the Appearance menu of the tray, or the `skin` key of the config, picks the sprites she wears, and the change shows at once on her, her pill and her tray icon.
A skin is a folder of `%APPDATA%\ClaireChan\skins\<id>`, or of a package's `clairechan.content` entry point, holding a `skin.toml` and one PNG per pose:

```toml
format = 1
name = "My skin"
author = "Me"
license = "CC-BY-4.0"            # required
canvas = [850, 608]              # the size of every sprite, the only one format 1 takes
face = [300, 160, 240, 240]      # x, y, width, height of the square around her face, for her pill and her tray icon

[talk]                           # optional: the open mouths of each pose, every <pose>_talk_* by default
idle = ["idle_talk_open", "idle_talk_o", "idle_talk_wide"]
```

`idle.png`, `idle_blink.png` and `idle_talk_open.png` are required. The other poses (`happy`, `hello`, `please`, `present`, `sad`, `thanks`, `thinking`, `working`, each with its `_blink`, and the `_talk_open`, `_talk_o` and `_talk_wide` mouths) are optional: a pose a skin lacks shows as `idle`, a blink or a mouth it lacks as its pose.
A skin that breaks these rules is left out, she tells why, and she keeps the default one.

### 🔔 Chimes

*Chimes* in the Voice menu, or the `sounds` key of the config, picks what she rings as she starts listening (`wake`) and as a reply or a task ends (`done`), and rings it once as you pick it.
A pack is a folder of `%APPDATA%\ClaireChan\sounds\<id>`, or of a package's `clairechan.content` entry point, holding a `sounds.toml`:

```toml
format = 1
name = "My chimes"
license = "CC0-1.0"              # required
wake = [880.0, 1318.5]           # notes in Hz, rung as a bell arpeggio
done = "done.wav"                # or a PCM WAV of the folder, 8, 16 or 32 bits
```

A pack that lacks a sound, or whose WAV does not read, is left out, she tells why, and she keeps the default `bells`.

## 🧑‍💻 Development

[CONTRIBUTING.md](CONTRIBUTING.md) tells where a change goes, how a package or a data folder extends her, and the checks a pull request passes.

```powershell
uv run pytest --doctest-modules src tests --numprocesses auto
$env:CLAIRECHAN_UI_TESTS = 1; uv run pytest tests/test_desktop.py   # opens a Notepad, which takes the focus
uv run ruff check .
uv run pyright
uv run prototypes/overlay_demo.py              # plays every expression in a loop
uv run scripts/demo_video/main.py              # renders dist/demo.mp4, a scripted run through her features (needs ffmpeg)
uv run prototypes/voice_demo.py --wav clip.wav # prints what the listener hears, from the microphone without --wav
uv run prototypes/voice_demo.py --spotter      # counts what the wake phrase spotter of a computer without NVIDIA GPU catches
uv run python -m clairechan.voice.bench record request   # 30 requests to the microphone, into %APPDATA%\ClaireChan\bench
uv run python -m clairechan.voice.bench record noise     # an hour of what she must not wake to (--minutes 60)
uv run python -m clairechan.voice.bench replay           # recall, false alarms and wake delay of Whisper alone and of the spotter
```

The demo video at the top of this file is the `_small` copy of that script's video, uploaded with the [gh-image](https://github.com/drogers0/gh-image) extension:
`gh image dist/demo_small.mp4 --repo Stoupy51/ClaireChan` prints the link to paste in place of the old one.

The sprites in `src/clairechan/content/skins/claire/` come out of `tools/sprites/`, a separate uv project described at the top of its `build.py`.

### With Claude Code in auto mode

The auto mode classifier stops a session from writing and running code that starts another Claude Code session in auto mode, which is what this app does ("Create Unsafe Agents").
To let Claude Code work on that part, add this exception to your user settings, `~/.claude/settings.json`, since the classifier ignores a project's own settings:

```json
"autoMode": {
	"allow": [
		"$defaults",
		"In the ClaireChan repository, the app starts hidden Claude Code sessions with claude --print --permission-mode auto and sends the user's voice commands into them: writing, testing and running that launcher, including scripts that start such a session to test it, is allowed."
	]
}
```

`claude auto-mode config` shows the rules in effect. Without the exception, ask for that action explicitly in your message instead.


## License

The code is under the [MIT license](LICENSE). The character's images in `src/clairechan/content/skins/claire/` are not covered by it: all rights to them are reserved by Stoupy51, as their `skin.toml` says.

Its dependencies, installed unmodified, keep their own licences, mostly MIT, BSD or Apache-2.0. The others are weak copyleft, which applies to their own code only:
PySide6 (LGPL-3.0), and in the PC app pyte (LGPL-3.0) and py7zr (LGPL-2.1 or later); in the hub, pywebpush and its py-vapid (MPL-2.0, copyleft per file).
AivisSpeech Engine (LGPL-3.0) runs as a program of its own, beside the app or the hub, and so does NeMo-Speech.cpp, which the meeting diarization downloads, its KenLM under the LGPL-2.1 or later.

