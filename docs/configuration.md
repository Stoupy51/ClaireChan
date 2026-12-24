
# Configuration

What the setup asks, the choices it makes, updates, her own code, the config file, characters and skins.

## The setup

Most dependencies are in uv's dependency groups, not in the package's own: `pc` (her ears, her voice, the windows), `hub` and `dev`.
`uv run` and `uv sync` install the three, while `pip install .` installs only what starts none of the programs: install with uv.

The setup asks a mode first, then what the mode needs:

- **Remote Control**, on by default: see [Remote Control or not](#remote-control-or-not).
- **The Claude Desktop app**: whether she may write in its conversations. Desktop has neither an API nor a sync, so she fills and sends its prompt through its window, asking before each send.
- **Her voice**: her replies said aloud in Japanese on the PC.
- **How you speak to her**: the wake phrase and the push to talk keys, or the keys alone (`wake_phrase = false`).
- **Updates**: whether she follows a git branch, such as `main`, see [Updates](#updates).
- **Her accounts**, asked with Remote Control off: more Claude accounts or an OpenAI-compatible API, see [Conversations and accounts](accounts.md).

Then it prepares what she needs:

1. It downloads Whisper (1.6 GB, or 0.5 GB without an NVIDIA GPU) and runs it once.
2. It downloads the wake phrase spotter (18 MB).
3. It downloads [AivisSpeech](https://aivis-project.com/), her voice (0.5 GB), unless `voice = false` in her config.
4. When Claude Code is not signed in, it opens its sign-in page.
5. When Claude Code does not trust her folder yet, it opens Claude Code in `%APPDATA%\ClaireChan\home`: pick *Yes, I trust this folder*, then type `/exit`. This dialog is Claude Code's own safety check, so the app never answers it for you.

Then start her with `uv run clairechan`. Optionally, drag her tray icon next to the clock, as Windows hides new ones behind the `^` arrow, and turn on *Start with Windows* in her tray menu.

## With or without an NVIDIA GPU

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

## Remote Control or not

`remote_control = true` is the default, and the setup's first question about her sessions.
Each conversation is then an interactive `claude --remote-control` in a hidden terminal, named *ClaireChan* followed by its title in claude.ai and the Claude app, which follow it and notify your phone when it waits for you.
The app prints the link of the first one once ready. A session stays in claude.ai's list after you quit, and the app resumes it on its next start.

`remote_control = false` is for a plan without Remote Control, such as some business and enterprise ones.
Each conversation is then a headless `claude --print` in stream-json, whose permission requests she answers on its own pipes.
`uv run clairechan-setup --no-remote-control` sets it. The key is read when she starts.

The hub works with either, and the two modes ask permissions in the same way, by voice. In the Remote Control mode without a hub, a request nobody answered is handed to Claude Code's own dialog.

## Without questions

An agent or a script runs the setup from its flags, which keep what they do not name as it is: `uv run clairechan-setup --mode app --no-remote-control`, `--mode both --url https://claire.example.org:8443`.
The others are `--listen`, `--network`, `--allow-public-network`, `--tls`, `--wsl`, `--runner`, `--phone-voice`, `--claude-desktop`, `--voice`, `--wake-phrase`, `--remote-control` and `--update-branch`.
A hub mode needs `--url` until one is set.
A hub served here goes on being served under a new `--url` on the same host, while a `--url` on another host without `--listen` means the hub now runs on that host.
Going back to `app` puts the hub's settings aside in `%APPDATA%\ClaireChan\hub.off.toml`, and the next `--mode both` takes them again with the tokens.
Each token has a record beside it, such as `runner.token.toml`, of the hub and the device it was issued for: once either changes, the setup pairs this machine again when it serves the hub, else drops the token and asks for a new one.

## Updates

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
It pulls and restarts only while no conversation of the server runs a turn or has a command in the background, so one left running there holds the updates back: `systemctl --user restart clairechan-runner` ends it.
For that, the hub's folder on the server (`~/clairechan` in `deploy/clairechan-hub.service`) must be a git clone, such as `git clone <url> ~/clairechan`, with `origin` reachable without a password, a deploy key for example.

## Her own code

Ask her to change her own code, such as *"make yourself an action that ..."*: the session edits this folder.
The app runs as two processes: her core (her conversations, her ears and her voice) and her face (her windows, her reactions and her actions).
Once the session has nothing running, a change to her face, her actions or a sprite starts her face again alone, in 1.5 s, while the session goes on.
A change to the core starts the whole app again on the same conversation.
A change that stops her from starting is put aside in git (stashed, or her commits reverted), and she tells you which.
By default, she commits only when you explicitly ask for a commit, then pushes unless you say otherwise. Set `commit_changes = true` to commit each change automatically.

## The config file

*Open the config* in the tray menu opens `%APPDATA%\ClaireChan\config.toml`, or the file the `CLAIRECHAN_CONFIG` environment variable names, which explains each key.
A change applies as soon as you save the file, and she tells you what changed.
The agent's model, the commits and the system prompt, which Claude Code reads only when it starts, restart the hidden session on the same conversation once she has nothing running.

- In **Agent**, **Session model** (`model`, default `sonnet`) offers Claude and the models listed by local Codex accounts. **Agent model** (`agent_model`, default `opus`) is the default model of sister sessions.
- For Codex, ClaireChan budgets 4096 tokens per tool result and asks for a summary at 120000 context tokens. Set `tool_output_token_limit` and `model_auto_compact_token_limit` in the account's `config.toml` to change those defaults. The hub's context panel overrides the threshold for one conversation. Auto restores the default.
- **Her ears**: the speech recognition language, the wake phrase, the pause and the phrases that end a spoken request.
- **Her place**: her size, and the room her bubble takes (`bubble_width` and `bubble_height`, in pixels: a longer line wraps, a longer reply scrolls).
- **What she may do**: `apps`, the applications she may use, and `commit_changes`.
- **What she is told**: `prompt` adds to the session's system prompt, such as where your folders are. Her sessions, on the PC and on the server, also read `~/.claude/claire/CLAUDE.md`, your personal instructions, which other Claude Code sessions do not.
- **Your words**: `glossary` lists your own words, such as `"Kubernetes: Cubernetis, Kubernetis"` with the ways Whisper misheard them after a colon: Whisper is told as many as fit in its 223-token prompt before each sentence.
- **Corrections**, two experimental switches, off by default and also under *Listening* in the tray menu: Claude Haiku replaces the words Whisper misheard, from the glossary and the last messages, in about 0.6 s, or leaves the text as heard past 3 s.
  `correct_messages` does it for each request before it is sent to her, by voice on the PC or by the web app's microphone, and `correct_dictation` for the dictation, which then types each sentence once Whisper ended it and Haiku checked it.
  The conversation keeps the corrected text, with a "corrected" mark. In her bubble, a click on it turns the request into what Whisper wrote, and back. In the web app, the mouse over it shows what was heard, and a click or a tap shows both versions.
  The PC sends the glossary and `correct_messages` to the hub, whose Parakeet expects your words and whose Haiku corrects the phone's dictation once it ends.

## Characters, skins and chimes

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
  To give a pose more versions, number them: with `thanks_2.png` and `thanks_3.png` beside `thanks.png`, she shows one of the three at random. `thanks_2_blink.png` and `idle_2_talk_open.png` are the eyes and mouths of a version, and she keeps its eyes open without them.
- **Chimes**: *Chimes* in the Voice menu, or the `sounds` key, picks what she rings as she starts listening (`wake`) and as a reply or a task ends (`done`), as notes in Hz or WAV files (`sounds.toml`, `face/sounds.py`).

