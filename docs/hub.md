
# The hub and the phone

A hub on your network keeps her conversations, serves the web app for your phone, and gives each conversation to a machine.
A hub or a runner runs on Windows, WSL or Linux. A hub that serves your devices needs a name that points to its machine, a certificate for that name, and a private network or a VPN.

## The app with a hub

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

Then `uv run clairechan-hub pair phone --qr` shows a QR code for the phone, see [The web app](#the-web-app).

The hub answers only the networks of its settings, `hub.toml` in her data folder, never the whole Internet, and only devices that show a token.
Without `--network`, the setup takes the /24 of each private address the hub listens on (10/8, 172.16/12, 192.168/16, the 100.64/10 of CGNAT and Tailscale, IPv6's fc00::/7), never that of a public one.
A public network is accepted only once confirmed, or with `--allow-public-network` without a terminal, and `0.0.0.0/0` or `::/0` never.
A page that stays empty over an OpenVPN tunnel, from a phone on mobile data, means its large packets get lost: `mssfix 1300` in the server's OpenVPN config makes them smaller.

On the PC, the app is itself the `pc` runner once `%APPDATA%\ClaireChan\runner.token` exists.
Her spoken conversations then show live on the phone, which can go on with them, and a permission is answered by voice or on the phone, whichever comes first.
A call that auto mode blocked can be allowed once from the phone.

## The hub alone on a server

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

### Dictation from the phone

The microphone of the web app writes what you say as you say it, with NVIDIA's [Parakeet TDT 0.6b v3](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3) (CC-BY-4.0) on the hub's CPU: French, English and 23 other European languages.
The hub downloads it on its first start, 490 MB to `dictation/` in her data folder, with [Silero VAD](https://github.com/snakers4/silero-vad) (MIT, 0.6 MB) so that silence and noise write nothing, and keeps both in memory.
Parakeet cannot be told a language, so French with English words in it can come out partly in English.
While the PC is connected, its Whisper writes the finished dictation again, in the language of her ears, which takes about a second.
It expects her name, the Claude models' names and the words of the PC's `glossary`.

### Calls

The telephone in the header of a conversation, or of a sister session, starts a voice call about it, from any browser.
Talk as you would to a colleague: she answers when you pause, you cut her off by talking over her, and "mm-hmm" does not.
Claude Sonnet talks with you, on the first Claude account of `accounts.toml`, and knows the history of the session. It hands your requests to the session, which works meanwhile, and tells you aloud what came of them.
Permissions and Claude's questions are still answered on the screen.
Say goodbye to hang up, or press the red button. What you both said stays in the conversation, and the session is told it with your next request.

- The sound goes to your hub only: Parakeet and Silero VAD hear you, and [Piper](https://github.com/OHF-Voice/piper1-gpl)'s voices siwis in French (CC-BY 4.0) and kristin in English (public domain) speak, on its CPU. The hub downloads them on its first start, 65 MB each to `voices/`.
- She answers in the language you speak, French or English, each line said by the voice of its language. Without headphones, a phone that does not cancel her voice from its microphone well may have her cut herself off: turn the volume down.
- A conversation has one call at a time: calling it from another device moves the call there. The hub takes its updates once nobody is on a call.

### Her voice on the phone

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

## Runners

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

While the PC's app is connected, the conversations of the other machines call some of its actions as tools: the groups `screen`, `everyday`, `desktop` and `keys` of [actions.md](actions.md).
They act on the PC, within its tool matrix and its `apps` key, and `press` and `fill` ask you on your phone when they would ask on the PC. A Codex conversation has neither of these two.
An action that `private_tools` names is not offered, as it would keep the conversation on its machine. A tool switched on reaches a conversation at the next start of its session.

## The web app

On a network the hub answers, `clairechan-hub pair phone --qr` prints a QR code that opens the hub's URL with its token, kept after the `#` and never sent to the server.
Add the page to the home screen to install Claire as an app. It:

- lists live conversations under their day and searches their titles, prompts and replies. Select an excerpt to jump to the message. Scroll up and choose **Load earlier messages** to read older turns. The bin of a day deletes its conversations, after listing them;
- switches the PC's push to talk to the selected conversation with **Assistant**. Close a terminal holding the same Codex thread before speaking. Select **Assistant** again to detach;
- zooms a picture opened full size with the wheel or two fingers, a drag moving around it, and a click giving it its own size back before the next one closes it;
- shows, on that picture, where its file lies when a session read it or a reply linked it. For a file of the PC, pressing the path selects it in the PC's File Explorer;
- plays a video a message names (mp4, webm, mov, m4v), read from its machine as you watch or seek: its button shows once the machine has the file. A name without its folder is looked for in the conversation's folder, then in the places its messages and commands named, those naming the file first;
- opens a page a message names (html) full screen, the same way. The page holds all it shows, as it reaches neither the hub nor the network. Its script may call `parent.postMessage({ answer: text }, "*")` to close it and put the text in the message box, for you to send, and `parent.postMessage({ keep: text }, "*")` to find the text again after `#kept=` in its address the next time it opens on that device;
- takes text, or a dictation: a tap on the microphone shows the sound and the words as you say them, ■ puts them in the message box to correct before sending and the arrow sends them at once. A press held dictates until released. Enter sends and Shift+Enter makes a new line. On a phone's or a tablet's screen keyboard, Enter makes the new line and the arrow sends;
- asks for permissions with yes and no, and Claude's questions as lists in the order of her bubble's. Allowing a tool that writes or runs a command asks to confirm first;
- shows the accounts' usage, one line each on a tablet until a tap unfolds it, and reads the replies aloud when that is ticked;
- offers, under a turn a plan's limit ended, to try again, to pick another model, or to go on by itself once the limit resets. The hub then sends "Continue." a minute after the reset, the page closed or not, unless you write first;
- writes **Not read yet** on a message Claude Code keeps for later in its turn, until it reads it. Codex conversations do not have it;
- shows under a working conversation the time of its turn, the tokens written, its steps and what still runs. **Run in background**, beside it once a command or an agent has kept the turn waiting for 3 s, leaves it running and lets the turn go on, with the messages that waited for it. Codex conversations do not have it. Press that line, or **Background commands** in the header, for the shell commands Claude Code left in the background: each with its status, time and output, the last 200 kB of it, and of the file it redirects to. The page names a command, never a path: the machine serves only the files of that command. Codex conversations list none;
- keeps Claude's reasoning folded with the tool calls of the turn, a press showing it, when `"showThinkingSummaries": true` is in Claude Code's `settings.json`. Codex gives none;
- lists what a conversation and the other sessions wrote to each other with **Messages between sessions** in its header: what it received on the left, what it sent on the right, with the reason under a message that did not leave. The name of the other session opens its conversation when the hub has it. Claude's `SendMessage` and what a sister session, Claude or Codex, writes to the assistant are both there. An older one may show its first 300 characters only;
- shows the sister sessions of the PC and those started on a runner's machine with `claude --bg`, with their state and their thread, and offers on each what it offers on a conversation, on any machine. A message starts one whose process ended again, as after a restart of its machine, on its session when Claude Code lists it nowhere. Its permissions and questions are asked and answered like a conversation's, and wait without end: it alone is held. Claire tells aloud those of the PC's sister sessions. One started without ClaireChan's settings takes the answer in its terminal, some 10 to 20 seconds later, until its next restart. **Stop** ends its turn and **Run in background** leaves its commands running. The model, the effort, the compaction window and the Claude account each restart it on its conversation. Another account reads the whole context again without the cache, which the page says first above 100,000 tokens, or when no machine measured it;
- makes a sister session at rest a conversation like the others with **Make it a conversation** in its header, and a conversation that ran a turn on a Claude account a sister session with **Make it a sister session**: the process that held its session stops, and the other kind resumes it with its model, folder and compaction window. A sister session sent to another machine or to a ChatGPT account becomes a conversation first, as Claude Code keeps a background session on one machine and its Claude accounts;
- shows the model and effort of a conversation's last turn and picks those of its next ones, with the models offered by the account on that machine. The model menu stays open while you pick, and applies the picks once you leave it;
- shows how full the context is as a ring on its button, offers a way back to the end of the thread, with a dot when a reply or a question arrived below, and wraps the long lines of code at a tap;
- on a phone, a long press on a message of yours copies it, sends it again or takes it back into the message box, a swipe to the right on a conversation of the list renames or deletes it, and Android's back button closes what is on top before it leaves the app;
- accepts a file or a folder dropped from the PC's File Explorer: for a conversation on the PC, its absolute path goes into the message, which Claude reads in place. For one on the server, a file of up to 50 MB is sent to the hub and its path there put in, a folder being refused, to be zipped first.

Its chart button opens the consumption of every turn of every machine over the last 7, 30 or 90 days: tokens read, written, their cost through the API (a way to compare on a subscription, not a bill), working time, by day, conversation, model, account and machine, and the background agents the PC's usage log holds.
A conversation whose context passes 150,000 tokens is flagged there, and its thread says so once: each step reads it all again, so a new conversation costs less and resumes faster.

- **Devices**: `clairechan-hub devices` lists them and `clairechan-hub revoke <id>` revokes one. Pairing a name again in the same role revokes the token it had.
- **Tokens**: a phone's token lasts `client_token_days` (30 by default in `hub.toml`, 0 for ever) since it was issued or last renewed, which the page does each day it is opened. Its settings' "Sign this device out" revokes it. Runners and terminals keep theirs, in files of their user only, until revoked.
- **Notifications**: they tell push services who runs the hub, by its URL without its port or by `contact = "mailto:you@example.org"` in `hub.toml`.

When the PC is back, it takes back at their next prompt the conversations the server took over, never those you put on the server yourself.

## Mind maps

The page's mind map button lists the maps the hub keeps and opens one, edited at once on every device that shows it.
Each map of the list shows drawn small, as it is folded, with its number of ideas, how long ago it changed, how many of its tasks are done, the next one due and the sessions at work on it.
**Import a MindMeister export** takes the `.json` of a map MindMeister exported, with its order, folded branches and notes.
A deleted map waits 30 days in the bin under the list, where it can be restored with its history.

- **Keys**: those of MindMeister. Tab adds a child, Enter a sibling, F2 or typing edits, Delete removes a branch, Space folds it, the arrows move, Ctrl+Z undoes, Ctrl+F finds, Ctrl+0 shows the whole map, Alt+1, Alt+2 and Alt+0 show one level, two or all.
- **Mouse and fingers**: drag the board to move it, the wheel or two fingers to zoom toward the pointer, an idea to put it elsewhere (a finger rests on it first). Shift with the wheel, or a trackpad's two fingers going sideways, move the map. The square on the selected idea's corner sets its width, a double click on it gives the automatic width back.
- **Text**: an idea's title takes Markdown on several lines (Shift+Enter), its links open. Ctrl+V of a picture puts it on the selected idea, Ctrl+V of indented lines adds them as a branch, Ctrl+C copies a branch as such lines.
- **Several ideas**: Ctrl+click or Shift+click adds an idea to the selection, Shift with a drag of the board draws a rectangle, Ctrl+A takes all, and **Select several ideas** in the toolbar's menu does it with a finger. A drag, a style, an icon, a copy or Delete then applies to all.
- **Look**: the drop sets the color, the shape and a boundary around the branch, the smiley adds icons and emoji. Ctrl+Shift+V gives the selected ideas the style of the last idea copied. The eye button, **Theme, lines and font**, changes the whole map.
- **Tasks and details**: Ctrl+Enter makes an idea a task to do, then done, then none. Ctrl+F2 opens its note, due date, files (50 MB each) and comments. A video or a sound plays in the page. A file dropped on an idea is attached to it.
- **Connections and floating ideas**: the toolbar's menu connects two ideas, and a press on the line sets its label, arrows and color. A double click or a double tap on the empty board makes an idea tied to no other, which a drop on another idea attaches.
- **Views**: the eye button shows the map as an outline (Ctrl+Shift+O), lists its tasks with the next due first, presents it branch by branch, or hides the bars (Ctrl+Shift+F).
- **Without the hub**: the maps already opened on the device stay there, edited as usual, and the list keeps the last drawing it read of the others. The changes wait on the device, page closed or not, and go once the hub is back. Pictures and files need the hub.
- **Export**: the button beside the zoom gives the map as a PNG or JPG picture, or prints it (a PDF from the print dialog), folded branches staying folded. **Markdown**, with notes, tasks, comments and pictures, and **Mermaid**, a `mindmap` block, take every branch.
- **History**: the clock button lists every change kept, with its time and the device or machine that made it. A moment shows the map as it was then, read only, and **Restore this version** makes the map so again in one step that Ctrl+Z takes back.
- **Sessions**: the Claude and Codex sessions of the PC and of the runners read and edit the maps through the MCP tools `map_list`, `map_read`, `map_change` and `map_create`, with nothing to pair: each machine serves them on its loopback and relays the calls over its own connection to the hub. A Claude Code started by hand on a runner's machine gets them with `claude mcp add --transport http maps http://127.0.0.1:<port>/<token>`, the port and the token being those of `runner_address.json`, beside `runner.token`.

## Live

The page's pulse button shows every session that works, or ended a turn in the last 3 hours, on the PC and on the runners, sister sessions and the dream among them.

- **Map or column**: the sessions spread as a mind map, a branch per folder they work in, which moves and zooms as a mind map does. A narrow screen opens them as a column, where **Spread** shows the map too.
- **A session**: its card tells since when it works, what it does now, how far the steps it listed for itself are (Claude Code's task list, Codex's plan), its model and its machine. The round sign of a session at work draws its last tool call: a command, a file it edits or reads, a search, a web page, an agent. One that waits for your answer is ringed and shows a question mark, one that ended tells when.
- **Its branch**: lights run along the branches that lead to a session at work, and each tool call goes up from its card to the root as a spark. A branch is wider the more tools its turn called, and that of a project the more its sessions work. Nothing moves where the system asks for less motion, nor while another page shows.
- **Its panel**: a press on a card opens what it said last, its steps, its last tool calls, what it wrote to the other sessions, and a box to write to it.
- **Its idea**: a session says which idea of a mind map it works on with the MCP tool `map_work`. Its panel names the idea and shows it in its map, and the map shows the session on that idea while it works. **Change**, then a press on an idea, corrects it. A session that keeps no list takes the tasks under its idea as its steps.
- **Activity**: the button at the top lists, the last first, the sessions that started, asked something or ended a turn in the last 12 hours, and what they wrote to one another, which flies from one card to the other as the hub learns it. A line opens its session.
- **Dream**: while the PC dreams, and for 3 hours after, **Dream** shows it as a night: its steps, its readers, and a star for each change it proposes.
- **Sessions**: `live_sessions`, served beside the tools of the mind maps, tells a session what the others do.

A session `claire` runs in a terminal shows there with what it does, without its steps. The hub knows nothing of one started with `claude --bg` outside ClaireChan.

## `claire` in a terminal

`claire` starts Claude Code in the current folder and shows its prompts, tools and replies live on the phone, which can go on with the conversation afterwards.
Claude Code asks its permissions as usual. `claire --dangerously-skip-permissions` runs every command without asking, as any argument goes to Claude Code: keep it for folders you trust.

- **PowerShell**: load `scripts/claire.ps1` from your profile, as `. '<ClaireChan>\scripts\claire.ps1'`. Its token, `clairechan-hub pair pc-terminal --role terminal`, is in `%APPDATA%\ClaireChan\terminal.token`, which the setup writes when the hub runs on the PC.
- **WSL**: install `scripts/claire.sh` as `~/.local/bin/claire`. Its token, `clairechan-hub pair wsl-terminal --role terminal`, goes in `~/.config/clairechan/terminal.token`, and the hub's URL as `url = "https://claire.example.org:8443"` in `~/.config/clairechan/hub.toml`.

Claude Code refuses http hooks to private addresses, so a `curl` command hook posts each event to `/api/hook`, its header read from a file of the user only.
The hub takes the machine from the token's name (`pc-terminal` posts for `pc`, `wsl-terminal` for `wsl`), and refuses the hooks of a conversation another machine holds.

`uv run clairechan-import` hands the hub the past Claude Code sessions of the PC and of WSL (`--dry-run` counts them first), with their history, so that Claire lists them and picks them up where they stopped.

