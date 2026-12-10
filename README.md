
<div align="center">

# 🎙️ ClaireChan

**Never out of reach of your Claude.**

A voice and a face for Claude Code on Windows, on your own Claude subscription.

</div>

https://github.com/user-attachments/assets/aa96f23f-de15-49b6-aca3-930d36a95323

- 🗣️ **Say it from anywhere.** *"Hey Claire, fix the export bug."* Whisper hears you on your own GPU, a hidden Claude Code session does the work, and she asks before anything risky: answer *"yes"* from across the room.
- 📱 **Run five jobs. Follow them anywhere.** Conversations and sister sessions run side by side, and a hub on your own network puts them on your phone, permissions included.
- 🧠 **Correct her once.** Her sessions share one memory, and her dream turns your corrections into rules you keep or drop.

## 🚀 Quick start

You need Windows 10 or 11, a microphone, [uv](https://docs.astral.sh/uv/getting-started/installation/) and [Claude Code](https://code.claude.com/docs/en/setup) signed in to a Claude Pro or Max plan. An NVIDIA GPU makes her faster.

```powershell
git clone https://github.com/Stoupy51/ClaireChan
cd ClaireChan
uv run clairechan-setup
uv run clairechan
```

Then say *"Hey Claire, ..."*, or hold the push to talk keys. For your phone, run `uv run clairechan-setup --mode both`, then scan the QR code of `uv run clairechan-hub pair phone --qr`.

> [!NOTE]
> Work in progress: what is planned is in the [issues](https://github.com/Stoupy51/ClaireChan/issues).

## 📚 In detail

<details>
<summary><b>✨ Everything she does</b></summary>

- 🎙️ **Voice**: say *"Hey Claire, ..."* or hold a key, and Whisper transcribes you on your own GPU, or on the CPU behind a wake phrase spotter.
- 🗂️ **Conversations**: start, name and resume several conversations by voice, which run side by side, and go on with another Claude account when one reaches its limits.
- ✅ **Permissions by voice**: answer her permission requests and Claude's questions with *"yes"*, *"no"* or an option, without touching the keyboard.
- 🧵 **Background work**: long tasks go to an Opus agent while she waits as a small pill, and she tells you when they are done.
- 🌐 **Any language**: the session answers in the language you speak, and she says her replies aloud in Japanese, her bubble being their subtitles.
- 📱 **Phone and browser**: a hub and its web app follow and drive her conversations from another device, and a `claire` command of your terminals shows theirs there too.
- 🖥️ **Actions on the computer**: screenshots, meeting transcripts, timers, weather, programs, other apps' windows and ShadowPlay clips, see [Actions](#-actions).
- ⛏️ **Test clients**: a Minecraft client of its own, and any program on a hidden desktop, which the session drives without taking your screen.
- ♻️ **She changes her own code**: ask for a new action and she writes it, restarts her face on it without losing the conversation, and puts a change that breaks her aside in git.

</details>

<details>
<summary><b>🔧 Requirements and installation</b>: setup modes, GPU, Remote Control, hub, server, runners</summary>

## 📋 Requirements

- **The app**: Windows 10 or 11 and a microphone.
- **A hub or a runner**: Windows, WSL or Linux. A hub that serves your devices needs a name that points to its machine, a certificate for that name, and a private network or a VPN.
- [uv](https://docs.astral.sh/uv/getting-started/installation/), which installs Python 3.14 by itself.
- [Claude Code](https://code.claude.com/docs/en/setup), signed in with a Claude Pro or Max subscription, or the plan of your organization. See [Remote Control or not](#remote-control-or-not).
- Preferably an NVIDIA GPU with the CUDA 12 runtime, which the [CUDA Toolkit 12](https://developer.nvidia.com/cuda-downloads) installs, for Whisper. See [With or without an NVIDIA GPU](#with-or-without-an-nvidia-gpu).

## 🔧 Installation

Choose what runs where, then follow its part. The setup can be run again at any time to change its answers, and loses nothing.

| I want | Mode | Go to |
| --- | --- | --- |
| Her on this PC alone, nothing reachable from elsewhere | `app` | [The Windows app](#the-windows-app) |
| Her on this PC, and a web app for my phone, with the hub here or on a server | `both` | [The app with a hub](#the-app-with-a-hub) |
| A hub alone, on a Linux server | `hub` | [The hub alone on a server](#the-hub-alone-on-a-server) |
| Conversations that run on another machine | | [Runners](#runners) |

### The Windows app

```powershell
git clone https://github.com/Stoupy51/ClaireChan
cd ClaireChan
uv run clairechan-setup
```

Most dependencies are in uv's dependency groups, not in the package's own: `pc` (her ears, her voice, the windows), `hub` and `dev`.
`uv run` and `uv sync` install the three, while `pip install .` installs only what starts none of the programs: install with uv.

The setup asks a mode first, then what the mode needs:

- **Remote Control**, on by default: see [Remote Control or not](#remote-control-or-not).
- **The Claude Desktop app**: whether she may write in its conversations. Desktop has neither an API nor a sync, so she fills and sends its prompt through its window, asking before each send.
- **Her voice**: her replies said aloud in Japanese on the PC.
- **How you speak to her**: the wake phrase and the push to talk keys, or the keys alone (`wake_phrase = false`).
- **Updates**: whether she follows a git branch, such as `main`, see [Updates](#-updates).
- **Her accounts**, asked with Remote Control off: more Claude accounts or an OpenAI-compatible API, see [Conversations and accounts](#%EF%B8%8F-conversations-and-accounts).

Then it prepares what she needs:

1. It downloads Whisper (1.6 GB, or 0.5 GB without an NVIDIA GPU) and runs it once.
2. It downloads the wake phrase spotter (18 MB).
3. It downloads [AivisSpeech](https://aivis-project.com/), her voice (0.5 GB), unless `voice = false` in her config.
4. When Claude Code is not signed in, it opens its sign-in page.
5. When Claude Code does not trust her folder yet, it opens Claude Code in `%APPDATA%\ClaireChan\home`: pick *Yes, I trust this folder*, then type `/exit`. This dialog is Claude Code's own safety check, so the app never answers it for you.

Then start her with `uv run clairechan`. Optionally, drag her tray icon next to the clock, as Windows hides new ones behind the `^` arrow, and turn on *Start with Windows* in her tray menu.

### With or without an NVIDIA GPU

The setup and the app choose by themselves.
With a GPU, Whisper's `large-v3-turbo` transcribes every sentence in about 0.6 s and she wakes on the regex of her wake phrase.
Without one, that model takes 20 s a sentence on a 6-core CPU, so the app switches to a lighter setup.
A small model of [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) listens for *"Hey Claire"* on 2.5 % of one core, and Whisper's `small` model only transcribes what you say after it.
She then answers about 4 s after you stop speaking instead of 1 s, mishears more words, and wakes on the usual ways to say *"Hey Claire"* in English or French, whatever `wake` says.
With a GPU, `wake_gate = true` gives the spotter the same role, so that Whisper transcribes only what follows the wake phrase.
Left off, the log notes "Wake phrase spotted" each time the spotter would have woken her, to compare with the "Woken" lines.

`whisper_model = "auto"` runs `large-v3-turbo` with a GPU and `small` without one.
Any other faster-whisper name, also offered in the Listening menu, replaces it at the next start.
`wake_keywords` replaces the pronunciations the spotter listens for, written in the tokens of `%APPDATA%\ClaireChan\wake\tokens.txt`, a word starting with `_`, as `"_HE Y _C LA I RE"`.
`uv run python -m clairechan.voice.bench replay` measures how well new ones wake her: `record request` and `record noise` first record 30 requests and an hour of what she must not wake to.

### Remote Control or not

`remote_control = true` is the default, and the setup's first question about her sessions.
Each conversation is then an interactive `claude --remote-control` in a hidden terminal, named *ClaireChan* followed by its title in claude.ai and the Claude app, which follow it and notify your phone when it waits for you.
The app prints the link of the first one once ready. A session stays in claude.ai's list after you quit, and the app resumes it on its next start.

`remote_control = false` is for a plan without Remote Control, such as some business and enterprise ones.
Each conversation is then a headless `claude --print` in stream-json, whose permission requests she answers on its own pipes.
`uv run clairechan-setup --no-remote-control` sets it. The key is read when she starts.

The hub works with either, and the two modes ask permissions in the same way, by voice. In the Remote Control mode without a hub, a request nobody answered is handed to Claude Code's own dialog.

### The app with a hub

The hub keeps every conversation, serves the web app, and gives each conversation to a runner: the PC while it is on, else the server.
A runner always connects out to the hub, so the PC opens no port.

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

Run `uv run clairechan-setup --mode both`. It asks whether the hub runs on this PC or elsewhere.

- **Here**: it asks the addresses the hub listens on, the networks it answers, and the folder of its certificate, `fullchain.pem` and `privkey.pem` for the name of the URL you give. It pairs the PC's runner and its terminal itself.
  The app then serves the hub beside itself once the certificate is there, starts it again when it stops, and logs to `%APPDATA%\ClaireChan\hub.log`.
- **Elsewhere**: it asks the hub's URL and the token that `clairechan-hub pair pc --role runner` prints on the hub's machine, hidden as you paste it.

Then `uv run clairechan-hub pair phone --qr` shows a QR code for the phone, see [The hub and the phone](#%EF%B8%8F-the-hub-and-the-phone).

The hub answers only the networks of its settings, `hub.toml` in her data folder, never the whole Internet, and only devices that show a token.
Without `--network`, the setup takes the /24 of each private address the hub listens on (10/8, 172.16/12, 192.168/16, the 100.64/10 of CGNAT and Tailscale, IPv6's fc00::/7), never that of a public one.
A public network is accepted only once confirmed, or with `--allow-public-network` without a terminal, and `0.0.0.0/0` or `::/0` never.
A page that stays empty over an OpenVPN tunnel, from a phone on mobile data, means its large packets get lost: `mssfix 1300` in the server's OpenVPN config makes them smaller.

On the PC, the app is itself the `pc` runner once `%APPDATA%\ClaireChan\runner.token` exists.
Her spoken conversations then show live on the phone, which can go on with them, and a permission is answered by voice or on the phone, whichever comes first.

### The hub alone on a server

On a Linux server, in a git clone of this repository (updates need one):

```bash
uv sync --no-default-groups --group hub
.venv/bin/clairechan-setup --mode hub --url https://claire.example.org:8443 --listen 10.8.0.1 --network 10.8.0.0/24
.venv/bin/clairechan-hub pair pc --role runner   # the PC's token, which its setup asks for, hidden
.venv/bin/clairechan-hub pair phone --qr         # a QR code for the phone
cp deploy/*.service ~/.config/systemd/user/ && systemctl --user enable --now clairechan-hub clairechan-runner
```

- `--url` is where your devices reach it, `--listen` an address it binds, `--network` a network it answers, `--tls` the folder of its certificate (`~/.local/share/clairechan/tls` by default).
- `--runner` has the server run conversations too, on its own Claude accounts, and pairs its `server` runner. The `clairechan-runner` unit then runs it.
- The units in `deploy/` run the hub, the server's runner, and an optional AivisSpeech Engine.
- A server nobody signs in to takes each Claude account through a token of `claude setup-token`, named by `token_file` in `accounts.toml`.
- On the PC, `uv run clairechan-setup --mode both` then asks for the hub's URL and the PC's token.

#### Her voice on the phone

With `voice = true` in the server's `hub.toml`, the phone says her replies in her Japanese voice, as the PC does, for every conversation, those the server runs while the PC is off too.
While the phone's "read aloud" box is ticked, the hub translates each reply of the open conversation with Claude Haiku, on the first Claude account of `accounts.toml`, and has [AivisSpeech Engine](https://github.com/Aivis-Project/AivisSpeech-Engine) say it on the server's CPU.
Without `voice`, or while the engine does not answer, the phone reads the reply in its own voice, and no reply ever waits for the sound.
With a hub served on the PC, `--phone-voice` of the setup asks the same for an engine on that machine.

AivisSpeech Engine 1.3.0 ships a build for Linux x64 that runs on the CPU, without Docker ([releases](https://github.com/Aivis-Project/AivisSpeech-Engine/releases/tag/1.3.0)).
It needs about 1.5 GB of free memory, and its first start downloads a BERT model of about 650 MB.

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

### Runners

A runner runs the conversations the hub gives its machine, each a headless Claude Code (`claude --print`), or a Codex session for an account of `engine = "codex"`.
It connects out to the hub over a WebSocket, with the token of `clairechan-hub pair <machine> --role runner`, kept in `runner.token` of its data folder or in `CLAIRECHAN_TOKEN`, and the URL of its `hub.toml`.
It needs no display.

| Where | How |
| --- | --- |
| The PC, with the app | Nothing to start: the app is the `pc` runner once `runner.token` exists. |
| The PC, without the app | `uv run clairechan-runner pc`. Never together with the app, as both are named `pc`. |
| WSL, beside the app | `wsl = true` in the PC's `hub.toml`, or `clairechan-setup --mode both --wsl`. The app then starts the `wsl` runner in WSL's default distribution, on this same copy of the code, at low priority, and stops it when it quits. |
| A Linux server | `clairechan-setup --mode hub --runner`, and the `clairechan-runner` unit of `deploy/`, or `clairechan-runner server`. |

WSL needs, once:

1. uv: `curl -LsSf https://astral.sh/uv/install.sh | sh`.
2. The token of `clairechan-hub pair wsl --role runner` in `~/.local/share/ClaireChan/runner.token`, with mode 600.
3. A `hub.toml` next to it holding the hub's `url`.

The WSL runner logs to `%APPDATA%\ClaireChan\wsl_runner.log`.

### Without questions

An agent or a script runs the setup from its flags, which keep what they do not name as it is: `uv run clairechan-setup --mode app --no-remote-control`, `--mode both --url https://claire.example.org:8443`.
The others are `--listen`, `--network`, `--allow-public-network`, `--tls`, `--wsl`, `--runner`, `--phone-voice`, `--claude-desktop`, `--voice`, `--wake-phrase`, `--remote-control` and `--update-branch`.
A hub mode needs `--url` until one is set.
A hub served here goes on being served under a new `--url` on the same host, while a `--url` on another host without `--listen` means the hub now runs on that host.
Going back to `app` puts the hub's settings aside in `%APPDATA%\ClaireChan\hub.off.toml`, and the next `--mode both` takes them again with the tokens.
Each token has a record beside it, such as `runner.token.toml`, of the hub and the device it was issued for: once either changes, the setup pairs this machine again when it serves the hub, else drops the token and asks for a new one.

</details>

<details>
<summary><b>🗣️ Running and talking to her</b>: wake phrase, push to talk, dictation, permissions, questions, her voice</summary>

## ▶️ Running her

```powershell
uv run clairechan
```

The app starts in the background and keeps running until you quit it from her tray icon.
She then says goodbye and stays on screen until the app has quit, which takes up to 3 minutes when she first compacts a long conversation.
She starts on the conversation you last talked to.
A request said while she works is sent at once: Claude Code takes it at the next step of the running turn, which answers both.
Only a permission she asks, a compaction you asked for, or in the Remote Control mode a question Claude Code shows on its terminal, holds it until it is settled.

Her own lines are in French when you speak French, in English otherwise.

## 🗣️ Talking to her

Say *"Hey Claire, ..."*: she shows up as soon as she hears it, shows the sentence she understood, then what the session does and its answer.
Or hold the push to talk keys, which "Push to talk" in her tray menu records, while you speak: she sends what you said when you release them.
Pressing them stops her voice.

You may pause while you speak: she sends your request after 15 s of silence, or as soon as you say *"done"* (or *"terminé"*) as a sentence of its own after a pause, or end it with *"over"* (or *"c'est tout"*).
*"Cancel"* said alone, or *"cancel prompt"* at the end, drops it. The bubble reminds you of the word.

- **Dictation**: held with Ctrl, the push to talk keys type what you say where the keyboard focus is (a chat, a search field) as you speak, a few words behind, instead of sending it, and she does not show up.
  A word is typed once two hearings agree on it, and nothing typed is erased or sends itself with Enter. It does not work when the keys themselves include Ctrl, nor in a window run as administrator.
- **Permissions**: when she asks your permission, say *"yes"* or *"no"* as a sentence of its own. A request of another conversation names it, and waits until you answered the one she asks.
  A request takes a spoken answer for `permission_voice_s` (15 s) once her voice has said it, so that a word meant for the last request never answers the next one. Then it stays open for the phone, a click on her, or Claude Code's own dialog.
  `permission_wait_s` bounds the wait: past it, the request is refused, or handed to Claude Code's dialog in the Remote Control mode, and the phone shows it expired.
- **Questions**: when Claude asks you a question, her bubble lists its options, then *Other* and *Chat about this*, marked ○ for a single choice and ☐ for several.
  Say an option's label or its place in the list, *"other"* and then your answer, or *"no"*: Claude then asks what you would like to clarify. Several questions come one after the other.
- **Her bubble and her**: a click on a link or a path in her bubble opens it. A click on her or on her pill opens the conversation your voice talks to on claude.ai, or lists the conversations with `remote_control = false`, as `click` in the config says (`conversations`, the agents' usage, or closing her).
  A long press on either drags it. Dropped on a second screen, she comes back there, and shows up on the main screen while it is unplugged. The close key, which "Close key" records, makes her step aside from any window.
- **Her menu**, with a left or a right click on her tray icon or a right click on her pill, has *Session*, *Appearance*, *Voice*, *Listening*, *Meetings*, *Controls*, *Agent*, *Tools* and *System*. Each setting is saved in the config at once; the regexes, `prompt`, `apps` and `trusted_folders` stay in the file.
- **Her voice**: Claude Haiku translates each line into Japanese, which takes a little of your plan's usage, and AivisSpeech says it on the CPU, about 4 s after the bubble shows.
  `voice_engine` picks another engine: `voicevox` (the [VOICEVOX](https://voicevox.hiroshiba.jp/) app, which you start), `windows` (the voice of Windows' speech settings), or one a package adds through `clairechan.voices`.
  `voice_language = "same"` has her say her lines as they are written, without Haiku.

A game that runs as administrator hides the keyboard from her. `scripts/key_relay/install.ps1`, run once from an elevated PowerShell, builds a small relay into Program Files that reads only the keys of her two shortcuts, at most four each, and runs elevated at each logon.
Run it again after recording other keys. An anti-cheat may still flag an elevated process that runs all the time: remove it with `Unregister-ScheduledTask 'ClaireChan key relay (admin)' -TaskPath '\ClaireChan\' -Confirm:$false; Stop-Process -Name key-relay; Remove-Item -Recurse "$env:ProgramFiles\ClaireChan"`.

</details>

<details>
<summary><b>🧰 Actions</b>: what she does on the computer, by voice or as tools, and the tool matrix</summary>

### 🧰 Actions

A request that is exactly one of the phrases below is done by the app itself, at once and without the session.
Any other wording goes to the session, which has the same actions as tools (`mcp__clairechan__*`) and calls them itself.

| Group | What it holds |
| --- | --- |
| `screen` | Screenshots, the clipboard, the screen she stands on |
| `meeting` | Transcription of a meeting |
| `conversations` | Listing, starting, switching and renaming conversations |
| `session` | Her own session: stop, restart, model, compact, context, plan usage |
| `agents` | Background agents, sister sessions and their usage |
| `dream` | The dream of the shared memory and its proposals |
| `keys` | ShadowPlay clip, mute |
| `everyday` | Timer, weather, Google search |
| `desktop` | Programs and the windows of other applications |
| `minecraft` | Test Minecraft clients |
| `hidden` | Programs on a hidden desktop |

| Action | Say | Does |
| --- | --- | --- |
| `screenshot` | *"take a screenshot of screen 2"*, *"capture l'écran 2"* | Saves the screen (1 to 3, the first by default) in `Pictures\Screenshots` |
| `clipboard_read` | *"read my clipboard"*, *"lis mon presse-papier"* | Shows what you copied: text, file paths, or a picture saved in `%APPDATA%\ClaireChan\captures` |
| `clipboard_write` | (tool only) | Puts text in your clipboard for you to paste |
| `move_to_screen` | *"va sur l'écran 2"*, *"move to screen 2"*, or *Next screen* in the tray menu | She stands in the bottom-right corner of that screen from then on |
| `meeting_start` | *"transcribe the meeting"*, *"transcris la réunion"* | Writes everything the PC plays and your microphone hears into `Documents\Transcriptions`, one timed line per sentence, from the Windows default devices or `meeting_microphones` and `meeting_speakers` |
| `meeting_stop` | *"stop the transcription"*, *"arrête la transcription"* | Closes that file. With `meeting_diarization = true`, as an experiment, a copy beside it names the speakers of the PC's lines, told apart by NVIDIA's [Nemotron 3 Diarization](https://huggingface.co/nvidia/Nemotron-3-Diarization) (OpenMDW 1.1, up to 8 voices) run on the CPU by NVIDIA's [NeMo-Speech.cpp](https://github.com/NVIDIA/NeMo-Speech.cpp) (Apache 2.0), both downloaded the first time (110 MB) |
| `conversations` | *"mes conversations"*, *"list the conversations"*, or the tray menu | Lists your conversations, newest first, the one your voice talks to marked |
| `new_conversation` | *"nouvelle conversation sur la météo"*, *"new conversation"* | Starts a conversation, which your voice talks to from then on. Without a title, it takes the first words of your first request |
| `switch_conversation` | *"reprends la conversation 2"*, *"passe sur la conversation des tests"* | Your voice talks to that conversation, picked by its number or its title, while the others go on. She tells you when one of them ends its turn |
| `rename_conversation` | *"renomme la conversation en refonte du menu"* | Renames the one your voice talks to |
| `stop_all` | *"stop everything"*, *"arrête tout"* | Drops the queued commands and stops the running request. With `remote_control = false` and no background agent, the session goes on. Otherwise the request and its agents are killed and the session starts again on the same conversation |
| `restart_app` | *"restart yourself"*, *"relance-toi"* | Quits and starts the whole app again on the same conversation |
| `model` | *"switch to Opus"*, *"passe en Sonnet"* | Types `/model` into the session once its current request is done |
| `compact` | *"compacte la conversation"* | Types `/compact` into the session once its current request is done |
| `context` | *"show me the context"*, *"le contexte"*, or the tray menu | How full the session's context window is, as `/context` reports it |
| `plan_usage` | *"my usage"*, *"mon usage"*, or the tray menu | Share of the 5-hour window and of the week used, as `/usage` reports it |
| `agent_progress` | *"il en est où ?"*, *"agent progress"* | What each background agent works on: running or finished, its age, its tool calls and the last one |
| `child_session` | (tool only) | Starts a `claude --bg` sister session you read in your Code list on claude.ai, and tells the session when it has finished. The web app shows it and sends it your messages, which the PC types into it with `claude attach`. Never stop it with `claude stop`, which removes it from the list |
| `agent_usage` | *"usage des agents"*, *"agent costs"* | What the background agents used over the last day, or the last N days, by model or by conversation: turns, largest context, tokens read from the cache, written to it, uncached and output. Each agent that stops adds a line to `usage.jsonl` next to the config |
| `dream` | *"lance le rêve"*, *"start the dream"* | Starts a sister session that reads what every Claude Code session did since the last dream and proposes changes to the shared memory, `~/.claude/memory`, as commits on a branch `dream`. Its `rapport.md` is in `%APPDATA%\ClaireChan\dream`, a folder to list in `trusted_folders` |
| `dream_digest`, `dream_propose`, `dream_done` | (tool only) | For the dream session only: it writes the digest of the sessions, records each proposal, and marks where the next dream starts |
| `dream_review` | *"montre les propositions"* | Lists the proposals with their diff |
| `dream_apply` | *"applique la proposition 2"* | Carries a proposal into the memory and pushes it. Nothing reaches the memory without your word |
| `dream_reject` | *"refuse la proposition 2, parce que ..."* | Refuses a proposal with a reason the next dream reads |
| `clip` | *"clip that"*, *"enregistre ça"* | Presses Alt+F10, ShadowPlay's instant replay |
| `mute` | *"mute"*, *"coupe le son"* | Mutes the PC's sound, or unmutes it |
| `timer` | *"set a timer for 10 minutes"*, *"mets un minuteur de 5 min"* | Rings with a chime and a message once the time is up |
| `weather` | *"what's the weather in Lyon"*, *"quel temps fait-il"* | The weather now and for the day, in the city you name |
| `google` | *"Google how to center a div"* (by voice only) | Searches the rest on Google, in the default browser |
| `allow_acting` | *"tu peux agir dans Firefox"* | Lets her act for 10 min in a program the `apps` key only lets her read |
| `launch_program` | (tool only) | Opens the program whose Start menu shortcut matches the name |
| `list_windows`, `read_window`, `look_window` | (tool only) | Lists the windows of the programs of the `apps` key, reads what a window shows as numbered elements, or draws it as a picture, without ever taking the focus |
| `press`, `fill` | (tool only) | Presses a button, or fills a field, in the programs set to `"act"`, after asking you, again every 10 min and each time for a button that sends, pays, deletes or logs in. She never takes the focus from a game |
| `minecraft_start`, `minecraft_quit` | (tool only) | Starts a Minecraft 26.3 test client of its own (`tools/minecraft/`, never your game) and closes it. Up to three run at once, for sessions testing in parallel, on a hidden desktop at idle priority so they never take your focus or cursor |
| `minecraft_connect`, `minecraft_disconnect` | (tool only) | Joins a server with a test client, or leaves it |
| `minecraft_state`, `minecraft_chat` | (tool only) | Read the screen, the position and the health of the player, and the chat |
| `minecraft_command`, `minecraft_hold`, `minecraft_look`, `minecraft_click` | (tool only) | Run a command, hold a key, turn the player, click in a screen |
| `minecraft_screenshot`, `minecraft_record_start`, `minecraft_record_stop` | (tool only) | Take a screenshot, or film MP4 videos |
| `hidden_screenshot` | (tool only) | Looks at a program the session started from its shell on a hidden desktop of its own, such as VS Code or a browser, so a test never takes your screen, focus or cursor |
| `hidden_click`, `hidden_type`, `hidden_key` | (tool only) | Click, type and press keys in that program, posted as window messages, which a classic menu bar and a game ignore. The sound and the clipboard stay shared with you |
| `hidden_quit` | (tool only) | Closes that program and everything it started |

#### Tool matrix

The *Tools* submenu of her tray menu switches the groups above on and off: a switch per themed group, then per group of actions in it, then a list of its tools.
A group switched off leaves her tools and her phrases at once, the session being told its tools changed; the switches below it are kept and apply again once it is back on.
*Her session* and *Conversations* never go off.

The MCP servers you added to Claude Code (a browser, the claude.ai connectors...) are in the matrix too, each with the tools a session of hers showed, in *Other* unless a themed group names them.
A server or a tool switched off is denied to her sessions, her sister sessions and the Remote Control mode by a rule of `permissions.deny` (`--disallowedTools` for a sister), never to your other Claude Code sessions.
Claude Code reads these rules only as it starts, so her session starts again on the same conversation once she has nothing running.

The switches live in `%APPDATA%\ClaireChan\tools.toml`, absent until one is switched off. It also declares themed groups of your own, as the docstring of `matrix.py` shows.

A package installed beside ClaireChan adds a group through an entry point, see [CONTRIBUTING.md](CONTRIBUTING.md).

</details>

<details>
<summary><b>🗂️ Conversations and accounts</b>: several Claude accounts, Codex, an OpenAI-compatible API</summary>

## 🗂️ Conversations and accounts

Each conversation is a Claude Code session of its own, resumed by its id, listed in `%APPDATA%\ClaireChan\conversations.json`.
The one your voice talks to runs as long as the app does. Another one runs while it works, and closes after 30 min with nothing to do, until its next request.

To go on when an account reaches its limits, `clairechan-setup` adds more accounts and signs each in.
By hand, log in to each in a folder of its own (`$env:CLAUDE_CONFIG_DIR = "C:\Users\you\.claude-pro"; claude`, then `/login`), and list them in `%APPDATA%\ClaireChan\accounts.toml`:

```toml
[[account]]
name = "perso"          # Claude Code's own folder, ~/.claude

[[account]]
name = "pro"
config = "C:/Users/you/.claude-pro"
```

A Codex account (`engine = "codex"`, logged in with `codex login`, its `config` folder being its `CODEX_HOME`) takes over on a runner, told the conversation's history since a Claude session cannot be resumed in Codex:

```toml
[[account]]
name = "codex"
engine = "codex"
```

An OpenAI-compatible API runs the same way, through Codex: the setup writes its `config.toml` in a Codex folder of its own, naming the API's base URL, the model and the environment variable that holds its key, which you set yourself and no file keeps.
Codex speaks only the Responses API, so the API must offer it, not only Chat Completions.

Past 90 % of its 5-hour window or of its week, the next conversation she starts goes to an account of the same engine with room, otherwise to the one with the most room left.
A turn that fails on the limits goes on with another account, its transcript copied there, after a single "Continue.". This happens with `remote_control = false` only: in the Remote Control mode, each conversation stays on its account.

> [!WARNING]
> Using several Claude accounts must follow [Anthropic's terms](https://www.anthropic.com/legal/consumer-terms) and the terms of each plan: check that yours allow it before you list more than one account.
> Moving to another account copies the conversation's whole transcript to that account's folder: your prompts, the code and files the session read, the output of its commands, and any secret they showed. Do not list together accounts that must stay apart, such as a work account and a personal one.

</details>

<details>
<summary><b>🛰️ The hub and the phone</b>: the web app, devices, notifications, <code>claire</code> in a terminal</summary>

## 🛰️ The hub and the phone

On a network the hub answers, `clairechan-hub pair phone --qr` prints a QR code that opens the hub's URL with its token, kept after the `#` and never sent to the server.
Add the page to the home screen to install Claire as an app. It:

- lists the conversations and shows each one live;
- takes text, or the microphone held down, transcribed by Whisper `small` on the server (about 5 s) into the message box, to correct before sending it;
- asks for permissions with yes and no, and Claude's questions as lists in the order of her bubble's. Allowing a tool that writes or runs a command asks to confirm first;
- shows the accounts' usage, and reads the replies aloud when that is ticked;
- shows the model and effort of a conversation's last turn and picks those of its next ones, on whichever machine runs it. Codex takes neither;
- accepts a file or a folder dropped from the PC's File Explorer: for a conversation on the PC, its absolute path goes into the message, which Claude reads in place. For one on the server, a file of up to 50 MB is sent to the hub and its path there put in, a folder being refused, to be zipped first.

Its chart button opens the consumption of every turn of every machine over the last 7, 30 or 90 days: tokens read, written, their cost through the API (a way to compare on a subscription, not a bill), working time, by day, conversation, model, account and machine, and the background agents the PC's usage log holds.
A conversation whose context passes 150,000 tokens is flagged there, and its thread says so once: each step reads it all again, so a new conversation costs less and resumes faster.

- **Devices**: `clairechan-hub devices` lists them and `clairechan-hub revoke <id>` revokes one. Pairing a name again in the same role revokes the token it had.
- **Tokens**: a phone's token lasts `client_token_days` (30 by default in `hub.toml`, 0 for ever) since it was issued or last renewed, which the page does each day it is opened. Its settings' "Sign this device out" revokes it. Runners and terminals keep theirs, in files of their user only, until revoked.
- **Notifications**: they tell push services who runs the hub, by its URL without its port or by `contact = "mailto:you@example.org"` in `hub.toml`.

When the PC is back, it takes back at their next prompt the conversations the server took over, never those you put on the server yourself.

### 💻 `claire` in a terminal

`claire` starts Claude Code in the current folder and shows its prompts, tools and replies live on the phone, which can go on with the conversation afterwards.
Claude Code asks its permissions as usual. `claire --dangerously-skip-permissions` runs every command without asking, as any argument goes to Claude Code: keep it for folders you trust.

- **PowerShell**: load `scripts/claire.ps1` from your profile, as `. '<ClaireChan>\scripts\claire.ps1'`. Its token, `clairechan-hub pair pc-terminal --role terminal`, is in `%APPDATA%\ClaireChan\terminal.token`, which the setup writes when the hub runs on the PC.
- **WSL**: install `scripts/claire.sh` as `~/.local/bin/claire`. Its token, `clairechan-hub pair wsl-terminal --role terminal`, goes in `~/.config/clairechan/terminal.token`, and the hub's URL as `url = "https://claire.example.org:8443"` in `~/.config/clairechan/hub.toml`.

Claude Code refuses http hooks to private addresses, so a `curl` command hook posts each event to `/api/hook`, its header read from a file of the user only.
The hub takes the machine from the token's name (`pc-terminal` posts for `pc`, `wsl-terminal` for `wsl`), and refuses the hooks of a conversation another machine holds.

`uv run clairechan-import` hands the hub the past Claude Code sessions of the PC and of WSL (`--dry-run` counts them first), with their history, so that Claire lists them and picks them up where they stopped.

</details>

<details>
<summary><b>🔄 Updates and her own code</b>: following a branch, signed commits, changes she makes to herself</summary>

## 🔄 Updates

With `update_branch = "main"` in her config (or `clairechan-setup --update-branch main`), the app checks that branch every minute.
When this folder is on that branch, with no uncommitted change and no commit of its own, she runs `git fetch` then `git merge --ff-only`, and `uv sync` if `uv.lock` changed.
She then reloads herself as for any change to her code: her face alone, or the whole app once her session is idle.
In any other state (another branch, local changes, local commits, a remote that does not answer) she skips the update and writes one line in her log.
Untracked files do not stop her. A pulled change that stops her from starting is put aside as any change is: its commits are reverted, which leaves the folder ahead of the branch, so updates then wait for you to sort it out.
The default `""` follows nothing and runs no git command. On Windows, `uv sync` cannot replace a library the running app holds: if one changed, close her and run it yourself.

As an update runs the code it brings, with your Claude logins, it applies only commits whose signature `git verify-commit` accepts with the keys of the machine, as long as `update_verify_signatures = true`, the default, in her config and in `hub.toml`.
Import once, on the PC and on the server, the public key of whoever signs the branch (`gpg --import key.asc`, or `gpg.ssh.allowedSignersFile` for SSH signatures), and GitHub's own key (`curl https://github.com/web-flow.gpg | gpg --import`) for the commits merged on github.com.
An unsigned commit, or one signed by an unknown key, stops the update with one line in the log.
`update_verify_signatures = false` turns the check off, which only a repository you alone can push to should do, with branch protection and two-factor authentication on GitHub.

The hub does the same from `hub.toml`: `update_branch = "main"` (or `clairechan-setup --mode hub --update-branch main`) pulls every minute, installs the hub group's dependencies, and restarts `clairechan-hub`, and `clairechan-runner` when it runs from the same folder.
For that, the hub's folder on the server (`~/clairechan` in `deploy/clairechan-hub.service`) must be a git clone, such as `git clone <url> ~/clairechan`, with `origin` reachable without a password, a deploy key for example.

## ♻️ Her own code

Ask her to change her own code, such as *"make yourself an action that ..."*: the session edits this folder.
The app runs as two processes: her core (her conversations, her ears and her voice) and her face (her windows, her reactions and her actions).
Once the session has nothing running, a change to her face, her actions or a sprite starts her face again alone, in 1.5 s, while the session goes on.
A change to the core starts the whole app again on the same conversation.
A change that stops her from starting is put aside in git (stashed, or her commits reverted), and she tells you which.
She leaves her changes for you to review and commit, unless `commit_changes = true` in the config.

</details>

<details>
<summary><b>⚙️ Configuration, characters and skins</b></summary>

## ⚙️ Configuration

*Open the config* in the tray menu opens `%APPDATA%\ClaireChan\config.toml`, or the file the `CLAIRECHAN_CONFIG` environment variable names, which explains each key.
A change applies as soon as you save the file, and she tells you what changed.
The agent's model, the commits and the system prompt, which Claude Code reads only when it starts, restart the hidden session on the same conversation once she has nothing running.

- **The models**: `model` is the hidden session's, `sonnet` by default, and `agent_model` the model of the agent it hands complicated requests to, `opus` by default. Sonnet answers quick requests faster, which suits the session that is always on. Opus takes the complicated ones.
- **Her ears**: the speech recognition language, the wake phrase, the pause and the phrases that end a spoken request.
- **Her place**: her size, and the room her bubble takes (`bubble_width` and `bubble_height`, in pixels: a longer line wraps, a longer reply scrolls).
- **What she may do**: `apps`, the applications she may use, and `commit_changes`.
- **What she is told**: `prompt` adds to the session's system prompt, such as where your folders are. Her sessions, on the PC and on the server, also read `~/.claude/claire/CLAUDE.md`, your personal instructions, which other Claude Code sessions do not.
- **Your words**: `glossary` lists your own words, such as `"Kubernetes: Cubernetis, Kubernetis"` with the ways Whisper misheard them after a colon: Whisper is told as many as fit in its 223-token prompt before each sentence.
- **Corrections**, two experimental switches, off by default and also under *Listening* in the tray menu: Claude Haiku replaces the words Whisper misheard, from the glossary and the last messages, in about 0.6 s, or leaves the text as heard past 3 s.
  `correct_messages` does it for each request before it is sent to her, by voice on the PC or by the web app's microphone, and `correct_dictation` for the dictation, which then types each sentence once Whisper ended it and Haiku checked it.
  The conversation keeps the corrected text, with a "corrected" mark. In her bubble, a click on it turns the request into what Whisper wrote, and back. In the web app, the mouse over it shows what Whisper heard, and a click or a tap shows both versions.
  The PC sends the glossary and `correct_messages` to the hub, whose Whisper and Haiku do the same for the phone's push to talk.

### 🎭 Characters, skins and chimes

Each is a data folder with a TOML manifest, which anyone can drop in without code: `%APPDATA%\ClaireChan\<kind>\<id>`, or a package's `clairechan.content` entry point.
Every manifest gives a `license`, which the menu shows. A folder that breaks its format is left out, and she tells why.
CONTRIBUTING.md says where each is searched, and the docstring at the top of each module gives its manifest in full.

- **Character**: *Character* in the Appearance menu, or the `character` key of the config, picks who she is (`character.toml`, read by `modules/characters.py`).
  It gives her name, skin, chimes, voice, personality and wake phrase at once. Claire (`claire`) is the default.
  Each of the config's `name`, `skin`, `sounds`, `voice_engine`, `voice_style`, `voice_language`, `wake`, `wake_variants` and `wake_keywords` replaces the character's value when it is not empty.
  Her wake phrase derives from her name: "hey", "hé" or "ok", then the name or one of its variants.
  A name of one syllable wakes her by mistake more often: `uv run python -m clairechan.voice.bench replay` measures a name before you adopt it.
  A change of name, `intro` or `tone` starts her session again on the same conversation once she has nothing running.
- **Skin**: *Skin* in the Appearance menu, or the `skin` key, picks the sprites she wears (`skin.toml`, `modules/skins.py`), and the change shows at once on her, her pill and her tray icon.
  It is one PNG of 850x608 px per pose. `idle.png`, `idle_blink.png` and `idle_talk_open.png` are required, and a pose a skin lacks shows as `idle`.
- **Chimes**: *Chimes* in the Voice menu, or the `sounds` key, picks what she rings as she starts listening (`wake`) and as a reply or a task ends (`done`), as notes in Hz or WAV files (`sounds.toml`, `face/sounds.py`).

</details>

<details>
<summary><b>🧑‍💻 Development</b></summary>

## 🧑‍💻 Development

[CONTRIBUTING.md](CONTRIBUTING.md) tells where a change goes, how a package or a data folder extends her, and the checks a pull request passes.
[CODING.md](CODING.md) holds the rules every change follows.

```powershell
$env:CLAIRECHAN_UI_TESTS = 1; uv run pytest tests/test_desktop.py   # opens a Notepad, which takes the focus
uv run prototypes/overlay_demo.py                # plays every expression in a loop
uv run prototypes/voice_demo.py --wav clip.wav   # prints what the listener hears, from the microphone without --wav
uv run python scripts/demo_film/film.py          # renders scripts/demo_film/out/clairechan-demo.mp4 (needs Chrome and ffmpeg)
uv run python scripts/demo_film/render.py 3 night b   # the still frames of shot 3, in frames/
```

The demo video at the top of this file comes out of `scripts/demo_film/`: each shot is an HTML scene (`shots.js`), sought frame by frame in a headless Chrome.
The terminal it shows replays a real Claude Code session, `scripts/demo_film/terminal/session.cast`, recorded by `terminal/record.py`.
It is uploaded with the [gh-image](https://github.com/drogers0/gh-image) extension, as GitHub plays only an attachment under 10 MB:
`gh image scripts/demo_film/out/clairechan-demo.mp4 --repo Stoupy51/ClaireChan` prints the link to paste in place of the old one.

The sprites in `src/clairechan/content/skins/claire/` come out of `tools/sprites/`, a separate uv project described at the top of its `build.py`.

</details>

## License

The code is under the [MIT license](LICENSE). The character's images in `src/clairechan/content/skins/claire/` are not covered by it: all rights to them are reserved by Stoupy51, as their `skin.toml` says.

Its dependencies, installed unmodified, keep their own licences, mostly MIT, BSD or Apache-2.0. The others are weak copyleft, which applies to their own code only:
PySide6 (LGPL-3.0), and in the PC app pyte (LGPL-3.0) and py7zr (LGPL-2.1 or later); in the hub, pywebpush and its py-vapid (MPL-2.0, copyleft per file).
AivisSpeech Engine (LGPL-3.0) runs as a program of its own, beside the app or the hub, and so does NeMo-Speech.cpp, which the meeting diarization downloads, its KenLM under the LGPL-2.1 or later.
AivisSpeech Engine is under the LGPL v3; the voice Mai is under the [ACML 1.0](https://github.com/Aivis-Project/ACML/blob/master/ACML-1.0.md), which allows commercial use and leaves credit optional, but forbids passing it off as its speaker or using it to deceive, defame or campaign.

