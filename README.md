
# 🎙️ ClaireChan

<div align="center">

*Say "Hey Claire": Claire pops up on your screen while hidden Claude Code conversations, running on your Claude subscription, do the work.*

</div>

https://github.com/user-attachments/assets/362c7b06-fcf6-4984-8b7d-4766ba969d6c

> [!NOTE]
> Work in progress: the roadmap is in [PLAN.md](PLAN.md), in French.

## ✨ Features

- 🎙️ **Voice**: say *"Hey Claire, ..."* and Whisper transcribes you on your own GPU, or on the CPU after a wake phrase spotter.
- 🗂️ **Conversations**: start, name and resume several conversations by voice, which run side by side, and go on with another Claude account when one reaches its limits.
- ✅ **Permissions by voice**: answer her permission requests with *"yes"* or *"no"*, without touching the keyboard.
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

The setup installs the dependencies, downloads Whisper (1.6 GB, or 0.5 GB without an NVIDIA GPU) and runs it once, downloads the wake phrase spotter (18 MB),
then downloads [AivisSpeech](https://aivis-project.com/), her voice (0.5 GB, unless `voice = false` in the config).
Then, only when needed, it opens Claude Code's sign-in page, and Claude Code itself in her folder, `%APPDATA%\ClaireChan\home`, so that you trust it:
pick *Yes, I trust this folder*, then type `/exit`. This dialog is Claude Code's safety check before it works in a folder, so the app never answers it for you.

Optional, once:

- Windows hides new tray icons behind the `^` arrow: drag Claire's next to the clock to keep it in sight.
- Turn on *Start with Windows* in her tray menu to start her at logon.

## ▶️ Usage

```powershell
uv run clairechan
```

The app starts in the background and keeps running until you quit it from her tray icon. Your conversations with her, which you start, name and switch between by voice, run side by side, and she starts on the one you last talked to.
By default (`remote_control = true` in her config), each is a Claude Code session with Remote Control (`claude --remote-control`) in a hidden terminal in her folder, named ClaireChan followed by the conversation's title in claude.ai's list and the Claude app, which notifies your phone when it waits for you. The app prints the link of the first one and your plan usage once ready. A session stays in claude.ai's list after you quit, and the app resumes it on its next start.
With `remote_control = false`, for a plan without Remote Control, each conversation is a headless Claude Code (`claude --print`) instead.
Say *"Hey Claire, ..."*: she shows up as soon as she hears it, shows the sentence she understood, then what the session does and its answer.
Or hold the push to talk keys, which "Push to talk" in her tray menu records, while you speak: she sends what you said when you release them. Windows hides the keyboard from her while a window run as administrator has the focus, as Genshin Impact's does: `scripts/key_relay/install.ps1`, run once from an elevated PowerShell, builds a small relay into Program Files that reads it for her, started elevated at each logon. It reads only the keys of her two shortcuts, at most four each, never what you type: run it again after recording other keys. It only reads the state of those few keys, injecting nothing and reading no other program's memory, yet an anti-cheat may still flag an elevated process that runs all the time: should a game complain, remove it from an elevated PowerShell with `Unregister-ScheduledTask 'ClaireChan key relay (admin)' -TaskPath '\ClaireChan\' -Confirm:$false; Stop-Process -Name key-relay; Remove-Item -Recurse "$env:ProgramFiles\ClaireChan"`. The close key, which "Close key" records, does what the cross of her bubble does from any window: she stops speaking, drops what she was listening to and steps aside.
Her own lines are in French when you speak French, in English otherwise.
A request said while she works is sent at once: Claude Code takes it at the next step of the running turn, which answers both. Only a permission she asks, a compaction you asked for, or in the remote control mode a question Claude Code shows on its terminal, holds it until it is settled.
Her Japanese voice says her replies and her permission requests: Claude Haiku translates each line, which takes a little of your plan's usage, and AivisSpeech says it on the CPU, about 4 s after the bubble shows.

You may pause while you speak: she sends your request after 15 s of silence, or as soon as you say *"done"* (or *"terminé"*, *"termine"*) as a sentence of its own after a pause, or end it with *"over"* (or *"c'est tout"*). *"Cancel"* said alone, or *"cancel prompt"* at the end, drops it. The bubble reminds you of the word.

- When she asks your permission, say *"yes"* or *"no"* as a sentence of its own. A request of another conversation names it, and waits until you answered the one she asks.
  With `remote_control = false`, answer within 10 s once her voice has said the request (once it shows when her voice is off): she takes no answer before, so that a word meant for the last request never answers the next one, and refuses the request after. In the remote control mode, a request nobody answers by voice within 60 s stays open in Claude Code: answer it on claude.ai or in the Claude app.
- A click on a link or a path in her bubble opens it. A click on her or on her pill opens the session of the conversation your voice talks to on claude.ai (lists your conversations with `remote_control = false`), and a long press on either drags it.
- Dropped on a second screen, she comes back there, and shows up on the main screen while it is unplugged.
- Her tray icon, with a left or a right click, or her pill with a right click, opens her menu: the session, your conversations, the context of the current one, your plan usage, her voice's volume (zero also stops her voice's processes once the menu closes), the frame rate of her windows (from the screen's own refresh rate to unlimited), the config, the log, the start with Windows, and quitting.

### 🧰 Actions

A request that is exactly one of the phrases below is done by the app itself, at once and without the session. Any other wording goes to the session, which has the same actions as tools (`mcp__clairechan__*`) and calls them itself.

| Action | Say | Does |
|---|---|---|
| Screenshot | *"take a screenshot of screen 2"*, *"capture l'écran 2"* | Saves the screen (1 to 3, the first by default) in `Pictures\Screenshots` |
| Clipboard | *"read my clipboard"*, *"lis mon presse-papier"* | Shows what you copied: text, file paths, or a picture saved in `%APPDATA%\ClaireChan\captures`. The session can also put text in it for you to paste |
| Start a transcription | *"transcribe the meeting"*, *"transcris la réunion"* | Writes everything the PC plays and your microphone hears into `Documents\Transcriptions`, one timed line per sentence, from the Windows default devices or those `meeting_microphones` and `meeting_speakers` name in the config |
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
| Child session | (tool only) | Starts a `claude --bg` session the user reads in their Code list on claude.ai, and tells the session when it has finished. Never stop it with `claude stop`, which removes it from the list |
| Agent usage | *"usage des agents"*, *"agent costs"* | What the background agents used over the last day, or over the last N days when asked (*"agent usage over the last week"*), in all and by model: turns, largest context, tokens read from the cache, written to it, uncached and output. Each agent that stops adds a line to `usage.jsonl` next to the config |
| Dream | *"lance le rêve"*, *"start the dream"* | Starts a child session that reads what every Claude Code session did since the last dream and proposes changes to the shared memory, `~/.claude/memory`, as commits on a branch `dream` of its repository. Its `rapport.md` is in `%APPDATA%\ClaireChan\dream`, a folder to list in `trusted_folders` |
| Dream proposals | *"montre les propositions"*, *"applique la proposition 2"*, *"refuse la proposition 2, parce que ..."* | Lists the proposals with their diff, carries one into the memory and pushes it, or refuses one with a reason the next dream reads. Nothing reaches the memory without your word |
| Plan usage | *"my usage"*, *"mon usage"*, or the tray menu | Share of the 5-hour window and of the week used, as `/usage` reports it |
| Timer | *"set a timer for 10 minutes"*, *"mets un minuteur de 5 min"* | Rings with a chime and a message once the time is up |
| Weather | *"what's the weather in Lyon"*, *"quel temps fait-il"* | The weather now and for the day, in the city you name |
| Mute | *"mute"*, *"coupe le son"* | Mutes the PC's sound, or unmutes it |
| Open a program | Any request, through the session (`launch_program` tool) | Opens the program whose Start menu shortcut matches the name |
| Use an application | Any request, through the session (`list_windows`, `read_window`, `look_window`, `press`, `fill` tools) | Reads the windows of the applications of the `apps` config key, and presses or fills what they show in those set to `"act"`, after asking you, again every 10 min and each time for a button that sends, pays, deletes or logs in. *"Tu peux agir dans Firefox"* lets her act for 10 min in a program set to `"read"`. She never takes the focus from a game |
| ShadowPlay clip | *"clip that"*, *"enregistre ça"* | Presses Alt+F10 |
| Test Minecraft | Any request, through the session (`minecraft_*` tools) | Starts a Minecraft 26.3 test client of its own (`tools/minecraft/`, never your game), up to three at once for sessions testing in parallel, on a hidden desktop at idle priority so it never takes your focus or cursor, joins a server, runs commands, reads the chat, holds keys, clicks in screens and takes screenshots |

### 🗂️ Conversations and accounts

Each conversation is a Claude Code session of its own, resumed by its id, listed in `%APPDATA%\ClaireChan\conversations.json`.
The one your voice talks to runs as long as the app does. Another one runs while it works, and closes after 30 min with nothing to do, until its next request.
To go on when an account reaches its limits, log in to more accounts, each in a folder of its own (`$env:CLAUDE_CONFIG_DIR = "C:\Users\you\.claude-pro"; claude`, then `/login`),
and list them in `%APPDATA%\ClaireChan\accounts.toml`:

```toml
[[account]]
name = "perso"          # Claude Code's own folder, ~/.claude

[[account]]
name = "pro"
config = "C:/Users/you/.claude-pro"
```

Past 90 % of its 5-hour window or of its week, the next conversation she starts goes to the account with the most room left.
A turn that fails on the limits goes on with another account, its transcript copied there, after a single "Continue.". This happens with `remote_control = false` only: in the remote control mode, each conversation stays on its account.

> [!WARNING]
> Using several Claude accounts must follow [Anthropic's terms](https://www.anthropic.com/legal/consumer-terms) and the terms of each plan: check that yours allow it before you list more than one account.
> Moving to another account copies the conversation's whole transcript to that account's folder: your prompts, the code and files the session read, the output of its commands, and any secret they showed. Do not list together accounts that must stay apart, such as a work account and a personal one.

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
With a GPU, `wake_gate = true` in the config gives it the same role, so that Whisper no longer transcribes every sentence the microphone hears.

## ⚙️ Configuration

*Open the config* in the tray menu opens `%APPDATA%\ClaireChan\config.toml`, which explains each key:
the speech recognition language, the wake phrase, the pause and the phrases that end a spoken request,
the models of the hidden session (Sonnet) and of the agent it hands complicated requests to (Opus), whether she commits the changes to her own code, the applications she may use, her size on screen, her voice, and your additions to the session's system prompt, such as where your folders are. Her sessions also read `~/.claude/claire/CLAUDE.md`, your personal instructions, which other Claude Code sessions do not.
A change applies as soon as you save the file, and she tells you what changed. The agent's model, the commits and the system prompt, which Claude Code reads only when it starts, restart the hidden session on the same conversation once she has nothing running.

## 🧑‍💻 Development

```powershell
uv run pytest --doctest-modules src tests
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

The sprites in `assets/claude/` come out of `tools/sprites/`, a separate uv project described in [PLAN.md](PLAN.md#sprites).

### With Claude Code in auto mode

The auto mode classifier stops a session from writing and running code that starts another Claude Code session in auto mode, which is what this app does ("Create Unsafe Agents").
To let Claude Code work on that part, add this exception to your user settings, `~/.claude/settings.json`, since the classifier ignores a project's own settings:

```json
"autoMode": {
	"allow": [
		"$defaults",
		"In the ClaireChan repository, the app starts hidden Claude Code sessions with claude --remote-control or claude --print, with --permission-mode auto, and sends the user's voice commands into them: writing, testing and running that launcher, including scripts that start such a session to test it, is allowed."
	]
}
```

`claude auto-mode config` shows the rules in effect. Without the exception, ask for that action explicitly in your message instead.


## License

The code is under the [MIT license](LICENSE). The character's images in `assets/` come from a third-party video and are not covered by it.

