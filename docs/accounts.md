
# Conversations and accounts

How her conversations run, and how she goes on with another account when one reaches its limits.

Each conversation is a Claude Code session of its own, resumed by its id, listed in `%APPDATA%\ClaireChan\conversations.json`.
The one your voice talks to runs as long as the app does. Another one runs while it works, and closes after 30 min with nothing to do, until its next request.

To go on when an account reaches its limits, `clairechan-setup` adds more accounts and signs each in.
On the PC, it then offers to sign the account in on the server whose runner goes on while the PC is off: it makes a `claude setup-token` login, sends it over SSH, lists the account in the server's `accounts.toml` and restarts its runner.
By hand, log in to each in a folder of its own (`$env:CLAUDE_CONFIG_DIR = "C:\Users\you\.claude-pro"; claude`, then `/login`), and list them in `%APPDATA%\ClaireChan\accounts.toml`:

```toml
[[account]]
name = "perso"          # Claude Code's own folder, ~/.claude

[[account]]
name = "pro"
config = "C:/Users/you/.claude-pro"
```

Each Claude account of its own folder runs with your `~/.claude` setup: its `rules`, `skills`, `memory`, `hooks`, `agents` and `plugins` folders are links to yours, its `CLAUDE.md` imports yours, and your `settings.json` is copied there at each start.
Its login and its transcripts stay its own. A folder the account already has is kept as it is.

A Codex account (`engine = "codex"`, logged in with `codex login`, its `config` folder being its `CODEX_HOME`) takes over on a runner, told the conversation's history since a Claude session cannot be resumed in Codex:

```toml
[[account]]
name = "codex"
engine = "codex"
```

An OpenAI-compatible API runs the same way, through Codex: the setup writes its `config.toml` in a Codex folder of its own, naming the API's base URL, the model and the environment variable that holds its key, which you set yourself and no file keeps.
Codex speaks only the Responses API, so the API must offer it, not only Chat Completions.

With more than one account, a click on an account's name in the hub's usage panel sends the new conversations of every machine there. A conversation already started stays on its account.
Past 90 % of its 5-hour window or of its week, the next conversation she starts goes to an account of the same engine with room, otherwise to the one with the most room left.
A turn that fails on the limits goes on with another account, its transcript copied there, after a single "Continue.". This happens with `remote_control = false` only: in the Remote Control mode, each conversation stays on its account.

> [!WARNING]
> Using several Claude accounts must follow [Anthropic's terms](https://www.anthropic.com/legal/consumer-terms) and the terms of each plan: check that yours allow it before you list more than one account.
> Moving to another account copies the conversation's whole transcript to that account's folder: your prompts, the code and files the session read, the output of its commands, and any secret they showed. Do not list together accounts that must stay apart, such as a work account and a personal one.

