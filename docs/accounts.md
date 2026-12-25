
# Conversations and accounts

How her conversations run, and how she goes on with another account when one reaches its limits.

Each conversation has its own Claude Code session or Codex thread, resumed by its id, listed in `%APPDATA%\ClaireChan\conversations.json`.
With both accounts configured, the PC starts Claude Code and Codex together. Your voice stays on the selected conversation.
The app resumes the latest saved conversation for the other engine or starts a new one. It keeps one session per engine ready and closes extra sessions after 30 minutes of inactivity, but for one that waits for a command in the background or for a prompt it scheduled. The app starts the latter again with itself.

## Machines and accounts

Choose **Forget** beside a disconnected custom machine to remove its name from the hub. Its conversations stay available and it reappears if it reconnects.

The sidebar keeps the last five-hour and weekly usage each browser received, even when a machine disconnects. It shows `?` until the first reading. Names differing only in case share a row when their plan labels match.

In **Settings**, find **Machines and accounts** and choose **Add account** next to the PC, server or other connected machine. Optionally name the account, choose **Claude** or **ChatGPT**, then follow the sign-in link. For ChatGPT, enter the device code on the provider's page. If Claude gives you a code, paste it into the waiting form. An attempt expires after ten minutes. The machine needs its provider CLI on PATH and device sign-in must be available on the account.

The hub signs in one machine at a time. Repeat the sign-in on your other machines using the same account name. The account files and refresh tokens stay on the machine that signed in. For a one-year Claude token, use [manual setup](#manual-setup). That token cannot start Remote Control sessions.

Select a machine and choose from its Claude and Codex models, including in an open conversation. Changing engines starts a session with recent conversation history on the next prompt. **Default model** uses the preferred account from **Usage** for new conversations when available. Codex models come from the local catalog of each ChatGPT account.

The header shows the selected model, effort and, for Codex, the approval setting. During a response, changes apply to the next turn. **Auto** routes approval requests to Codex for review. **Manual** sends them to you. Both request workspace write access with network restrictions.

The usage bars show the plan reported by the local login, such as **ChatGPT Plus** or **Claude Pro**. Accounts with the same plan also show their names. If the plan is unavailable, the account name stays visible.

## Work with both engines

On the PC, keep the parent on Opus at medium effort and ask it to start a Codex sister for a specific folder. The `child_session` tool takes `engine="codex"`, a model ID and an effort. The sister uses the restricted child tools, appears as a separate hub conversation and sends the result to the original parent. Both sessions share the working tree. Give each a separate set of files or wait for one to finish before the other starts editing.

The PC app connects Codex to its MCP server, voice and avatar even when Claude uses Remote Control. A standalone runner has no desktop avatar or PC action server. Codex reads its native settings and the supported user-level Claude HTTP and stdio servers. It is given what a Claude Code session loads of `~/.claude`: `CLAUDE.md`, the rules, the index of the memory and the list of skills, read from there on each start, and reads the project's `CLAUDE.md` itself. If the `AGENTS.md` of your Codex folder is a link to your `CLAUDE.md`, the thread gets it once. Claude-specific hooks and plugins still require Claude.

## Manual setup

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

A Codex account (`engine = "codex"`, logged in with `codex login`, its `config` folder being its `CODEX_HOME`) can run on the PC or a runner. The following example uses the default Codex home.

```toml
[[account]]
name = "codex"
engine = "codex"
```

An OpenAI-compatible API runs the same way, through Codex: the setup writes its `config.toml` in a Codex folder of its own, naming the API's base URL, the model and the environment variable that holds its key, which you set yourself and no file keeps.
Codex speaks only the Responses API, so the API must offer it, not only Chat Completions.

With more than one account, a click on an account's name in the hub's usage panel sends the new conversations of every machine there. A conversation already started stays on its account, until you pick another one at the left of its model.
The one picked takes the next message with the whole history, even when it looked full, as its limits may have reset since. The conversation then stays there however full it gets, across restarts too, until it refuses a turn at its limits. A pin on the button shows that an account is held this way, and picking the one already ticked holds it too, or lets go of it when it is pinned.
A Claude conversation whose account you did not pick resumes by itself on another Claude account past 90 % of a limit, until that limit resets. A turn a limit ended is taken up there with the messages it had not answered, whoever picked the account. So is, on the same account, a turn of the PC that a restart of the app or a crash cut.
The sessions of `claire` in your own terminals stay on their account.
To switch between Claude and ChatGPT, which she never does by herself, choose an account or a model of the other provider in the conversation header and confirm. The next message sends the history saved by the hub, including tool events and pictures, to the selected provider. The new session has its own context limit.

> [!WARNING]
> Using several Claude accounts must follow [Anthropic's terms](https://www.anthropic.com/legal/consumer-terms) and the terms of each plan: check that yours allow it before you list more than one account.
> Moving to another account copies the conversation's whole transcript to that account's folder: your prompts, the code and files the session read, the output of its commands, and any secret they showed. Do not list together accounts that must stay apart, such as a work account and a personal one.

